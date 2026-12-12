"""ORION obedience layer. Sits in front of the rule engine (assistant.handle) and makes it follow
general speech: taught shortcuts, compound commands, synonym and mis-hearing correction via the
lexicon, plus general commands (dictionary, maths, timers, web, shell, small utilities). No AI."""
import ast
import difflib
import math
import operator
import random
import re
import subprocess
import time

import assistant as A
import config
import lexicon as L
import pet as P

_last = {"reply": ""}

# ---------------------------------------------------------------- vocabulary the rule engine understands
def _build_vocab():
    src = open(A.__file__).read()
    words = set()
    for args in re.findall(r"has\(([^)]*)\)", src):
        for lit in re.findall(r'"([^"]+)"', args):
            for w in re.split(r"[\s|()?\\]+", re.sub(r"\\b|\(\w\|", " ", lit)):
                w = re.sub(r"[^a-z'-]", "", w.lower())
                if len(w) > 2:
                    words.add(w)
    words |= {w for k in A.SERVICE_ALIASES for w in k.split() if len(w) > 2}
    words |= {"restart", "start", "stop", "reboot", "shutdown", "kill", "show", "open", "status", "report", "lockdown",
              "temperature", "memory", "disk", "cpu", "network", "services", "processes", "logs", "scan", "block", "unblock",
              "timer", "countdown", "alarm", "remind"}
    return words


VOCAB = _build_vocab()
STOP = {"the", "a", "an", "please", "can", "you", "could", "would", "will", "me", "my", "for", "of", "to", "is", "are", "and",
        "what", "whats", "what's", "how", "now", "just", "kindly", "i", "want", "need", "tell", "give", "let", "know", "about",
        "on", "in", "it", "this", "that", "do", "does", "your", "our", "us", "be", "with", "some", "any", "much", "many"}


def _correct(text):
    """Rewrite words the engine doesn't know into ones it does: fuzzy spelling, WordNet synonyms, Datamuse sound-alikes."""
    toks = text.split()
    out, changed = [], False
    for t in toks:
        w = re.sub(r"[^a-z'-]", "", t.lower())
        if not w or w in VOCAB or w in STOP or w.isdigit():
            out.append(t); continue
        rep = None
        m = difflib.get_close_matches(w, VOCAB, n=1, cutoff=0.82)
        if m:
            rep = m[0]
        if not rep and L.is_word(w):
            for syn in L.synonyms(w, limit=30):
                for part in syn.split():
                    if part in VOCAB and part not in STOP:
                        rep = part; break
                if rep:
                    break
        if not rep and not L.is_word(w):
            for cand in L.datamuse("sl", w, 6):
                if cand in VOCAB:
                    rep = cand; break
        if rep and rep != w:
            out.append(rep); changed = True
        else:
            out.append(t)
    return " ".join(out) if changed else None


# ---------------------------------------------------------------- maths
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos, ast.FloorDiv: operator.floordiv}
NUMW = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                   "sixteen seventeen eighteen nineteen twenty".split())}
NUMW.update({"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000})


def _ev(n):
    if isinstance(n, ast.Expression): return _ev(n.body)
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)): return n.value
    if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
        a, b = _ev(n.left), _ev(n.right)
        if isinstance(n.op, ast.Pow) and abs(b) > 100: raise ValueError("too big")
        return _OPS[type(n.op)](a, b)
    if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS: return _OPS[type(n.op)](_ev(n.operand))
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("sqrt", "sin", "cos", "tan", "log", "abs", "round"):
        return getattr(math, n.func.id, {"abs": abs, "round": round}.get(n.func.id))(*[_ev(a) for a in n.args])
    if isinstance(n, ast.Name) and n.id in ("pi", "e"): return getattr(math, n.id)
    raise ValueError("bad expression")


def calc(expr):
    e = expr.lower().replace(",", "")
    e = re.sub(r"\b(" + "|".join(NUMW) + r")\b", lambda m: str(NUMW[m.group(1)]), e)
    for a, b in [(r"square root of", "sqrt "), (r"squared", "**2"), (r"cubed", "**3"), (r"to the power of|raised to|power", "**"),
                 (r"(\d+(?:\.\d+)?)\s*percent of", r"\1/100*"), (r"multiplied by|times|into|x(?=\s*\d)", "*"), (r"divided by|over", "/"),
                 (r"plus|add", "+"), (r"minus|subtract|less", "-"), (r"mod(ulo)?", "%"), (r"[×]", "*"), (r"[÷]", "/")]:
        e = re.sub(a, b, e)
    e = re.sub(r"sqrt\s*(\d+(?:\.\d+)?)", r"sqrt(\1)", e)
    e = re.sub(r"[^0-9+\-*/%.() a-z]", "", e).strip()
    e = re.sub(r"\b(?!sqrt|sin|cos|tan|log|abs|round|pi|e\b)[a-z]+\b", "", e).strip()
    if not re.search(r"\d", e):
        return None
    try:
        v = _ev(ast.parse(e, mode="eval"))
    except Exception:  # noqa: BLE001
        return None
    if isinstance(v, float):
        v = round(v, 6)
        if v.is_integer(): v = int(v)
    return e, v


# ---------------------------------------------------------------- shell
DENY = [r"\brm\s+-[a-z]*r[a-z]*f?\s+/(\s|$|\*)", r"\bmkfs", r"\bdd\b.*\bof=/dev/", r":\(\)\s*\{", r">\s*/dev/sd", r"\bchmod\s+-R\s+\d+\s+/(\s|$)",
        r"\bchown\s+-R\s+\S+\s+/(\s|$)", r"\bwipefs", r"\bfdisk|\bparted", r"\bpasswd\b", r"\bufw\s+(disable|reset)", r"\bsystemctl\s+(stop|disable)\s+(ssh|tailscaled|orion)"]


def run_shell(cmd):
    for d in DENY:
        if re.search(d, cmd):
            return False, "That command could wreck the server or lock you out. I won't run it."
    try:
        p = subprocess.run(["bash", "-lc", cmd], capture_output=True, text=True, timeout=30, cwd=config.SHELL_DIR)
        out = (p.stdout + p.stderr).strip() or "(no output)"
        return p.returncode == 0, out[-3000:]
    except subprocess.TimeoutExpired:
        return False, "Timed out after 30 seconds."


# ---------------------------------------------------------------- general commands
SITES = {"youtube": "https://youtube.com", "google": "https://google.com", "gmail": "https://mail.google.com", "github": "https://github.com",
         "tailscale": "https://login.tailscale.com/admin/machines", "cloudflare": "https://dash.cloudflare.com", "chatgpt": "https://chat.openai.com",
         "claude": "https://claude.ai", "netflix": "https://netflix.com", "spotify": "https://open.spotify.com", "maps": "https://maps.google.com",
         "wikipedia": "https://wikipedia.org", "reddit": "https://reddit.com", "whatsapp": "https://web.whatsapp.com", "twitter": "https://x.com"}
UNIT_S = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600}

r = A.r


def _speak_def(d, limit=2):
    if not d["senses"] and not d["user"]:
        sug = L.spell_suggest(d["word"])
        return f"I couldn't find '{d['word']}' offline or online." + (f" Did you mean {sug[0]}?" if sug and sug[0] != d["word"] else "")
    parts = []
    if d["user"]:
        parts.append(f"In your dictionary, {d['word']} means: {d['user']}.")
    for s in d["senses"][:limit]:
        parts.append(f"{d['word'].capitalize()}, {s['pos']}: {s['definition']}.")
    if d["senses"] and d["senses"][0].get("examples"):
        parts.append(f"As in: {d['senses'][0]['examples'][0]}")
    return " ".join(parts)


def _digits(t):
    """Speech often arrives as words: 'twenty five minutes', 'half an hour', 'a minute'."""
    tens = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
    t = re.sub(r"\b(" + tens + r")[\s-](one|two|three|four|five|six|seven|eight|nine)\b", lambda m: str(NUMW[m[1]] + NUMW[m[2]]), t)
    t = re.sub(r"\b(" + "|".join(NUMW) + r")\b", lambda m: str(NUMW[m[1]]), t)
    t = re.sub(r"\bhalf an? hour\b", "30 minutes", t)
    t = re.sub(r"\ban? (second|minute|hour)\b", r"1 \1", t)
    return re.sub(r"(\d)-(?=second|sec|minute|min|hour|hr)", r"\1 ", t)


def _timer(t):
    t = _digits(t)
    dur = r"(\d+(?:\.\d+)?)\s*(second|sec|minute|min|hour|hr)s?\b"
    m = re.search(dur, t)
    if not m:
        return r("For how long? Say 'set a timer for 5 minutes'.") if re.search(r"\b(set|start)\b|^(timer|countdown|alarm)$", t) else None
    n, unit = m[1], m[2]
    lab = re.search(r"\bto\s+(.+)$", t[m.end():]) or re.search(r"\bremind me to\s+(.+?)\s+in\s+\d", t)
    label = lab[1] if lab else ""
    return r(f"Timer set for {n} {unit}{'s' if n != '1' else ''}" + (f" to {label}" if label else "") + ". Keep this page open.",
             mood="happy", ui={"timer": {"secs": int(float(n) * UNIT_S[unit]), "label": label or f"{n} {unit} timer"}})


def general(t, raw):
    # --- teach shortcuts (writes)
    m = re.match(r"^(?:when|whenever|if) i say\s+[\"']?(.+?)[\"']?\s*,?\s+(?:you should\s+|then\s+|please\s+)?(?:do|run|execute|mean|means|say)\s+(.+)$", t) \
        or re.match(r"^(?:make|create|add|set)\s+(?:a\s+)?(?:shortcut|alias|command)\s+[\"']?(.+?)[\"']?\s+(?:for|to|that runs|=)\s+(.+)$", t) \
        or re.match(r"^alias\s+(.+?)\s+(?:to|as|=)\s+(.+)$", t)
    if m:
        phrase, cmd = m.group(1).strip(), m.group(2).strip()
        L.add_alias(phrase, cmd)
        return r(f"Learned. When you say '{phrase}', I'll {cmd}.", mood="happy", ui={"refresh": "lexicon"})
    m = re.match(r"^(?:forget|delete|remove|unlearn)\s+(?:the\s+)?(?:shortcut|alias|command)\s+[\"']?(.+?)[\"']?$", t)
    if m:
        n = L.forget_alias(m.group(1))
        return r(f"Forgot '{m.group(1)}'." if n else f"I had no shortcut called '{m.group(1)}'.", ui={"refresh": "lexicon"})
    if re.search(r"\b(list|show|what are)\b.*\b(shortcuts|aliases|learned|taught)\b|what have you learned", t):
        al = L.aliases()
        return r("No shortcuts yet. Teach me: 'when I say movie time, do flush caches'." if not al else
                 f"{len(al)} shortcut{'s' if len(al) != 1 else ''}: " + "; ".join(f"'{a['phrase']}' does {a['command']}" for a in al[:6]) + ".", ui={"tab": "lexicon"})

    # --- dictionary writes
    m = re.match(r"^(?:remember|note|learn)\s+(?:that\s+)?[\"']?([\w' -]{1,40}?)[\"']?\s+(?:means|is|=)\s+(.+)$", t) \
        or re.match(r"^(?:add|save)\s+(?:the\s+)?word\s+[\"']?([\w' -]{1,40}?)[\"']?\s+(?:meaning|means|as|=)\s+(.+)$", t) \
        or re.match(r"^define\s+[\"']?([\w' -]{1,40}?)[\"']?\s+as\s+(.+)$", t)
    if m:
        L.add_word(m.group(1), m.group(2))
        return r(f"Saved to your dictionary: {m.group(1)} means {m.group(2)}.", mood="happy", ui={"refresh": "lexicon"})
    m = re.match(r"^(?:forget|delete|remove)\s+(?:the\s+)?word\s+[\"']?(.+?)[\"']?$", t)
    if m:
        n = L.forget_word(m.group(1))
        return r(f"Removed {m.group(1)} from your dictionary." if n else f"{m.group(1)} wasn't in your dictionary.", ui={"refresh": "lexicon"})

    # --- file browser
    if re.fullmatch(r"(open|show|browse|go to|view)( me)?( the| my)? (files|file browser|file manager|file server|samba( share| files)?|shared? (files|folder))", t):
        return r("Opening the file browser.", mood="happy", ui={"go": "/files"})

    # --- manual
    m = re.search(r"\b(?:open|show|read|display|bring up|where is|give me)?\s*(?:the\s+)?(?:user\s+)?(manual|user guide|guide|handbook|documentation|docs|instructions)\b(?:\s+(?:for|on|about)\s+(.+))?", t)
    if m and (re.match(r"^(?:open|show|read|display|bring up|where is|give me|the|user|manual|guide|handbook|documentation|docs|instructions|how do i use)", t)):
        topic = (m.group(2) or "").strip()
        key = next((k for k, words in MANUAL_TOPICS.items() if any(w in topic for w in words)), None) if topic else None
        return r("Opening the manual" + (f" at {topic}." if key else ".") + " Tap any command in it to try it.", mood="happy", ui={"manual": key or True})
    if re.search(r"\bhow do i use (?:you|this|orion)\b", t):
        return r("Opening the manual. Tap any command in it to try it.", mood="happy", ui={"manual": True})

    # --- pet dog
    pr = _pet(t)
    if pr:
        return pr

    # --- dictionary reads
    m = re.match(r"^(?:define|definition of|meaning of|look ?up|dictionary)\s+(?:the\s+word\s+)?(.+)$", t) \
        or re.match(r"^what(?:'s| is| does)\s+(?:the\s+)?(?:meaning|definition)\s+of\s+(?:the\s+word\s+)?(.+)$", t) \
        or re.match(r"^what does\s+(?:the\s+word\s+)?(.+?)\s+mean$", t) \
        or re.match(r"^what is (?:a|an)\s+([a-z'-]+)$", t)
    if m:
        d = L.define(m.group(1).strip(" '\""))
        return r(_speak_def(d), ui={"lexicon": d, "speak": _speak_def(d, 1)})
    m = re.match(r"^(?:synonyms?|another word|other words|thesaurus|similar words?)\s*(?:for|of|to)?\s+(.+)$", t) \
        or re.match(r"^what(?:'s| is| are)\s+(?:a\s+|some\s+)?(?:synonyms?|another word)\s+(?:for|of)\s+(.+)$", t)
    if m:
        w = m.group(1).strip(" '\""); syn = L.synonyms(w)
        return r(f"Synonyms for {w}: {', '.join(syn[:10])}." if syn else f"No synonyms found for {w}.")
    m = re.match(r"^(?:antonyms?|opposite)\s*(?:for|of)?\s+(.+)$", t) or re.match(r"^what(?:'s| is)\s+the opposite of\s+(.+)$", t)
    if m:
        w = m.group(1).strip(" '\""); a = L.antonyms(w)
        return r(f"The opposite of {w}: {', '.join(a[:6])}." if a else f"No antonyms found for {w}.")
    m = re.match(r"^(?:how (?:do you|to) )?spell\s+(.+)$", t)
    if m:
        w = m.group(1).strip(" '\"")
        extra = "" if L.is_word(w) or " " in w else (lambda s: f" Not in the dictionary; did you mean {s[0]}?" if s and s[0] != w else "")(L.spell_suggest(w))
        return r(f"{w}: " + ", ".join(c.upper() for c in w if c.isalnum()) + "." + extra)
    m = re.match(r"^(?:how (?:do you|to) )?(?:pronounce|say the word)\s+(.+)$", t)
    if m:
        w = m.group(1).strip(" '\""); d = L.define(w)
        return r(f"{w}." + (f" Phonetically: {d['ipa']}." if d["ipa"] else ""), ui={"speak": w})
    m = re.match(r"^is\s+(.+?)\s+a\s+(?:real\s+)?word$", t)
    if m:
        w = m.group(1).strip(" '\""); ok = L.is_word(w) or bool(L.online_define(w))
        return r(f"Yes, {w} is a word." if ok else f"I don't think {w} is a word.")

    # --- maths
    m = re.match(r"^(?:calculate|compute|calc|solve|evaluate|what(?:'s| is)|how much is)\s+(.+)$", t)
    if m or re.fullmatch(r"[\d\s+\-*/().x×÷^%]+", t) or (re.search(r"\d", t) and re.search(r"\b(plus|minus|times|divided|square root|squared|cubed|percent of|power)\b", t)):
        res = calc((m.group(1) if m else t).replace("^", "**"))
        if res:
            return r(f"{res[1]:,}" if isinstance(res[1], int) else f"{res[1]}", ui={"interpreted": res[0]})

    # --- timers / reminders (run in the browser)
    if re.search(r"\b(timer|countdown|alarm|remind me)\b", t):
        tm = _timer(t)
        if tm:
            return tm

    # --- web
    m = re.match(r"^(?:search|google|look up online|search the web|search google)\s+(?:for\s+)?(.+)$", t)
    if m:
        q = m.group(1)
        return r(f"Searching the web for {q}.", ui={"open": "https://www.google.com/search?q=" + re.sub(r"\s+", "+", q)})
    m = re.match(r"^(?:open|launch|go to|take me to|visit)\s+(?:the\s+)?([\w.-]+?)(?:\s+website|\s+site)?$", t)
    if m and m.group(1) not in ("processes", "logs", "ports", "maintenance", "connections", "lexicon"):
        site = m.group(1)
        url = SITES.get(site) or ("https://" + site if "." in site else f"https://{site}.com")
        return r(f"Opening {site}.", ui={"open": url})

    # --- speech utilities
    if re.fullmatch(r"(repeat that|say that again|what did you say|come again|pardon)", t):
        return r(_last["reply"] or "I haven't said anything yet.")
    m = re.match(r"^(?:say|repeat after me|speak|announce)\s+(.+)$", t)
    if m:
        return r(raw.split(None, 1)[1] if raw.lower().startswith(("say", "speak", "announce")) else m.group(1), mood="happy")
    if re.fullmatch(r"(repeat that|say that again|what did you say|come again|pardon)", t):
        return r(_last["reply"] or "I haven't said anything yet.")
    if re.search(r"\b(flip|toss) a coin\b|\bcoin flip\b", t):
        return r(f"It's {random.choice(['heads', 'tails'])}.", mood="happy")
    m = re.search(r"\broll (?:a |the )?(?:(\d+)[- ]sided )?(?:die|dice)\b", t)
    if m:
        n = int(m.group(1) or 6)
        return r(f"You rolled a {random.randint(1, max(2, n))}.", mood="happy")
    m = re.search(r"\brandom number(?: between (\d+) and (\d+))?", t)
    if m:
        a, b = (int(m.group(1)), int(m.group(2))) if m.group(1) else (1, 100)
        return r(f"{random.randint(min(a, b), max(a, b))}.")

    # --- shell (always confirmed)
    m = re.match(r"^(?:run|execute|terminal|shell|command)\s+(?:the\s+)?(?:command\s+)?(.+)$", raw.strip(), re.I)
    if m and not re.match(r"^(security|audit|lynis|diagnostics?|system|network|status|updates?|port ?scan|rootkit|malware|virus|scan|sweep|a |an |the |full |it\b|that\b|this\b)", m.group(1).lower()):
        cmd = re.sub(r"(?<=[\w])[.?!]+$", "", m.group(1).strip().strip("`"))  # speech adds a full stop
        cmd = re.sub(r"^[A-Z](?=[a-z]+\b)", lambda c: c[0].lower(), cmd)        # ...and a capital
        for d in DENY:
            if re.search(d, cmd):
                return r("That command could wreck the server or lock you out. I won't run it.", mood="alert")
        def go(cmd=cmd):
            ok, out = run_shell(cmd)
            first = out.splitlines()[0][:120] if out else ""
            return r(out, mood="happy" if ok else "alert", ui={"speak": ("Done. " if ok else "It failed. ") + first, "pre": True})
        A._set_pending(go, "run " + cmd)
        return r(f"Run as root: {cmd}  —  say 'confirm' to execute.", mood="alert", ui={"confirm": "run " + cmd})
    return None


def _pet(t):
    name = P.state()["name"].lower()
    dog = r"(?:the |my |our )?(?:dog|doggy|doggo|puppy|pup|pupper|" + re.escape(name) + r")"
    has_dog = re.search(r"\b" + dog + r"\b", t)
    m = re.match(r"^(?:name|call|rename)\s+" + dog + r"\s+(?:to\s+|as\s+)?(.+)$", t) or re.match(r"^(?:the )?dog(?:'s| is) name is\s+(.+)$", t)
    if m:
        ok, msg, anim = P.act("rename", m.group(1))
        return _pr(ok, msg, anim)
    rules = [
        (r"\b(feed|dinner|breakfast|lunch|kibble|food)\b", "feed"),
        (r"\b(treat|biscuit|snack|bone)\b", "treat"),
        (r"\b(fetch|throw (?:the |a )?ball|play)\b", "fetch"),
        (r"\b(walk|walkies|stroll)\b", "walk"),
        (r"\b(wake up|wake)\b", "wake"),
        (r"\b(go to sleep|sleep|bedtime|nap|go to bed)\b", "sleep"),
        (r"\b(roll over|roll)\b", "roll"), (r"\bsit\b", "sit"), (r"\b(speak|bark|woof)\b", "speak"),
        (r"\b(shake|paw|high five)\b", "paw"), (r"\bspin\b", "spin"), (r"\bjump\b", "jump"),
        (r"\b(pet|scratch|belly rub|cuddle|hug|stroke|pat)\b", "pet"),
    ]
    if re.fullmatch(r"(who's a |who is a |you're a |)good (boy|girl|dog|pup)( .*)?", t):
        return _pr(*P.act("pet"))
    if not has_dog and not re.search(r"\b(walkies|fetch|belly rub|throw the ball)\b", t):
        return None
    if re.search(r"\b(how(?:'s| is)|status|doing|feeling|mood|check on|is .* (?:hungry|ok|okay|happy))\b", t):
        s = P.state()
        return r(P.report(), mood="happy" if s["mood"] in ("playful", "content") else "idle", ui={"pet": {"anim": "wag", "state": s}})
    for pat, action in rules:
        if re.search(pat, t):
            return _pr(*P.act(action))
    return None


def _pr(ok, msg, anim):
    return r(msg, mood="happy" if ok else "idle", ui={"pet": {"anim": anim, "state": P.state()}})


_sampler = None
MANUAL_TOPICS = {"m-start": ["start", "access", "url", "address"], "m-voice": ["voice", "talk", "mic", "wake"], "m-cmd": ["command", "reference"],
                 "m-confirm": ["confirm"], "m-shell": ["shell", "terminal", "run"], "m-teach": ["shortcut", "teach", "alias"],
                 "m-lexicon": ["dictionary", "lexicon", "word"], "m-security": ["security", "shield", "lockdown", "ban", "scan"],
                 "m-alerts": ["alert"], "m-pet": ["pet", "dog", "byte"], "m-ori": ["ori", "robot"], "m-safety": ["safety", "privacy"],
                 "m-trouble": ["trouble", "problem", "fix", "help"]}
CMD_START = ("check|show|tell|give|restart|reboot|start|stop|scan|open|run|flush|clear|set|block|unblock|ban|what|whats|how|define|"
             "search|list|kill|trim|clean|lock|lift|engage|turn|ping|refresh|update|read|say|play|calculate|spell|remind|count")
SPLIT = re.compile(r"\s*(?:;|,\s*(?:and\s+)?then\b|\band then\b|\bthen\b|\bafter that\b|\band also\b|,?\s*\band\s+(?=(?:" + CMD_START + r")\b))\s*")


def obey(text, sampler, depth=0):
    global _sampler
    _sampler = sampler
    raw = (text or "").strip()
    t = re.sub(r"^(hey|ok|okay|yo)?\s*(orion|ori)[,!. ]*", "", raw.lower()).strip()
    t = re.sub(r"^(please|kindly|can you|could you|would you|will you|i want you to|i need you to)\s+", "", t)
    t = re.sub(r"\s+(please|now|for me|right now)$", "", t)
    t = re.sub(r"[?!.]+$", "", t).strip()

    # 1. taught shortcuts
    alias = L.find_alias(t) if t else None
    if alias and depth < 3:
        res = obey(alias, sampler, depth + 1)
        res.setdefault("ui", {})["interpreted"] = alias
        return _remember(res)

    # 2. general commands
    g = general(t, raw) if t else None
    if g:
        return _remember(g)

    # 3. compound commands: "check temperature and then restart samba"
    parts = [p for p in SPLIT.split(t) if p and p.strip()]
    if len(parts) > 1 and depth == 0:
        results = [obey(p.strip(), sampler, 1) for p in parts]
        ui = {}
        for x in results:
            ui.update({k: v for k, v in x.get("ui", {}).items() if k not in ("interpreted", "unknown")})
        ui["interpreted"] = " + ".join(p.strip() for p in parts)
        replies = [x["reply"] if not x.get("ui", {}).get("unknown") else f"(I didn't understand '{p.strip()}'.)" for x, p in zip(results, parts)]
        moods = [x["mood"] for x in results]
        return _remember(r(" ".join(replies), mood="alert" if "alert" in moods else moods[-1], ui=ui))

    # 4. the rule engine
    res = A.handle(t, sampler)
    if not res.get("ui", {}).get("unknown"):
        return _remember(res)

    # 5. correct mis-heard / synonym words and retry
    fixed = _correct(t)
    if fixed and fixed != t and depth < 2:
        res2 = obey(fixed, sampler, depth + 1)
        if not res2.get("ui", {}).get("unknown"):
            res2.setdefault("ui", {})["interpreted"] = fixed
            return _remember(res2)

    # 6. single word → dictionary
    if re.fullmatch(r"[a-z'-]{3,30}", t):
        d = L.define(t)
        if d["senses"] or d["user"]:
            return _remember(r(_speak_def(d), ui={"lexicon": d, "speak": _speak_def(d, 1)}))

    return _remember(r(f"I don't know how to do that yet. You can teach me: say 'when I say {t[:40]}, do' followed by a command I know.",
                       mood="confused", ui={"unknown": True}))


def _remember(res):
    _last["reply"] = res.get("reply", "")
    return res
