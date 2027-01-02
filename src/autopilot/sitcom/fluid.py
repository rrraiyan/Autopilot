"""Fire, explosions and water, worked out here as they move: a small fluid solver for flames and smoke, and waves and falling drops
for water. The same movement is painted softly for 3D shows and in flat bands with an ink line for drawn ones, so it never looks
like a second style. No AI, no download and no Blender: a few seconds for each.
"""
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

KINDS = ("fire", "explosion", "flood")
RATE = 30  # pictures a second
SECONDS = {"fire": 2.6, "explosion": 2.6, "flood": 3.0}
LOOP = 75  # pictures in the part that goes on behind the people afterwards
GRID = 288  # cells across the longer side


class Fluid:
    """Hot gas on a grid: it is carried by its own movement, rises while it is hot, curls, and never piles up (Stam's stable fluids)."""

    def __init__(self, w: int, h: int, seed: int = 0):
        self.w, self.h, self.rng = w, h, np.random.default_rng(seed)
        self.u, self.v, self.heat, self.soot = (np.zeros((h, w), np.float32) for _ in range(4))
        self.x, self.y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        # twice as high with a mirror below, so that nothing flows through the floor
        kx, ky = np.meshgrid(2 * np.pi * np.fft.rfftfreq(w), 2 * np.pi * np.fft.fftfreq(2 * h))
        self.kx, self.ky, self.k2 = kx, ky, kx ** 2 + ky ** 2
        self.k2[0, 0] = 1

    def carried(self, a: np.ndarray) -> np.ndarray:
        return cv2.remap(a, self.x - self.u, self.y - self.v, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)

    def step(self, rise: float = .16, curl: float = .22, cool: float = .016, fade: float = .985, swell: np.ndarray | None = None, smoke: float = .03) -> None:
        """swell: where the gas grows, as burning gas does."""
        self.v -= rise * self.heat
        spin = np.gradient(self.v, axis=1) - np.gradient(self.u, axis=0)
        gy, gx = np.gradient(cv2.GaussianBlur(np.abs(spin), (0, 0), 1))
        size = np.sqrt(gx ** 2 + gy ** 2) + 1e-4
        self.u += curl * gy / size * spin
        self.v -= curl * gx / size * spin
        u2, v2 = np.fft.rfft2(np.concatenate([self.u, self.u[::-1]])), np.fft.rfft2(np.concatenate([self.v, -self.v[::-1]]))
        flow = (self.kx * u2 + self.ky * v2) / self.k2  # what would pile up is taken out
        if swell is not None:
            flow = flow + 1j * np.fft.rfft2(np.concatenate([swell, swell[::-1]])) / self.k2
        self.u = np.fft.irfft2(u2 - self.kx * flow, (2 * self.h, self.w))[:self.h].astype(np.float32) * .995
        self.v = np.fft.irfft2(v2 - self.ky * flow, (2 * self.h, self.w))[:self.h].astype(np.float32) * .995
        self.u, self.v, heat, self.soot = self.carried(self.u), self.carried(self.v), self.carried(self.heat), self.carried(self.soot) * fade
        self.heat = np.maximum(0, heat - cool - .02 * heat)
        self.soot = np.minimum(1.5, self.soot + smoke * np.clip(.6 - self.heat, 0, 1) * (self.heat > .05))


def _small(size: tuple[int, int]) -> tuple[int, int]:
    k = GRID / max(size)
    return round(size[0] * k), round(size[1] * k)


@lru_cache(maxsize=8)
def burning(w: int, h: int, n: int, warm: int, seed: int = 0, high: float = 1.0) -> list:
    """n pictures of flames along the floor, as (heat, soot) on the small grid, after `warm` pictures of catching fire."""
    f, out, k = Fluid(w, h, seed), [], h / 162
    spots = [((i + f.rng.uniform(.2, .8)) / 10, f.rng.uniform(.018, .05), f.rng.uniform(1.5, 4)) for i in range(10)]
    rows, across = max(4, h // 26), np.arange(w) / w
    for i in range(warm + n):
        on = min(1, .25 + i / 25) * high
        for half in (0, .5):
            t, bed = (i + half) / 30, np.zeros(w, np.float32)
            for at, wide, pace in spots:
                bed += np.exp(-((across - at - .012 * np.sin(t * pace * 2)) / wide) ** 2) * (.72 + .28 * np.sin(t * pace * 5 + at * 40))
            hot = np.clip(bed * 1.1 + f.rng.uniform(-.3, .1, (rows, w)), 0, 1.2).astype(np.float32)
            f.heat[-rows:] = np.maximum(f.heat[-rows:], hot * min(1, on * 1.4))
            swell = np.zeros((h, w), np.float32)
            swell[-rows:] = hot * .1 * on * k ** .5
            f.u += cv2.GaussianBlur(f.rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 3 * k) * .55 * (f.heat > .1)
            f.step(rise=.11 * on, curl=.16, cool=.0105 / k / max(.5, on), fade=.975, swell=swell, smoke=.016)
        if i >= warm:
            out.append((np.float16(f.heat), np.float16(f.soot)))
    return out


@lru_cache(maxsize=4)
def bursting(w: int, h: int, n: int, seed: int = 0) -> list:
    """An explosion in the middle: the fireball swells, curls, rises and turns to smoke."""
    f, out = Fluid(w, h, seed), []
    cx, cy, r = w * .5, h * .66, min(w, h) * .17
    d = np.hypot(f.x - cx, f.y - cy) + 1e-3
    lumps = np.zeros((h, w), np.float32)
    for wide, much in ((.3, 1), (.14, .7), (.07, .45)):  # a fireball is uneven at every size: that is where its curls come from
        one = cv2.GaussianBlur(f.rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), r * wide)
        lumps += one / one.std() * much * .33
    out_x, out_y = (f.x - cx) / d, (f.y - cy) / d
    for i in range(n):
        for half in (0, .5):
            t, swell = i + half, None
            if t < 6:  # the blast: hot gas that grows and flies apart for a fifth of a second
                core = np.clip(1.35 - d / (r * (1 + .07 * t)) + lumps * .55, 0, 1) * (1 - t / 9)
                f.heat = np.maximum(f.heat, core * np.clip(1.25 + lumps * .8, .3, 2.1))
                f.soot = np.maximum(f.soot, core * np.clip(1 + lumps * .4, .4, 1.4))
                swell = (core * np.clip(1 + lumps, 0, 3) * .5 * (1 - t / 6)).astype(np.float32)
                push = np.exp(-(d / (r * 1.5)) ** 2) * r * .13 * np.clip(1 + .5 * lumps, 0, 3) * .6 ** t
                f.u += push * out_x
                f.v += push * out_y
            f.step(rise=.05, curl=.34, cool=.0125, fade=.995, swell=swell, smoke=.05)
            f.u *= .97
            f.v *= .97
        out.append((np.float16(f.heat), np.float16(f.soot)))
    return out


HOT = np.array([(0, 0, 0), (120, 18, 8), (214, 52, 14), (250, 128, 20), (255, 205, 64), (255, 246, 196), (255, 255, 246)], np.float32)
BANDS = ((.12, (196, 44, 22)), (.34, (240, 110, 24)), (.58, (252, 184, 46)), (.84, (255, 240, 170)))  # for drawn shows
INK = (46, 24, 22)


def flames(heat: np.ndarray, soot: np.ndarray, size: tuple[int, int], drawn: bool) -> Image.Image:
    """Heat and smoke as a picture to lay over the frame."""
    h = cv2.resize(heat.astype(np.float32), size, interpolation=cv2.INTER_CUBIC)
    s = cv2.resize(soot.astype(np.float32), size, interpolation=cv2.INTER_CUBIC)
    out = np.zeros((size[1], size[0], 4), np.uint8)
    lit = np.clip(.5 - 2.2 * cv2.GaussianBlur(cv2.Sobel(s, cv2.CV_32F, 0, 1, ksize=3), (0, 0), size[1] / 150) * size[1] / -540, 0, 1)  # smoke is lighter on top
    if drawn:
        smoke = s > .22
        out[smoke] = (92, 84, 92, 205)
        out[smoke & (lit > .62)] = (128, 120, 128, 215)
        out[(s > .6) & (lit < .5)] = (66, 58, 68, 225)
        for level, colour in BANDS:
            out[h > level] = (*colour, 255)
        wide = max(2, round(min(size) / 270))
        for mask in (smoke.astype(np.uint8), (h > BANDS[0][0]).astype(np.uint8)):
            lines, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            paper = np.zeros(out.shape[:2], np.uint8)
            cv2.drawContours(paper, [c for c in lines if len(c) > 12], -1, 255, wide, cv2.LINE_AA)
            a = paper[..., None] / 255
            out = (out * (1 - a) + np.array((*INK, 255)) * a).astype(np.uint8)
        return Image.fromarray(out, "RGBA")
    fire = np.clip((h - .05) * 1.9, 0, 1)
    at = np.clip(h * 1.25, 0, 1) * (len(HOT) - 1.001)
    i = at.astype(int)
    hot = HOT[i] + (HOT[i + 1] - HOT[i]) * (at - i)[..., None]
    thick = np.clip(s * .95, 0, .86)
    alpha = 1 - (1 - fire) * (1 - thick)
    rgb = (hot * fire[..., None] + (np.array((30, 27, 31)) + np.array((95, 92, 98)) * lit[..., None] + np.array((150, 62, 14)) * np.clip(h, 0, 1)[..., None]) * (thick * (1 - fire))[..., None]) / np.maximum(alpha, 1e-3)[..., None]
    out[..., :3], out[..., 3] = np.clip(rgb, 0, 255), alpha * 255
    return Image.fromarray(out, "RGBA")


def glow(room: Image.Image, heat: np.ndarray, size: tuple[int, int], dark: float = 1.0) -> Image.Image:
    """The firelight on everything around it. dark: 0..1, how much the rest of the room sinks into shadow."""
    small = cv2.resize(np.clip(heat.astype(np.float32), 0, 1.6), (48, max(8, round(48 * size[1] / size[0]))), interpolation=cv2.INTER_AREA)
    light = cv2.resize(cv2.GaussianBlur(small, (0, 0), 7), size, interpolation=cv2.INTER_CUBIC)[..., None]
    a = np.asarray(room.convert("RGB")).astype(np.float32)
    return Image.fromarray(np.clip(a * (1 - .38 * dark + light * np.array((2.3, 1.15, .5), np.float32)) + light * np.array((70, 26, 4), np.float32), 0, 255).astype(np.uint8)).convert("RGBA")


@lru_cache(maxsize=LOOP + 2)
def low_flames(f: int, size: tuple[int, int], drawn: bool) -> Image.Image:
    """Flames that go on burning along the floor, as a strip to lay behind the people; picture f of a loop."""
    w, h = _small(size)
    high = max(h, 162)  # worked out in a higher room than the strip, or the flames would be as low as it is
    seq = burning(w, high, LOOP + 15, 50, 3, 1.3)
    heat, soot = (a[-h:].astype(np.float32) for a in seq[f])
    if f < 15:  # the end flows into the start
        k = f / 15
        heat, soot = heat * k + seq[LOOP + f][0][-h:] * (1 - k), soot * k + seq[LOOP + f][1][-h:] * (1 - k)
    foot = np.clip((np.arange(h) - h + 7) / 7, 0, 1)[:, None]  # round at the foot: they stand on a floor, not on a picture's edge
    return flames(np.maximum(0, heat - foot ** 2 * .9), soot * .5 * (1 - foot), size, drawn)


WATER = {True: ((92, 178, 214), (46, 122, 178)), False: ((96, 158, 176), (34, 92, 118))}  # drawn? -> the surface, and looking into it


def waves(x: np.ndarray, t: float, high: float) -> np.ndarray:
    """How far the water stands above its level at x (in room pixels). It repeats after a loop, and never looks it."""
    p = 2 * np.pi * t / (LOOP / RATE)
    return high * (.5 * np.sin(x / 210 - p * 2) + .32 * np.sin(x / 97 + p * 3 + 1) + .2 * np.sin(x / 51 - p * 5 + 2))


def surface(frame: Image.Image, t: float, back: float, front: float, left: float, k: float, drawn: bool) -> None:
    """The top of the water from its far edge down, in place; people are put in afterwards. back, front: heights in the frame.
    left, k: where the frame begins in the room, and its scale, so that the waves stay put when the camera moves."""
    w, h = frame.size
    if back > h + 40 * k:
        return
    xs = left + np.arange(w, dtype=np.float32) / k
    edge = back - waves(xs * 1.5, t, 7) * k
    first = min(h - 1, max(0, int(edge.min() - 12 * k)))  # only the rows that the water reaches
    y = np.arange(first, h, dtype=np.float32)[:, None]
    inside = np.clip(y - edge, 0, 1)
    down = np.clip((y - edge) / max(1, front - back), 0, 1.5)
    shine = np.sin(xs / 60 + down * 9 + 3 * np.sin(xs / 170 - 2 * np.pi * t / (LOOP / RATE))) * np.sin(xs / 23 - down * 14 + 2 * np.pi * 2 * t / (LOOP / RATE))
    top, deep = (np.array(c, np.float32) for c in WATER[drawn])
    a = np.asarray(frame.crop((0, first, w, h)).convert("RGB")).astype(np.float32)
    colour = top + (deep - top) * np.clip(down, 0, 1)[..., None] * .55
    shine = np.where(down < 1, shine, 0)
    glint = (shine > .78).astype(np.float32) if drawn else np.clip(shine - .35, 0, 1) * .8
    colour = colour + (255 - colour) * (glint * (.75 if drawn else .6))[..., None]
    k_ = (inside * np.where(down < 1, .9 if drawn else .78, .3))[..., None]  # below the front edge one looks into it: see body
    a = a * (1 - k_) + colour * k_
    if drawn:  # its edge, in ink
        line = (np.abs(y - edge) < max(1.5, 3 * k))[..., None]
        a = np.where(line, np.array(INK, np.float32), a)
    frame.paste(Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)), (0, first))


def body(frame: Image.Image, t: float, front: float, left: float, k: float, drawn: bool) -> None:
    """The water in front of everyone, in place: what stands in it is bent and tinted, with foam along the edge."""
    w, h = frame.size
    if front > h + 60 * k:
        return
    xs = left + np.arange(w, dtype=np.float32) / k
    edge = front - waves(xs, t, 15) * k
    first = min(h - 1, max(0, int(edge.min() - 12 * k)))  # only the rows that the water reaches
    y = np.arange(first, h, dtype=np.float32)[:, None]
    under = np.clip(y - edge, 0, 1)
    a = np.asarray(frame.crop((0, first, w, h)).convert("RGB"))
    p = 2 * np.pi * t / (LOOP / RATE)
    gx = np.arange(w, dtype=np.float32) + 9 * k * np.sin(y / (34 * k) + p * 2) * under
    bent = cv2.remap(a, gx.astype(np.float32), np.repeat(y - first, w, 1), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    top, deep = (np.array(c, np.float32) for c in WATER[drawn])
    down = np.clip((y - edge) / (330 * k), 0, 1)[..., None]
    out = a + ((bent * (1 - .5 - .22 * down) + (top + (deep - top) * down) * (.5 + .22 * down)) - a) * under[..., None]
    foam = np.clip(1.4 - np.abs(y - edge - 5 * k) / (7 * k), 0, 1) * (.75 + .25 * np.sin(xs / 31 + p))
    out += (np.array((246, 252, 255), np.float32) - out) * ((foam > .5) if drawn else foam * .85)[..., None]
    if drawn:
        out = np.where((np.abs(y - edge + 4 * k) < max(1.5, 3 * k))[..., None], np.array(INK, np.float32), out)
    frame.paste(Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)), (0, first))


def jet(frame: Image.Image, t: float, level: float, drawn: bool) -> None:
    """Water that bursts in from the left and splashes where it lands; drops that merge where they touch. level: height of the water."""
    w, h = frame.size
    k, rng, half = h / 1080, np.random.default_rng(5), 2
    blob = np.zeros((h // half, w // half), np.float32)
    grow = min(1.0, t / .5)

    def drop(x, y, r):
        cv2.circle(blob, (round(x / half * 8), round(y / half * 8)), max(4, round(r / half * 8)), 1.0, -1, cv2.LINE_AA, 3)
    fall, land = 2100 * k, None
    for i in range(420):
        life, wide = 1.1, rng.normal(0, 1)
        born, quick, r = rng.uniform(0, life), rng.uniform(.94, 1.06), rng.uniform(9, 26) * k
        age = (t + born) % life
        if t - age < 0:  # not yet on its way
            continue
        x, y = -20 * k + w * .62 * quick * age * grow, h * .2 + wide * 26 * k - 120 * k * age + fall * age ** 2 / 2
        if y < level + 20 * k:
            drop(x, y, r)
        else:
            land = (w * .62 * (max(0, level - h * .2) * 2 / fall) ** .5) if land is None else land
    if land:
        for i in range(150):
            life = rng.uniform(.35, .75)
            age, side, up = (t + rng.uniform(0, life)) % life, rng.normal(0, 260) * k, rng.uniform(250, 820) * k
            x, y = land + side * age * 1.6 + rng.normal(0, 30) * k, level - up * age + fall * .8 * age ** 2 / 2
            if y < level + 12 * k and t > .7:
                drop(x, y, rng.uniform(4, 13) * k)
    soft = cv2.GaussianBlur(blob, (0, 0), 5 * k / half * 2)
    soft = cv2.resize(soft, (w, h), interpolation=cv2.INTER_CUBIC)
    mask = np.clip((soft - .38) * 9, 0, 1)
    gy = cv2.Sobel(soft, cv2.CV_32F, 0, 1, ksize=3)
    gx = cv2.Sobel(soft, cv2.CV_32F, 1, 0, ksize=3)
    shine = np.clip((gy * .8 + gx * .4) * 9 * k, -1, 1)
    top, deep = (np.array(c, np.float32) for c in WATER[drawn])
    a = np.asarray(frame.convert("RGB")).astype(np.float32)
    if drawn:
        shade = np.where(shine[..., None] > .35, 250, np.where(shine[..., None] < -.3, deep, top))
        ring = np.clip(1 - np.abs(soft - .38) / .09, 0, 1)[..., None] * (mask < .9)[..., None]
        a = a * (1 - mask[..., None]) + shade * mask[..., None]
        a = a * (1 - ring) + np.array(INK, np.float32) * ring
    else:
        colour = top * 1.1 + 110 * np.clip(shine, 0, 1)[..., None] - 60 * np.clip(-shine, 0, 1)[..., None]
        m = (mask * .8)[..., None]
        a = a * (1 - m) + colour * m
    frame.paste(Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)))


def shot(kind: str, room: Image.Image, r: float, drawn: bool) -> Image.Image:
    """The picture r seconds into the shot. room: the place, already in the frame's size."""
    size, n = room.size, round(SECONDS[kind] * RATE) + 12
    w, h = _small(size)
    f = min(n - 1, max(0, round(r * RATE)))
    if kind == "flood":
        k, out = size[1] / 1080, room.convert("RGBA")
        e = min(1.0, r / (SECONDS[kind] - .4))
        rise = e * e * (3 - 2 * e)
        front, back = size[1] * (1.06 - .36 * rise), size[1] * (1.02 - .44 * rise)
        surface(out, r, back, front, 0, k, drawn)
        jet(out, r, front - 30 * k if e > .25 else size[1] * .97, drawn)
        body(out, r, front, 0, k, drawn)
        return out
    heat, soot = (burning(w, h, n, 8, 1) if kind == "fire" else bursting(w, h, n))[f]
    dark = min(1.0, r / .6) if kind == "fire" else max(0.0, 1 - max(0.0, r - .5) / 1.2)
    out = glow(room, heat, size, dark)
    out.alpha_composite(flames(heat, soot, size, drawn))
    if kind == "explosion":
        if f < 3:  # the flash
            out = Image.blend(out, Image.new("RGBA", size, (255, 250, 232, 255)), (.9, .55, .2)[f])
        shake = 26 * size[1] / 1080 * max(0.0, 1 - r / .9)
        if shake > 1:
            dx, dy, m = shake * np.sin(f * 2.3), shake * np.cos(f * 3.1), shake
            out = out.resize(size, Image.BILINEAR, box=(m + dx * .9, m + dy * .9, size[0] - m + dx * .9, size[1] - m + dy * .9))
    return out
