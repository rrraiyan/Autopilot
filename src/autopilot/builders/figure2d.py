"""A new person in the Bangla comedy's rickshaw-painting style, drawn by code from a recipe (see recipes.py).

Same call as the five hand-made drawings in sitcom/rig.py: figure(expression, talk, left, right, blink) -> picture. It uses
their face, arms and brush finish, so a new neighbour stands next to Tahsin without looking like a guest from another show.
"""
from autopilot.builders import recipes
from autopilot.sitcom import rig
from autopilot.sitcom.rig import INK, arm, face, flower, oval

LOOKS = {"uneasy": "worried", "scared": "worried", "terrified": "shocked", "afraid": "worried", "suspicious": "smug", "focused": "neutral", "alarmed": "shocked",
         "relieved": "happy", "distant": "bored", "anxious": "worried", "cold": "bored", "hurt": "sad", "hopeful": "happy"}


def shade(c, k):
    return tuple(max(0, min(255, round(v * k))) for v in c)


def draw(recipe: dict):
    """The drawing function for this recipe."""
    r = recipes.figure(recipe)
    C = recipes.COLOURS
    skin, top, accent, bottom, shoes = recipes.SKINS[r["skin"]], C[r["top_color"]], C[r["accent"]], C[r["bottom_color"]], C[r["shoes"]]
    hair = recipes.HAIR_COLOURS["grey" if r["age"] == "old" and r["hair_color"] != "white" else r["hair_color"]]
    fem = r["body"] == "feminine"
    wide = {"slim": .9, "average": 1.0, "stocky": 1.2}[r["build"]] * (.94 if fem else 1)
    kid = r["age"] == "child"
    cx, cy, sh = 300, 205, 360  # the head's middle and the shoulders' height
    X = lambda v: cx + v * wide  # noqa: E731
    lips = (200, 50, 70) if fem else tuple(round(v * .68) for v in skin)

    def figure(expr="neutral", talk=0.0, left="down", right="down", blink=False):
        c = rig.Canvas()
        sides = ((-1, left), (1, right))
        short = r["top"] in ("tshirt", "sari", "dress")
        sleeve = accent if r["top"] == "sari" else top

        def arms(down):
            for side, pose in sides:
                if (pose == "down") == down:
                    arm(c, (X(side * (100 if fem else 110)), sh), pose, side, sleeve, skin, short=short, k=.86)

        back_hair(c)
        if r["extra"] == "backpack":
            c.poly([(X(-100), sh - 5), (X(100), sh - 5), (X(135), sh + 320), (X(-135), sh + 320)], accent)
        legs(c)
        arms(True)
        body(c)
        arms(False)
        c.poly([(276, cy + 85), (324, cy + 85), (328, sh + 8), (272, sh + 8)], skin)
        if r["head"] not in ("headscarf", "sari_hood") and r["hair"] not in ("long", "bob"):
            c.ell((208, cy - 16, 238, cy + 36), skin)
            c.ell((362, cy - 16, 392, cy + 36), skin)
        if r["head"] == "sari_hood":
            hood(c, top)
        c.poly(oval(cx, cy, 90 if r["build"] == "stocky" else 84, 102 if kid else 106, chin=.1 if kid else .16), skin)
        if r["beard"] == "full":
            c.poly([(cx - 88, cy + 8), (cx - 84, cy + 70), (cx - 44, cy + 116), (cx, cy + 126), (cx + 44, cy + 116), (cx + 84, cy + 70), (cx + 88, cy + 8), (cx + 60, cy + 44),
                    (cx + 34, cy + 56), (cx + 34, cy + 92), (cx - 34, cy + 92), (cx - 34, cy + 56), (cx - 60, cy + 44)], hair)
        face(c, cx, cy + 8, skin, expr if expr in rig.EXPRESSIONS else LOOKS.get(expr, "neutral"), talk, lashes=fem, lips=lips, blink=blink)
        if r["beard"] != "none":
            c.poly([(cx - 46, cy + 68), (cx, cy + 56), (cx + 46, cy + 68), (cx + 36, cy + 82), (cx, cy + 71), (cx - 36, cy + 82)], hair, 3)
        front_hair(c)
        headwear(c)
        glasses(c)
        collar(c)
        extras(c, left, right)
        return c.done()

    def legs(c):
        if r["top"] == "sari":
            for a, b in ((212, 290), (310, 388)):
                c.ell((a, 1438, b, 1478), skin, 3)
            return
        bare = r["bottom"] in ("shorts", "skirt") or r["top"] == "dress"
        w = {"pyjama": 1.12, "jeans": .94}.get(r["bottom"], 1.0)
        for s in (-1, 1):
            a, b = (X(s * 4), X(s * 92 * w)) if not bare else (X(s * 18), X(s * 70))
            c.poly([(a, 740), (b, 740), (X(s * 78 * w) if not bare else X(s * 58), 1420), (X(s * 12) if not bare else X(s * 26), 1420)], skin if bare else bottom)
            if r["bottom"] == "shorts" and r["top"] != "dress":
                c.poly([(X(s * 4), 740), (X(s * 98), 740), (X(s * 96), 1050), (X(s * 10), 1050)], bottom)
            lo, hi = sorted((X(s * 4), X(s * 96)))
            c.ell((lo, 1400, hi, 1478), shoes, 4)
            c.line([(lo + 22, 1424), (lo + 58, 1414)], shade(shoes, 1.6) if sum(shoes) > 120 else (120, 120, 140), 4)
        if r["bottom"] == "skirt" and r["top"] != "dress":
            c.poly([(X(-100), 730), (X(100), 730), (X(160), 1130), (X(-160), 1130)], bottom)

    def body(c):
        t, dark = r["top"], shade(top, .84)
        hem = {"kurta": 1060, "coat": 1080, "dress": 1160, "sari": 1452, "suit": 840}.get(t, 785)
        flare = {"kurta": 128, "coat": 134, "dress": 176, "sari": 148}.get(t, 116)
        c.poly([(X(-122), sh - 8), (X(-60), sh - 40), (X(60), sh - 40), (X(122), sh - 8), (X(108), sh + 250), (X(flare), hem), (X(-flare), hem), (X(-108), sh + 250)], top)
        c.poly([(X(40), sh - 10), (X(112), sh + 2), (X(102), sh + 250), (X(flare - 8), hem - 6), (X(46), hem - 6)], dark, 0)
        if t in ("shirt", "uniform", "coat", "kurta"):
            c.line([(300, sh), (300, hem - 20 if t != "kurta" else sh + 210)], shade(top, .7), 3)
            for y in range(sh + 40, min(hem - 40, sh + (400 if t != "kurta" else 200)), 72):
                c.ell((294, y - 6, 306, y + 6), accent, 2)
        if t in ("shirt", "uniform"):
            c.poly([(X(-120), 768), (X(120), 768), (X(120), 794), (X(-120), 794)], (95, 55, 30), 4)
            c.poly([(X(34), sh + 62), (X(84), sh + 62), (X(84), sh + 122), (X(34), sh + 122)], shade(top, .92), 3)
        if t in ("kurta", "dress", "sari"):  # the painted flowers and the border every rickshaw panel has
            for x, y in ((-62, sh + 190), (58, sh + 290), (-40, sh + 400), (66, sh + 520), (-70, sh + 620), (30, sh + 720), (-40, sh + 860), (70, sh + 960)):
                if y < hem - 60:
                    flower(c, X(x), y, 11, accent, shade(top, .55))
            c.poly([(X(-flare * .9), hem - 36), (X(flare * .9), hem - 36), (X(flare * .88), hem), (X(-flare * .88), hem)], accent, 4)
        if t == "sari":
            for x in (-45, -15, 15, 45):
                c.line([(X(x), 900), (X(x * 1.5), 1405)], shade(top, .78), 4)
            c.poly([(X(-112), sh + 210), (X(20), sh - 36), (X(112), sh - 10), (X(122), sh + 560), (X(40), sh + 420), (X(-60), sh + 330)], top)
            c.line([(X(-112), sh + 210), (X(-60), sh + 330), (X(40), sh + 420), (X(122), sh + 560)], accent, 12)
            c.line([(X(-112), sh + 210), (X(20), sh - 36)], accent, 9)
        if t == "suit":
            c.poly([(X(-42), sh - 38), (X(42), sh - 38), (300, sh + 250)], accent, 3)
            for s in (-1, 1):
                c.poly([(X(s * 50), sh - 40), (X(s * 92), sh + 60), (300, sh + 270), (X(s * 20), sh + 110)], shade(top, 1.22), 4)
            for y in (sh + 300, sh + 365):
                c.ell((294, y - 7, 306, y + 7), (30, 26, 30), 0)
        if t == "hoodie":
            c.poly([(X(-74), sh - 42), (X(74), sh - 42), (X(54), sh + 46), (X(-54), sh + 46)], dark)
            for s in (-1, 1):
                c.line([(X(s * 18), sh + 40), (X(s * 22), sh + 150)], accent, 6)
            c.poly([(X(-70), 620), (X(70), 620), (X(88), 742), (X(-88), 742)], dark, 4)
        if t == "tshirt":
            flower(c, 300, sh + 130, 30, accent, shade(top, .55))

    def collar(c):
        if r["top"] in ("shirt", "uniform", "coat", "suit"):
            col = shade(top, 1.15) if r["top"] in ("shirt", "coat") else accent
            for s in (-1, 1):
                c.poly([(cx + s * 30, sh - 52), (cx, sh - 4), (cx + s * 30, sh + 24), (cx + s * 58, sh - 34)], col, 4)
        if r["head"] == "headscarf":
            c.poly([(cx - 96, sh - 30), (cx, sh - 62), (cx + 96, sh - 30), (cx + 84, sh + 52), (cx, sh + 86), (cx - 84, sh + 52)], accent)
            c.line([(cx - 60, sh + 6), (cx, sh + 30), (cx + 62, sh + 2)], shade(accent, .75), 4)

    def hood(c, col):
        h = [(cx - 150, cy + 190), (cx - 120, cy + 60), (cx - 116, cy - 30), (cx - 88, cy - 112), (cx, cy - 140), (cx + 88, cy - 112), (cx + 116, cy - 30), (cx + 120, cy + 60), (cx + 150, cy + 190)]
        c.poly(h + [(cx + 100, cy + 205), (cx - 100, cy + 205)], col, 0)
        c.line(h, INK, 14)
        c.line(h, accent, 8)
        c.poly([(276, cy + 85), (324, cy + 85), (328, sh + 8), (272, sh + 8)], skin)

    def back_hair(c):
        if r["head"] in ("headscarf", "sari_hood"):
            return
        h = r["hair"]
        if h in ("long", "bob"):
            low = cy + (330 if h == "long" else 142)
            c.poly([(cx - 104, cy - 60), (cx, cy - 128), (cx + 104, cy - 60), (cx + 122, cy + 80), (cx + 108, low), (cx - 108, low), (cx - 122, cy + 80)], hair)
        elif h == "ponytail":
            c.poly([(cx + 60, cy - 74), (cx + 118, cy - 34), (cx + 130, cy + 90), (cx + 108, cy + 200), (cx + 88, cy + 206), (cx + 92, cy + 80), (cx + 70, cy - 20)], hair)
        elif h == "bun":
            c.ell((cx - 48, cy - 176, cx + 48, cy - 88), hair)
            c.line([(cx - 26, cy - 156), (cx + 10, cy - 164)], shade(hair, 2.2), 4)
        elif h == "curly":
            for k in range(13):
                import math
                a = math.pi * (k / 12) * 1.25 - math.pi * .125
                x, y = cx - 96 * math.cos(a), cy - 22 - 92 * math.sin(a)
                c.ell((x - 32, y - 32, x + 32, y + 32), hair, 4)

    def front_hair(c):
        if r["head"] == "headscarf" or r["hair"] == "bald":
            return
        h = r["hair"]
        if h == "receding":
            for s in (-1, 1):
                c.poly([(cx + s * 88, cy + 5), (cx + s * 86, cy - 55), (cx + s * 50, cy - 78), (cx + s * 38, cy - 32), (cx + s * 68, cy - 5)], hair)
            c.line([(cx - 45, cy - 92), (cx, cy - 100), (cx + 45, cy - 92)], shade(hair, .9), 4)
            return
        tops = [(cx - 87, cy + 6), (cx - 90, cy - 58), (cx - 58, cy - 106), (cx, cy - 122), (cx + 62, cy - 108), (cx + 91, cy - 56), (cx + 88, cy + 6)]
        fringe = {"bob": [(cx + 70, cy - 36), (cx + 30, cy - 46), (cx - 20, cy - 44), (cx - 70, cy - 34)],
                  "curly": [(cx + 72, cy - 40), (cx + 40, cy - 66), (cx, cy - 56), (cx - 40, cy - 68), (cx - 72, cy - 38)]}.get(
                      h, [(cx + 74, cy - 44), (cx + 30, cy - 64), (cx - 36, cy - 70), (cx - 62, cy - 42), (cx - 78, cy - 8)])
        c.poly(tops + fringe, hair)
        c.line([(cx - 10, cy - 108), (cx + 38, cy - 98), (cx + 70, cy - 72)], shade(hair, 1.2) if sum(hair) > 300 else (120, 150, 200), 5)

    def headwear(c):
        h = r["head"]
        if h == "headscarf":
            c.poly([(cx - 122, cy + 110), (cx - 116, cy - 40), (cx - 78, cy - 118), (cx, cy - 138), (cx + 78, cy - 118), (cx + 116, cy - 40), (cx + 122, cy + 110), (cx + 40, cy + 158), (cx - 40, cy + 158),
                    (cx, cy + 108), (cx - 60, cy + 84), (cx - 80, cy + 10), (cx - 66, cy - 50), (cx, cy - 78), (cx + 66, cy - 50), (cx + 80, cy + 10), (cx + 60, cy + 84), (cx, cy + 108)], accent)
        elif h in ("cap", "knit_cap", "hard_hat"):
            c.poly([(cx - 96, cy - 46), (cx - 86, cy - 110), (cx, cy - 148), (cx + 86, cy - 110), (cx + 96, cy - 46)], accent)
            if h == "knit_cap":
                c.poly([(cx - 102, cy - 70), (cx + 102, cy - 70), (cx + 100, cy - 32), (cx - 100, cy - 32)], shade(accent, .8), smooth=0)
                c.ell((cx - 22, cy - 180, cx + 22, cy - 138), shade(accent, 1.15))
            else:
                c.poly([(cx - 100, cy - 56), (cx + 100, cy - 56), (cx + (118 if h == "hard_hat" else 70), cy - 34), (cx - (118 if h == "hard_hat" else 70), cy - 34)], shade(accent, .82))
        elif h == "wide_hat":
            c.ell((cx - 190, cy - 92, cx + 190, cy - 34), accent)
            c.poly([(cx - 88, cy - 66), (cx - 74, cy - 158), (cx + 74, cy - 158), (cx + 88, cy - 66)], accent)
            c.line([(cx - 86, cy - 80), (cx + 86, cy - 80)], shade(accent, .5), 12)

    def glasses(c):
        g = r["glasses"]
        if g == "none":
            return
        for s in (-1, 1):
            ex = cx + s * 37
            box = (ex - 30, cy - 16, ex + 30, cy + 34)
            if g == "round":
                c.ell(box, None, 4)
            else:
                c.d.rounded_rectangle([v * rig.S for v in box], 9 * rig.S, outline=INK, width=4 * rig.S, fill=(26, 24, 34, 255) if g == "sunglasses" else None)
        c.line([(cx - 8, cy + 6), (cx + 8, cy + 6)], INK, 4)

    def extras(c, left, right):
        e = r["extra"]
        if e in ("scarf", "shawl"):
            c.poly([(X(-98), sh - 12), (cx, sh + 34), (X(98), sh - 12), (X(88), sh + 36), (cx, sh + 86), (X(-88), sh + 36)], accent)
            c.line([(X(78), sh + 20), (X(104), sh + 290)], INK, 40 if e == "shawl" else 34)
            c.line([(X(78), sh + 20), (X(104), sh + 290)], accent, 30 if e == "shawl" else 25)
        elif e == "tie":
            c.poly([(284, sh - 20), (316, sh - 20), (310, sh + 12), (290, sh + 12)], accent, 3)
            c.poly([(291, sh + 12), (309, sh + 12), (326, sh + 290), (300, sh + 330), (274, sh + 290)], accent, 4)
        elif e == "lanyard":
            for s in (-1, 1):
                c.line([(cx + s * 32, sh - 30), (cx + s * 10, sh + 200)], accent, 7)
            c.poly([(272, sh + 196), (328, sh + 196), (328, sh + 268), (272, sh + 268)], (255, 255, 255), 4)
            c.poly([(284, sh + 208), (316, sh + 208), (316, sh + 232), (284, sh + 232)], (120, 170, 220), 2)
        elif e == "tote_bag":
            x, y = X(-128), sh + 300
            c.line([(X(-66), sh - 34), (x + 12, y + 8)], INK, 14)
            c.line([(X(-66), sh - 34), (x + 12, y + 8)], accent, 8)
            c.poly([(x - 62, y), (x + 62, y), (x + 70, y + 180), (x - 70, y + 180)], accent)
            flower(c, x, y + 92, 18, (230, 60, 80), (245, 190, 40))
        elif e == "backpack":
            for s in (-1, 1):
                c.line([(X(s * 78), sh - 26), (X(s * 86), sh + 200)], accent, 20)
        elif e == "apron":
            c.poly([(X(-62), sh + 40), (X(62), sh + 40), (X(96), sh + 250), (X(104), 960), (X(-104), 960), (X(-96), sh + 250)], accent)
            for s in (-1, 1):
                c.line([(X(s * 58), sh + 44), (X(s * 40), sh - 36)], accent, 9)
        elif e == "necklace":
            for k in range(-4, 5):
                x, y = cx + k * 12, sh + 26 - abs(k) ** 2 * 2.6
                c.ell((x - 8, y - 8, x + 8, y + 8), (240, 190, 60), 2)

    return figure


def limbs(recipe: dict) -> dict:
    """The same facts about this person that rig.LIMBS has about the five hand-made ones."""
    r, C = recipes.figure(recipe), recipes.COLOURS
    fem = r["body"] == "feminine"
    wide = {"slim": .9, "average": 1.0, "stocky": 1.2}[r["build"]] * (.94 if fem else 1)
    hem = {"kurta": 1060, "coat": 1080, "dress": 1160, "sari": None}.get(r["top"], 1130 if r["bottom"] == "skirt" else 794)
    return dict(out=(100 if fem else 110) * wide, y=360, sleeve=C[r["accent"]] if r["top"] == "sari" else C[r["top_color"]], skin=recipes.SKINS[r["skin"]],
                short=r["top"] in ("tshirt", "sari", "dress"), k=.86, hem=hem)
