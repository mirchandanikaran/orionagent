"""Serves a trusted Tailscale certificate for the ts.net name once the tailnet has HTTPS certificates
turned on. Every other address keeps the self-signed one. No restart needed."""
import json
import os
import ssl
import subprocess
import sys
import threading
import time

import config

NAME = ""  # learned from Tailscale
EVERY = 15 * 60


def fetch(crt, key):
    """Get or renew the certificate (tailscaled only renews when it is due)."""
    global NAME
    NAME = config.tailscale_name()
    if not NAME:
        return
    st = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=30)
    if NAME not in (json.loads(st.stdout).get("CertDomains") or []):
        return  # not switched on in the admin console
    p = subprocess.run(["tailscale", "cert", "--cert-file", crt, "--key-file", key, NAME],
                       capture_output=True, text=True, timeout=180)
    if p.returncode:
        print(f"ORION tls: could not get the certificate: {p.stderr.strip()}", file=sys.stderr, flush=True)


def _keep(crt, key):
    while True:
        try:
            fetch(crt, key)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            print(f"ORION tls: {e}", file=sys.stderr, flush=True)
        time.sleep(EVERY)


def _context(crt, key):
    c = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    c.load_cert_chain(crt, key)
    return c


def context(conf_dir):
    base = _context(os.path.join(conf_dir, "cert.pem"), os.path.join(conf_dir, "key.pem"))
    crt, key = os.path.join(conf_dir, "ts-cert.pem"), os.path.join(conf_dir, "ts-key.pem")
    cache = {}

    def pick(sock, name, _):
        if not NAME or (name or "").lower() != NAME:
            return
        try:
            stamp = os.path.getmtime(crt)
            if cache.get("stamp") != stamp:
                cache.update(ctx=_context(crt, key), stamp=stamp)
            sock.context = cache["ctx"]
        except (OSError, ssl.SSLError):
            pass  # no trusted certificate yet: keep the self-signed one

    base.sni_callback = pick
    threading.Thread(target=_keep, args=(crt, key), daemon=True).start()
    return base
