"""File browser for the Samba share, behind the server's root password."""
import ctypes
import ctypes.util
import hmac
import os
import secrets
import shutil
import sys
import threading
import time
import zipfile
from functools import wraps
from urllib.parse import quote

from flask import Blueprint, Response, abort, jsonify, request, send_file, send_from_directory, session

import config

ROOT = os.path.realpath(config.SHARE)
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
IDLE = 30 * 60          # signed out after this long without a request
TRIES, WINDOW = 5, 600  # wrong passwords allowed per address in this many seconds

bp = Blueprint("files", __name__)
_fails = {}


_libcrypt = ctypes.CDLL(ctypes.util.find_library("crypt") or "libcrypt.so.1")
_libcrypt.crypt.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
_libcrypt.crypt.restype = ctypes.c_char_p
_crypt_lock = threading.Lock()  # crypt() returns a shared buffer


def hash_password(password, setting):
    with _crypt_lock:
        out = _libcrypt.crypt(password.encode("utf-8", "surrogateescape"), setting.encode())
    return out.decode() if out else ""


def root_hash():
    """Root's password hash, or None while the account is locked (Ubuntu's default)."""
    with open("/etc/shadow") as f:
        for line in f:
            name, h = line.split(":", 2)[:2]
            if name == "root":
                return h if h.startswith("$") else None
    return None


def _stamp(h):
    return hmac.new(b"orion-files", h.encode(), "sha256").hexdigest()[:16]


def signed_in():
    h = root_hash()
    if not h or session.get("stamp") != _stamp(h) or time.time() - session.get("t", 0) > IDLE:
        return False
    session["t"] = time.time()
    return True


def guard(fn):
    @wraps(fn)
    def wrap(*a, **kw):
        if request.method == "POST" and request.headers.get("X-Orion") != "1":
            return jsonify(msg="Request refused."), 403
        if not signed_in():
            return jsonify(msg="Please sign in."), 401
        try:
            return fn(*a, **kw)
        except FileNotFoundError:
            return jsonify(msg="That file or folder no longer exists."), 404
        except FileExistsError:
            return jsonify(msg="Something with that name already exists."), 409
        except OSError as e:
            return jsonify(msg=e.strerror or "The disk refused that."), 400
    return wrap


# ---------------- paths: nothing may resolve outside the share
def _inside(p):
    return p == ROOT or p.startswith(ROOT + os.sep)


def folder(rel):
    p = os.path.realpath(os.path.join(ROOT, (rel or "").lstrip("/")))
    if not _inside(p):
        abort(400)
    return p


def good_name(n):
    """Checked exactly as given: trimming here could point delete at a different file."""
    n = n or ""
    if n in ("", ".", "..") or "/" in n or "\0" in n or len(n.encode()) > 240:
        abort(400)
    return n


def entry(rel):
    """A file or folder itself (a link is not followed), never the share's top folder."""
    head, tail = os.path.split((rel or "").strip("/"))
    return os.path.join(folder(head), good_name(tail))


def own(path, mode):
    """Give new items to the share's owner so Samba users can change them."""
    st = os.stat(ROOT)
    os.chown(path, st.st_uid, st.st_gid)
    os.chmod(path, mode)


def note(msg):
    print(msg, file=sys.stderr, flush=True)


# ---------------- pages and sign-in
@bp.get("/files")
def page():
    resp = send_from_directory(STATIC, "files.html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.get("/api/files/session")
def state():
    return jsonify(authed=signed_in(), ready=bool(root_hash()))


@bp.post("/api/files/login")
def login():
    if request.headers.get("X-Orion") != "1":
        return jsonify(msg="Request refused."), 403
    ip, now = request.remote_addr, time.time()
    recent = [t for t in _fails.get(ip, []) if now - t < WINDOW]
    if len(recent) >= TRIES:
        return jsonify(msg="Too many wrong passwords. Wait 10 minutes."), 429
    h = root_hash()
    if not h:
        return jsonify(msg="Root has no password yet. Run: sudo passwd root"), 403
    pw = str((request.get_json(silent=True) or {}).get("password", ""))[:512]
    if "\0" in pw or not hmac.compare_digest(hash_password(pw, h).encode(), h.encode()):
        _fails[ip] = recent + [now]
        note(f"ORION auth failure from {ip}")  # read by fail2ban and the Defense Grid
        time.sleep(1)
        return jsonify(msg="Wrong password."), 401
    _fails.pop(ip, None)
    session.clear()
    session.update(stamp=_stamp(h), t=now)
    note(f"ORION files: sign-in from {ip}")
    return jsonify(ok=True)


@bp.post("/api/files/logout")
def logout():
    if request.headers.get("X-Orion") == "1":
        session.clear()
    return jsonify(ok=True)


# ---------------- files
@bp.get("/api/files/list")
@guard
def listing():
    d = folder(request.args.get("path"))
    items = []
    with os.scandir(d) as it:
        for e in it:
            try:
                st = e.stat()
                is_dir = e.is_dir()
            except OSError:
                continue  # broken link
            if _inside(os.path.realpath(e.path)):
                items.append({"name": e.name, "dir": is_dir, "size": st.st_size, "t": st.st_mtime})
    items.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    du = shutil.disk_usage(ROOT)
    return jsonify(path="" if d == ROOT else os.path.relpath(d, ROOT), items=items, free=du.free, total=du.total, root=os.path.basename(ROOT))


@bp.get("/api/files/download")
@guard
def download():
    p = folder(request.args.get("path"))
    if not os.path.isfile(p):
        abort(404)
    # Always a download, never rendered: a web page stored in the share must not run here.
    return send_file(p, as_attachment=True, mimetype="application/octet-stream", conditional=True)


class _Pipe:
    """Write-only sink: zipfile fills it and the response empties it, so nothing is staged on disk."""
    def __init__(self):
        self.buf = bytearray()

    def write(self, b):
        self.buf += b
        return len(b)

    def flush(self):
        pass

    def take(self):
        out = bytes(self.buf)
        self.buf.clear()
        return out


def _walk(base, names):
    """Files (and empty folders) to pack. Links that leave the share are skipped."""
    for name in names:
        top = os.path.join(base, name)
        if not _inside(os.path.realpath(top)):
            continue
        if not os.path.isdir(top):
            if os.path.isfile(top):
                yield top
            continue
        for d, dirs, found in os.walk(top):  # does not descend into linked folders
            dirs.sort()
            if not dirs and not found:
                yield d
            for f in sorted(found):
                p = os.path.join(d, f)
                if os.path.isfile(p) and _inside(os.path.realpath(p)):
                    yield p


def _zip(base, names):
    pipe = _Pipe()
    # Stored, not compressed: this CPU is slow and the share is mostly compressed already.
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_STORED) as z:
        for p in _walk(base, names):
            arc = os.path.relpath(p, base).encode("utf-8", "replace").decode()
            if os.path.isdir(p):
                z.writestr(arc + "/", b"")
                continue
            try:
                src = open(p, "rb")
            except OSError:
                note(f"ORION files: left out of zip, unreadable: {p!r}")
                continue
            with src:
                mtime = max(os.fstat(src.fileno()).st_mtime, 315532800)  # zip starts at 1980
                info = zipfile.ZipInfo(arc, time.localtime(mtime)[:6])
                with z.open(info, "w", force_zip64=True) as dst:
                    while chunk := src.read(1 << 18):
                        dst.write(chunk)
                        if pipe.buf:
                            yield pipe.take()
    if pipe.buf:
        yield pipe.take()


@bp.get("/api/files/zip")
@guard
def download_zip():
    """A folder, or the items picked in it (?n=a&n=b), as one zip built while it downloads."""
    d = folder(request.args.get("path"))
    names = [good_name(n) for n in request.args.getlist("n")]
    if not os.path.isdir(d) or not all(os.path.lexists(os.path.join(d, n)) for n in names):
        abort(404)
    title = names[0] if len(names) == 1 else os.path.basename(d)
    title = (title + ".zip").encode("utf-8", "replace").decode()
    note(f"ORION files: zip download of {d!r} ({len(names) or 'all'} items)")
    resp = Response(_zip(d, names or sorted(os.listdir(d))), mimetype="application/zip")
    resp.headers["Content-Disposition"] = f"attachment; filename=\"orion-files.zip\"; filename*=UTF-8''{quote(title)}"
    return resp


@bp.post("/api/files/upload")
@guard
def upload():
    """Body is the raw file, streamed to disk. An existing file is never overwritten."""
    d = folder(request.args.get("path"))
    name = good_name(request.args.get("name"))
    size = request.content_length
    if size is None:
        abort(411)
    if size > shutil.disk_usage(d).free - 2 * 1024**3:
        return jsonify(msg="Not enough free disk space."), 507
    tmp = os.path.join(d, f".upload-{secrets.token_hex(6)}.part")
    try:
        got = 0
        with open(tmp, "xb") as f:
            while chunk := request.stream.read(1 << 20):
                f.write(chunk)
                got += len(chunk)
        if got != size:
            return jsonify(msg="The upload was cut off."), 400
        own(tmp, 0o664)
        stem, ext = os.path.splitext(name)
        final, n = name, 1
        while True:
            try:
                os.link(tmp, os.path.join(d, final))  # fails if the name is taken
                break
            except FileExistsError:
                n += 1
                final = f"{stem} ({n}){ext}"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    note(f"ORION files: uploaded {os.path.join(d, final)!r}")
    return jsonify(ok=True, msg=f"Uploaded {final}")


def _body():
    return request.get_json(silent=True) or {}


@bp.post("/api/files/mkdir")
@guard
def mkdir():
    b = _body()
    p = os.path.join(folder(b.get("path")), good_name(str(b.get("name", "")).strip()))
    os.mkdir(p)
    own(p, 0o775)
    return jsonify(ok=True, msg="Folder created.")


@bp.post("/api/files/rename")
@guard
def rename():
    b = _body()
    old = entry(b.get("path"))
    new = os.path.join(os.path.dirname(old), good_name(str(b.get("name", "")).strip()))
    if os.path.lexists(new):
        raise FileExistsError
    os.rename(old, new)
    note(f"ORION files: renamed {old!r} to {new!r}")
    return jsonify(ok=True, msg="Renamed.")


@bp.post("/api/files/delete")
@guard
def delete():
    p = entry(_body().get("path"))
    if os.path.isdir(p) and not os.path.islink(p):
        shutil.rmtree(p)
    else:
        os.unlink(p)
    note(f"ORION files: deleted {p!r}")
    return jsonify(ok=True, msg="Deleted.")
