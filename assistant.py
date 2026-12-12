"""ORION assistant: rule-based intent engine. No AI, just patterns and logic."""
import datetime as dt
import random
import re
import subprocess
import time

import psutil

import security as sec
import sysinfo as si

SERVICE_ALIASES = {
    "samba": "smbd", "smb": "smbd", "file share": "smbd", "file sharing": "smbd", "share": "smbd",
    "netbios": "nmbd", "nmbd": "nmbd", "smbd": "smbd",
    "tailscale": "tailscaled", "vpn": "tailscaled", "tail scale": "tailscaled",
    "ssh": "ssh", "secure shell": "ssh",
    "wifi": "NetworkManager", "wi-fi": "NetworkManager", "hotspot": "NetworkManager",
    "access point": "NetworkManager", "network manager": "NetworkManager",
    "torrent": "transmission-daemon", "transmission": "transmission-daemon",
    "cron": "cron", "scheduler": "cron",
    "dns": "systemd-resolved", "resolver": "systemd-resolved",
    "avahi": "avahi-daemon", "thermal": "thermald",
    "yourself": "orion", "orion": "orion", "dashboard": "orion",
}

_pending = {"action": None, "label": None, "t": 0}
CONFIRM_WINDOW = 25


def _set_pending(fn, label):
    _pending.update(action=fn, label=label, t=time.time())


def _pct_word(p):
    if p < 30: return "light"
    if p < 60: return "moderate"
    if p < 85: return "heavy"
    return "critical"


def _greeting():
    h = dt.datetime.now().hour
    if h < 5: return "Burning the midnight oil, sir"
    if h < 12: return "Good morning"
    if h < 17: return "Good afternoon"
    if h < 22: return "Good evening"
    return "Working late, I see"


def _status(sampler, short=False):
    o = si.overview(sampler)
    t = f", core temperature {o['temp']:.0f} degrees" if o["temp"] else ""
    problems = [a for a in o["alerts"][:5] if a["level"] in ("warning", "critical")
                and sampler._alert_state.get(a["key"])]
    verdict = "All systems nominal." if not problems else f"Attention: {len(problems)} active alert{'s' if len(problems) > 1 else ''}. " + problems[0]["msg"] + "."
    if short:
        return f"CPU at {o['cpu']:.0f} percent, memory {o['mem']['pct']:.0f} percent{t}. {verdict}"
    failed = [s["name"] for s in sampler.services_cache.values() if s["active"] == "failed"]
    running = sum(1 for s in sampler.services_cache.values() if s["active"] == "active")
    return (f"Status report for {o['host']}. Uptime {o['uptime_h']}. "
            f"CPU load is {_pct_word(o['cpu'])} at {o['cpu']:.0f} percent across {o['cores']} cores{t}. "
            f"Memory {o['mem']['pct']:.0f} percent, {si.human_bytes(o['mem']['used'])} of {si.human_bytes(o['mem']['total'])}. "
            f"Root disk {o['disk']['pct']:.0f} percent full, {si.human_bytes(o['disk']['free'])} free. "
            f"{running} watched services running" + (f", failed: {', '.join(failed)}" if failed else "") + ". "
            + verdict)


def _find_service(text):
    for alias in sorted(SERVICE_ALIASES, key=len, reverse=True):
        if re.search(r"\b" + re.escape(alias) + r"\b", text):
            return SERVICE_ALIASES[alias]
    return None


def handle(text, sampler):
    raw = (text or "").strip()
    t = raw.lower()
    t = re.sub(r"^(hey|ok|okay|yo)?\s*(orion|ori)[,!. ]*", "", t).strip()
    t = re.sub(r"[?!.]+$", "", t)
    if not t:
        return r("At your service. Say 'help' to hear what I can do.", mood="happy")

    has = lambda *words: any(re.search(r"\b" + w + r"\b", t) for w in words)  # noqa: E731

    # ---- lockdown release (before generic 'cancel')
    if re.search(r"\b(lift|end|cancel|disengage|deactivate|release|stop|disable)\b.*\block ?down\b", t) or has("all clear"):
        ok, msg = sec.lockdown(False)
        sec.invalidate()
        return r(msg, mood="happy" if ok else "alert", ui={"refresh": "security"})

    # ---- confirmations
    if has("confirm", "yes", "do it", "proceed", "affirmative", "go ahead", "execute"):
        if _pending["action"] and time.time() - _pending["t"] < CONFIRM_WINDOW:
            fn, label = _pending["action"], _pending["label"]
            _pending.update(action=None)
            return fn()
        if re.fullmatch(r"(yes|confirm|proceed|do it|go ahead|affirmative|execute)( it)?", t):
            return r("There's nothing waiting for confirmation.", mood="idle")
    if has("cancel", "abort", "never ?mind", "stand down", "no"):
        if _pending["action"]:
            _pending.update(action=None)
            return r("Cancelled. Standing down.", mood="idle")
        if t in ("no", "cancel", "abort", "nevermind", "never mind"):
            return r("Understood.", mood="idle")

    # ---- SECURITY
    sec_reply = _security(t, has)
    if sec_reply:
        return sec_reply

    # ---- power
    if re.search(r"\b(reboot|restart)\b.*\b(server|system|machine|computer|box|everything)\b", t) and not _find_service(t) or t in ("reboot", "reboot now"):
        def go():
            subprocess.Popen(["bash", "-c", "sleep 5; systemctl reboot"])
            return r("Rebooting in 5 seconds. I'll be back online in about a minute.", mood="alert", ui={"effect": "shutdown"})
        _set_pending(go, "reboot")
        return r("This will reboot the server. Say 'confirm' within 25 seconds to proceed.", mood="alert", ui={"confirm": "reboot the server"})
    if re.search(r"\b(shut ?down|power off|turn off)\b", t) and not _find_service(t):
        def go():
            subprocess.Popen(["bash", "-c", "sleep 5; systemctl poweroff"])
            return r("Powering down in 5 seconds. Someone will need to press the power button to bring me back.", mood="alert", ui={"effect": "shutdown"})
        _set_pending(go, "shutdown")
        return r("Shutting down means nobody can reach me remotely until the power button is pressed. Say 'confirm' to proceed.", mood="alert", ui={"confirm": "shut down the server"})

    # ---- service control
    m = re.search(r"\b(start|stop|restart|reload|kill|bounce|reboot)\b", t)
    svc = _find_service(t)
    if m and svc and not has("process"):
        if svc != "orion" and not any(x["name"] == svc for x in si.services()):
            return r(f"{svc} isn't installed on this server.", mood="confused")
        action = {"reload": "restart", "bounce": "restart", "reboot": "restart", "kill": "stop"}.get(m.group(1), m.group(1))
        if action == "stop":
            if svc in si.PROTECTED_STOP:
                return r(f"I won't stop {svc}. It keeps your remote access, or me, alive. I can restart it instead.", mood="alert")
            def go(svc=svc):
                ok, msg = si.service_action(svc, "stop")
                return r(f"{svc} stopped." if ok else f"Couldn't stop {svc}: {msg}", mood="happy" if ok else "alert", ui={"refresh": "services"})
            _set_pending(go, f"stop {svc}")
            return r(f"Stop {svc}? Say 'confirm'.", mood="alert", ui={"confirm": f"stop {svc}"})
        ok, msg = si.service_action(svc, action)
        verb = {"start": "started", "restart": "restarted"}[action]
        return r(msg if svc == "orion" else (f"{svc} {verb} successfully." if ok else f"That failed: {msg[:160]}"),
                 mood="happy" if ok else "alert", ui={"refresh": "services"})

    if has("services?", "daemons?") or "what's running" in t or "what is running" in t:
        sv = list(sampler.services_cache.values()) or si.services()
        up = [s["name"] for s in sv if s["active"] == "active"]
        down = [s["name"] for s in sv if s["active"] != "active"]
        msg = f"{len(up)} of {len(sv)} watched services are running."
        if down:
            msg += " Not running: " + ", ".join(down) + "."
        return r(msg, ui={"focus": "services"})

    if svc and has("status", "running", "up", "down", "ok", "alive", "how is", "how's", "check"):
        s = next((x for x in si.services() if x["name"] == svc), None)
        if not s:
            return r(f"{svc} isn't installed here.")
        return r(f"{svc} is {s['active']} ({s['sub']}).", mood="happy" if s["active"] == "active" else "alert", ui={"focus": "services"})

    # ---- processes
    if re.search(r"\bkill\b", t):
        name = re.sub(r".*\bkill\b\s*(the\s+)?(process\s+)?", "", t).strip()
        if not name:
            return r("Which process should I kill?")
        if name.isdigit():
            matches = [p for p in psutil.process_iter(["pid", "name"]) if p.info["pid"] == int(name)]
        else:
            matches = [p for p in psutil.process_iter(["pid", "name"]) if name.replace(" ", "") in (p.info["name"] or "").lower()]
        matches = [p for p in matches if p.info["pid"] > 1]
        if not matches:
            return r(f"No process matching '{name}'.")
        def go(ms=matches):
            done = [si.kill_process(p.info["pid"])[0] for p in ms]
            return r(f"Terminated {sum(done)} process{'es' if sum(done) != 1 else ''}.", ui={"tab": "processes"})
        _set_pending(go, f"kill {name}")
        return r(f"Found {len(matches)} process{'es' if len(matches) > 1 else ''} matching {matches[0].info['name']}. Say 'confirm' to terminate.",
                 mood="alert", ui={"confirm": f"kill {matches[0].info['name']}"})

    if has("process", "processes", "hog", "hogging", "using", "eating", "consuming", "top"):
        by = "mem" if has("memory", "ram", "mem") else "cpu"
        ps = si.processes(3, by)
        items = ", ".join(f"{p['name']} at {si.human_bytes(p['rss'])}" if by == "mem" else f"{p['name']} at {p['cpu']:.0f} percent" for p in ps)
        return r(f"Top by {'memory' if by == 'mem' else 'CPU'}: {items}.", ui={"tab": "processes", "sort": by})

    # ---- vitals
    o = None
    def ov():
        nonlocal o
        o = o or si.overview(sampler)
        return o
    if has("status", "report", "diagnostic", "diagnostics", "systems?", "how are you", "how are we", "sitrep", "health", "overview", "vitals"):
        return r(_status(sampler), mood="happy")
    if has("temp", "temperature", "heat", "hot", "warm", "thermals?", "cool", "fan"):
        x = ov()
        if x["temp"] is None:
            return r("I can't read a temperature sensor.")
        mood = "alert" if x["temp"] > 75 else "happy"
        note = "Running cool." if x["temp"] < 60 else ("Warm but fine." if x["temp"] < 75 else "Running hot. Check the vents.")
        return r(f"CPU package at {x['temp']:.0f} degrees Celsius. {note}", mood=mood, ui={"focus": "temp"})
    if has("cpu", "processor", "load"):
        x = ov()
        return r(f"CPU is at {x['cpu']:.0f} percent, {_pct_word(x['cpu'])} load. Per core: "
                 + ", ".join(f"{c:.0f}" for c in x["percore"]) + f". Load average {x['load'][0]}.", ui={"focus": "cpu"})
    if has("memory", "ram"):
        x = ov()
        return r(f"Memory at {x['mem']['pct']:.0f} percent: {si.human_bytes(x['mem']['used'])} used of {si.human_bytes(x['mem']['total'])}. "
                 f"Swap {x['swap']['pct']:.0f} percent.", ui={"focus": "mem"})
    if has("swap"):
        x = ov()
        return r(f"Swap is {x['swap']['pct']:.0f} percent used, {si.human_bytes(x['swap']['used'])} of {si.human_bytes(x['swap']['total'])}.")
    if has("disk", "storage", "space", "drive", "hard drive", "ssd"):
        x = ov()
        return r(f"Root disk is {x['disk']['pct']:.0f} percent full. {si.human_bytes(x['disk']['free'])} free of {si.human_bytes(x['disk']['total'])}.", ui={"focus": "disk"})
    if has("uptime", "how long", "since when", "online for", "been up"):
        return r(f"I've been online for {ov()['uptime_h']}.")
    if has("bandwidth", "traffic", "throughput", "download", "upload", "speed"):
        h = sampler.snapshot()
        rx = sum(h["rx"][-5:]) / max(len(h["rx"][-5:]), 1)
        tx = sum(h["tx"][-5:]) / max(len(h["tx"][-5:]), 1)
        return r(f"Network is moving {si.human_bytes(rx)} per second down and {si.human_bytes(tx)} per second up.", ui={"focus": "net"})

    # ---- network / devices
    if has("who are you", "your name", "what are you", "introduce yourself"):
        return r("I'm ORION, the Operational Real-time Infrastructure Oversight Node. I keep watch over this home server. "
                 "My little friend on screen is Ori.", mood="happy")
    if has("ip", "address", "addresses"):
        n = si.network()
        parts = [f"{i['name']} {', '.join(i['ipv4'])}" for i in n["interfaces"] if i["ipv4"]]
        return r("My addresses: " + "; ".join(parts) + ".", ui={"focus": "network"})
    if has("devices?", "peers?", "online", "connected", "who", "clients?", "phone", "tailnet"):
        n = si.network()
        on = [p["name"] for p in n["peers"] if p["online"]]
        off = [p["name"] for p in n["peers"] if not p["online"]]
        msg = f"Tailscale: {len(on)} device{'s' if len(on) != 1 else ''} online" + (f": {', '.join(on)}" if on else "") + "."
        if off:
            msg += f" Offline: {', '.join(off)}."
        msg += f" {len(n['wifi_clients'])} client{'s' if len(n['wifi_clients']) != 1 else ''} on the Wi-Fi access point."
        users = ov()["users"]
        if users:
            msg += f" Logged in users: {', '.join(users)}."
        return r(msg, ui={"focus": "network"})
    if has("ports?", "listening"):
        n = si.network()
        return r(f"{len(n['ports'])} ports listening: " + ", ".join(f"{p['port']} {p['proc']}" for p in n["ports"][:10]) + ".", ui={"tab": "ports"})
    if has("network", "internet", "ping", "connection", "online"):
        ok = subprocess.run(["ping", "-c", "1", "-W", "2", "1.1.1.1"], capture_output=True, text=True)
        mt = re.search(r"time=([\d.]+)", ok.stdout)
        return r(f"Internet is reachable, {float(mt.group(1)):.0f} millisecond round trip to Cloudflare." if ok.returncode == 0 and mt
                 else "I can't reach the internet right now.", mood="happy" if ok.returncode == 0 else "alert", ui={"focus": "network"})

    # ---- maintenance
    if has("updates?", "upgrades?", "patch", "patches"):
        if has("refresh", "fetch", "scan", "run"):
            si.updates(refresh=True)
            return r("Refreshing package lists in the background. Ask me about updates in a minute.", ui={"tab": "maintenance"})
        u = si.updates()
        n = u["count"] or 0
        return r("The system is fully up to date." if n == 0 else f"{n} package update{'s' if n != 1 else ''} available, including {', '.join(u['list'][:3])}.",
                 ui={"tab": "maintenance"})
    if has("flush", "drop", "free up", "clear") and has("cache", "caches", "memory", "ram"):
        return r(si.drop_caches(), mood="happy")
    if has("clean", "vacuum", "trim") and has("logs?", "journal"):
        return r(si.vacuum_journal(), mood="happy")
    if has("logs?", "journal") and not has("errors?", "problems?", "issues?", "wrong"):
        return r("Opening the server logs.", ui={"tab": "logs", "priority": ""})
    if has("errors?", "logs?", "journal", "problems?", "issues?", "wrong"):
        out = si.logs(lines=200, priority="err")
        cutoff = dt.datetime.now(dt.timezone.utc).astimezone() - dt.timedelta(hours=24)
        recent = 0
        for line in out.splitlines():
            try:
                if dt.datetime.fromisoformat(line.split(" ")[0]) > cutoff:
                    recent += 1
            except ValueError:
                pass
        return r(f"{recent} error-level log entr{'y' if recent == 1 else 'ies'} in the last 24 hours. Opening the logs.",
                 mood="alert" if recent > 20 else "idle", ui={"tab": "logs", "priority": "err"})
    if has("alerts?", "warnings?", "anything wrong"):
        act = [a for a in sampler.alerts if a["level"] != "good" and sampler._alert_state.get(a["key"])]
        return r("No active alerts. Everything is green." if not act else f"{len(act)} active: " + "; ".join(a["msg"] for a in act[:3]) + ".",
                 mood="happy" if not act else "alert")

    # ---- navigation
    for tab in ("processes", "logs", "ports", "maintenance"):
        if has("show", "open", "go to", "display") and tab[:-1] in t:
            return r(f"Opening {tab}.", ui={"tab": tab})

    # ---- small talk
    if has("time"):
        return r(f"It's {dt.datetime.now().strftime('%-I:%M %p')}.")
    if has("date", "day", "today"):
        return r(f"Today is {dt.datetime.now().strftime('%A, %B %-d, %Y')}.")
    if has("hello", "hi", "hey", "morning", "evening", "afternoon", "wake up", "you there", "sup"):
        return r(f"{_greeting()}. {_status(sampler, short=True)}", mood="happy")
    if has("thanks?", "thank you", "cheers", "good job", "nice", "awesome"):
        return r(random.choice(["Always a pleasure.", "Anytime.", "That's what I'm here for.", "Happy to help."]), mood="happy")
    if has("who are you", "your name", "what are you", "introduce"):
        return r("I'm ORION, the Operational Real-time Infrastructure Oversight Node. I keep watch over this home server. "
                 "My little friend on screen is Ori.", mood="happy")
    if has("joke", "funny", "laugh"):
        return r(random.choice([
            "I'd tell you a UDP joke, but you might not get it.",
            "There are 10 kinds of people: those who understand binary and those who don't.",
            "My idea of a wild night is rotating the logs.",
            "I asked the swap file how it was doing. It said it was under a lot of pressure.",
            "Why do programmers prefer dark mode? Because light attracts bugs.",
        ]), mood="happy")
    if has("party", "celebrate", "dance"):
        return r("Party protocol engaged.", mood="happy", ui={"effect": "party"})
    if has("sleep", "quiet", "shut up", "mute", "silence", "stop talking"):
        return r("Going quiet.", ui={"mute": True})
    if has("help", "commands", "what can you do", "options"):
        return r("Say 'open the manual' for the full guide. I follow plain speech, and you can chain commands with 'and then'. Try: define a word, synonyms for, calculate, "
                 "set a timer, open youtube, search for, run a shell command, or teach me with 'when I say X, do Y'. "
                 "Your dog: feed the dog, play fetch, walk the dog, dog sit, how's the dog. "
                 "Server: status report. Security report. Failed logins. Scan network. Port scan. Run security audit. Rootkit scan. "
                 "Check integrity. Block IP. Lockdown. CPU, memory, disk, temperature, uptime, bandwidth. "
                 "Restart samba. Services. Top processes. Who's online. IP address. Check updates. "
                 "Flush caches. Show errors. Reboot server. Tell me a joke.", ui={"help": True})

    return r(random.choice([
        "I didn't catch a command in that. Say 'help' for the list.",
        "That one isn't in my protocols yet. Try 'help'.",
    ]), mood="confused", ui={"unknown": True})


IP_RE = re.compile(r"\b(\d{1,3})[.\s]+(\d{1,3})[.\s]+(\d{1,3})[.\s]+(\d{1,3})\b")


def _ip_in(t):
    t = re.sub(r"\s+(dot|point)\s+", ".", t)
    m = IP_RE.search(t)
    if m and all(0 <= int(x) <= 255 for x in m.groups()):
        return ".".join(m.groups())
    return None


def _job_line(name, label):
    j = sec.job_status(name)
    if not j:
        return None
    if j["running"]:
        return f"The {label} is still running, {int(time.time() - j['start'])} seconds so far."
    return j.get("result") or {}


def _security(t, has):
    ui = {"focus": "security"}
    ip = _ip_in(t)

    if re.search(r"\block ?down\b", t):
        if sec.lockdown_active():
            return r("Lockdown is already active. Say 'lift lockdown' to end it.", mood="alert", ui=ui)
        def go():
            ok, msg = sec.lockdown(True)
            sec.invalidate()
            return r(msg, mood="alert", ui={"refresh": "security", "effect": "lockdown"})
        _set_pending(go, "lockdown")
        return r("Lockdown closes file sharing and this dashboard to the home LAN and Wi-Fi. SSH and Tailscale stay open. Say 'confirm' to engage.",
                 mood="alert", ui={"confirm": "engage lockdown"})

    if (has("unban", "unblock", "allow", "whitelist", "pardon")) and ip:
        ok, msg = sec.unban(ip)
        sec.invalidate()
        return r(msg, mood="happy" if ok else "idle", ui=ui)
    if has("ban", "block", "blacklist", "deny") and ip:
        ok, msg = sec.ban(ip)
        sec.invalidate()
        return r(msg, mood="alert" if ok else "confused", ui=ui)

    if has("banned", "bans", "blocked", "blocklist", "jail", "jailed", "fail2ban"):
        b = sec.bans()
        if not b["active"]:
            return r("fail2ban isn't running. Brute-force protection is offline.", mood="alert", ui=ui)
        tot = sum(j["banned_total"] for j in b["jails"].values())
        if not b["banned"]:
            return r(f"No addresses are banned right now. {tot} ban{'s' if tot != 1 else ''} since fail2ban started.", mood="happy", ui=ui)
        return r(f"{len(b['banned'])} banned now: " + ", ".join(x["ip"] for x in b["banned"][:5]) + f". {tot} total since start.", mood="alert", ui=ui)

    if has("failed logins?", "login attempts?", "intrusions?", "intruders?", "attacks?", "brute ?force", "hack", "hacked", "hacking", "break ?in", "who tried"):
        ev = sec.auth_events(24)
        if not ev["failed"]:
            last = ev["logins"][0] if ev["logins"] else None
            return r("No failed logins in the last 24 hours. No intrusion attempts detected." +
                     (f" Last successful login: {last['user']} from {last['ip']}." if last else ""), mood="happy", ui=ui)
        top = ev["top"][0]
        return r(f"{ev['failed']} failed login{'s' if ev['failed'] != 1 else ''} in 24 hours: {ev['ssh_failed']} on SSH, {ev['orion_failed']} on this dashboard. "
                 f"Top source {top['ip']} with {top['count']} attempt{'s' if top['count'] != 1 else ''}{', on your own network' if top['local'] else ''}.", mood="alert", ui=ui)

    if has("connections?", "connected to (me|you|the server)", "who is talking", "who's talking", "sessions?"):
        cs = sec.connections()
        ext = [c for c in cs if not c["local"]]
        inbound = [c for c in cs if c["inbound"]]
        msg = f"{len(cs)} active connections, {len(inbound)} inbound to my services, {len(ext)} to the internet."
        if ext:
            msg += " Internet peers: " + ", ".join(f"{c['proc']} to {c['rip']}" for c in ext[:3]) + "."
        return r(msg, ui={"tab": "connections"})

    if has("trust", "recogni[sz]e", "known") and has("devices?", "all", "them", "everything"):
        n = sec.trust_device()
        sec.invalidate()
        return r(f"Marked {n} device{'s' if n != 1 else ''} as trusted. I'll only flag newcomers from now on.", mood="happy", ui=ui)

    if (has("scan", "sweep", "discover", "find", "check") and has("network", "devices?", "lan", "wi-?fi")) or has("new devices?", "unknown devices?", "intruder devices?", "rogue"):
        res = sec.scan_devices()
        devs = sec.devices()
        un = [d for d in devs if not d["trusted"] and d["online"]]
        msg = f"Network sweep complete. {res['seen']} device{'s' if res['seen'] != 1 else ''} online."
        if res["first_run"]:
            msg += " First sweep, so I've recorded them all as your known devices."
        elif un:
            msg += f" {len(un)} unrecognised: " + ", ".join(f"{d['ip']} ({d['vendor']})" for d in un[:3]) + ". Say 'trust all devices' if they're yours."
        else:
            msg += " All recognised."
        sec.invalidate()
        return r(msg, mood="alert" if un and not res["first_run"] else "happy", ui=ui)

    if has("port ?scan", "scan ports?", "scan (me|myself|yourself|the server)", "open ports", "nmap"):
        jr = _job_line("portscan", "port scan")
        if has("results?", "report", "finished", "done", "found") and jr:
            if isinstance(jr, str):
                return r(jr, ui=ui)
            ports = jr.get("open", [])
            return r(f"Port scan of {jr.get('target')}: {len(ports)} open. " + ", ".join(f"{p['port']} {p['service']}" for p in ports[:8]) + ".", ui=ui)
        target = ip or "self"
        ok, msg = sec.start_portscan(target)
        if not msg.startswith("Scanning"):
            return r(msg, mood="confused")
        return r(msg + (" Ask for 'port scan results' in a minute." if ok else " A scan is already running."), ui=ui)

    if has("lynis", "audit", "hardening", "harden", "vulnerabilit(y|ies)"):
        jr = _job_line("lynis", "Lynis audit")
        if has("results?", "report", "score", "index", "finished", "done", "suggestions?") and jr:
            if isinstance(jr, str):
                return r(jr, ui=ui)
            if jr.get("error"):
                return r("The audit failed: " + jr["error"], mood="alert")
            idx = jr.get("index", 0)
            return r(f"Lynis hardening index is {idx} out of 100, from {jr.get('tests', 0)} tests. {len(jr.get('warnings', []))} warnings, "
                     f"{jr.get('n_suggestions', 0)} suggestions." + (" Top warning: " + jr["warnings"][0] + "." if jr.get("warnings") else ""),
                     mood="happy" if idx >= 70 else "alert", ui=ui)
        p = sec.posture()
        ok, msg = sec.start_lynis()
        bad = [c["name"] for c in p["checks"] if not c["ok"]]
        quick = f"Quick posture score: {p['score']} out of 100." + (f" Failing: {', '.join(bad[:3])}." if bad else " Every quick check passes.")
        return r(quick + " " + (msg if ok else "A deep audit is already running."), ui=ui)

    if has("rootkits?", "malware", "virus", "viruses", "trojans?", "infected", "backdoors?"):
        jr = _job_line("rootkit", "rootkit scan")
        if has("results?", "report", "finished", "done", "found") and jr:
            if isinstance(jr, str):
                return r(jr, ui=ui)
            inf = jr.get("infected", [])
            return r("Rootkit scan clean. Nothing infected." if not inf else f"Warning: {len(inf)} suspicious findings. First: {inf[0]}",
                     mood="happy" if not inf else "alert", ui=ui)
        ok, msg = sec.start_rootkit()
        return r(msg + (" Ask for 'rootkit results' later." if ok else " One is already running."), ui=ui)

    if has("accept", "approve", "rebaseline", "re-baseline", "reset") and has("changes?", "files?", "integrity", "baseline"):
        def go():
            n = sec.fim_accept()
            sec.invalidate()
            return r(f"New integrity baseline recorded for {n} files.", mood="happy", ui={"refresh": "security"})
        _set_pending(go, "accept file changes")
        return r("Only accept the changes if you made them yourself. Say 'confirm' to record the new baseline.", mood="alert",
                 ui={"confirm": "accept file changes"})

    if has("integrity", "tamper(ed|ing)?", "file changes", "modified files", "changed files"):
        f = sec.fim_check()
        bad = f["changed"] + f["removed"] + f["added"]
        if not bad:
            return r(f"File integrity intact. All {f['count']} critical files match the baseline.", mood="happy", ui=ui)
        return r(f"Integrity alert: {len(bad)} critical file{'s' if len(bad) > 1 else ''} differ from the baseline: " + ", ".join(bad[:3]) +
                 ". If you made these changes, say 'accept file changes'.", mood="alert", ui=ui)

    if has("security", "threat", "secure", "safe", "defen[cs]e", "shields?", "protected", "firewall"):
        s = sec.summary()
        th, p, ev, b = s["threat"], s["posture"], s["events"], s["bans"]
        msg = (f"Threat level {th['level']}. Hardening score {p['score']} out of 100. "
               f"{ev['failed']} failed login{'s' if ev['failed'] != 1 else ''} in 24 hours, {len(b['banned'])} address{'es' if len(b['banned']) != 1 else ''} banned. "
               f"File integrity {'intact' if not (s['fim']['changed'] or s['fim']['removed']) else 'COMPROMISED'}. "
               f"Firewall {'up' if p['checks'][0]['ok'] else 'DOWN'}, fail2ban {'on guard' if b['active'] else 'offline'}.")
        if p["lockdown"]:
            msg += " Lockdown is active."
        if th["reasons"]:
            msg += " Notes: " + "; ".join(th["reasons"][:3]) + "."
        weak = [c for c in p["checks"] if not c["ok"]]
        if weak:
            msg += f" Top fix: {weak[0]['name'].lower()}."
        return r(msg, mood={"green": "happy", "amber": "alert", "red": "alert"}[th["level"]], ui=ui)
    return None


def r(reply, mood="idle", ui=None):
    return {"reply": reply, "mood": mood, "ui": ui or {}}
