"""Settings that differ between machines. Override any of them in /etc/orion/orion.env."""
import json
import os
import shutil
import socket
import subprocess
import time

import psutil

CONF_DIR = os.environ.get("ORION_CONF", "/etc/orion")          # certificates and orion.env
STATE_DIR = os.environ.get("ORION_STATE", "/var/lib/orion")    # dictionary, dog, devices, scans
SHARE = os.environ.get("ORION_SHARE", "/srv/orion-share")      # folder the file browser shows
SHELL_DIR = os.environ.get("ORION_SHELL_DIR", "/root")         # where "run ..." commands start
PORT = int(os.environ.get("ORION_PORT", "8443"))
AP_IFACE = os.environ.get("ORION_AP_IFACE", "")                # set if this machine runs a Wi-Fi hotspot


def interfaces():
    """Network cards to watch, as {name: label}. ORION_IFACES="eth0=Home LAN,wlan0=Wi-Fi" overrides."""
    given = os.environ.get("ORION_IFACES")
    if given:
        return dict(p.strip().split("=", 1) for p in given.split(",") if "=" in p)
    found = {}
    try:
        for n in sorted(os.listdir("/sys/class/net")):
            if os.path.exists(f"/sys/class/net/{n}/device"):
                found[n] = "Wi-Fi" if os.path.isdir(f"/sys/class/net/{n}/wireless") else "LAN"
    except OSError:
        pass
    return found


def tailscale_name():
    """This machine's ts.net name, or "" without Tailscale."""
    if not shutil.which("tailscale"):
        return ""
    try:
        p = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=10)
        return (json.loads(p.stdout).get("Self") or {}).get("DNSName", "").rstrip(".").lower()
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""


_hosts = {"t": 0.0, "names": set()}


def allowed_hosts():
    """Names and addresses this machine answers to. Anything else is refused, which stops DNS rebinding."""
    if time.time() - _hosts["t"] > 60:
        host = socket.gethostname().lower()
        names = {"localhost", "127.0.0.1", host, host + ".local", tailscale_name()}
        names |= {a.address for al in psutil.net_if_addrs().values() for a in al if a.family == socket.AF_INET}
        names |= {h.strip().lower() for h in os.environ.get("ORION_HOSTS", "").split(",")}
        _hosts.update(t=time.time(), names=names - {""})
    return _hosts["names"]
