"""Weather, smoke and light over a finished picture: rain, snow, fog, dust, embers and smoke as loops, and the hour of the day as
a change of colour. Works on every quality level, because it only touches the finished picture. No AI and no download."""
import math
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

LOOP = 60  # frames in a loop: two seconds
DRAWN = ("rain", "snow", "fog", "dust", "embers", "smoke", "leaves", "petals", "fireflies", "sparkles")
SLOW = {"leaves": 4, "petals": 4, "fireflies": 3, "sparkles": 2}  # how many times longer these take to come round again
GRADES = {  # multiply red, green, blue; then how much of the brightest light is kept
    "dawn": ((1.08, .9, .86), .92), "dusk": ((1.1, .78, .62), .86), "night": ((.38, .48, .82), .62), "power_cut": ((.22, .28, .5), .42),
    "flashback": ((1.05, .92, .7), 1.0), "dream": ((1.02, 1.0, 1.1), 1.06),
}


def graded(im: Image.Image, name: str) -> Image.Image:
    """The picture at another hour, or as a memory or a dream."""
    if name not in GRADES:
        return im
    (r, g, b), top = GRADES[name]
    a = np.asarray(im.convert("RGB")).astype(np.float32) / 255
    if name in ("flashback", "dream"):
        grey = a.mean(axis=2, keepdims=True)
        a = a * (.45 if name == "flashback" else .75) + grey * (.55 if name == "flashback" else .25)
    if name == "dream":
        soft = np.asarray(im.convert("RGB").filter(ImageFilter.GaussianBlur(im.height / 60))).astype(np.float32) / 255
        a = 1 - (1 - a) * (1 - soft * .45)
    a = a * (r, g, b) * top
    h, w = a.shape[:2]
    if name in ("night", "power_cut", "flashback"):  # darker towards the edges
        y, x = np.ogrid[-1:1:h * 1j, -1:1:w * 1j]
        a *= (1 - .38 * np.clip(x ** 2 * .7 + y ** 2 * .5, 0, 1))[..., None]
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


def _specks(seed, n, w, h):
    rng = np.random.default_rng(seed)
    return rng.uniform(0, w, n), rng.uniform(0, h, n), rng.uniform(.4, 1, n), rng.uniform(0, 2 * math.pi, n)


@lru_cache(maxsize=4)
def _cloud(w, h, seed=1):
    """Soft fog that repeats sideways, as a strip twice as wide."""
    rng, out = np.random.default_rng(seed), np.zeros((h // 8, w // 8), np.float32)
    for cells, gain in ((3, 1), (6, .5), (12, .3)):
        g = rng.random((cells + 1, cells * 2 + 1)).astype(np.float32)
        g[:, -1] = g[:, 0]
        out += gain * np.asarray(Image.fromarray(g).resize((w // 8, h // 8), Image.BICUBIC))
    out = (out - out.min()) / (np.ptp(out) or 1)
    strip = np.concatenate([out, out], axis=1)
    return Image.fromarray((strip * 255).astype(np.uint8)).resize((w * 2, h), Image.BILINEAR)


@lru_cache(maxsize=LOOP + 4)
def layer(name: str, f: int, size: tuple[int, int]) -> Image.Image:
    """The air at frame f of its loop, as a picture to lay over the frame."""
    w, h = size
    p = f / LOOP / SLOW.get(name, 1)
    if name in ("fog", "smoke"):
        cloud = _cloud(w, h)
        other = cloud.transpose(Image.FLIP_LEFT_RIGHT)
        q = (p + .5) % 1  # two drifting layers; each starts again while the other one covers for it
        part = lambda im, at: np.asarray(im.crop((int(at * w / 2), 0, int(at * w / 2) + w, h))).astype(np.float32)  # noqa: E731
        a = part(cloud, p) * math.sin(math.pi * p) ** 2 + part(other, q) * math.sin(math.pi * q) ** 2
        fall = np.linspace(.35, 1, h)[:, None] if name == "fog" else np.linspace(1, .55, h)[:, None]
        out = Image.new("RGBA", size, (214, 222, 236, 0) if name == "fog" else (120, 118, 122, 0))
        out.putalpha(Image.fromarray((a * fall * (.52 if name == "fog" else .6)).astype(np.uint8)))
        return out
    k = 1 if name in ("rain", "snow", "leaves", "petals", "sparkles") else 2
    im = Image.new("RGBA", (w // k, h // k), (0, 0, 0, 0))
    d, W, H = ImageDraw.Draw(im), w // k, h // k
    u = H / 1080
    if name == "rain":
        x, y, z, _ = _specks(2, 420, W * 1.2, H)
        for a, b, c in zip(x, y, z):
            turns = 5 if c > .7 else 4  # whole falls in a loop, so that it repeats without a jump
            yy = (b + p * turns * H) % H
            n = 34 * u * c + 14 * u
            d.line((a - yy * .14, yy, a - (yy + n) * .14, yy + n), fill=(208, 222, 244, int(70 + 80 * c)), width=max(1, round(2.2 * u * c)))
    elif name == "snow":
        x, y, z, s = _specks(3, 240, W, H)
        for a, b, c, q in zip(x, y, z, s):
            yy, r = (b + p * H) % H, (2 + 4 * c) * u
            xx = (a + 26 * u * math.sin(2 * math.pi * p + q)) % W
            d.ellipse((xx - r, yy - r, xx + r, yy + r), fill=(250, 252, 255, int(120 + 120 * c)))
    elif name == "dust":
        x, y, z, s = _specks(4, 90, W, H)
        for a, b, c, q in zip(x, y, z, s):
            r = (1 + 2.2 * c) * u
            xx, yy = a + 30 * u * math.sin(2 * math.pi * p + q), b + 20 * u * math.cos(2 * math.pi * p + q * 2)
            d.ellipse((xx - r, yy - r, xx + r, yy + r), fill=(255, 240, 205, int(60 + 110 * c * (.6 + .4 * math.sin(2 * math.pi * p + q)))))
    elif name == "embers":
        x, y, z, s = _specks(5, 80, W, H)
        for a, b, c, q in zip(x, y, z, s):
            yy, r = (b - p * H) % H, (1.6 + 2.8 * c) * u
            xx = a + 24 * u * math.sin(4 * math.pi * p + q)
            d.ellipse((xx - r, yy - r, xx + r, yy + r), fill=(255, int(120 + 90 * c), 50, int(255 * min(1, yy / H * 1.6))))
    elif name in ("leaves", "petals"):
        x, y, z, s = _specks(6, 46 if name == "leaves" else 90, W * 1.2, H)
        for i, (a, b, c, q) in enumerate(zip(x, y, z, s)):
            yy, r = (b + p * H) % H, (9 + 14 * c if name == "leaves" else 5 + 7 * c) * u
            xx = (a + 60 * u * math.sin(2 * math.pi * p + q)) % (W * 1.1)
            turn, lean = 2 * math.pi * p * (1 if i % 2 else -1) + q, .25 + .75 * abs(math.sin(2 * math.pi * p + q))
            dx, dy = math.cos(turn), math.sin(turn)
            pts = [(xx + dx * r * m - dy * r * n * lean, yy + dy * r * m + dx * r * n * lean) for m, n in ((1.3, 0), (.5, .55), (-.5, .5), (-1.2, 0), (-.5, -.5), (.5, -.55))]
            d.polygon(pts, fill=((204, 104, 34, 235), (176, 66, 30, 235), (214, 160, 46, 235))[i % 3] if name == "leaves" else ((250, 190, 206, 225), (255, 220, 228, 225))[i % 2])
    elif name == "fireflies":
        x, y, z, s = _specks(7, 40, W, H)
        for a, b, c, q in zip(x, y, z, s):
            on = max(0.0, math.sin(2 * math.pi * p * (1 if c < .7 else 2) + q)) ** 2
            xx, yy = a + 60 * u * math.sin(2 * math.pi * p + q), H * .25 + b * .72 + 34 * u * math.sin(4 * math.pi * p + q)
            for r, m in ((26, 22), (14, 52), (5, 255)):
                r *= u * (.6 + .6 * c)
                d.ellipse((xx - r, yy - r, xx + r, yy + r), fill=(246, 255, 140, int(m * on)))
    elif name == "sparkles":
        x, y, z, s = _specks(8, 70, W, H)
        for a, b, c, q in zip(x, y, z, s):
            on = max(0.0, math.sin(2 * math.pi * p * (1 + int(c * 3)) + q)) ** 4
            r = (5 + 13 * c) * u * on
            if r > .8:
                d.polygon([(a, b - r), (a + r * .16, b - r * .16), (a + r, b), (a + r * .16, b + r * .16), (a, b + r), (a - r * .16, b + r * .16), (a - r, b), (a - r * .16, b - r * .16)], fill=(255, 252, 226, int(245 * on)))
    return im if k == 1 else im.resize(size, Image.BILINEAR)


def over(frame: Image.Image, name: str, f: int) -> Image.Image:
    """Lays the air over an RGBA frame, in place."""
    if name in DRAWN:
        frame.alpha_composite(layer(name, f % (LOOP * SLOW.get(name, 1)), frame.size))
    return frame
