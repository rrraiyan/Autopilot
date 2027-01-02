"""The look recipe: what a show's pictures are made with, beyond the look it is drawn in (looks.json). A mix is one light, one surface,
one colour, one drawing style, any shots and camera effects and one thing in the air; every part may be left out. The list people choose from is
src/autopilot/ingredients.json, which the dashboard shows too; this file says what each light and surface means to Blender, and
mix.py paints the rest. Plain Python, read by the engine and by Blender.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

GROUPS = ("light", "surface", "colour", "style", "shots", "camera", "air")
MANY = ("shots", "camera")  # the groups where people pick as many as they like
FILE = Path(__file__).resolve().parents[1] / "ingredients.json"

# sky: its colour and strength. sun: colour, strength, height in degrees, how wide (soft) it is. inside: the lamps' colour and strength.
# low and top: the sky behind the houses. key, fill, rim: the lights on people (colour, strength against the usual). ambient: light from all round.
DAY = {"sky": ((172, 208, 244), 1.0), "sun": ((1, .88, .7), 5.0, 34, 3.5), "inside": ((1, .95, .88), .6), "low": (.86, .93, 1), "top": (.12, .34, .8),
       "key": ((1, .87, .7), 1), "fill": ((.72, .84, 1), 1), "rim": ((1, .9, .76), 1), "ambient": 1, "soft": 1.1, "lamps": False}
LIGHTS = {
    "golden": {"sky": ((255, 206, 160), .7), "sun": ((1, .62, .3), 7, 14, 3), "inside": ((1, .74, .48), .3), "low": (1, .68, .36), "top": (.3, .42, .74), "key": ((1, .68, .36), 1.15), "fill": ((.6, .7, 1), .8), "rim": ((1, .66, .34), 1.9), "ambient": .7},
    "dawn": {"sky": ((214, 196, 226), .7), "sun": ((1, .72, .62), 3.4, 15, 6), "inside": ((1, .84, .8), .3), "low": (1, .74, .66), "top": (.38, .44, .74), "key": ((1, .8, .74), .9), "fill": ((.7, .76, 1), 1.6), "rim": ((1, .74, .66), 1.2), "ambient": .9},
    "overcast": {"sky": ((206, 214, 224), 1.5), "sun": ((.9, .95, 1), .5, 50, 60), "inside": ((.92, .96, 1), .5), "low": (.78, .82, .87), "top": (.58, .64, .72), "key": ((.92, .96, 1), .6), "fill": ((.86, .92, 1), 3), "rim": ((.9, .95, 1), .5), "ambient": 1.9, "soft": 3},
    "moonlight": {"sky": ((40, 62, 130), .5), "sun": ((.5, .66, 1), 2.2, 40, 2), "inside": ((.5, .62, 1), .06), "low": (.05, .08, .22), "top": (.008, .014, .06), "key": ((.5, .66, 1), .62), "fill": ((.3, .4, .9), .8), "rim": ((.6, .76, 1), 1.5), "ambient": .35, "lamps": True},
    "candle": {"sky": ((20, 24, 50), .15), "sun": ((.5, .62, 1), .2, 50, 2), "inside": ((1, .5, .18), 0), "low": (.03, .03, .08), "top": (.004, .005, .02), "key": ((1, .52, .2), .75), "fill": ((1, .4, .16), .5), "rim": ((.5, .55, 1), .3), "ambient": .18, "soft": .5, "lamps": True, "glow": ((1, .5, .18), 30)},
    "firelight": {"sky": ((30, 18, 30), .2), "sun": ((1, .4, .14), .6, 20, 8), "inside": ((1, .36, .1), .1), "low": (.2, .06, .03), "top": (.01, .008, .03), "key": ((1, .4, .12), 1.15), "fill": ((1, .24, .08), .9), "rim": ((1, .5, .2), 1.3), "ambient": .22, "soft": .8, "lamps": True, "glow": ((1, .36, .1), 75)},
    "neon": {"sky": ((60, 20, 110), .5), "sun": ((.4, .3, 1), .5, 40, 20), "inside": ((1, .1, .62), .4), "low": (.3, .04, .36), "top": (.02, .01, .1), "key": ((1, .16, .66), 1.1), "fill": ((.06, .7, 1), 7), "rim": ((.1, .86, 1), 2.4), "ambient": .3, "lamps": True, "wash": ((.04, .6, 1), (1, .08, .6))},
    "noir": {"sky": ((150, 160, 180), .12), "sun": ((1, .96, .9), 3.5, 24, .8), "inside": ((1, .94, .84), .05), "low": (.1, .11, .14), "top": (.006, .008, .014), "key": ((1, .95, .88), 1.7), "fill": ((.7, .8, 1), .15), "rim": ((1, .97, .92), 2.2), "ambient": .1, "soft": .3},
    "spotlight": {"sky": ((40, 40, 60), .08), "sun": ((1, 1, 1), 0, 60, 1), "inside": ((1, .9, .8), .05), "low": (.02, .02, .03), "top": (.004, .004, .008), "key": ((1, .95, .86), 1.5), "fill": ((.5, .5, 1), .4), "rim": ((1, .9, .76), 1.6), "ambient": .15, "soft": .4, "spot": 1900},
    "studio": {"sky": ((236, 238, 242), 1.0), "sun": ((1, 1, 1), .6, 60, 40), "inside": ((1, .98, .95), 1.25), "low": (.9, .92, .95), "top": (.66, .74, .86), "key": ((1, .98, .95), .9), "fill": ((1, 1, 1), 3.2), "rim": ((1, 1, 1), 1.1), "ambient": 1.5, "soft": 2.6},
    "office": {"sky": ((190, 214, 214), .6), "sun": ((.9, 1, .95), .8, 50, 20), "inside": ((.84, 1, .9), 1.1), "low": (.72, .82, .8), "top": (.44, .56, .6), "key": ((.86, 1, .9), .85), "fill": ((.8, 1, .94), 2.2), "rim": ((.9, 1, .96), .5), "ambient": 1.1, "soft": 2},
}

# rough: how dull (0 a mirror, 1 chalk). coat: a clear layer of varnish. sheen: soft fuzz. metal. sss: light goes into it. pale: mixed with white.
# relief: two layers of bumps (in a metre, strength, depth in metres). streak: stretched like wood, "up" and down or along. tint: every colour leans to this one. uneven: how far the colour wanders.
SURFACES = {
    "clay": {"rough": .62, "sss": .12, "relief": ((13, .9, .05), (70, .3, .006)), "uneven": .1},
    "felt": {"rough": 1, "sheen": 1, "relief": ((26, .5, .02), (240, 1, .012)), "uneven": .16},
    "plastic": {"rough": .22, "coat": .7, "relief": None, "uneven": 0},
    "porcelain": {"rough": .1, "coat": 1, "pale": .3, "sss": .15, "relief": None, "uneven": 0},
    "paper": {"rough": .95, "pale": .1, "relief": ((9, .35, .02), (130, .5, .005)), "uneven": .07},
    "carved_wood": {"rough": .5, "tint": ((168, 112, 62), .5), "relief": ((6, .7, .012), (40, .4, .005)), "streak": "up", "uneven": .38},
    "metal": {"rough": .3, "metal": 1, "relief": ((5, .12, .01), (120, .1, .002)), "uneven": .1},
    "ice": {"rough": .12, "coat": 1, "pale": .35, "tint": ((150, 206, 240), .45), "sss": .6, "relief": ((7, .5, .03), (30, .2, .006)), "uneven": .14},
    "worn": {"rough": .85, "tint": ((126, 104, 78), .28), "relief": ((9, 1, .05), (60, 1, .012)), "uneven": .9},
}


@lru_cache(maxsize=1)
def book() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def choices() -> dict[str, tuple[str, ...]]:
    return {g["key"]: tuple(i["key"] for i in g["items"]) for g in book()["groups"]}


def tidy(mix) -> dict:
    """Only what exists, so that a typing mistake or an old list can never stop an episode. The MANY are lists; the rest are words."""
    if not isinstance(mix, dict):
        return {}
    out = {g: mix[g] for g in GROUPS if g not in MANY and isinstance(mix.get(g), str) and mix[g] in choices()[g]}
    for g in MANY:
        if picked := [c for c in choices()[g] if c in mix[g]] if isinstance(mix.get(g), list) else []:
            out[g] = picked
    return out


def built(mix: dict) -> dict:
    """The part of a mix that Blender must draw; the rest is painted over finished pictures."""
    return {k: mix[k] for k in ("light", "surface") if mix.get(k)}


def light(name: str) -> dict:
    return DAY | LIGHTS.get(name, {})
