"""What people do besides talking: they walk in and out, walk up to someone, hold a thing, hand it over and hug.

Only the arithmetic lives here: who stands where, who holds what, and how long each takes. animate.py turns it into pictures
(limbs.py for people drawn in 2D, builders/studio.py for people built in 3D). The script says it per line:
    "holds": {"Ammu": "cup"}                 from this line on ("" puts it down)
    "act": {"do": "give", "who": "Ammu", "to": "Tahsin", "what": "cup"}   right after the line; also "hug" and "walk_to"
"""
from autopilot.builders.recipes import HAND

ACTS = {"give": 2.3, "hug": 3.0, "walk_to": 1.5}  # seconds each takes, in the pause after its line
APPROACH = {"give": 1.1, "hug": 1.0, "walk_to": 1.3}  # of those, the seconds it takes to get there
PACE = 1050  # room pixels a second: a brisk walk, so the story does not wait
CYCLE, STEPS = 680, 6  # two steps cover CYCLE pixels, drawn as STEPS pictures
LEAVE = 1.5  # the shortest pause after a line when someone walks out
OUT = 380  # this far beyond the room's edge nobody is seen
NEAR = {"flat": 640, "kit": 720}  # between two people who hand something over, as far as their arms reach
ROOMY = 330  # nobody stops closer than this to a third person


def time_of(line: dict) -> float:
    """The pause a line needs for what happens after it."""
    act = (line.get("act") or {}).get("do")
    return ACTS.get(act, 0) + (LEAVE if line.get("exit") and not line.get("show") else 0)


def phase(distance: float) -> int:
    return int(abs(distance) / CYCLE * STEPS) % STEPS


def edge(x: float, width: float) -> float:
    """Where someone who stands at x comes from and goes to: the nearer side of the room, out of sight."""
    return -OUT if x <= width / 2 else width + OUT


def walk_time(a: float, b: float, most: float) -> float:
    return min(max(abs(a - b) / PACE, .7), 2.2, max(most, .1))


def beside(x: dict, who: str, to: str, here: list[str], near: float, width: float) -> float:
    """Where `who` stops next to `to`: on their own side, or on the other when someone stands there."""
    side = -1 if x[who] <= x[to] else 1
    others = [x[k] for k in here if k not in (who, to) and k in x]
    free = lambda p: 200 <= p <= width - 200 and all(abs(p - o) >= ROOMY for o in others)  # noqa: E731
    if abs(x[who] - x[to]) <= near and free(x[who]) and abs(x[who] - x[to]) > near * .8:
        return x[who]
    for s in (side, -side):
        if free(x[to] + s * near):
            return x[to] + s * near
    return min(max(x[to] + side * near, 200), width - 200)


def places(x: dict, lines: list, n: int, after: bool, here, near: float, width: float) -> dict:
    """Where everyone stands at line n (after: in the pause that follows, when its act is over). here(k): who is in the room after line k."""
    x = dict(x)
    for ln in lines:
        if ln.scene == lines[n].scene and (ln.n < n or after and ln.n == n) and ln.act:
            who, to = ln.act["who"], ln.act["to"]
            if who in x and to in x:
                there = here(ln.n)
                x[who] = beside(x, who, to, there, near, width)
                for k in there:  # a third person in the way steps aside
                    if k in x and k not in (who, to) and abs(x[k] - x[who]) < ROOMY:
                        x[k] = min(max(x[who] + (ROOMY if x[who] > x[to] else -ROOMY), 200), width - 200)
        if ln.n >= n:
            break
    return x


def holding(lines: list, n: int, after: bool = False) -> dict:
    """Who has what in their hand during line n, or after its act."""
    has = {}
    for ln in lines:
        if ln.n > n:
            break
        if ln.scene != lines[n].scene:
            continue
        has |= ln.holds
        if ln.act and ln.act["do"] == "give" and (ln.n < n or after):
            what = ln.act.get("what") or has.get(ln.act["who"], "")
            has |= {ln.act["who"]: "", ln.act["to"]: what}
        elif ln.act and ln.act["do"] == "give" and ln.act.get("what"):
            has.setdefault(ln.act["who"], ln.act["what"])  # it is in the hand before it is handed over
    return {k: v for k, v in has.items() if v in HAND}


def in_room(ep: dict, key) -> list[tuple[set, set]]:
    """Per line: who is there while it is said, and who is still there after it. key: a script name -> a cast key."""
    out = []
    for sc in ep["scenes"]:
        here = {key(w) for w in sc["start"]} if "start" in sc else {key(ln["who"]) for ln in sc["lines"]}
        for ln in sc["lines"]:
            here = here | {key(w) for w in ln.get("enter") or []}
            stay = here - {key(w) for w in ln.get("exit") or []}
            out.append((here, stay))
            here = stay
    return out
