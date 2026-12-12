"""ORION telemetry: background sampler + system queries (psutil, systemd, tailscale, journald)."""
import json
import os
import re
import socket
import subprocess
import threading
import time
from collections import deque

import psutil

import config

HISTORY = 120  # seconds of history kept for charts

# Services ORION watches on this box. Units that don't exist are skipped.
WATCHED = [
    ("smbd", "Samba file share"),
    ("nmbd", "Samba name service"),
    ("tailscaled", "Tailscale VPN"),
    ("ssh", "Secure shell"),
    ("NetworkManager", "Network / Wi-Fi AP"),
    ("transmission-daemon", "Torrent client"),
    ("cron", "Scheduler"),
    ("thermald", "Thermal daemon"),
    ("unattended-upgrades", "Auto updates"),
    ("systemd-resolved", "DNS resolver"),
    ("avahi-daemon", "mDNS discovery"),
    ("orion", "ORION (me)"),
]
# Stopping these would cut remote access or kill ORION itself.
PROTECTED_STOP = {"ssh", "sshd", "tailscaled", "NetworkManager", "orion", "systemd-networkd", "dbus"}


def run(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:  # noqa: BLE001
        return 1, str(e)


class Sampler(threading.Thread):
    daemon = True

    def __init__(self):
        super().__init__(name="sampler")
        self.lock = threading.Lock()
        self.cpu = deque(maxlen=HISTORY)
        self.mem = deque(maxlen=HISTORY)
        self.rx = deque(maxlen=HISTORY)
        self.tx = deque(maxlen=HISTORY)
        self.temp = deque(maxlen=HISTORY)
        self.percore = []
        self.alerts = deque(maxlen=50)
        self._alert_state = {}
        self._hot_since = {}
        self._last_net = psutil.net_io_counters()
        self._last_t = time.time()
        self.services_cache = {}
        psutil.cpu_percent(percpu=True)

    def alert(self, key, level, msg, active):
        prev = self._alert_state.get(key, False)
        if active and not prev:
            self.alerts.appendleft({"t": time.time(), "level": level, "msg": msg, "key": key})
        elif prev and not active:
            self.alerts.appendleft({"t": time.time(), "level": "good", "msg": msg.split(" —")[0] + " — back to normal", "key": key})
        self._alert_state[key] = active

    def sustained(self, key, cond, secs):
        if cond:
            self._hot_since.setdefault(key, time.time())
            return time.time() - self._hot_since[key] >= secs
        self._hot_since.pop(key, None)
        return False

    def run(self):
        tick = 0
        while True:
            try:
                self.sample(tick)
            except Exception as e:  # noqa: BLE001
                print("sampler error", e, flush=True)
            tick += 1
            time.sleep(1)

    def sample(self, tick):
        per = psutil.cpu_percent(percpu=True)
        tot = sum(per) / len(per)
        vm = psutil.virtual_memory()
        net = psutil.net_io_counters()
        now = time.time()
        dt = max(now - self._last_t, 0.001)
        rx = (net.bytes_recv - self._last_net.bytes_recv) / dt
        tx = (net.bytes_sent - self._last_net.bytes_sent) / dt
        self._last_net, self._last_t = net, now
        t = cpu_temp()
        with self.lock:
            self.percore = per
            self.cpu.append(round(tot, 1))
            self.mem.append(round(vm.percent, 1))
            self.rx.append(round(rx))
            self.tx.append(round(tx))
            self.temp.append(t)
        # alerts
        self.alert("cpu", "warning", f"CPU load sustained above 90% — {tot:.0f}%", self.sustained("cpu", tot > 90, 30))
        self.alert("mem", "warning", f"Memory above 90% — {vm.percent:.0f}%", self.sustained("mem", vm.percent > 90, 15))
        if t is not None:
            self.alert("temp", "critical", f"CPU temperature high — {t:.0f}°C", self.sustained("temp", t > 80, 10))
        if tick % 15 == 0:
            du = psutil.disk_usage("/")
            self.alert("disk", "warning", f"Root disk above 90% — {du.percent:.0f}%", du.percent > 90)
            svc = services()
            self.services_cache = {s["name"]: s for s in svc}
            for s in svc:
                self.alert("svc:" + s["name"], "critical", f"Service {s['name']} failed — {s['desc']}", s["active"] == "failed")

    def snapshot(self):
        with self.lock:
            return {
                "cpu": list(self.cpu), "mem": list(self.mem), "rx": list(self.rx),
                "tx": list(self.tx), "temp": list(self.temp), "percore": list(self.percore),
            }


def cpu_temp():
    try:
        temps = psutil.sensors_temperatures()
        for key in ("coretemp", "k10temp", "cpu_thermal", "acpitz"):
            if temps.get(key):
                pkg = [x for x in temps[key] if "Package" in (x.label or "")]
                return round((pkg or temps[key])[0].current, 1)
    except Exception:  # noqa: BLE001
        pass
    return None


def human_bytes(n):
    n = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024:
            return f"{n:.1f} {u}" if u != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} PB"


def human_dur(secs):
    secs = int(secs)
    d, r = divmod(secs, 86400)
    h, r = divmod(r, 3600)
    m, _ = divmod(r, 60)
    parts = []
    if d: parts.append(f"{d} day{'s' if d != 1 else ''}")
    if h: parts.append(f"{h} hour{'s' if h != 1 else ''}")
    if m or not parts: parts.append(f"{m} minute{'s' if m != 1 else ''}")
    return ", ".join(parts)


def overview(sampler):
    vm = psutil.virtual_memory()
    sw = psutil.swap_memory()
    du = psutil.disk_usage("/")
    boot = psutil.boot_time()
    freq = psutil.cpu_freq()
    snap = sampler.snapshot()
    load = os.getloadavg()
    return {
        "host": socket.gethostname(),
        "time": time.time(),
        "uptime": time.time() - boot,
        "uptime_h": human_dur(time.time() - boot),
        "cpu": snap["cpu"][-1] if snap["cpu"] else 0,
        "percore": snap["percore"],
        "freq": round(freq.current) if freq else None,
        "load": [round(x, 2) for x in load],
        "cores": psutil.cpu_count(),
        "mem": {"pct": vm.percent, "used": vm.total - vm.available, "total": vm.total},
        "swap": {"pct": sw.percent, "used": sw.used, "total": sw.total},
        "disk": {"pct": du.percent, "used": du.used, "total": du.total, "free": du.free},
        "temp": snap["temp"][-1] if snap["temp"] else None,
        "procs": len(psutil.pids()),
        "users": sorted({u.name for u in psutil.users()}),
        "history": snap,
        "alerts": list(sampler.alerts)[:20],
    }


def services():
    names = [n for n, _ in WATCHED]
    code, out = run(["systemctl", "show", *[n + ".service" for n in names],
                     "--property=Id,LoadState,ActiveState,SubState,UnitFileState,MemoryCurrent,ActiveEnterTimestamp"])
    blocks = [b for b in out.strip().split("\n\n") if b.strip()]
    desc = dict(WATCHED)
    res = []
    for b in blocks:
        p = dict(line.split("=", 1) for line in b.splitlines() if "=" in line)
        if p.get("LoadState") != "loaded":
            continue
        name = p.get("Id", "").removesuffix(".service")
        mem = p.get("MemoryCurrent", "")
        res.append({
            "name": name, "desc": desc.get(name, name),
            "active": p.get("ActiveState"), "sub": p.get("SubState"),
            "enabled": p.get("UnitFileState"),
            "mem": int(mem) if mem.isdigit() else None,
            "since": p.get("ActiveEnterTimestamp", ""),
            "protected": name in PROTECTED_STOP,
        })
    return res


UNIT_RE = re.compile(r"^[A-Za-z0-9@._-]{1,64}$")


def service_action(name, action):
    if not UNIT_RE.match(name) or action not in {"start", "stop", "restart"}:
        return False, "Invalid request."
    if action == "stop" and name in PROTECTED_STOP:
        return False, f"I won't stop {name}: it keeps your remote access (or me) alive. Restart is allowed."
    if name == "orion" and action == "restart":
        subprocess.Popen(["bash", "-c", "sleep 1; systemctl restart orion"])
        return True, "Restarting myself. Back in a few seconds."
    code, out = run(["systemctl", action, name + ".service"], timeout=30)
    return code == 0, (out.strip() or f"{name} {action} OK")


def processes(limit=15, sort="cpu"):
    procs = []
    for p in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_info", "cmdline", "status"]):
        try:
            i = p.info
            procs.append({
                "pid": i["pid"], "name": i["name"], "user": i["username"],
                "cpu": round(i["cpu_percent"] or 0, 1),
                "rss": i["memory_info"].rss if i["memory_info"] else 0,
                "cmd": " ".join(i["cmdline"] or [])[:140] or i["name"],
                "status": i["status"],
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    key = "rss" if sort == "mem" else "cpu"
    procs.sort(key=lambda x: (x[key], x["rss"]), reverse=True)
    return procs[:limit]


def kill_process(pid):
    if pid <= 1 or pid == os.getpid():
        return False, "Refusing to kill that process."
    try:
        p = psutil.Process(pid)
        name = p.name()
        p.terminate()
        return True, f"Sent terminate to {name} ({pid})."
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def network():
    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    ifs = []
    for name, al in addrs.items():
        if name == "lo":
            continue
        v4 = [a.address for a in al if a.family == socket.AF_INET]
        st = stats.get(name)
        ifs.append({"name": name, "ipv4": v4, "up": bool(st and st.isup), "speed": st.speed if st else 0})
    peers = []
    code, out = run(["tailscale", "status", "--json"], timeout=5)
    ts_self = None
    if code == 0:
        try:
            j = json.loads(out)
            s = j.get("Self", {})
            ts_self = {"name": s.get("HostName"), "ip": (s.get("TailscaleIPs") or [""])[0], "dns": s.get("DNSName", "").rstrip(".")}
            for p in (j.get("Peer") or {}).values():
                peers.append({"name": p.get("HostName"), "os": p.get("OS"), "online": p.get("Online"),
                              "ip": (p.get("TailscaleIPs") or [""])[0], "last": p.get("LastSeen")})
        except Exception:  # noqa: BLE001
            pass
    listen = {}
    for c in psutil.net_connections(kind="inet"):
        if c.status == psutil.CONN_LISTEN and c.laddr:
            try:
                pname = psutil.Process(c.pid).name() if c.pid else "?"
            except Exception:  # noqa: BLE001
                pname = "?"
            listen.setdefault(c.laddr.port, {"port": c.laddr.port, "proc": pname, "addrs": set()})["addrs"].add(c.laddr.ip)
    ports = sorted(({**v, "addrs": sorted(v["addrs"])} for v in listen.values()), key=lambda x: x["port"])
    wifi_clients = []
    try:
        with open("/proc/net/arp") as f:
            for line in f.read().splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 6 and parts[5] == config.AP_IFACE and parts[2] != "0x0":
                    wifi_clients.append({"ip": parts[0], "mac": parts[3]})
    except OSError:
        pass
    return {"interfaces": ifs, "tailscale": ts_self, "peers": peers, "ports": ports, "wifi_clients": wifi_clients}


def logs(unit=None, lines=80, priority=None):
    cmd = ["journalctl", "--no-pager", "-o", "short-iso", "-n", str(min(int(lines), 400))]
    if unit:
        if not UNIT_RE.match(unit):
            return "invalid unit"
        cmd += ["-u", unit]
    if priority in {"err", "warning"}:
        cmd += ["-p", priority]
    return run(cmd, timeout=10)[1]


_upd = {"t": 0, "count": None, "list": [], "running": False}


def updates(refresh=False):
    if refresh and not _upd["running"]:
        def job():
            _upd["running"] = True
            run(["apt-get", "update", "-q"], timeout=300)
            _scan_updates()
            _upd["running"] = False
        threading.Thread(target=job, daemon=True).start()
    elif _upd["count"] is None or time.time() - _upd["t"] > 3600:
        _scan_updates()
    return {k: _upd[k] for k in ("count", "list", "running", "t")}


def _scan_updates():
    code, out = run(["apt", "list", "--upgradable"], timeout=60)
    pk = [l.split("/")[0] for l in out.splitlines() if "/" in l and "upgradable" in l]
    _upd.update(t=time.time(), count=len(pk), list=pk[:50])


def drop_caches():
    os.sync()
    before = psutil.virtual_memory().available
    with open("/proc/sys/vm/drop_caches", "w") as f:
        f.write("3\n")
    after = psutil.virtual_memory().available
    return f"Caches flushed. Freed about {human_bytes(max(after - before, 0))}."


def vacuum_journal():
    code, out = run(["journalctl", "--vacuum-size=200M"], timeout=60)
    m = re.search(r"freed ([\d.]+\w)", out)
    return f"Journal trimmed to 200 MB. Freed {m.group(1) if m else '0B'}."
