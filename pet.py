"""Byte, ORION's virtual pet dog. Stats decay in real time and persist on the server,
so every device sees the same dog."""
import json
import os
import random
import threading
import time
from datetime import datetime

import config

PET_F = os.path.join(config.STATE_DIR, "pet.json")
_lock = threading.Lock()
RATES = {"hunger": -4.0, "happiness": -3.0, "energy": -2.5}  # per hour while awake
SLEEP_ENERGY = 18.0  # per hour while asleep


def _default():
    now = time.time()
    return {"name": "Byte", "born": now, "t": now, "hunger": 80.0, "happiness": 80.0, "energy": 90.0,
            "asleep": False, "pets": 0, "meals": 0, "games": 0, "walks": 0, "last": "Born. Wagging furiously."}


def _clamp(v):
    return max(0.0, min(100.0, v))


def _night():
    h = datetime.now().hour
    return h >= 23 or h < 7


def _advance(p):
    now = time.time()
    hrs = max(0.0, (now - p["t"]) / 3600)
    if hrs:
        if p["asleep"]:
            p["energy"] = _clamp(p["energy"] + SLEEP_ENERGY * hrs)
            p["hunger"] = _clamp(p["hunger"] + RATES["hunger"] * 0.5 * hrs)
            if p["energy"] >= 98 and not _night():
                p["asleep"] = False
                p["last"] = "Woke up refreshed."
        else:
            for k, r in RATES.items():
                p[k] = _clamp(p[k] + r * hrs)
            if p["energy"] < 8 or (_night() and p["energy"] < 60):
                p["asleep"] = True
                p["last"] = "Curled up and fell asleep."
        p["t"] = now
    return p


def _load():
    try:
        with open(PET_F) as f:
            p = {**_default(), **json.load(f)}
    except (OSError, ValueError):
        p = _default()
    return _advance(p)


def _save(p):
    os.makedirs(os.path.dirname(PET_F), exist_ok=True)
    tmp = PET_F + ".tmp"
    with open(tmp, "w") as f:
        json.dump(p, f)
    os.replace(tmp, PET_F)


def mood(p):
    if p["asleep"]:
        return "sleeping"
    if p["hunger"] < 25:
        return "hungry"
    if p["energy"] < 20:
        return "tired"
    if p["happiness"] < 30:
        return "sad"
    if p["happiness"] > 75 and p["energy"] > 50:
        return "playful"
    return "content"


def state():
    with _lock:
        p = _load()
        _save(p)
        return {**{k: (round(v, 1) if isinstance(v, float) else v) for k, v in p.items()}, "mood": mood(p),
                "age_days": int((time.time() - p["born"]) / 86400)}


def act(action, arg=None):
    """Returns (ok, message, animation)."""
    with _lock:
        p = _load()
        n = p["name"]
        anim = action
        if action == "rename":
            name = (arg or "").strip()[:20].title()
            if not name:
                return False, "What should I call the dog?", None
            p["name"], msg, anim = name, f"Your dog is now called {name}. {name} approves.", "wag"
        elif p["asleep"] and action not in ("wake", "pet"):
            return False, f"{n} is asleep. Say 'wake up {n.lower()}' first, or let them rest.", "sleep"
        elif action == "wake":
            if not p["asleep"]:
                return True, f"{n} is already awake.", "wag"
            p["asleep"], msg, anim = False, f"{n} stretches, yawns and wags.", "wag"
        elif action == "pet":
            p["happiness"] = _clamp(p["happiness"] + 8); p["pets"] += 1
            msg = f"{n} {'sighs happily in their sleep' if p['asleep'] else random.choice(['leans into the scratches', 'rolls over for belly rubs', 'thumps a back leg', 'gives you a lick'])}."
        elif action == "feed":
            if p["hunger"] > 92:
                return False, f"{n} sniffs the bowl and walks away. Already full.", "shake"
            p["hunger"] = _clamp(p["hunger"] + 35); p["happiness"] = _clamp(p["happiness"] + 5); p["meals"] += 1
            msg = f"{n} devours the kibble. Hunger {int(p['hunger'])} percent full."
        elif action == "treat":
            p["hunger"] = _clamp(p["hunger"] + 10); p["happiness"] = _clamp(p["happiness"] + 15)
            msg, anim = f"{n} catches the treat mid-air!", "jump"
        elif action in ("play", "fetch"):
            if p["energy"] < 15:
                return False, f"{n} is too tired to play. Let them nap.", "tired"
            p["happiness"] = _clamp(p["happiness"] + 20); p["energy"] = _clamp(p["energy"] - 15); p["hunger"] = _clamp(p["hunger"] - 8); p["games"] += 1
            msg, anim = f"{n} chases the ball and brings it back, tail going wild.", "fetch"
        elif action == "walk":
            if p["energy"] < 20:
                return False, f"{n} flops down. Too tired for a walk.", "tired"
            p["happiness"] = _clamp(p["happiness"] + 25); p["energy"] = _clamp(p["energy"] - 20); p["hunger"] = _clamp(p["hunger"] - 10); p["walks"] += 1
            msg, anim = f"{n} trots happily around the block, sniffing everything.", "walk"
        elif action == "sleep":
            p["asleep"], msg = True, f"{n} circles three times and curls up. Goodnight."
        elif action in ("sit", "roll", "speak", "paw", "spin", "jump"):
            if p["energy"] < 10:
                return False, f"{n} is too sleepy for tricks.", "tired"
            p["happiness"] = _clamp(p["happiness"] + 4); p["energy"] = _clamp(p["energy"] - 3)
            msg = {"sit": f"{n} sits. Very good.", "roll": f"{n} rolls over!", "speak": f"{n} says: woof!", "paw": f"{n} offers a paw.",
                   "spin": f"{n} spins in a circle.", "jump": f"{n} jumps up excitedly!"}[action]
        else:
            return False, "Unknown pet action.", None
        p["last"] = msg
        _save(p)
        return True, msg, anim


def report():
    s = state()
    n = s["name"]
    feel = {"sleeping": "fast asleep", "hungry": "hungry", "tired": "tired", "sad": "a bit lonely", "playful": "full of energy and wants to play",
            "content": "content"}[s["mood"]]
    return (f"{n} is {feel}. Fullness {int(s['hunger'])} percent, happiness {int(s['happiness'])} percent, energy {int(s['energy'])} percent. "
            f"{n} has been fed {s['meals']} time{'s' if s['meals'] != 1 else ''} and petted {s['pets']} time{'s' if s['pets'] != 1 else ''}.")
