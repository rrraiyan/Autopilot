"""Recipes: a few plain words that describe a person, a place or a thing. Plain Python, read by the engine and by Blender.

An AI writes only the recipe (about 100 to 400 tokens); code does the drawing. The same recipe is drawn as a flat cartoon
(builders/figure2d.py) or as a 3D model (blender/kit/), so a show can change its quality level and keep its cast.
Every word comes from the lists below, so nothing an AI invents can break a build.

A thing (furniture, a car, an animal) is a list of simple parts, one per line:
    shape x,y,z width,depth,height colour[/finish] [turnX,turnY,turnZ in degrees]
    box 0,0,.4 1.4,.8,.05 brown/wood
Metres; x right, y away from the viewer, z up; the thing stands on z = 0 and faces the viewer. `x,y,z` is the part's centre.
items.txt holds the ready-made things in the same words.
"""
from __future__ import annotations

import math
import random
import re
from functools import lru_cache
from pathlib import Path

COLOURS = {  # sRGB, 0 to 255
    "black": (28, 26, 30), "charcoal": (62, 64, 72), "grey": (150, 150, 156), "silver": (196, 200, 206), "white": (246, 246, 242),
    "cream": (240, 228, 200), "beige": (214, 190, 150), "tan": (186, 140, 92), "brown": (122, 76, 44), "dark_brown": (72, 44, 28),
    "red": (200, 40, 44), "maroon": (128, 24, 46), "pink": (240, 140, 168), "coral": (238, 112, 92), "orange": (236, 130, 40),
    "mustard": (232, 176, 46), "yellow": (250, 212, 70), "gold": (222, 168, 62), "olive": (122, 124, 54), "green": (62, 142, 76),
    "dark_green": (28, 82, 56), "mint": (150, 214, 180), "teal": (24, 140, 132), "sky": (146, 200, 240), "blue": (52, 104, 196),
    "navy": (32, 46, 92), "lavender": (186, 168, 226), "purple": (110, 62, 150),
}
HAIR_COLOURS = {"black": (26, 20, 24), "dark_brown": (58, 36, 26), "brown": (104, 66, 38), "auburn": (142, 62, 36),
                "blonde": (214, 170, 96), "grey": (158, 158, 164), "white": (228, 228, 226)}
SKINS = {"very_light": (246, 212, 190), "light": (232, 184, 150), "medium": (214, 152, 112), "tan": (188, 124, 84),
         "brown": (142, 88, 56), "dark": (92, 56, 38)}

FIGURE = {  # field -> allowed words; the first is what an empty field means
    "age": ("adult", "child", "teen", "young", "old"),
    "body": ("neutral", "feminine", "masculine"),
    "build": ("average", "slim", "stocky"),
    "height": ("average", "short", "tall"),
    "skin": ("medium", "very_light", "light", "tan", "brown", "dark"),
    "hair": ("short", "side_part", "curly", "bob", "long", "ponytail", "bun", "receding", "bald"),
    "hair_color": tuple(HAIR_COLOURS),
    "beard": ("none", "moustache", "full"),
    "eyes": ("brown", "blue", "green", "grey"),
    "head": ("none", "cap", "knit_cap", "headscarf", "sari_hood", "hard_hat", "wide_hat"),
    "glasses": ("none", "round", "square", "sunglasses"),
    "top": ("shirt", "tshirt", "kurta", "sari", "dress", "suit", "hoodie", "coat", "uniform"),
    "top_color": ("blue", *(c for c in COLOURS if c != "blue")),
    "accent": ("white", *(c for c in COLOURS if c != "white")),
    "bottom": ("trousers", "jeans", "skirt", "pyjama", "shorts"),
    "bottom_color": ("charcoal", *(c for c in COLOURS if c != "charcoal")),
    "shoes": ("black", *(c for c in COLOURS if c != "black")),
    "extra": ("none", "scarf", "shawl", "tie", "lanyard", "tote_bag", "backpack", "apron", "necklace"),
}
LEGLESS = ("sari", "dress")  # tops that reach the floor or the calves

SHAPES = ("box", "cyl", "ball", "cone", "ring", "dome")
FINISHES = ("plain", "wood", "metal", "glass", "cloth", "leaf", "glow", "shiny")
MAX_PARTS, MAX_SIZE = 90, 14.0

TIMES = ("day", "dawn", "dusk", "night", "power_cut")
AIR = ("clear", "rain", "snow", "fog", "dust", "embers", "smoke")
PLACE = {
    "kind": ("room", "outside"),
    "floor": ("wood", "tiles", "concrete", "carpet", "grass", "dirt", "road", "sand", "stone", "water"),
    "wall_color": ("cream", *(c for c in COLOURS if c != "cream")),
    "floor_color": ("", *COLOURS),
    "window": ("none", "small", "wide"),
    "horizon": ("city", "trees", "hills", "sea", "fields", "none"),
    "time": TIMES, "air": AIR,
}
NUMBER = r"-?\d*\.?\d+"
PART = re.compile(rf"(\w+)\s+({NUMBER}(?:,{NUMBER}){{2}})\s+({NUMBER}(?:,{NUMBER}){{2}})\s+(\w+)(?:/(\w+))?(?:\s+({NUMBER}(?:,{NUMBER}){{2}}))?\s*$")


def _words(recipe: dict, fields: dict) -> list[str]:
    return [f"{k} must be one of {', '.join(w or '(empty)' for w in words)} (got {recipe[k]!r})"
            for k, words in fields.items() if recipe.get(k) not in (None, "") and recipe[k] not in words]


def figure_problems(r) -> list[str]:
    """What is wrong with a person's recipe, in plain words; [] means it can be drawn."""
    if not isinstance(r, dict):
        return ["a person's recipe must be an object"]
    p = _words(r, FIGURE)
    if r.get("age") == "child" and r.get("beard", "none") not in ("none", ""):
        p.append("a child has no beard")
    return p


def figure(r: dict) -> dict:
    """The recipe with every empty field filled in."""
    return {k: r.get(k) or words[0] for k, words in FIGURE.items()}


def parts(text: str) -> list[dict]:
    """The parts of a thing. ValueError names the first line that is wrong."""
    out = []
    for n, line in enumerate(x.strip() for x in re.split(r"[\n;]", text)):
        if not line:
            continue
        m = PART.match(line)
        if not m:
            raise ValueError(f"part {n + 1} is not 'shape x,y,z w,d,h colour/finish': {line[:60]}")
        shape, at, size, colour, finish, turn = m.groups()
        if shape not in SHAPES:
            raise ValueError(f"part {n + 1}: shape '{shape}' is not one of {', '.join(SHAPES)}")
        if colour not in COLOURS:
            raise ValueError(f"part {n + 1}: colour '{colour}' is not one of {', '.join(COLOURS)}")
        if (finish or "plain") not in FINISHES:
            raise ValueError(f"part {n + 1}: finish '{finish}' is not one of {', '.join(FINISHES)}")
        three = lambda s: tuple(float(v) for v in s.split(","))  # noqa: E731
        at, size = three(at), three(size)
        if min(size) <= 0 or max(size) > MAX_SIZE or max(map(abs, at)) > MAX_SIZE:
            raise ValueError(f"part {n + 1}: sizes must be above 0 and everything within {MAX_SIZE:.0f} metres")
        out.append({"shape": shape, "at": at, "size": size, "colour": colour, "finish": finish or "plain",
                    "turn": three(turn) if turn else (0.0, 0.0, 0.0)})
    if not out:
        raise ValueError("no parts")
    if len(out) > MAX_PARTS:
        raise ValueError(f"{len(out)} parts; at most {MAX_PARTS}")
    return out


@lru_cache(maxsize=1)
def library() -> dict[str, str]:
    """The ready-made things: name -> parts text."""
    out: dict[str, list[str]] = {}
    name = ""
    for line in (Path(__file__).parent / "items.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1]
            out[name] = []
        elif line:
            out[name].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


def thing(name: str, own: dict | None = None) -> list[dict]:
    """The parts of a thing by name: the show's own first, then the library."""
    text = (own or {}).get(name) or library().get(name)
    if not text:
        raise ValueError(f"no thing called '{name}'")
    return parts(text)


def height(name: str, own: dict | None = None) -> float:
    return max(p["at"][2] + p["size"][2] / 2 for p in thing(name, own))


def place_problems(r, own: dict | None = None) -> list[str]:
    if not isinstance(r, dict):
        return ["a place's recipe must be an object"]
    p = _words(r, PLACE)
    items = r.get("items") or []
    if not isinstance(items, list) or len(items) > 24:
        return p + ["items must be a list of at most 24 things"]
    for i in items:
        what = i.get("what") if isinstance(i, dict) else None
        if what not in library() and what not in (own or {}):
            p.append(f"'{what}' is not a ready-made thing and has no parts in \"things\"")
            continue
        x, y = i.get("x", 0), i.get("y", 2)
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x, y)) or not (-7 <= x <= 7 and -0.5 <= y <= 14):
            p.append(f"{what}: x must be from -7 to 7 and y from -0.5 to 14")
    return p


def things_problems(own) -> list[str]:
    p = []
    for name, text in (own or {}).items() if isinstance(own, dict) else []:
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", str(name)):
            p.append(f"thing name '{name}' must be lowercase words joined by _")
        try:
            parts(str(text))
        except ValueError as e:
            p.append(f"{name}: {e}")
    return p


def looks_like(r: dict) -> str:
    """The recipe in words, for a painter."""
    f = figure(r)
    hair = "bald head" if f["hair"] == "bald" else f"{f['hair_color'].replace('_', ' ')} {f['hair'].replace('_', ' ')} hair"
    worn = [f"{f['top_color'].replace('_', ' ')} {f['top']}"] + ([] if f["top"] in LEGLESS else [f"{f['bottom_color'].replace('_', ' ')} {f['bottom']}"])
    more = [f[k].replace("_", " ") for k in ("head", "extra") if f[k] != "none"] + ([f"{f['glasses']} glasses"] if f["glasses"] not in ("none", "sunglasses") else
            ["sunglasses"] if f["glasses"] == "sunglasses" else []) + ([f"{f['beard']} beard" if f["beard"] == "full" else "moustache"] if f["beard"] != "none" else [])
    return f"{f['age']} {f['body'] if f['body'] != 'neutral' else 'person'}, {f['build']} build, {f['skin'].replace('_', ' ')} skin, {hair}, {', '.join(worn + more)}"


def passer_by(seed: int, like: dict | None = None) -> dict:
    """A random extra for a crowd: no AI is asked. `like` fixes any fields (age, top...)."""
    rnd = random.Random(seed)
    r = {k: rnd.choice(w) for k, w in FIGURE.items()}
    r |= {"head": rnd.choice(("none", "none", "none", "cap", "headscarf")), "glasses": rnd.choice(("none", "none", "round")),
          "extra": rnd.choice(("none", "none", "tote_bag", "scarf", "backpack")), "hair_color": rnd.choice(("black", "black", "dark_brown", "grey")), "eyes": "brown"}
    r |= {"beard": "none" if r["body"] != "masculine" or r["age"] in ("child", "teen") else r["beard"]}
    if r["body"] == "masculine" and r["top"] in ("sari", "dress"):
        r["top"] = "shirt"
    return r | (like or {})


# ---- faces: every expression any genre uses, as numbers both drawers understand ----
# brow: inner ends up (+) or down (-); lift: whole brow; open: eyes 0..1.3; smile: -1..1; round: an open round mouth 0..1; gaze: -1..1
FACES = {
    "neutral": dict(brow=0, lift=0, open=1.0, smile=0.08, round=0, gaze=0),
    "happy": dict(brow=.15, lift=.25, open=.86, smile=1, round=0, gaze=0),
    "smug": dict(brow=-.25, lift=.1, open=.66, smile=.6, round=0, gaze=-.45, skew=1),
    "angry": dict(brow=-1, lift=-.45, open=.82, smile=-.75, round=0, gaze=0),
    "shocked": dict(brow=.35, lift=1, open=1.3, smile=0, round=1, gaze=0),
    "worried": dict(brow=.9, lift=.3, open=1.04, smile=-.45, round=0, gaze=.35),
    "sad": dict(brow=.95, lift=.05, open=.72, smile=-.8, round=0, gaze=.25),
    "bored": dict(brow=0, lift=-.1, open=.5, smile=-.15, round=0, gaze=-.5),
    "embarrassed": dict(brow=.7, lift=.2, open=.78, smile=.3, round=0, gaze=.6, blush=1),
}
FACES |= {"uneasy": FACES["worried"] | dict(open=.95, smile=-.25), "scared": FACES["worried"] | dict(open=1.25, lift=.8, smile=-.6),
          "terrified": FACES["shocked"] | dict(brow=.95), "afraid": FACES["worried"] | dict(open=1.2, lift=.7, smile=-.6),
          "suspicious": dict(brow=-.45, lift=-.1, open=.58, smile=-.2, round=0, gaze=.5), "focused": dict(brow=-.5, lift=-.2, open=.8, smile=0, round=0, gaze=0),
          "alarmed": FACES["shocked"] | dict(round=.6, open=1.22), "relieved": dict(brow=.5, lift=.2, open=.7, smile=.6, round=0, gaze=0),
          "distant": dict(brow=.2, lift=0, open=.72, smile=-.05, round=0, gaze=.7), "anxious": FACES["worried"], "cold": dict(brow=-.35, lift=-.15, open=.7, smile=-.2, round=0, gaze=0),
          "hurt": FACES["sad"], "hopeful": dict(brow=.6, lift=.45, open=1.05, smile=.45, round=0, gaze=0)}


def face_of(name: str) -> dict:
    return FACES.get(name, FACES["neutral"])


def key_of(name: str) -> str:
    """'Nabila Rahman' -> nabila; the cast's key for a new person. '' when nothing usable is left."""
    return re.sub(r"[^a-z]", "", str(name).split()[0].lower())[:20] if str(name).split() else ""


def spots(r: dict, n: int) -> list[float]:
    """Where n people stand across a place, in metres from its middle."""
    return [round(-1.5 + 3.0 * (i + 1) / (n + 1), 3) for i in range(n)] if n else []


assert math.isclose(sum(spots({}, 3)), 0, abs_tol=.01)
