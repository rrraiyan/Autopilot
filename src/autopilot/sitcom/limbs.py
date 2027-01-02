"""Movement for people drawn in 2D: a walk, arms that reach anywhere, things in the hand, and a hug.

The drawings in rig.py and builders/figure2d.py know five arm poses. Any other arm is drawn here on top of a figure without that
arm, as two bones that reach for a point, with the same ink and brush. A walk bends the finished picture: each leg swings from
the hem of the clothes and the body sways, as paper cut-outs do; someone in a sari sways only.
"""
import math

from PIL import Image

from autopilot.sitcom import rig

PAD = 280  # room beside a figure for an arm that reaches out
UPPER, LOWER = 205, 200  # the arm's two bones, at k = 1
SWING = 78  # how far a foot swings, in the picture's own pixels
HANDED = ("hold", "give", "take", "none")


class Wide(rig.Canvas):
    """A figure's canvas with PAD more on both sides, in the figure's own coordinates."""

    def __init__(self):
        self.im = Image.new("RGBA", ((rig.W + 2 * PAD) * rig.S, rig.H * rig.S), (0, 0, 0, 0))
        self.d = rig.ImageDraw.Draw(self.im)

    def _p(self, pts):
        return [((x + PAD) * rig.S, y * rig.S) for x, y in pts]

    def ell(self, b, fill, lw=5):
        super().ell((b[0] + PAD, b[1], b[2] + PAD, b[3]), fill, lw)

    def done(self):
        return rig.painted(self.im.resize((rig.W + 2 * PAD, rig.H), Image.LANCZOS))


def box(c, x0, y0, x1, y1, fill, lw=4):
    c.poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], fill, lw)


def thing(c: Wide, what: str, x: float, y: float) -> None:
    """Something in a hand at (x, y), a little larger than life so that it reads."""
    white, grey = (250, 248, 240), (160, 165, 175)
    if what == "cup":
        c.ell((x + 20, y - 52, x + 56, y - 14), None, 7)
        c.poly([(x - 34, y - 66), (x + 34, y - 66), (x + 26, y + 6), (x - 26, y + 6)], white)
        c.ell((x - 34, y - 76, x + 34, y - 56), (120, 66, 30), 4)
        rig.flower(c, x - 2, y - 32, 9, (230, 60, 80), (240, 190, 40))
    elif what == "glass":
        c.poly([(x - 28, y - 86), (x + 28, y - 86), (x + 22, y + 10), (x - 22, y + 10)], (190, 225, 245))
        c.poly([(x - 25, y - 56), (x + 25, y - 56), (x + 20, y + 5), (x - 20, y + 5)], (245, 150, 50), 0)
    elif what == "plate":
        c.ell((x - 86, y - 40, x + 86, y - 2), white)
        for dx, col in ((-34, (240, 200, 110)), (4, (200, 80, 50)), (38, (90, 150, 60))):
            c.ell((x + dx - 26, y - 56, x + dx + 26, y - 20), col, 4)
    elif what == "phone":
        box(c, x - 26, y - 82, x + 26, y + 18, (36, 36, 52))
        box(c, x - 19, y - 72, x + 19, y + 6, (120, 200, 250), 0)
    elif what == "letter":
        box(c, x - 46, y - 112, x + 46, y + 16, white)
        for k in range(5):
            c.line([(x - 32, y - 92 + k * 18), (x + (32 if k < 4 else 4), y - 92 + k * 18)], grey, 4)
    elif what == "money":
        for dx, dy, col in ((-8, 6, (60, 130, 100)), (4, -4, (90, 170, 130))):
            box(c, x - 62 + dx, y - 48 + dy, x + 62 + dx, y + 10 + dy, col)
        c.ell((x - 14, y - 38, x + 22, y - 4), (235, 220, 160), 3)
    elif what == "book":
        box(c, x - 50, y - 108, x + 50, y + 16, (150, 30, 50))
        box(c, x - 34, y - 88, x + 34, y - 58, (240, 195, 70), 3)
        c.line([(x - 38, y - 106), (x - 38, y + 14)], (95, 16, 34), 5)
    elif what == "file":
        c.poly([(x - 62, y - 118), (x - 20, y - 118), (x - 8, y - 104), (x + 62, y - 104), (x + 62, y + 14), (x - 62, y + 14)], (225, 180, 105))
        box(c, x - 40, y - 78, x + 40, y - 46, white, 3)
    elif what == "keys":
        c.ell((x - 18, y + 6, x + 18, y + 42), None, 6)
        for dx in (-12, 10):
            c.line([(x + dx, y + 38), (x + dx * 1.8, y + 86)], rig.INK, 15)
            c.line([(x + dx, y + 38), (x + dx * 1.8, y + 86)], (240, 195, 70), 8)
    elif what == "gift":
        box(c, x - 58, y - 92, x + 58, y + 10, (225, 60, 85))
        box(c, x - 10, y - 92, x + 10, y + 10, (245, 200, 60), 3)
        box(c, x - 58, y - 52, x + 58, y - 34, (245, 200, 60), 3)
        for s in (-1, 1):
            c.ell((x + min(0, s * 40), y - 122, x + max(0, s * 40), y - 90), (245, 200, 60), 4)
    elif what == "lunchbox":
        c.line([(x - 34, y - 118), (x - 34, y - 138), (x + 34, y - 138), (x + 34, y - 118)], rig.INK, 7)
        for k in range(3):
            box(c, x - 44, y - 34 - k * 42, x + 44, y + 8 - k * 42, (205, 210, 218) if k % 2 else (185, 192, 204))
            c.line([(x - 30, y - 24 - k * 42), (x - 30, y - 6 - k * 42)], white, 5)
    elif what == "bag":
        c.line([(x - 34, y + 52), (x - 22, y - 2), (x + 22, y - 2), (x + 34, y + 52)], rig.INK, 9)
        c.poly([(x - 74, y + 46), (x + 74, y + 46), (x + 84, y + 200), (x - 84, y + 200)], (20, 140, 130))
        rig.flower(c, x, y + 122, 20, (240, 190, 50), (220, 50, 80))
    elif what == "flowers":
        c.poly([(x - 40, y - 62), (x + 40, y - 62), (x + 8, y + 30), (x - 8, y + 30)], (150, 210, 160))
        for dx, dy, col in ((-30, -80, (240, 90, 130)), (30, -80, (245, 190, 50)), (0, -102, (220, 40, 60)), (0, -66, (250, 250, 240))):
            rig.flower(c, x + dx, y + dy, 17, col, (240, 200, 60) if col[1] < 180 else (200, 60, 60))


def reach(c: Wide, spec: dict, side: int, hand: tuple[float, float], what: str = "", bend: int = 1) -> None:
    """An arm from the shoulder on `side` (-1 left, 1 right of the picture) to `hand`, and what it holds. bend: which way the elbow goes."""
    k, skin = spec.get("k", 1), spec["skin"]
    sx, sy = 300 + side * spec["out"], spec["y"]
    a, b = UPPER * k, LOWER * k
    dx, dy = hand[0] - sx, hand[1] - sy
    far = math.hypot(dx, dy) or 1
    d = min(max(far, abs(a - b) + 4), a + b - 4)
    dx, dy = dx / far * d, dy / far * d
    hx, hy = sx + dx, sy + dy
    along = (a * a - b * b + d * d) / (2 * d)
    off = math.sqrt(max(0, a * a - along * along)) * bend * side
    elbow = (sx + dx / d * along - dy / d * -off, sy + dy / d * along - dx / d * off)
    if elbow[1] < sy + dy / d * along:  # elbows hang down
        elbow = (sx + dx / d * along + dy / d * -off, sy + dy / d * along + dx / d * off)
    if spec.get("short"):
        cut = (sx + (elbow[0] - sx) * .45, sy + (elbow[1] - sy) * .45)
        c.limb([(sx, sy), cut], spec["sleeve"], 62)
        c.limb([cut, elbow, (hx, hy)], skin, 46)
    else:
        c.limb([(sx, sy), elbow, (hx, hy)], spec["sleeve"], 60)
    if what:
        thing(c, what, hx, hy)
    c.ell((hx - 25, hy - 23, hx + 25, hy + 25), skin)
    if what:  # fingers closed round it
        for v in (-8, 4, 15):
            c.line([(hx - 15, hy + v), (hx + 13, hy + v)], tuple(round(q * .72) for q in skin), 3)


def hand_at(spec: dict, side: int, pose: str, out: int = 0) -> tuple[float, float]:
    """Where the hand goes. out: 0 to 4, how far it has reached towards the other person."""
    k, sx, sy = spec.get("k", 1), 300 + side * spec["out"], spec["y"]
    near = (sx - side * 12 * k, sy + 190 * k)  # in front of the chest's side
    far = (sx + side * 325 * k, sy + 120 * k)
    return tuple(a + (b - a) * out / 4 for a, b in zip(near, far)) if pose in ("give", "take") else near


class Puppet:
    """A 2D person who can move: the same call as the drawing inside, and also poses "hold:cup", "give3:cup" and "take3", and
    step, the picture of a walk. spec: see rig.LIMBS; None for a painted figure, which can walk but not use its arms."""

    def __init__(self, draw, spec: dict | None):
        self.draw, self.spec = draw, spec

    def __call__(self, expr="neutral", talk=0.0, left="down", right="down", blink=False, step=None) -> Image.Image:
        from autopilot.builders.recipes import HANGS
        from autopilot.sitcom.acts import STEPS
        own, arms = [], []
        for side, pose in ((-1, left), (1, right)):
            word, _, what = pose.partition(":")
            out = int(word[-1]) if word[-1].isdigit() else 0
            word = word.rstrip("0123456789")
            special = word in HANDED
            own.append("down" if special and (self.spec is None or what in HANGS and word == "hold") else "none" if special else pose)
            if special and self.spec and word != "none":
                arms.append((side, word, out, what))
        im = self.draw(expr, talk, *own, blink=blink)
        if arms:
            c = Wide()
            for side, word, out, what in arms:
                if what in HANGS and word == "hold":
                    k = self.spec.get("k", 1)
                    thing(c, what, 300 + side * (self.spec["out"] + 22 * k), self.spec["y"] + 396 * k)
                else:
                    reach(c, self.spec, side, hand_at(self.spec, side, word, out), what)
            im = over(im, c.done())
        return im if step is None else stride(im, step / STEPS, self.spec.get("hem") if self.spec else None)


def over(im: Image.Image, top: Image.Image) -> Image.Image:
    out = Image.new("RGBA", top.size, (0, 0, 0, 0))
    out.alpha_composite(im, ((top.width - im.width) // 2, 0))
    out.alpha_composite(top)
    return out


def stride(im: Image.Image, at: float, hem: int | None) -> Image.Image:
    """One picture of a walk, `at` 0..1 through two steps. hem: below this the legs show and swing; None: the whole body only sways."""
    swing = math.sin(2 * math.pi * at)
    w, h, pad = im.width, im.height, 90
    out = Image.new("RGBA", (w + 2 * pad, h), (0, 0, 0, 0))
    if hem:
        mid, cut = w // 2, hem - 4
        for side in ((0, 1) if swing > 0 else (1, 0)):  # the foot in front is drawn last
            s = swing if side else -swing
            lift = 20 * max(0, math.cos(2 * math.pi * at) * (1 if side else -1))
            leg = Image.new("RGBA", (w + 2 * pad, h - cut), (0, 0, 0, 0))
            box_ = (mid, cut, w, h) if side else (0, cut, mid, h)
            leg.paste(im.crop(box_), (pad + box_[0], 0))
            lean = s * SWING / (h - cut)
            leg = leg.transform(leg.size, Image.AFFINE, (1, -lean, 0, 0, 1 + lift / (h - cut), 0), Image.BICUBIC)
            out.alpha_composite(leg, (0, cut))
        out.alpha_composite(im.crop((0, 0, w, hem)), (pad, 0))
    else:
        out.alpha_composite(im, (pad, 0))
    tilt = 2.2 * math.cos(2 * math.pi * at) if not hem else 1.4 * math.cos(2 * math.pi * at)
    return out.rotate(tilt, Image.BICUBIC, center=(out.width / 2, h * .96))


def hug(pair: list[tuple[Puppet, int]], faces: list[str], close: float = 1.0) -> Image.Image:
    """Two people in each other's arms, the first on the left, in room pixels with the feet on the bottom line. pair: (who, height).
    close: 0..1, how far the arms are round each other."""
    w, h = 1600, max(tall for _, tall in pair) + 30
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    scale = [tall / rig.H for _, tall in pair]
    apart = sum(p.spec["out"] * s for (p, _), s in zip(pair, scale)) * 1.12
    xs = [w / 2 - apart / 2, w / 2 + apart / 2]

    def put(im, n):
        im = im.resize((round(im.width * scale[n]), pair[n][1]), Image.LANCZOS)
        side = -1 if n == 0 else 1
        full = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        full.alpha_composite(im, (round(xs[n] - im.width / 2), h - im.height))
        out.alpha_composite(full.rotate(side * 1.6, Image.BICUBIC, center=(xs[n], h)))  # heads together
    shorter = 0 if pair[0][1] <= pair[1][1] else 1
    for n in (1 - shorter, shorter):  # the shorter one in front
        put(pair[n][0].draw(faces[n], 0.0, "none", "none", blink=True), n)
    for n in (shorter, 1 - shorter):  # then the outer arms, each round the other's back
        p, other = pair[n][0], pair[1 - n][0]
        side = -1 if n == 0 else 1
        c = Wide()
        sx = 300 + side * p.spec["out"]
        target = (300 - side * (apart / scale[n] + other.spec["out"] * .15), p.spec["y"] + (150 if n == shorter else 90))
        reach(c, p.spec, side, tuple(a + (b - a) * close for a, b in zip((sx, p.spec["y"] + 300), target)))
        put(c.done(), n)
    return out
