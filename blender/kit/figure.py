"""A person in 3D from a recipe (src/autopilot/builders/recipes.py). Runs inside Blender only.

There is no skeleton: the body is built straight into the asked pose, which takes well under a second, so every pose and
every frame of a moving shot is simply built again. 1.7 m tall for an average adult, feet on z = 0, facing -Y.
"""
from __future__ import annotations

import math

import bpy
import numpy as np

from kit import geo
from kit.geo import ball, loft, mat, obj, tube

HEAD = np.array([0, -.01, 1.475])  # the head's centre
R = np.array([.15, .148, .175])


def head_point(u, v, out=0.0):
    """A point on the face: u across (-1 to 1), v up (-1 to 1)."""
    z = v
    w = jaw(z)
    x = u * w * math.sqrt(max(0, 1 - z * z))
    y = -math.sqrt(max(0, 1 - z * z - (x / max(w, .01)) ** 2)) * (1 - .06 * max(0, z))
    n = np.array([x, y, z])
    return HEAD + n * R * (1 + out / .15)


def jaw(z):
    """How wide the head is at height z: cheeks below the middle, a softer chin."""
    return 1 - .2 * max(0, -z - .25) ** 1.3 - .05 * max(0, z) ** 2


def shell(name, material, keep, grow, sub=1, n=56):
    """A cap over the head (hair, a hood): keep(u, z) says how far it covers; grow(theta, z) is its thickness in metres."""
    rows, cols = 30, n
    verts, faces, idx = [], [], {}
    for j in range(rows + 1):
        z = math.cos(math.pi * .86 * j / rows)
        for i in range(cols):
            a = 2 * math.pi * i / cols  # 0 is the face, pi the back of the head
            if keep(a, z):
                s = math.sqrt(max(0, 1 - z * z))
                p = np.array([math.sin(a) * s * jaw(z), -math.cos(a) * s, z])
                idx[j, i] = len(verts)
                verts.append(HEAD + p * (R + grow(a, z)))
    for j in range(rows):
        for i in range(cols):
            q = [idx.get((j, i)), idx.get((j, (i + 1) % cols)), idx.get((j + 1, (i + 1) % cols)), idx.get((j + 1, i))]
            if None not in q:
                faces.append(tuple(q))
    o = obj(name, verts, faces, material)
    s = o.modifiers.new("t", "SOLIDIFY")
    s.thickness, s.offset = .022, -1
    s = o.modifiers.new("s", "SUBSURF")
    s.levels = s.render_levels = sub
    return o


def front(a):
    """1 at the face, -1 at the back."""
    return math.cos(a)


ARMS = {  # elbow and wrist from the shoulder, for the arm on the +x side; then how the hand is held
    "down": ((.05, .0, -.25), (.075, -.05, -.47), "rest"),
    "hip": ((.2, .05, -.2), (.035, -.06, -.37), "fist"),
    "up": ((.13, -.08, -.17), (.13, -.17, .09), "point"),
    "stop": ((.1, -.05, -.23), (.05, -.3, -.07), "palm"),
    "shrug": ((.1, -.02, -.22), (.27, -.16, -.1), "open"),
    "hold": ((.06, -.03, -.24), (.0, -.25, -.13), "fist"),
    "give": ((.03, -.2, -.12), (-.01, -.44, -.04), "fist"),
    "take": ((.03, -.19, -.14), (-.01, -.42, -.07), "rest"),
    "hug": ((.1, -.17, -.07), (-.03, -.33, -.03), "fist"),
    "hug_low": ((.11, -.14, -.17), (-.01, -.31, -.17), "fist"),
}
FORE, BACK = ((.03, -.09, -.24), (.02, -.27, -.39)), ((.05, .13, -.21), (.06, .15, -.45))  # the arm's swing in a walk


def arm_of(pose: str, swing=None):
    """Elbow, wrist, how the hand is held and what is in it. pose: a word of ARMS, with ":cup" for a thing in the hand."""
    from autopilot.builders.recipes import HANGS
    word, _, item = pose.partition(":")
    if item in HANGS and word == "hold":
        word = "down"
    e, w, hand = ARMS[word]
    if word == "down" and swing is not None:
        e, w = (tuple(b + (f - b) * (swing + 1) / 2 for f, b in zip(*pair)) for pair in zip(FORE, BACK))
    return e, w, "fist" if item else hand, item


class Look:
    def __init__(self, recipe):
        from autopilot.builders import recipes as rc
        self.r = r = rc.figure(recipe)
        self.skin = mat(rc.SKINS[r["skin"]], rough=.48, sss=.12 if r["skin"] not in ("brown", "dark") else .04)
        self.hair = mat(rc.HAIR_COLOURS["grey" if r["age"] == "old" and r["hair_color"] != "white" else r["hair_color"]], rough=.42)
        self.top = mat(r["top_color"], "cloth")
        self.accent = mat(r["accent"], "cloth")
        self.bottom = mat(r["bottom_color"], "cloth")
        self.shoes = mat(r["shoes"], "shiny")
        self.dark = mat((38, 16, 20), rough=.5)


def build(recipe: dict, face="neutral", left="down", right="down", talk=0.0, blink=False, walk=None, only_head=False):
    """Everything for one pose. talk 0..1 opens the mouth; walk: 0..1 through two steps of a walk."""
    k = Look(recipe)
    r = k.r
    slim = {"slim": .88, "average": 1.0, "stocky": 1.2}[r["build"]]
    fem, child = r["body"] == "feminine", r["age"] in ("child",)
    wide = slim * (.9 if fem else 1.06 if r["body"] == "masculine" else .97)
    if not only_head:
        body(k, r, slim, wide, fem, left, right, walk)
    head(k, r, face, talk, blink, fem, child)
    return {"child": .74, "teen": .93, "old": .97}.get(r["age"], 1.0) * {"short": .94, "average": 1, "tall": 1.06}[r["height"]]


# ---------------------------------------------------------------- body


def body(k, r, slim, wide, fem, left, right, walk):
    top, robe = r["top"], r["top"] in ("sari", "dress")
    shoulder = .165 * wide
    turn = None if walk is None else 2 * math.pi * walk
    steps = (0, 0) if walk is None else (math.sin(turn), -math.sin(turn))  # how far forward each foot is
    lifts = (0, 0) if walk is None else (max(0, math.cos(turn)), max(0, -math.cos(turn)))  # the foot that swings forward is off the floor
    # legs
    if r["top"] != "sari":
        bare = r["bottom"] in ("shorts", "skirt") or top == "dress"
        loose = {"pyjama": 1.25, "jeans": .95}.get(r["bottom"], 1.05)
        under = .74 if top in ("kurta", "coat", "dress") or r["bottom"] == "skirt" else 1  # thighs that stay inside what hangs over them
        for s, step, lift in zip((1, -1), steps, lifts):
            hip, foot = (s * .078 * wide, .01, .74), (s * .09 * wide, .02 - .2 * step + .05 * lift, .07 + .05 * max(0, -step) + .07 * lift)
            knee = (s * .088 * wide, -.02 - .12 * step - .07 * lift, .4 + .02 * lift)
            tube("leg", [hip, knee, foot], [.083 * slim * loose * under, .064 * slim * loose * (1 if under == 1 else .9), (.056 if not bare else .045) * slim * loose], k.skin if bare else k.bottom)
            if r["bottom"] == "shorts" and top != "dress":
                tube("short", [hip, (s * .086 * wide, -.01, .46)], [.095 * slim, .092 * slim], k.bottom)
            x, y = foot[0], foot[1]
            loft("shoe", [(foot[2] - .07, .05, .1, y - .045), (foot[2] - .045, .053, .105, y - .045), (foot[2] - .01, .047, .085, y - .025), (foot[2] + .03, .042, .05, y + .01)],
                 k.shoes, 20, power=2.1)
            bpy.context.scene.collection.objects[-1].location.x = x
    else:
        for s, step in zip((1, -1), steps):
            ball("toe", (s * .07, -.1 - .07 * step, .025), (.085, .16, .06), k.skin)
    if r["bottom"] == "skirt" and not robe:
        loft("skirt", [(.4, .2 * wide, .17 * slim, 0), (.6, .17 * wide, .145 * slim, 0), (.82, .135 * wide, .11 * slim, 0)], k.bottom, fold=.05, folds=11)
    # torso and what it wears
    waist, hips = (.118 if fem else .14) * wide, (.15 if fem else .145) * wide
    if r["build"] == "stocky":
        waist *= 1.12
    hem = {"kurta": .44, "coat": .46, "dress": .3, "sari": .035, "shirt": .7, "tshirt": .71, "hoodie": .69, "suit": .64, "uniform": .69}[top]
    flare = {"kurta": 1.16, "coat": 1.2, "dress": 1.65, "sari": 1.12}.get(top, 1.0)
    bust = .012 if fem else 0
    rings = [(hem, hips * flare * 1.02, .105 * slim * flare, 0)]
    if hem < .6:
        rings += [(hem + .012, hips * flare * 1.03, .107 * slim * flare, 0), ((hem + .74) / 2, hips * (1 + flare) / 2 * 1.02, .108 * slim * (1 + flare) / 2, 0)]
    rings += [(.76, hips * 1.03, .108 * slim, 0), (.9, waist * 1.04, .096 * slim, -.002), (1.04, .14 * wide, .103 * slim + bust, -.006 - bust),
              (1.14, .158 * wide, .096 * slim, -.002), (1.2, .125 * wide, .078 * slim, .004), (1.235, .07, .062, .006)]
    torso = loft("torso", rings, k.top, 44, fold=.035 if flare > 1 else 0, folds=13)
    tube("neck", [(0, .01, 1.19), (0, 0, 1.33)], [.056, .052], k.skin)
    # arms
    bare = top in ("tshirt", "sari", "dress")
    for s, pose, other in ((1, left, steps[1]), (-1, right, steps[0])):  # an arm swings with the other side's leg
        e, w, hand, item = arm_of(pose, None if walk is None else other)
        sh = np.array([s * (shoulder - .012), .005, 1.15])
        el, wr = sh + np.array(e) * (s, 1, 1), sh + np.array(w) * (s, 1, 1)
        fat = .9 if fem else 1.0
        cuff = {"kurta": 1.25, "coat": 1.25, "hoodie": 1.25, "suit": 1.12}.get(top, 1.0)
        if bare:
            cut = sh + (el - sh) * .55
            tube("arm", [sh, el, wr], [.045 * slim * fat, .037 * slim * fat, .029 * fat], k.skin)
            tube("sleeve", [sh - np.array([s * .03, 0, -.006]), sh + (el - sh) * .2, cut], [.055 * slim, .06 * slim * fat, .056 * slim * fat], k.accent if top == "sari" else k.top)
        else:
            tube("sleeve", [sh - np.array([s * .03, 0, -.006]), sh + (el - sh) * .2, el, wr - (wr - el) * .06],
                 [.055 * slim, .058 * slim * fat, .048 * slim * fat * cuff, .042 * fat * cuff], k.top)
            if top in ("suit", "shirt", "uniform"):
                tube("cuff", [wr - (wr - el) * .1, wr - (wr - el) * .02], [.041 * fat * cuff, .041 * fat * cuff], k.accent, k=2)
        hands(k, el, wr, hand, s)
        if item:
            from autopilot.builders.recipes import HAND
            geo.thing(item, HAND, at=tuple(wr + (wr - el) / np.linalg.norm(wr - el) * .05))
    wear(k, r, slim, wide, top)
    extras(k, r, slim, wide, torso)


def hands(k, el, wr, kind, s):
    d = (wr - el) / np.linalg.norm(wr - el)
    palm = wr + d * .05
    if kind in ("rest", "fist", "point"):
        ball("palm", palm, (.072, .06, .085) if kind == "rest" else (.078, .072, .078), k.skin)
        if kind == "rest":
            for i, dy in enumerate((-.022, -.007, .008, .022)):
                tube("finger", [palm + d * .015 + (0, dy, 0), palm + d * .058 + (-s * .008, dy * 1.05, 0), palm + d * .078 + (-s * .018, dy, 0)], [.0125, .0115, .009], k.skin, 8, 3)
            tube("thumb", [palm + (0, -.024, .012), palm + d * .03 + (-s * .01, -.045, 0)], [.014, .0105], k.skin, 8, 3)
        elif kind == "point":
            tube("finger", [palm + (0, -.01, .02), palm + (0, -.016, .088)], [.0145, .0115], k.skin, 10, 3)
            tube("thumb", [palm + (-s * .03, -.03, -.01), palm + (s * .012, -.046, .008)], [.013, .012], k.skin, 8, 3)
        return
    # an open hand, palm to the viewer, fingers up (stop) or out (shrug)
    up, out = (np.array([0, -.1, 1.0]), np.array([1.0, 0, 0])) if kind == "palm" else (np.array([s * .7, -.35, .6]), np.array([s * .55, .1, -.75]))
    up = up / np.linalg.norm(up)
    base = wr + up * .035
    ball("palm", base, (.084, .038, .09), k.skin, (0, 0 if kind == "palm" else s * 48, 0))
    for f, long in zip((-1.5, -.5, .5, 1.5), (.052, .062, .06, .046)):
        a = base + out * f * .0195 + up * .035
        tube("finger", [a, a + up * long + out * f * .006], [.0125, .0098], k.skin, 8, 3)
    a = base - out * (.032 if kind == "palm" else .034) * (s if kind == "palm" else 1)
    tube("thumb", [a, a - out * .03 * (s if kind == "palm" else 1) + up * .03], [.0135, .0105], k.skin, 8, 3)


def wear(k, r, slim, wide, top):
    """Collars, buttons, lapels, borders."""
    f = lambda z: -.103 * slim - .002 if z > 1 else -.1 * slim  # the chest's front  # noqa: E731
    if top in ("shirt", "uniform", "suit", "coat"):
        m = k.accent if top in ("suit", "coat", "uniform") else k.top
        tube("band", [(.058, -.045, 1.205), (.068, .01, 1.225), (.05, .055, 1.235), (0, .07, 1.24), (-.05, .055, 1.235), (-.068, .01, 1.225), (-.058, -.045, 1.205)], [.018] * 7, m, 10, 4)
        for s in (1, -1):  # the collar's points
            tube("point", [(s * .064, -.03, 1.222), (s * .046, -.072 * slim - .006, 1.195), (s * .043, -.096 * slim - .006, 1.14)], [.017, .024, .004], m, 10, 5, flat=.45)
    if top in ("shirt", "uniform", "coat", "kurta"):
        low = .74 if top != "kurta" else .98
        for i, z in enumerate(np.linspace(low, 1.12, 5 if top != "kurta" else 3)):
            ball("button", (0, f(z) - .004 - (.006 if 1 < z < 1.09 else 0), z), (.014, .008, .014), k.accent, seg=12)
    if top == "suit":
        loft("front", [(.9, .004, .01, f(1) - .002), (1.0, .026, .012, f(1) - .004), (1.1, .046, .014, f(1) + .004), (1.17, .05, .02, -.07 * slim)], k.accent, 24)
        for s in (1, -1):
            tube("lapel", [(s * .07, -.066 * slim - .01, 1.19), (s * .078, -.098 * slim - .006, 1.1), (s * .045, f(1) - .012, .99), (s * .008, f(1) - .012, .88)], [.02, .034, .026, .006], k.top, 12, 5, flat=.3)
        for z in (.86, .8):
            ball("button", (.012, f(.8) - .012, z), (.018, .01, .018), mat("black", "shiny"), seg=12)
    if top == "hoodie":
        tube("hood", [(-.09, -.045, 1.2), (-.1, .05, 1.235), (0, .085, 1.25), (.1, .05, 1.235), (.09, -.045, 1.2)], [.028, .045, .05, .045, .028], k.top)
        for s in (1, -1):
            tube("cord", [(s * .025, -.088 * slim, 1.17), (s * .03, f(1) - .012, 1.05)], [.005, .005], k.accent, 8, 3)
        loft("pocket", [(.74, .085, .02, -.1 * slim), (.84, .07, .02, -.095 * slim)], k.top, 20)
    if top == "tshirt":
        loft("print", [(1.0, .03, .01, f(1.02) - .008), (1.035, .05, .01, f(1.02) - .008), (1.07, .03, .01, f(1.02) - .005)], k.accent, 16)
    if top in ("kurta", "dress"):
        hem, fl = (.44, 1.16) if top == "kurta" else (.3, 1.65)
        hips = .15 * wide
        loft("hem", [(hem - .004, hips * fl * 1.03, .107 * slim * fl, 0), (hem + .03, hips * fl * 1.03, .1085 * slim * fl, 0)], k.accent, 44, fold=.035, folds=13)
    if top == "sari":
        hips = .15 * wide
        loft("hem", [(.03, hips * 1.16, .121 * slim, 0), (.085, hips * 1.155, .122 * slim, 0)], k.accent, 44, fold=.035, folds=13)
        # the end of the sari: from the right hip, across the chest and over the left shoulder
        p = [(-.15 * wide, -.05, .8), (-.07 * wide, -.118 * slim, .95), (.05 * wide, -.125 * slim, 1.08), (.13 * wide, -.055, 1.2), (.13 * wide, .07, 1.16), (.12 * wide, .12, .8), (.12 * wide, .125, .5)]
        ribbon("drape", p, .085, k.top, k.accent)
        for i in range(5):
            x = -.05 + i * .024
            tube("pleat", [(x, -.114 * slim, .78), (x * 1.25, -.13 * slim, .4), (x * 1.5, -.138 * slim, .06)], [.008, .013, .015], k.top, 8, 4)


def ribbon(name, pts, half, cloth, edge):
    """A flat band of cloth lying along pts, with a border on both sides."""
    path = smooth_path_xyz(pts)
    verts, faces = [], []
    for i, p in enumerate(path):
        d = path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]
        d = d / np.linalg.norm(d)
        out = np.array([p[0] * .6, p[1], 0]) + (0, 0, .03)
        out = out / np.linalg.norm(out)
        side = np.cross(d, out)
        side = side / np.linalg.norm(side)
        for t in (-1, -.5, 0, .5, 1):
            verts.append(p + side * half * t - out * .018 * t * t)
    for i in range(len(path) - 1):
        faces += [(i * 5 + j, i * 5 + j + 1, i * 5 + j + 6, i * 5 + j + 5) for j in range(4)]
    o = obj(name, verts, faces, cloth, 0)
    s = o.modifiers.new("t", "SOLIDIFY")
    s.thickness = .008
    s = o.modifiers.new("s", "SUBSURF")
    s.levels = s.render_levels = 1
    for t in (0, 4):
        tube(name + "_edge", [verts[i * 5 + t] for i in range(0, len(path), 3)], [.0085] * len(range(0, len(path), 3)), edge, 8, 3)


def smooth_path_xyz(pts):
    return [np.array(p[:3]) for p in geo.smooth_path(pts, 6)]


def extras(k, r, slim, wide, torso):
    e = r["extra"]
    chest = -.108 * slim
    if e == "scarf":
        tube("scarf", [(-.075, -.03, 1.2), (-.05, .065, 1.225), (.05, .065, 1.225), (.075, -.03, 1.2), (0, -.085, 1.18), (-.075, -.03, 1.2)], [.033] * 6, k.accent, 12)
        tube("scarf", [(.045, -.085, 1.18), (.06, chest - .012, 1.05), (.065, chest - .012, .87)], [.03, .036, .038], k.accent, 12, flat=.4)
    elif e == "shawl":
        for s in (1, -1):
            ribbon("shawl", [(s * .16 * wide, .06, 1.17), (s * .155 * wide, -.045, 1.19), (s * .1 * wide, chest - .012, 1.02), (s * .095 * wide, chest - .012, .72)], .055, k.accent, k.accent)
        tube("shawl", [(-.15 * wide, .05, 1.18), (0, .1, 1.2), (.15 * wide, .05, 1.18)], [.045, .05, .045], k.accent, 12)
    elif e == "tie":
        ball("knot", (0, -.085 * slim - .012, 1.15), (.036, .025, .034), k.accent)
        loft("tie", [(.84, .006, .005, chest - .008), (.88, .03, .006, chest - .01), (1.02, .022, .006, chest - .014), (1.14, .012, .006, -.09 * slim - .01)], k.accent, 16)
    elif e == "lanyard":
        for s in (1, -1):
            tube("strap", [(s * .062, -.03, 1.215), (s * .045, chest - .003, 1.08), (s * .008, chest - .012, .94)], [.0055] * 3, k.accent, 8)
        geo.part({"shape": "box", "at": (0, chest - .014, .895), "size": (.07, .008, .095), "colour": "white", "finish": "shiny", "turn": (0, 0, 0)})
        geo.part({"shape": "box", "at": (0, chest - .02, .905), "size": (.034, .004, .036), "colour": "sky", "finish": "plain", "turn": (0, 0, 0)})
    elif e in ("tote_bag", "backpack"):
        side = -1
        if e == "tote_bag":
            tube("strap", [(side * .1, -.05, 1.19), (side * .17 * wide, chest * .9, 1.0), (side * .215 * wide, -.05, .74)], [.011] * 3, k.accent, 8, flat=.5)
            loft("bag", [(.47, .085, .04, .0), (.6, .095, .045, 0), (.74, .085, .035, 0)], k.accent, 28, power=5)
            bpy.context.scene.collection.objects[-1].location.x = side * .235 * wide
        else:
            loft("pack", [(.82, .11, .06, .15), (.95, .125, .075, .155), (1.16, .1, .055, .14)], k.accent, 28, power=3.5)
            for s in (1, -1):
                tube("strap", [(s * .1 * wide, .08, 1.17), (s * .115 * wide, -.04, 1.19), (s * .11 * wide, chest * .95, 1.05), (s * .125 * wide, -.05, .88)], [.014] * 4, k.accent, 8, flat=.5)
    elif e == "apron":
        loft("apron", [(.5, .125 * wide, .03, chest * .95), (.8, .13 * wide, .03, chest * .93), (.9, .11 * wide, .03, chest * .9), (1.07, .07, .025, chest * .97)], k.accent, 28, power=4)
        for s in (1, -1):
            tube("strap", [(s * .06, chest * 1.03, 1.06), (s * .055, -.045, 1.22)], [.007, .007], k.accent, 8, 3)
    elif e == "necklace":
        pts = [(.07 * math.sin(a), -.03 - .065 * max(0, math.cos(a)) * slim, 1.2 - .05 * max(0, math.cos(a))) for a in np.linspace(-1.5, 1.5, 9)]
        gold = mat("gold", "metal")
        for p in geo.smooth_path(pts, 2):
            ball("bead", p[:3], (.016,) * 3, gold, seg=12)


# ---------------------------------------------------------------- head


def head(k, r, face, talk, blink, fem, child):
    from autopilot.builders import recipes as rc
    f = rc.face_of(face)
    before = set(bpy.context.scene.collection.objects)
    # skull, jaw, ears and nose grow together into one soft piece
    rows, n = 24, 44
    verts, faces = [HEAD + (0, 0, R[2])], []
    for j in range(1, rows):
        z = math.cos(math.pi * j / rows)
        for i in range(n):
            a = 2 * math.pi * i / n
            s = math.sin(math.pi * j / rows)
            x, y = math.sin(a) * s * jaw(z), -math.cos(a) * s
            cheek = .035 * math.exp(-((z + .28) / .25) ** 2) * max(0, math.cos(a - .75) ** 8 + math.cos(a + .75) ** 8)
            verts.append(HEAD + np.array([x, y * (1 - .06 * max(0, z)), z]) * R * (1 + cheek))
    verts.append(HEAD - (0, 0, R[2]))
    for i in range(n):
        faces += [(0, 1 + i, 1 + (i + 1) % n), (len(verts) - 1, 1 + (rows - 2) * n + (i + 1) % n, 1 + (rows - 2) * n + i)]
        faces += [(1 + j * n + i, 1 + (j + 1) * n + i, 1 + (j + 1) * n + (i + 1) % n, 1 + j * n + (i + 1) % n) for j in range(rows - 2)]
    skull = obj("skull", verts, faces, k.skin)
    bits = [skull]
    nose = head_point(0, -.16)
    big = .85 if fem or child else 1.1
    bits.append(ball("nose", nose + (0, -.008, 0), (.042 * big, .05, .038 * big), k.skin))
    bits.append(ball("bridge", nose + (0, .006, .03), (.026 * big, .03, .07), k.skin))
    for s in (1, -1):
        bits.append(ball("ear", HEAD + (s * .149, .012, -.022), (.03, .055, .075), k.skin, (0, s * 10, s * -18)))
    for o in bits:
        o.select_set(True)
    bpy.context.view_layer.objects.active = skull
    for o in set(bpy.context.selected_objects) - set(bits):
        o.select_set(False)
    bpy.ops.object.join()
    m = skull.modifiers.new("one", "REMESH")
    m.mode, m.voxel_size, m.use_smooth_shade = "VOXEL", .0062, True
    m = skull.modifiers.new("soft", "CORRECTIVE_SMOOTH")
    m.factor, m.iterations, m.use_only_smooth = .5, 9, True
    eyes(k, r, f, blink, fem, child)
    mouth(k, r, f, talk, fem)
    if f.get("blush"):
        for s in (1, -1):
            pink = tuple(int(a * .6 + b * .4) for a, b in zip(rc.SKINS[r["skin"]], (235, 70, 90)))
            p = head_point(s * .58, -.3)
            ball("blush", p + (0, .012, 0), (.06, .03, .035), mat(pink, rough=.6))
    hair(k, r, fem)
    headwear(k, r)
    glasses(k, r)
    if child:  # a child's head is large for the body
        for o in set(bpy.context.scene.collection.objects) - before:
            o.location = [(v - c) * 1.13 + c for v, c in zip(o.location, (0, 0, 1.3))]
            o.scale = [v * 1.13 for v in o.scale]


def eyes(k, r, f, blink, fem, child):
    open_ = .04 if blink else f["open"]
    rad = .0385 * (1.1 if child else 1.0)
    white, pupil = mat((250, 247, 242), rough=.12), mat((12, 10, 12), rough=.05)
    iris = mat({"brown": (96, 54, 30), "blue": (60, 120, 180), "green": (62, 124, 82), "grey": (110, 124, 136)}[r["eyes"]], rough=.15)
    for s in (1, -1):
        c = head_point(s * .385, .07) + (0, .0215, 0)
        ball("eye", c, (rad * 2,) * 3, white)
        g = np.array([f["gaze"] * .011, 0, -.002 - .003 * (f["open"] < .7)])
        look = np.array([g[0], -math.sqrt(rad ** 2 - g[0] ** 2 - g[2] ** 2), g[2]])
        small = .86 if f["open"] > 1.2 else 1.0
        turn = (0, 0, math.degrees(math.atan2(look[0], -look[1])))
        if not blink:
            ball("iris", c + look * .93, (.041 * small, .013, .043 * small), iris, turn)
            ball("pupil", c + look * .985, (.0215 * small, .01, .0235 * small), pupil, turn)
            ball("shine", c + look * 1.1 + (-.008, -.001, .0095), (.009, .004, .009), mat((255, 255, 255), "glow"), seg=12)
        lids(k, c, rad, open_, s, f, fem)
        # brow: a tapered stroke that carries most of the feeling
        bz = .36 + .13 * f["lift"]
        ins, mid, outs = head_point(s * .2, bz - .01 + .1 * f["brow"], .006), head_point(s * .43, bz + .07, .008), head_point(s * .68, bz - .03 - .05 * f["brow"], .004)
        if f.get("skew") and s > 0:
            ins, mid, outs = (p + (0, 0, .014) for p in (ins, mid, outs))
        thick = .0068 if fem else .0098
        tube("brow", [ins, mid, outs], [thick, thick * 1.05, thick * .45], k.hair, 10, 6, flat=.7)


def lids(k, c, rad, open_, s, f, fem):
    """Skin over the eyeball, cut by a plane that drops as the eye closes."""
    for upper in (True, False):
        n, m, R_ = 22, 10, rad * 1.07
        edge = math.radians(-62 * (open_ / 1.0) + 2) if upper else math.radians(40 * min(1, open_) + 6 - 16 * max(0, f["smile"]) * (open_ > .1))
        if open_ < .1:  # shut: the lids meet
            edge = math.radians(14 if upper else 10)
        far = math.radians(-112) if upper else math.radians(88)
        verts = []
        for j in range(m + 1):
            e = edge + (far - edge) * j / m  # turn about the x axis; 0 looks at the viewer, minus is up
            for i in range(n + 1):
                a = math.radians(-88 + 176 * i / n)
                verts.append(c + R_ * np.array([math.sin(a), -math.cos(a) * math.cos(e), -math.cos(a) * math.sin(e)]))
        faces = [(j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i) for j in range(m) for i in range(n)]
        o = obj("lid", verts, faces, k.skin)
        t = o.modifiers.new("t", "SOLIDIFY")
        t.thickness, t.offset = .003, 1
        if upper:
            line = [verts[i] + (0, -.003, 0) for i in range(1, n, 3)]
            if fem:
                out = line[-1] if s > 0 else line[0]
                flick = out + (s * .009, .004, .008)
                line = line + [flick] if s > 0 else [flick] + line
            tube("lash", line, [.0016, *([.0042 if fem else .0026] * (len(line) - 2)), .0016], k.dark, 8, 3)


def mouth(k, r, f, talk, fem):
    lips = mat((176, 62, 70) if fem else tuple(int(v * .68) for v in _skin(r)), rough=.4)
    y = -.52
    open_ = max(f["round"] * .75, talk)
    w = (.33 + .07 * max(0, f["smile"])) * (1 - .42 * f["round"])
    if open_ > .12:
        h, sm = .04 + (.17 if f["round"] > .3 else .1) * open_, f["smile"]
        pts = []
        for i in range(28):
            a = 2 * math.pi * i / 28
            u, v = math.cos(a) * w * (1 - .1 * open_), math.sin(a) * h
            v += sm * .09 * (math.cos(a) ** 2) - (.35 * h if v > 0 else 0) * max(0, sm)
            pts.append((u, y - .03 + v))
        ring = [head_point(u, v, .0015) for u, v in pts]
        mid = np.mean(ring, axis=0) + (0, .002, 0)
        obj("inside", [mid, *ring], [(0, 1 + i, 1 + (i + 1) % 28) for i in range(28)], k.dark)
        tube("lip", ring + [ring[0]], [.006 if fem else .0042] * 29, lips, 8, 2)
        teeth = [head_point(u * .82, max(min(v, 9), y - .03 + h * (.34 - .3 * max(0, sm))), .003) for u, v in pts[1:14]]
        top = [head_point(u * .88, v - .006, .003) for u, v in pts[1:14]]
        obj("teeth", [*top, *teeth], [(i, i + 1, 14 + i, 13 + i) for i in range(12)], mat((250, 248, 240), rough=.25))
        t = head_point(0, y - .03 - h * .62, 0)
        ball("tongue", t + (0, .006, 0), (.045 * (w / .3), .014, .02 + .02 * open_), mat((214, 92, 98), rough=.4))
    else:
        curve = []
        for u in np.linspace(-1, 1, 9):
            v = y + f["smile"] * .11 * (u * u - .45)
            if f.get("skew"):
                v += .035 * u
            curve.append(head_point(u * w, v, .0015))
        t = .0052 if fem else .0036
        tube("lip", curve, [t * .5, t, t, t * 1.1, t * 1.15, t * 1.1, t, t, t * .5], lips, 8, 3)
        if fem:
            tube("lower", [p + (0, .001, -.008) for p in curve[2:7]], [.002, .0055, .0068, .0055, .002], lips, 8, 3)
    if r["beard"] != "none":
        for s in (1, -1):
            tube("moustache", [head_point(0, -.335, .005), head_point(s * .17, -.35, .009), head_point(s * .36, -.45, .004)], [.0085, .0125, .004], k.hair, 10, 6, flat=.7)
    if r["beard"] == "full":
        for a in np.linspace(-1.5, 1.5, 15):  # from ear to ear, fuller at the chin
            u, chin = math.sin(a), math.cos(a) ** 2
            for v, fat in ((-.3 - .42 * chin, .058), (-.52 - .36 * chin, .066)):
                z = v
                w = math.sqrt(max(0, 1 - z * z))
                p = HEAD + np.array([u * w * jaw(z), -math.cos(a) * w, z]) * R
                if not (abs(u) < .42 and v > -.7):
                    ball("beard", p, (fat, fat * .8, fat * 1.25), k.hair, seg=16)
        tube("goatee", [head_point(-.2, -.8, .004), head_point(0, -.86, .012), head_point(.2, -.8, .004)], [.022, .03, .022], k.hair, 12, 5)
        for s in (1, -1):
            tube("side", [head_point(s * .4, -.44, .004), head_point(s * .42, -.6, .005), head_point(s * .28, -.76, .006)], [.014, .02, .022], k.hair, 12, 5)


def _skin(r):
    from autopilot.builders import recipes as rc
    return rc.SKINS[r["skin"]]


def hair(k, r, fem):
    h = r["hair"]
    covered = r["head"] in ("headscarf", "sari_hood")
    if h == "bald" or r["head"] == "headscarf":
        return
    def line(a):  # the hairline, lower to the back; hair that is cut or tied up leaves the ears and the neck free
        f = front(a)
        if f > .55:
            return .48
        side = .48 - .95 * (.55 - max(f, -.1)) ** .8
        return side if f > -.1 else -.62 if h in ("bob", "long") else side - .26 * min(1, (-.1 - f) / .5)

    if h == "receding":
        for a in np.linspace(1.08, 2 * math.pi - 1.08, 26):
            back = 1 - max(0, front(a))
            for z in np.linspace(-.42 if front(a) < 0 else -.02, .18 + .34 * back, 6):
                w = math.sqrt(1 - z * z)
                ball("tuft", HEAD + np.array([math.sin(a) * w, -math.cos(a) * w, z]) * (R - .004), (.05, .05, .058), k.hair, seg=12)
        for x in (-.05, -.015, .02):
            tube("strand", [HEAD + (x - .05, -.06, .165), HEAD + (x, 0, .182), HEAD + (x + .04, .07, .165)], [.003, .005, .003], k.hair, 8, 4)
        return
    puff = {"curly": .045, "bob": .028, "long": .026}.get(h, .022)
    wave = (lambda a, z: puff + .016 * math.sin(a * 9 + z * 7) * math.sin(z * 11 + 1)) if h == "curly" else (lambda a, z: puff + .01 * max(0, z) + .003 * math.sin(a * 17))
    shell("hair", k.hair, lambda a, z: z > line(a), wave)
    if covered:
        return
    if h == "curly":
        rnd = np.random.default_rng(4)
        for _ in range(85):
            a, z = rnd.uniform(0, 2 * math.pi), rnd.uniform(-.35, .98)
            if z > line(a) - .02:
                s = math.sqrt(1 - z * z)
                ball("curl", HEAD + np.array([math.sin(a) * s, -math.cos(a) * s, z]) * (R + .038), (rnd.uniform(.05, .075),) * 3, k.hair, seg=14)
        return
    # a fringe swept to one side, in a few soft locks
    part, hat = .28 if h != "short" else -.05, r["head"] != "none"
    locks = [(-.95, .05), (-.75, .28), (-.5, .42), (-.22, .5), (.05, .55)] if h != "short" else [(-.85, .2), (-.55, .4), (-.2, .46), (.2, .48), (.6, .36)]
    for i, (u, v) in enumerate([] if hat else locks):  # a hat covers them
        root = head_point(part, .9, .03)
        end = head_point(u, v, .016 + .002 * i)
        tube("lock", [root, (root + end) / 2 + (0, -.012, .02), end], [.03, .036, .01], k.hair, 12, 6, flat=.6)
    for u, v in () if hat else ((.45, .55), (.8, .3)) if h != "short" else ((.88, .18),):
        root, end = head_point(part, .9, .03), head_point(u, v, .014)
        tube("lock", [root, (root + end) / 2 + (0, -.01, .02), end], [.03, .034, .01], k.hair, 12, 6, flat=.6)
    if h in ("long", "bob"):
        low = .98 if h == "long" else 1.27
        for s in (1, -1):
            for dx, dy, w in ((0, -.045, .036), (.012, .0, .045), (.004, .05, .05)):
                x = s * (.148 + dx)
                tube("side", [(x * .93, dy, 1.58), (x * 1.06, dy, 1.42), (x * (1.0 if h == "long" else 1.02), dy + .005, (low + 1.42) / 2), (x * (.86 if h == "long" else .9), dy - (.03 if h == "long" else .01), low + abs(dy) * .4)],
                     [w * .7, w, w, w * .35], k.hair, 12, 6)
        loft("back", [(low, .09, .03, .095), (low + .08, .125, .05, .09), (1.42, .14, .07, .08), (1.58, .1, .05, .06)], k.hair, 28)
    elif h == "ponytail":
        ball("band", HEAD + (0, .165, .06), (.05, .04, .05), k.accent)
        tube("tail", [HEAD + (0, .16, .06), HEAD + (.05, .235, .05), HEAD + (.1, .21, -.12), HEAD + (.115, .17, -.28)], [.03, .045, .048, .012], k.hair)
    elif h == "bun":
        ball("bun", HEAD + (0, .075, .215), (.125, .12, .11), k.hair)
        ball("band", HEAD + (0, .06, .175), (.095, .09, .045), k.accent, (-20, 0, 0))


def headwear(k, r):
    h = r["head"]
    if h == "none":
        return
    c = k.accent
    if h == "cap":
        shell("cap", c, lambda a, z: z > .42, lambda a, z: .034)
        ball("peak", HEAD + (0, -.17, .088), (.2, .19, .016), c, (8, 0, 0))
        ball("knob", HEAD + (0, 0, .212), (.022, .022, .014), c)
    elif h == "knit_cap":
        shell("cap", c, lambda a, z: z > .34, lambda a, z: .036 + .012 * max(0, z) + .0025 * math.sin(a * 26))
        pts = [HEAD + np.array([math.sin(a), -math.cos(a), 0]) * (R * .955 + .036) + (0, 0, .07) for a in np.linspace(0, 2 * math.pi, 25)]
        tube("rim", pts, [.022] * 25, c, 10, 2)
        ball("pom", HEAD + (0, 0, .24), (.07,) * 3, c)
    elif h in ("headscarf", "sari_hood"):
        cloth = c if h == "headscarf" else k.top
        full = h == "headscarf"
        edge = (lambda a, z: (front(a) < .5 or z > .62 or (full and z < -.78))) if full else (lambda a, z: front(a) < .3 or z > .74)
        shell("veil", cloth, edge, lambda a, z: .03 if full else .046 + .012 * max(0, z))
        if full:
            loft("wrap", [(1.14, .15, .115, -.008), (1.2, .125, .105, -.008), (1.28, .1, .09, 0), (1.33, .1, .095, .012)], cloth, 32, fold=.05, folds=7)
        else:
            for s in (1, -1):
                tube("fall", [HEAD + (s * .165, -.02, .02), HEAD + (s * .17, .01, -.13), (s * .15, .01, 1.19), (s * .17, .0, 1.05)], [.035, .038, .036, .03], cloth, 12, flat=.55)
            loft("fallback", [(1.05, .15, .035, .1), (1.3, .15, .06, .1), (1.5, .14, .07, .09)], cloth, 28)
            rim = [HEAD + np.array([math.sin(a) * .195, -.07 * 1 - .035 * math.cos(a) ** 2, .02 + math.cos(a) * .2]) for a in np.linspace(-1.9, 1.9, 15)]
            tube("rim", rim, [.0085] * 15, k.accent, 8, 3)
    elif h == "hard_hat":
        m = mat(r["accent"], "shiny")
        shell("hat", m, lambda a, z: z > .4, lambda a, z: .045)
        ball("rim", HEAD + (0, -.03, .085), (.43, .46, .018), m)
        tube("ridge", [HEAD + (0, -.17, .1), HEAD + (0, 0, .228), HEAD + (0, .17, .1)], [.014] * 3, m, 10)
    else:
        ball("brim", HEAD + (0, 0, .095), (.66, .64, .03), c)
        loft("crown", [(HEAD[2] + .09, .162, .165, 0), (HEAD[2] + .2, .145, .15, 0), (HEAD[2] + .235, .1, .1, 0)], c, 32)


def glasses(k, r):
    g = r["glasses"]
    if g == "none":
        return
    frame = mat((24, 22, 26), rough=.25)
    for s in (1, -1):
        c = head_point(s * .385, .05) + (0, -.022, 0)
        w, h = (.046, .044) if g == "round" else (.049, .034)
        p = 2 if g == "round" else 5
        pts = []
        for a in np.linspace(0, 2 * math.pi, 25):
            m = (abs(math.cos(a)) ** p + abs(math.sin(a)) ** p) ** (-1 / p)
            pts.append(c + (math.cos(a) * m * w, abs(math.cos(a)) * .002, math.sin(a) * m * h))
        tube("frame", pts, [.0038] * 25, frame, 8, 2)
        if g == "sunglasses":
            obj("lens", [c, *pts[:-1]], [(0, 1 + i, 1 + (i + 1) % 24) for i in range(24)], mat((22, 20, 30), "glass"))
        tube("arm", [c + (s * w, 0, .008), HEAD + (s * .158, 0, .01)], [.0035, .0035], frame, 8, 2)
    tube("bridge", [head_point(-.1, .07) + (-.0, -.026, 0), head_point(0, .1) + (0, -.016, 0), head_point(.1, .07) + (0, -.026, 0)], [.0035] * 3, frame, 8, 3)
