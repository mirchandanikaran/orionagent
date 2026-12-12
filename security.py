"""ORION defense module: intrusion monitoring, bans, device discovery, file integrity,
posture audit, on-demand scans (nmap, lynis, chkrootkit) and lockdown. Defensive use on own server/network only."""
import glob
import hashlib
import ipaddress
import json
import os
import re
import subprocess
import threading
import time
from collections import Counter

import psutil

from sysinfo import run

import config

STATE_DIR = config.STATE_DIR
DEVICES_F = os.path.join(STATE_DIR, "devices.json")
FIM_F = os.path.join(STATE_DIR, "fim.json")
LOCK_F = os.path.join(STATE_DIR, "lockdown.json")
JAILS = ("sshd", "orion")
LAN_IFACES = config.interfaces()

FIM_PATHS = [
    "/etc/passwd", "/etc/shadow", "/etc/group", "/etc/gshadow", "/etc/sudoers", "/etc/sudoers.d/*",
    "/etc/ssh/sshd_config", "/etc/ssh/sshd_config.d/*", "/root/.ssh/authorized_keys", "/home/*/.ssh/authorized_keys",
    "/etc/crontab", "/etc/cron.d/*", "/var/spool/cron/crontabs/*", "/etc/hosts", "/etc/ld.so.preload",
    "/etc/pam.d/sshd", "/etc/pam.d/common-auth", "/etc/systemd/system/*.service", "/etc/rc.local",
]

LOCKDOWN_RULES = [  # (iface, port, proto)
    *[(i, p, "tcp") for i in LAN_IFACES for p in (139, 445, config.PORT)],
    *[(i, p, "udp") for i in LAN_IFACES for p in (137, 138)],
]


def _load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def own_ips():
    return {a.address for al in psutil.net_if_addrs().values() for a in al if a.family.name in ("AF_INET", "AF_INET6")}


def local_networks():
    nets = {}
    for name, al in psutil.net_if_addrs().items():
        for a in al:
            if a.family.name == "AF_INET" and name in LAN_IFACES and a.netmask:
                nets[name] = ipaddress.ip_network(f"{a.address}/{a.netmask}", strict=False)
    return nets


def in_local_net(ip):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return addr.is_loopback or any(addr in n for n in local_networks().values()) or addr in ipaddress.ip_network("100.64.0.0/10")


# ---------------------------------------------------------------- intrusion log
SSH_FAIL = re.compile(r"(Failed password|Failed publickey|Invalid user|authentication failure|maximum authentication attempts).*?(?:from|rhost=)\s*([0-9a-fA-F.:]+)")
SSH_OK = re.compile(r"Accepted (\w+) for (\S+) from ([0-9a-fA-F.:]+)")
ORION_FAIL = re.compile(r"\]: ORION auth failure from ([0-9a-fA-F.:]+)$")


def auth_events(hours=24):
    since = f"-{int(hours)}h"
    _, ssh = run(["journalctl", "--no-pager", "-o", "short-iso", "--since", since, "-t", "sshd", "-t", "sshd-session"], timeout=20)
    _, orion = run(["journalctl", "--no-pager", "-o", "short-iso", "--since", since, "-u", "orion", "-g", "ORION auth failure"], timeout=20)
    fails, oks, recent = Counter(), [], []
    for line in ssh.splitlines():
        m = SSH_FAIL.search(line)
        if m:
            fails[m.group(2)] += 1
            recent.append({"t": line[:19], "kind": "ssh-fail", "ip": m.group(2), "msg": m.group(1)})
            continue
        m = SSH_OK.search(line)
        if m:
            oks.append({"t": line[:19], "method": m.group(1), "user": m.group(2), "ip": m.group(3)})
    ofails = Counter()
    for line in orion.splitlines():
        m = ORION_FAIL.search(line)
        if m:
            ofails[m.group(1)] += 1
            recent.append({"t": line[:19], "kind": "orion-fail", "ip": m.group(1), "msg": "Dashboard login failed"})
    total = sum(fails.values()) + sum(ofails.values())
    top = (fails + ofails).most_common(8)
    return {"hours": hours, "failed": total, "ssh_failed": sum(fails.values()), "orion_failed": sum(ofails.values()),
            "top": [{"ip": ip, "count": c, "local": in_local_net(ip)} for ip, c in top],
            "logins": oks[-10:][::-1], "recent": recent[-15:][::-1]}


# ---------------------------------------------------------------- fail2ban
def bans():
    out = {"active": False, "jails": {}, "banned": []}
    code, _ = run(["systemctl", "is-active", "fail2ban"])
    out["active"] = code == 0
    if not out["active"]:
        return out
    for j in JAILS:
        code, txt = run(["fail2ban-client", "status", j], timeout=8)
        if code != 0:
            continue
        g = lambda k: (re.search(k + r":\s*(.*)", txt) or [None, ""])[1].strip()  # noqa: E731
        ips = g("Banned IP list").split()
        out["jails"][j] = {"failed_now": int(g("Currently failed") or 0), "failed_total": int(g("Total failed") or 0),
                           "banned_now": int(g("Currently banned") or 0), "banned_total": int(g("Total banned") or 0)}
        out["banned"] += [{"ip": ip, "jail": j} for ip in ips]
    return out


def ban(ip):
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return False, f"'{ip}' isn't a valid IP address."
    ip = str(addr)
    if ip in own_ips() or addr.is_loopback:
        return False, "That's one of my own addresses. I won't block myself."
    if addr in ipaddress.ip_network("100.64.0.0/10"):
        return False, "That's a Tailscale address, which is your own device. Not blocking it."
    code, out = run(["fail2ban-client", "set", "sshd", "banip", ip])
    if code != 0:
        code, out = run(["ufw", "insert", "1", "deny", "from", ip, "comment", "orion-manual-ban"])
    return code == 0, (f"{ip} is now blocked." if code == 0 else out.strip())


def unban(ip):
    try:
        ip = str(ipaddress.ip_address(ip.strip()))
    except ValueError:
        return False, f"'{ip}' isn't a valid IP address."
    ok = False
    for j in JAILS:
        code, _ = run(["fail2ban-client", "set", j, "unbanip", ip])
        ok = ok or code == 0
    code, _ = run(["ufw", "delete", "deny", "from", ip])
    ok = ok or code == 0
    return ok, f"{ip} unblocked." if ok else f"{ip} wasn't blocked."


# ---------------------------------------------------------------- connections
def connections():
    rows = []
    for c in psutil.net_connections(kind="inet"):
        if c.status != psutil.CONN_ESTABLISHED or not c.raddr:
            continue
        rip = c.raddr.ip
        if ipaddress.ip_address(rip).is_loopback:
            continue
        try:
            pname = psutil.Process(c.pid).name() if c.pid else "?"
        except Exception:  # noqa: BLE001
            pname = "?"
        rows.append({"proc": pname, "lport": c.laddr.port, "rip": rip, "rport": c.raddr.port,
                     "inbound": c.laddr.port in {22, 445, 139, config.PORT}, "local": in_local_net(rip) or ipaddress.ip_address(rip).is_private})
    rows.sort(key=lambda r: (r["local"], not r["inbound"]))
    return rows


# ---------------------------------------------------------------- device discovery
def scan_devices():
    known = _load(DEVICES_F, {})
    first_run = not known
    seen, new = [], []
    now = time.time()
    for iface, label in LAN_IFACES.items():
        if iface not in local_networks():
            continue
        code, out = run(["arp-scan", "-x", "--ouifile=/usr/share/arp-scan/ieee-oui.txt", "-I", iface, "--localnet", "-r", "2", "-t", "300"], timeout=60)
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            ip, mac = parts[0], parts[1].lower()
            vendor = parts[2] if len(parts) > 2 else ""
            d = known.get(mac)
            if not d:
                d = known[mac] = {"mac": mac, "first": now, "trusted": first_run, "name": ""}
                if not first_run:
                    new.append(mac)
            d.update(ip=ip, iface=iface, net=label, last=now, vendor=d.get("vendor") or _vendor(mac, vendor))
            seen.append(mac)
    _save(DEVICES_F, known)
    return {"seen": len(seen), "new": [known[m] for m in new], "first_run": first_run}


def _vendor(mac, fallback):
    if fallback and "unknown" not in fallback.lower():
        return fallback
    if int(mac.split(":")[0], 16) & 2:
        return "Private (randomized) MAC"
    return "Unknown vendor"


def devices():
    known = _load(DEVICES_F, {})
    now = time.time()
    res = [{**d, "online": now - d.get("last", 0) < 900} for d in known.values()]
    res.sort(key=lambda d: (d["trusted"], not d["online"], d.get("ip", "")))
    return res


def trust_device(mac=None, name=None):
    known = _load(DEVICES_F, {})
    n = 0
    for m, d in known.items():
        if mac is None or m == mac.lower():
            if not d["trusted"]:
                n += 1
            d["trusted"] = True
            if name and mac:
                d["name"] = name[:40]
    _save(DEVICES_F, known)
    return n


# ---------------------------------------------------------------- file integrity
def _hash_targets():
    res = {}
    for pat in FIM_PATHS:
        for p in glob.glob(pat):
            try:
                with open(p, "rb") as f:
                    res[p] = hashlib.sha256(f.read()).hexdigest()
            except OSError:
                pass
    return res


def fim_check():
    base = _load(FIM_F, None)
    cur = _hash_targets()
    if base is None:
        _save(FIM_F, {"t": time.time(), "files": cur})
        return {"baseline": True, "changed": [], "added": [], "removed": [], "count": len(cur), "t": time.time()}
    bf = base["files"]
    return {"baseline": False, "count": len(cur), "t": base["t"],
            "changed": sorted(p for p in cur if p in bf and bf[p] != cur[p]),
            "added": sorted(p for p in cur if p not in bf),
            "removed": sorted(p for p in bf if p not in cur)}


def fim_accept():
    cur = _hash_targets()
    _save(FIM_F, {"t": time.time(), "files": cur})
    return len(cur)


def clear_issues(files, macs, sampler):
    """Accept the file changes and trust the devices a person was shown, and nothing that turned up since."""
    f = fim_check()
    bad = f["changed"] + f["removed"] + f["added"]
    if set(bad) - set(files):
        return False, "More files have changed since you looked. Check the list again."
    if bad:
        fim_accept()
        sampler._alert_state["fim"] = False
    macs = [m.lower() for m in macs if isinstance(m, str) and m]  # an empty one would mean "trust all"
    n = sum(trust_device(m) for m in macs)
    gone = {"dev:" + m for m in macs} | ({"fim"} if bad else set())
    keep = [a for a in list(sampler.alerts) if a["key"] not in gone]
    sampler.alerts.clear()
    sampler.alerts.extend(keep)
    done = []
    if bad:
        done.append(f"accepted {len(bad)} file change{'s' if len(bad) != 1 else ''}")
    if n:
        done.append(f"trusted {n} device{'s' if n != 1 else ''}")
    return True, ("Cleared: " + " and ".join(done) + ".") if done else "There was nothing to clear."


# ---------------------------------------------------------------- posture audit (fast, built-in)
def posture():
    checks = []

    def add(name, ok, detail, weight=10, fix=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail, "weight": weight, "fix": fix})

    _, ufw = run(["ufw", "status"])
    add("Firewall active", "Status: active" in ufw, "ufw is " + ("active" if "Status: active" in ufw else "INACTIVE"), 20, "sudo ufw enable")
    add("Brute-force protection", run(["systemctl", "is-active", "fail2ban"])[0] == 0, "fail2ban watching SSH and ORION", 15, "sudo systemctl enable --now fail2ban")
    _, sshd = run(["sshd", "-T"])
    sv = dict(l.split(" ", 1) for l in sshd.splitlines() if " " in l)
    keys = any(os.path.getsize(p) > 0 for p in glob.glob("/home/*/.ssh/authorized_keys") if os.path.exists(p))
    add("SSH key-only login", sv.get("passwordauthentication") == "no", "Password logins are " + ("off" if sv.get("passwordauthentication") == "no" else "ON") +
        ("" if keys else " (no SSH keys installed yet)"), 15, "Add your SSH public key, then set PasswordAuthentication no")
    add("SSH root login disabled", sv.get("permitrootlogin") == "no", f"PermitRootLogin {sv.get('permitrootlogin')}", 10)
    add("SSH auth attempts limited", int(sv.get("maxauthtries", 6)) <= 3, f"MaxAuthTries {sv.get('maxauthtries')}", 5)
    _, ua = run(["systemctl", "is-enabled", "unattended-upgrades"])
    add("Automatic security updates", "enabled" in ua, "unattended-upgrades " + ua.strip(), 10)
    _, upg = run(["apt", "list", "--upgradable"], timeout=60)
    sec = [l.split("/")[0] for l in upg.splitlines() if "-security" in l]
    add("No pending security patches", not sec, f"{len(sec)} pending" + (": " + ", ".join(sec[:4]) if sec else ""), 10, "sudo apt upgrade")
    uid0 = []
    empty = []
    try:
        uid0 = [l.split(":")[0] for l in open("/etc/passwd") if l.split(":")[2] == "0" and not l.startswith("root:")]
        empty = [l.split(":")[0] for l in open("/etc/shadow") if l.split(":")[1] == ""]
    except (OSError, IndexError):
        pass
    add("No hidden root accounts", not uid0, "Extra UID 0: " + ", ".join(uid0) if uid0 else "Only root has UID 0", 15)
    add("No passwordless accounts", not empty, ("Empty passwords: " + ", ".join(empty)) if empty else "All accounts have passwords or are locked", 15)
    fim = fim_check()
    add("Critical files unchanged", not (fim["changed"] or fim["added"] or fim["removed"]),
        f"{fim['count']} files watched" + (f"; changed: {', '.join(fim['changed'][:3])}" if fim["changed"] else ""), 15, "Say 'accept file changes' if you made them")
    exposed = sorted({c.laddr.port for c in psutil.net_connections(kind="inet")
                      if c.status == psutil.CONN_LISTEN and c.laddr.ip in ("0.0.0.0", "::")})
    add("Minimal exposed ports", len(exposed) <= 5, "Listening on all interfaces: " + ", ".join(map(str, exposed)), 5)
    lock = _load(LOCK_F, {}).get("on", False)
    total = sum(c["weight"] for c in checks)
    score = round(100 * sum(c["weight"] for c in checks if c["ok"]) / total)
    return {"score": score, "checks": checks, "lockdown": lock}


# ---------------------------------------------------------------- long jobs (nmap, lynis, chkrootkit)
JOBS = {}
_jlock = threading.Lock()


def _job(name, fn):
    with _jlock:
        if JOBS.get(name, {}).get("running"):
            return False
        JOBS[name] = {"running": True, "start": time.time(), "result": None}

    def wrap():
        try:
            res = fn()
        except Exception as e:  # noqa: BLE001
            res = {"error": str(e)}
        JOBS[name] = {"running": False, "start": JOBS[name]["start"], "end": time.time(), "result": res}
        _save(os.path.join(STATE_DIR, f"job-{name}.json"), JOBS[name])
    threading.Thread(target=wrap, daemon=True).start()
    return True


def job_status(name):
    if name not in JOBS:
        j = _load(os.path.join(STATE_DIR, f"job-{name}.json"), None)
        if j:
            JOBS[name] = j
    return JOBS.get(name)


def start_portscan(target="self"):
    if target in ("self", "", None):
        target = "127.0.0.1"
    try:
        addr = ipaddress.ip_address(target)
    except ValueError:
        return False, "Give me an IP address on your own network."
    if not in_local_net(str(addr)):
        return False, "I only scan devices on your own networks (home LAN, Wi-Fi AP, Tailscale)."

    def go():
        _, out = run(["nice", "-n", "19", "ionice", "-c3", "nmap", "-Pn", "-T4", "--top-ports", "200", "-sV", "--version-light", "-oX", "-", str(addr)], timeout=600)
        ports = []
        for m in re.finditer(r'<port protocol="(\w+)" portid="(\d+)"><state state="(\w+)"[^>]*/><service name="([^"]*)"(?:[^>]*product="([^"]*)")?(?:[^>]*version="([^"]*)")?', out):
            if m.group(3) == "open":
                ports.append({"port": int(m.group(2)), "proto": m.group(1), "service": m.group(4), "product": " ".join(x for x in (m.group(5), m.group(6)) if x)})
        return {"target": str(addr), "open": ports}
    return (_job("portscan", go), f"Scanning the top 200 ports on {addr}.")


def start_lynis():
    def go():
        run(["nice", "-n", "19", "ionice", "-c3", "lynis", "audit", "system", "--quick", "--no-colors", "--cronjob"], timeout=1500)
        rep = {}
        warns, sugg = [], []
        try:
            for line in open("/var/log/lynis-report.dat"):
                k, _, v = line.strip().partition("=")
                if k == "hardening_index":
                    rep["index"] = int(v)
                elif k == "warning[]":
                    warns.append(v.split("|")[1] if "|" in v else v)
                elif k == "suggestion[]":
                    sugg.append(v.split("|")[1] if "|" in v else v)
                elif k == "lynis_tests_done":
                    rep["tests"] = int(v)
        except OSError as e:
            return {"error": str(e)}
        rep.update(warnings=warns[:15], suggestions=sugg[:25], n_suggestions=len(sugg))
        return rep
    return (_job("lynis", go), "Running a full Lynis hardening audit. On this CPU it takes a few minutes.")


def start_rootkit():
    def go():
        _, out = run(["nice", "-n", "19", "ionice", "-c3", "chkrootkit", "-q"], timeout=1500)
        infected = [l.strip() for l in out.splitlines() if "INFECTED" in l]
        warnings = [l.strip() for l in out.splitlines() if l.strip() and "INFECTED" not in l][:20]
        return {"infected": infected, "notes": warnings}
    return (_job("rootkit", go), "Rootkit scan started with chkrootkit. Give it a few minutes.")


# ---------------------------------------------------------------- lockdown
def lockdown_active():
    return _load(LOCK_F, {}).get("on", False)


def lockdown(on):
    state = _load(LOCK_F, {"on": False})
    if on and state.get("on"):
        return True, "Lockdown is already active."
    if not on and not state.get("on"):
        return True, "Lockdown isn't active."
    errs = 0
    for iface, port, proto in LOCKDOWN_RULES:
        spec = ["deny", "in", "on", iface, "to", "any", "port", str(port), "proto", proto]
        cmd = ["ufw", "insert", "1", *spec, "comment", "orion-lockdown"] if on else ["ufw", "delete", *spec]
        errs += run(cmd)[0] != 0
    _save(LOCK_F, {"on": on, "t": time.time()})
    if on:
        return errs == 0, "Lockdown engaged. File sharing and this dashboard are closed to the home LAN and Wi-Fi. SSH and Tailscale stay open, so you can still reach me."
    return errs == 0, "Lockdown lifted. File sharing and LAN access restored."


# ---------------------------------------------------------------- threat level
def threat(ev, bn, fim, devs, post):
    reasons = []
    level = 0
    if fim["changed"] or fim["removed"]:
        level = 2; reasons.append(f"critical files changed: {', '.join((fim['changed'] + fim['removed'])[:2])}")
    rk = (job_status("rootkit") or {}).get("result") or {}
    if rk.get("infected"):
        level = 2; reasons.append("rootkit scanner flagged files")
    ext = [t for t in ev["top"] if not t["local"]]
    if ev["failed"] >= 50:
        level = max(level, 2 if ext else 1); reasons.append(f"{ev['failed']} failed logins in 24 hours")
    elif ev["failed"] >= 5:
        level = max(level, 1); reasons.append(f"{ev['failed']} failed logins in 24 hours")
    untrusted = [d for d in devs if not d["trusted"] and d["online"]]
    if untrusted:
        level = max(level, 1); reasons.append(f"{len(untrusted)} unrecognised device{'s' if len(untrusted) > 1 else ''} on the network")
    if post["score"] < 60:
        level = max(level, 1); reasons.append(f"hardening score {post['score']}")
    if bn["banned"]:
        reasons.append(f"{len(bn['banned'])} address{'es' if len(bn['banned']) > 1 else ''} currently banned")
    return {"level": ["green", "amber", "red"][level], "reasons": reasons}


class Watcher(threading.Thread):
    """Background guard: device sweeps, integrity checks and login-failure spikes feed the alert feed."""
    daemon = True

    def __init__(self, sampler):
        super().__init__(name="security-watch")
        self.sampler = sampler
        self.last_fail = None
        self.cache = {}

    def run(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        time.sleep(5)
        tick = 0
        while True:
            try:
                if tick % 10 == 0:  # every 10 min
                    r = scan_devices()
                    for d in r["new"]:
                        self.sampler.alerts.appendleft({"t": time.time(), "level": "warning", "key": "dev:" + d["mac"],
                                                        "msg": f"New device on {d['net']} — {d['ip']} ({d['vendor']})"})
                if tick % 5 == 0:  # every 5 min
                    f = fim_check()
                    bad = f["changed"] + f["removed"]
                    self.sampler.alert("fim", "critical", f"Critical file changed — {', '.join(bad[:2])}", bool(bad))
                ev = auth_events(1)
                if self.last_fail is not None and ev["failed"] - self.last_fail >= 5:
                    ip = ev["top"][0]["ip"] if ev["top"] else "?"
                    self.sampler.alerts.appendleft({"t": time.time(), "level": "warning", "key": "brute",
                                                    "msg": f"Login attack in progress — {ev['failed']} failures in the last hour, top source {ip}"})
                self.last_fail = ev["failed"]
            except Exception as e:  # noqa: BLE001
                print("security watcher error", e, flush=True)
            tick += 1
            time.sleep(60)


_cache = {}


def cached(key, ttl, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


def invalidate():
    _cache.clear()


def summary():
    return cached("summary", 15, _summary)


def _summary():
    ev = auth_events(24)
    bn = bans()
    fim = fim_check()
    devs = devices()
    post = cached("posture", 300, posture)
    return {"events": ev, "bans": bn, "fim": fim, "devices": devs, "posture": post,
            "threat": threat(ev, bn, fim, devs, post),
            "jobs": {k: job_status(k) for k in ("portscan", "lynis", "rootkit")}}
