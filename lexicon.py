"""ORION lexicon: instant offline dictionary (Open English WordNet 2026, CC BY 4.0) in SQLite,
plus user-written words, taught voice commands, and cached online fallbacks
(dictionaryapi.dev for definitions, Datamuse for synonyms / sounds-like)."""
import glob
import json
import os
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request

import config

DB = os.path.join(config.STATE_DIR, "lexicon.db")
SRC = os.path.join(config.STATE_DIR, "src/oewn/src/yaml")
ATTRIBUTION = "Open English WordNet 2026 (CC BY 4.0), dictionaryapi.dev, Datamuse"
POS = {"n": "noun", "v": "verb", "a": "adjective", "s": "adjective", "r": "adverb"}
_local = threading.local()


def db():
    c = getattr(_local, "c", None)
    if c is None:
        c = _local.c = sqlite3.connect(DB, timeout=5, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
    return c


SCHEMA = """
CREATE TABLE IF NOT EXISTS synsets(id TEXT PRIMARY KEY, pos TEXT, definition TEXT, examples TEXT, members TEXT);
CREATE TABLE IF NOT EXISTS senses(lemma TEXT, pos TEXT, synset TEXT, rank INTEGER);
CREATE INDEX IF NOT EXISTS senses_lemma ON senses(lemma);
CREATE TABLE IF NOT EXISTS antonyms(lemma TEXT, antonym TEXT);
CREATE INDEX IF NOT EXISTS ant_lemma ON antonyms(lemma);
CREATE TABLE IF NOT EXISTS pron(lemma TEXT PRIMARY KEY, ipa TEXT);
CREATE TABLE IF NOT EXISTS user_words(word TEXT PRIMARY KEY, definition TEXT, added REAL);
CREATE TABLE IF NOT EXISTS aliases(phrase TEXT PRIMARY KEY, command TEXT, added REAL, uses INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS online_cache(kind TEXT, word TEXT, data TEXT, t REAL, PRIMARY KEY(kind, word));
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""


def ensure():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = db()
    c.executescript(SCHEMA)
    if not c.execute("SELECT 1 FROM meta WHERE k='built'").fetchone() and os.path.isdir(SRC):
        build()


def build():
    """Load the WordNet JSON export into SQLite (about a minute on this CPU)."""
    c = db()
    t0 = time.time()
    c.execute("DELETE FROM synsets"); c.execute("DELETE FROM senses"); c.execute("DELETE FROM antonyms"); c.execute("DELETE FROM pron")
    for f in sorted(glob.glob(os.path.join(SRC, "*.json"))):
        name = os.path.basename(f)
        if name.startswith(("entries-", "frames")):
            continue
        data = json.load(open(f))
        c.executemany("INSERT OR REPLACE INTO synsets VALUES(?,?,?,?,?)", [
            (sid, s.get("partOfSpeech", ""), " / ".join(s.get("definition", [])),
             json.dumps(s.get("example", [])[:2], ensure_ascii=False), json.dumps(s.get("members", []), ensure_ascii=False))
            for sid, s in data.items()])
    sense_lemma = {}
    ant_pending = []
    for f in sorted(glob.glob(os.path.join(SRC, "entries-*.json"))):
        data = json.load(open(f))
        rows, prons = [], []
        for lemma, by_pos in data.items():
            low = lemma.lower()
            for pos, e in by_pos.items():
                for i, s in enumerate(e.get("sense", [])):
                    rows.append((low, POS.get(pos, pos), s["synset"], i))
                    sense_lemma[s["id"]] = low
                    for a in s.get("antonym", []):
                        ant_pending.append((low, a))
                for p in e.get("pronunciation", [])[:1]:
                    prons.append((low, p.get("value", "")))
        c.executemany("INSERT INTO senses VALUES(?,?,?,?)", rows)
        c.executemany("INSERT OR IGNORE INTO pron VALUES(?,?)", prons)
    c.executemany("INSERT INTO antonyms VALUES(?,?)", [(l, sense_lemma[a]) for l, a in ant_pending if a in sense_lemma])
    n = c.execute("SELECT COUNT(DISTINCT lemma) FROM senses").fetchone()[0]
    c.execute("INSERT OR REPLACE INTO meta VALUES('built', ?)", (json.dumps({"t": time.time(), "words": n, "secs": round(time.time() - t0, 1)}),))
    c.commit()
    return n


def stats():
    c = db()
    m = c.execute("SELECT v FROM meta WHERE k='built'").fetchone()
    return {"built": json.loads(m[0]) if m else None,
            "synsets": c.execute("SELECT COUNT(*) FROM synsets").fetchone()[0],
            "user_words": c.execute("SELECT COUNT(*) FROM user_words").fetchone()[0],
            "aliases": c.execute("SELECT COUNT(*) FROM aliases").fetchone()[0],
            "cached": c.execute("SELECT COUNT(*) FROM online_cache").fetchone()[0],
            "attribution": ATTRIBUTION}


# ------------------------------------------------------------------ online helpers (cached forever)
def _get_json(url, timeout=4):
    req = urllib.request.Request(url, headers={"User-Agent": "orion/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _cached(kind, word, fetch):
    c = db()
    row = c.execute("SELECT data FROM online_cache WHERE kind=? AND word=?", (kind, word)).fetchone()
    if row:
        return json.loads(row[0])
    try:
        data = fetch()
    except Exception:  # noqa: BLE001  (offline, 404, timeout)
        data = None
    if data is not None:
        c.execute("INSERT OR REPLACE INTO online_cache VALUES(?,?,?,?)", (kind, word, json.dumps(data), time.time()))
        c.commit()
    return data


def online_define(word):
    def fetch():
        try:
            j = _get_json("https://api.dictionaryapi.dev/api/v2/entries/en/" + urllib.parse.quote(word))
        except urllib.error.HTTPError as e:
            return [] if e.code == 404 else None
        out = []
        for entry in j:
            for m in entry.get("meanings", []):
                for d in m.get("definitions", [])[:2]:
                    out.append({"pos": m.get("partOfSpeech", ""), "definition": d.get("definition", ""), "example": d.get("example", "")})
        return out[:6]
    return _cached("define", word, fetch) or []


def datamuse(kind, word, max_=8):
    param = {"syn": "rel_syn", "ant": "rel_ant", "sl": "sl", "sp": "sp", "ml": "ml"}[kind]
    q = urllib.parse.urlencode({param: word, "max": max_})
    return _cached("dm-" + kind, word, lambda: [x["word"] for x in _get_json("https://api.datamuse.com/words?" + q)]) or []


# ------------------------------------------------------------------ instant reads
def define(word):
    w = word.lower().strip()
    c = db()
    res = {"word": w, "source": None, "senses": [], "user": None, "ipa": None}
    u = c.execute("SELECT definition FROM user_words WHERE word=?", (w,)).fetchone()
    if u:
        res["user"] = u[0]
        res["source"] = "your dictionary"
    rows = c.execute("""SELECT s.pos, y.definition, y.examples, y.members FROM senses s JOIN synsets y ON y.id=s.synset
                        WHERE s.lemma=? ORDER BY s.rank LIMIT 8""", (w,)).fetchall()
    if rows:
        res["senses"] = [{"pos": r["pos"], "definition": r["definition"], "examples": json.loads(r["examples"]),
                          "synonyms": [m for m in json.loads(r["members"]) if m.lower() != w][:6]} for r in rows]
        res["source"] = res["source"] or "WordNet"
    p = c.execute("SELECT ipa FROM pron WHERE lemma=?", (w,)).fetchone()
    res["ipa"] = p[0] if p else None
    if not rows and not u:
        on = online_define(w)
        if on:
            res["senses"] = [{"pos": d["pos"], "definition": d["definition"], "examples": [d["example"]] if d["example"] else [], "synonyms": []} for d in on]
            res["source"] = "dictionaryapi.dev"
    return res


def synonyms(word, pos=None, limit=12):
    w = word.lower().strip()
    q = "SELECT y.members FROM senses s JOIN synsets y ON y.id=s.synset WHERE s.lemma=?" + (" AND s.pos=?" if pos else "") + " ORDER BY s.rank"
    seen = []
    for (members,) in db().execute(q, (w, pos) if pos else (w,)):
        for m in json.loads(members):
            if m.lower() != w and m.lower() not in seen:
                seen.append(m.lower())
    if not seen:
        seen = datamuse("syn", w)
    return seen[:limit]


def antonyms(word):
    w = word.lower().strip()
    a = [r[0] for r in db().execute("SELECT DISTINCT antonym FROM antonyms WHERE lemma=?", (w,))]
    return a or datamuse("ant", w)


def is_word(word):
    w = word.lower()
    return bool(db().execute("SELECT 1 FROM senses WHERE lemma=? LIMIT 1", (w,)).fetchone()
                or db().execute("SELECT 1 FROM user_words WHERE word=?", (w,)).fetchone())


def spell_suggest(word):
    return datamuse("sp", word, 3)


# ------------------------------------------------------------------ instant writes
def add_word(word, definition):
    db().execute("INSERT OR REPLACE INTO user_words VALUES(?,?,?)", (word.lower().strip(), definition.strip(), time.time()))
    db().commit()


def forget_word(word):
    n = db().execute("DELETE FROM user_words WHERE word=?", (word.lower().strip(),)).rowcount
    db().commit()
    return n


def user_words():
    return [dict(r) for r in db().execute("SELECT word, definition, added FROM user_words ORDER BY added DESC")]


def norm_phrase(p):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", p.lower())).strip()


def add_alias(phrase, command):
    db().execute("INSERT OR REPLACE INTO aliases(phrase, command, added, uses) VALUES(?,?,?,0)", (norm_phrase(phrase), command.strip(), time.time()))
    db().commit()


def forget_alias(phrase):
    n = db().execute("DELETE FROM aliases WHERE phrase=?", (norm_phrase(phrase),)).rowcount
    db().commit()
    return n


def aliases():
    return [dict(r) for r in db().execute("SELECT phrase, command, added, uses FROM aliases ORDER BY added DESC")]


def find_alias(text):
    p = norm_phrase(text)
    row = db().execute("SELECT phrase, command FROM aliases WHERE phrase=?", (p,)).fetchone()
    if not row:
        import difflib
        allp = [r[0] for r in db().execute("SELECT phrase FROM aliases")]
        m = difflib.get_close_matches(p, allp, n=1, cutoff=0.85)
        if m:
            row = db().execute("SELECT phrase, command FROM aliases WHERE phrase=?", (m[0],)).fetchone()
    if row:
        db().execute("UPDATE aliases SET uses=uses+1 WHERE phrase=?", (row[0],))
        db().commit()
        return row[1]
    return None
