"""ORION — server command center. Flask app, served over HTTPS."""
import logging
import os
import secrets
from functools import wraps

from flask import Flask, abort, jsonify, redirect, request, send_from_directory

import assistant  # noqa: F401
import config
import files
import lexicon
import obey
import pet
import security as sec
import sysinfo as si
import tls

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")

app = Flask(__name__, static_folder=None)

# Only the file browser has a sign-in; its session ends when ORION restarts.
app.secret_key = secrets.token_bytes(32)
app.config.update(SESSION_COOKIE_NAME="orion_files", SESSION_COOKIE_SECURE=True,
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict")
app.register_blueprint(files.bp)

sampler = si.Sampler()
sampler.start()
sec.Watcher(sampler).start()
lexicon.ensure()

# The dashboard has no login (by request); the file browser does (files.py). Protection that remains:
#  * firewall: port 8443 only reachable from Tailscale and the home LAN
#  * Host allowlist: blocks DNS-rebinding attacks from websites you visit
#  * X-Orion header on every POST: blocks cross-site request forgery (needs a CORS preflight we never grant)

@app.before_request
def guard():
    host = (request.host or "").rsplit(":", 1)[0].strip("[]").lower()
    if host not in config.allowed_hosts():
        abort(403)


def auth(fn):
    @wraps(fn)
    def wrap(*a, **kw):
        if request.method == "POST" and request.headers.get("X-Orion") != "1":
            return jsonify(error="csrf"), 403
        return fn(*a, **kw)
    return wrap


@app.after_request
def headers(resp):
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "microphone=(self)"
    return resp


@app.get("/")
def index():
    resp = send_from_directory(STATIC, "index.html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory(STATIC, "manifest.webmanifest", mimetype="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    # Served from the top so it covers the whole app.
    resp = send_from_directory(STATIC, "sw.js", mimetype="text/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/login")
def login_page():
    return redirect("/")


@app.get("/static/<path:p>")
def static_files(p):
    gz = os.path.join(STATIC, p + ".gz")
    if p.startswith("vendor/") and "gzip" in request.headers.get("Accept-Encoding", "") and os.path.isfile(gz):
        resp = send_from_directory(STATIC, p + ".gz", mimetype="text/javascript")
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Vary"] = "Accept-Encoding"
    else:
        resp = send_from_directory(STATIC, p)
    resp.headers["Cache-Control"] = "public, max-age=2592000, immutable" if p.startswith("vendor/") else "no-cache"
    return resp


# ---------------- pet
@app.get("/api/pet")
@auth
def api_pet():
    return jsonify(pet.state())


@app.post("/api/pet/<action>")
@auth
def api_pet_act(action):
    ok, msg, anim = pet.act(action, (request.get_json(silent=True) or {}).get("arg"))
    return jsonify(ok=ok, msg=msg, anim=anim, pet=pet.state())


@app.get("/api/overview")
@auth
def api_overview():
    return jsonify(si.overview(sampler))


@app.get("/api/services")
@auth
def api_services():
    return jsonify(si.services())


@app.post("/api/services/<name>/<action>")
@auth
def api_service_action(name, action):
    ok, msg = si.service_action(name, action)
    return jsonify(ok=ok, msg=msg)


@app.get("/api/processes")
@auth
def api_processes():
    return jsonify(si.processes(25, request.args.get("sort", "cpu")))


@app.post("/api/processes/<int:pid>/kill")
@auth
def api_kill(pid):
    ok, msg = si.kill_process(pid)
    return jsonify(ok=ok, msg=msg)


@app.get("/api/network")
@auth
def api_network():
    return jsonify(si.network())


@app.get("/api/logs")
@auth
def api_logs():
    return jsonify(text=si.logs(request.args.get("unit") or None, request.args.get("n", 120), request.args.get("p")))


@app.get("/api/updates")
@auth
def api_updates():
    return jsonify(si.updates())


@app.post("/api/maintenance/<task>")
@auth
def api_maint(task):
    if task == "drop-caches":
        return jsonify(ok=True, msg=si.drop_caches())
    if task == "vacuum-journal":
        return jsonify(ok=True, msg=si.vacuum_journal())
    if task == "refresh-updates":
        si.updates(refresh=True)
        return jsonify(ok=True, msg="Refreshing package lists in the background.")
    return jsonify(ok=False, msg="Unknown task"), 404


@app.post("/api/assistant")
@auth
def api_assistant():
    text = (request.get_json(silent=True) or {}).get("text", "")[:300]
    res = obey.obey(text, sampler)
    if text != "hello":  # what was heard and how it was answered, visible in the logs
        app.logger.warning("heard %r -> %r", text, res.get("reply", "")[:90])
    return jsonify(res)


# ---------------- security
@app.get("/api/security")
@auth
def api_security():
    return jsonify(sec.summary())


@app.get("/api/security/connections")
@auth
def api_conns():
    return jsonify(sec.connections())


@app.post("/api/security/<action>")
@auth
def api_sec_action(action):
    body = request.get_json(silent=True) or {}
    if action == "ban":
        ok, msg = sec.ban(body.get("ip", ""))
    elif action == "unban":
        ok, msg = sec.unban(body.get("ip", ""))
    elif action == "scan-devices":
        r = sec.scan_devices(); ok, msg = True, f"Sweep done. {r['seen']} devices seen, {len(r['new'])} new."
    elif action == "trust":
        n = sec.trust_device(body.get("mac"), body.get("name")); ok, msg = True, f"Marked {n} device{'s' if n != 1 else ''} as trusted."
    elif action == "fim-accept":
        ok, msg = True, f"New integrity baseline saved for {sec.fim_accept()} files."
    elif action == "clear-issues":
        ok, msg = sec.clear_issues(list(body.get("files") or []), list(body.get("macs") or []), sampler)
    elif action == "portscan":
        ok, msg = sec.start_portscan(body.get("target", "self"))
    elif action == "lynis":
        ok, msg = sec.start_lynis()
    elif action == "rootkit":
        ok, msg = sec.start_rootkit()
    elif action in ("lockdown-on", "lockdown-off"):
        ok, msg = sec.lockdown(action == "lockdown-on")
    else:
        return jsonify(ok=False, msg="Unknown action"), 404
    sec.invalidate()
    return jsonify(ok=ok, msg=msg)


# ---------------- lexicon
@app.get("/api/lexicon")
@auth
def api_lexicon():
    return jsonify(stats=lexicon.stats(), aliases=lexicon.aliases(), words=lexicon.user_words())


@app.get("/api/lexicon/define")
@auth
def api_define():
    w = (request.args.get("w") or "").strip()[:60]
    return jsonify(lexicon.define(w) if w else {})


@app.post("/api/lexicon/<kind>")
@auth
def api_lex_write(kind):
    b = request.get_json(silent=True) or {}
    if kind == "alias" and b.get("phrase") and b.get("command"):
        lexicon.add_alias(b["phrase"][:80], b["command"][:200]); return jsonify(ok=True)
    if kind == "alias-delete":
        return jsonify(ok=bool(lexicon.forget_alias(b.get("phrase", ""))))
    if kind == "word" and b.get("word") and b.get("definition"):
        lexicon.add_word(b["word"][:40], b["definition"][:400]); return jsonify(ok=True)
    if kind == "word-delete":
        return jsonify(ok=bool(lexicon.forget_word(b.get("word", ""))))
    return jsonify(ok=False), 400


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    host = os.environ.get("ORION_HOST", "0.0.0.0")
    app.run(host=host, port=config.PORT, threaded=True,
            ssl_context=tls.context(config.CONF_DIR))
