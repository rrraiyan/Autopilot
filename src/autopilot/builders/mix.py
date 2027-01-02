"""Paints a show's look recipe (ingredients.py) over finished pictures, so it works on every look: drawing styles on each room and person
once, and colour, lens and film on every frame of the film. No AI, no download, no graphics card."""
import math
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageFilter

WHITE, INK = 255.0, (34, 28, 40)


# ---- drawing styles: one picture at a time, so nothing flickers --------------------------------------------------------------
def painted(im: Image.Image, style: str, person: bool = False) -> Image.Image:
    """A room, or a person on a clear background, as another kind of artwork. pixel is done on the whole frame (see film)."""
    if style not in STYLES:
        return im
    rgba = np.asarray(im.convert("RGBA"))
    a = rgba[..., 3].astype(np.float32) / 255
    rgb = rgba[..., :3].astype(np.float32)
    if person:  # the clear parts get the colour of what is beside them, so that no dark rim is painted
        near = cv2.GaussianBlur(a, (0, 0), 9)[..., None]
        rgb = np.where(a[..., None] > .5, rgb, cv2.GaussianBlur(rgb * a[..., None], (0, 0), 9) / np.maximum(near, .01))
    rgb, a = STYLES[style](np.clip(rgb, 0, 255).astype(np.uint8), a if person else None)
    out = np.dstack([np.clip(rgb, 0, 255), (a if person else np.ones(rgb.shape[:2], np.float32)) * 255]).astype(np.uint8)
    return Image.fromarray(out).convert(im.mode)


@lru_cache(maxsize=4)
def _grain(h, w, scale, seed=3):
    """Even noise from -1 to 1, with spots about `scale` pixels wide."""
    small = np.random.default_rng(seed).normal(0, 1, (max(2, int(h / scale)), max(2, int(w / scale)))).astype(np.float32)
    return np.clip(cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC) / 2, -1, 1)


def _flat(rgb, times=2, width=9):
    """Small details gone, edges kept."""
    small = cv2.resize(rgb, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    for _ in range(times):
        small = cv2.bilateralFilter(small, width, 46, 9)
    return cv2.resize(small, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)


def _steps(rgb, n):
    """Only n levels of brightness, with the colour kept."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    v = hsv[..., 2].astype(np.float32) / 255 * n
    hsv[..., 2] = np.clip((np.floor(v) + .5 + .5 * np.tanh((v % 1 - .5) * 9)) / n * 255, 0, 255).astype(np.uint8)  # soft at the steps
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB).astype(np.float32)


def _lines(rgb, a, strong=1.0):
    """Where a pen would draw: 0 to 1. Lines that are drawn already are not drawn again round their edges."""
    gap = cv2.morphologyEx(rgb, cv2.MORPH_CLOSE, np.ones((13, 13), np.uint8))  # the picture without its thin dark lines
    grey = cv2.cvtColor(cv2.GaussianBlur(gap, (0, 0), 1.6), cv2.COLOR_RGB2LAB).astype(np.float32)
    edge = sum(np.hypot(cv2.Sobel(grey[..., i], cv2.CV_32F, 1, 0), cv2.Sobel(grey[..., i], cv2.CV_32F, 0, 1)) for i in range(3))
    line = np.clip((edge - 38) / 60, 0, 1) * strong
    if a is not None:
        rim = cv2.morphologyEx((a * 255).astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8)).astype(np.float32) / 255
        line = np.maximum(line * (a > .5), rim * (a > .05))
    return cv2.GaussianBlur(line, (0, 0), .8)[..., None]


def _watercolour(rgb, a):
    h, w = rgb.shape[:2]
    c = _flat(rgb, 3).astype(np.float32)
    c = c + (c - c.mean(axis=2, keepdims=True)) * .3  # paint is purer than light
    wash = 1 + .05 * _grain(h, w, 120)[..., None] + .035 * _grain(h, w, 30, 5)[..., None]  # pools of thinner and thicker paint
    c = WHITE - (WHITE - c) * .74 * wash
    c -= 70 * _lines(rgb, a, .8)  # paint gathers at the edges
    c *= 1 + .035 * _grain(h, w, 3, 7)[..., None]  # paper
    return c, a


def _oil(rgb, a):
    """Each dot takes the calmest of the four corners round it, which looks like dabs of a flat brush; then the dabs catch the light."""
    small = cv2.resize(rgb, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA).astype(np.float32)
    r = 6
    mean, grey = cv2.blur(small, (r, r)), small.mean(axis=2)
    var = cv2.blur(grey * grey, (r, r)) - cv2.blur(grey, (r, r)) ** 2
    best, out = np.full(grey.shape, np.inf, np.float32), np.zeros_like(small)
    for dy, dx in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
        move = np.float32([[1, 0, dx * r / 2], [0, 1, dy * r / 2]])
        size = (small.shape[1], small.shape[0])
        m, v = (cv2.warpAffine(x, move, size, borderMode=cv2.BORDER_REPLICATE) for x in (mean, var))
        pick = v < best
        best, out = np.where(pick, v, best), np.where(pick[..., None], m, out)
    h, w = rgb.shape[:2]
    c = cv2.resize(out, (w, h), interpolation=cv2.INTER_LINEAR)
    strokes = cv2.GaussianBlur(np.random.default_rng(1).normal(0, 1, (h, w)).astype(np.float32), (0, 0), sigmaX=9, sigmaY=1.6)
    light = cv2.Sobel(strokes, cv2.CV_32F, 0, 1, ksize=3)
    return (c - 128) * 1.1 + 128 + (light / (light.std() + 1e-6) * 7)[..., None], a


def _pencil(rgb, a):
    grey = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    line = cv2.divide(grey, 255 - cv2.GaussianBlur(255 - grey, (0, 0), 7), scale=256).astype(np.float32)
    h, w = grey.shape
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    dark = np.clip((170 - cv2.GaussianBlur(grey, (0, 0), 3).astype(np.float32)) / 170, 0, 1)
    wobble = 2.4 * _grain(h, w, 60)
    hatch = np.maximum(np.sin((x + y) * .62 + wobble), np.where(dark > .5, np.sin((x - y) * .62 + wobble), -1)).clip(0, 1)
    c = 246 - (246 - np.minimum(line, 246)) * 1.25 - 120 * dark * hatch * (.75 + .5 * _grain(h, w, 2, 9)) - 34 * dark - 110 * _lines(rgb, a, .6)[..., 0]
    return np.repeat(np.clip(c, 26, 250)[..., None], 3, axis=2) * (1, .99, .96), a


def _comic(rgb, a):
    h, w = rgb.shape[:2]
    c = _steps(_flat(rgb), 4)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    u, v, cell = (x + y) * .7071, (x - y) * .7071, 11.0
    spot = np.hypot(u % cell - cell / 2, v % cell - cell / 2)
    dark = 1 - cv2.GaussianBlur(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), (0, 0), 4).astype(np.float32) / 255
    dots = np.clip(cell * .62 * np.clip(dark - .18, 0, .8) - spot + .5, 0, 1)[..., None]
    c = c * 1.12 + 10
    c = c * (1 - .42 * dots)
    line = np.clip(_lines(rgb, a, 1.5), 0, 1)
    return c * (1 - line) + np.float32(INK) * line, a


def _cutout(rgb, a):
    h, w = rgb.shape[:2]
    c = _steps(_flat(rgb, 3, 13), 3)
    c = c * (1 + .05 * _grain(h, w, 2, 11)[..., None] + .03 * _grain(h, w, 30, 12)[..., None])
    if a is None:
        return c, a
    solid = (a > .5).astype(np.uint8)
    edge = cv2.GaussianBlur(cv2.dilate(solid, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))).astype(np.float32), (0, 0), 1)
    shade = np.zeros_like(a)
    shade[12:, 10:] = cv2.GaussianBlur(edge, (0, 0), 5)[:-12, :-10] * .38
    c = c * a[..., None] + np.float32((250, 248, 240)) * (1 - a[..., None])
    alpha = np.maximum(edge, shade)
    k = (edge / np.maximum(alpha, 1e-3)).clip(0, 1)[..., None]
    return c * k + np.float32((20, 16, 30)) * (1 - k), alpha


def _chalk(rgb, a):
    h, w = rgb.shape[:2]
    board = np.float32((38, 58, 52)) * (1 + .12 * _grain(h, w, 70)[..., None])
    rough = (.62 + .5 * _grain(h, w, 2, 13))[..., None]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    light = cv2.GaussianBlur(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), (0, 0), 3).astype(np.float32)[..., None] / 255
    rubbed = light * (.34 + .34 * (np.sin((x + y) * .5 + 2 * _grain(h, w, 50)) > .2)[..., None]) * rough
    tone = np.float32(rgb) * .5 + 128
    thin = cv2.morphologyEx(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), cv2.MORPH_BLACKHAT, np.ones((13, 13), np.uint8))
    drawn = np.clip((thin.astype(np.float32) - 50) / 60, 0, 1)[..., None]  # a mouth or a seam that is a thin dark line already
    line = np.clip(np.maximum(_lines(rgb, a, 1.4), drawn) * rough * 1.7, 0, 1)
    c = board * (1 - rubbed) + tone * rubbed
    return c * (1 - line) + np.float32((244, 242, 232)) * line, a


STYLES = {"watercolour": _watercolour, "oil": _oil, "pencil": _pencil, "comic": _comic, "cutout": _cutout, "chalk": _chalk}


def far_blur(room: Image.Image) -> Image.Image:
    """A room with its back out of focus; the floor where people stand stays sharp."""
    w, h = room.size
    a = np.asarray(room.convert("RGB"))
    small = cv2.resize(a, None, fx=.25, fy=.25, interpolation=cv2.INTER_AREA)
    soft = cv2.resize(cv2.GaussianBlur(small, (0, 0), h / 4 / 110), (w, h), interpolation=cv2.INTER_LINEAR)
    k = np.clip((.9 - np.linspace(0, 1, h, dtype=np.float32)) / .18, 0, 1)[:, None, None]
    return Image.fromarray((a * (1 - k) + soft * k).astype(np.uint8)).convert(room.mode)


# ---- colour: one table for the whole film --------------------------------------------------------------------------------------
def _colour(name: str, c):
    """c: colours from 0 to 1, in the last axis."""
    grey = c @ np.float32((.299, .587, .114))
    grey = grey[..., None]
    full = lambda x, k: grey + (x - grey) * k  # noqa: E731
    curve = lambda x, k: x + k * (x - x * x) * (2 * x - 1) * 2  # more contrast, black and white stay  # noqa: E731
    dark, light = (1 - grey) ** 2, grey ** 2
    if name == "warm":
        return full(c, 1.04) * (1.06, 1.0, .88) + (.02, .012, 0)
    if name == "cold":
        return curve(full(c, .62), .5) * (.84, .97, 1.14)
    if name == "teal_orange":
        return curve(full(c, 1.12), .4) + dark * np.float32((-.07, .035, .07)) + light * np.float32((.09, .02, -.1))
    if name == "mono":
        return curve(np.repeat(grey, 3, axis=-1), .9)
    if name == "sepia":
        return curve(grey, .2) * (1.06, .9, .68) + (.05, .03, .01)
    if name == "pastel":
        return full(c, .72) * .62 + .38
    if name == "neon_night":
        return curve(full(c, 1.45), .6) * (1.02, .78, 1.12) + dark * np.float32((.02, -.01, .1))
    if name == "faded":
        return full(c, .62) * (.8, .78, .72) + (.14, .13, .13)
    if name == "rich":
        return curve(full(c, 1.4), .45)
    if name == "horror":
        return curve(full(c, .5), .5) * (.74, .95, .68)
    return c


@lru_cache(maxsize=12)
def table(name: str):
    n = 25
    ramp = np.linspace(0, 1, n, dtype=np.float32)
    b, g, r = np.meshgrid(ramp, ramp, ramp, indexing="ij")
    out = np.clip(_colour(name, np.stack([r, g, b], axis=-1)), 0, 1)
    return ImageFilter.Color3DLUT(n, out.reshape(-1).tolist())


POOL = ThreadPoolExecutor(4)


def coloured(im: Image.Image, name: str) -> Image.Image:
    """The whole frame through the table, in four strips side by side: a third of the time."""
    w, h = im.size
    at = [h * n // 4 for n in range(5)]
    for y, part in zip(at, POOL.map(lambda n: im.crop((0, at[n], w, at[n + 1])).filter(table(name)), range(4))):
        im.paste(part, (0, y))
    return im


# ---- lens and film: every frame ------------------------------------------------------------------------------------------------
@lru_cache(maxsize=2)
def _noise(w, h):
    """Eight pictures of grain; each frame shows one of them, moved and turned."""
    rng = np.random.default_rng(8)
    return [cv2.GaussianBlur(rng.normal(0, 17, (h + 64, w + 64)).astype(np.float32), (0, 0), .8).astype(np.int16) for _ in range(4)]


@lru_cache(maxsize=4)
def _edges(w, h, deep):
    y, x = np.ogrid[-1:1:h * 1j, -1:1:w * 1j]
    return (256 * (1 - deep * np.clip((x ** 2 + y ** 2 - .35) / 1.65, 0, 1) ** 1.3)).astype(np.uint16)[..., None]


@lru_cache(maxsize=2)
def _band(w, h):
    """Where a miniature is sharp: 0 in the middle, 1 at the top and the bottom."""
    y = np.abs(np.linspace(-1, 1, h, dtype=np.float32) + .16)  # a little above the middle, where faces are
    return np.clip((y - .46) / .36, 0, 1)[:, None, None]


def beat(f: int, camera) -> int:
    """The frame whose movement is shown at f: stop motion holds each picture for two or three frames (30 a second)."""
    return math.ceil(int(f * 12 / 30) * 30 / 12) if "stop_motion" in camera else f


def sway(f: int, camera) -> tuple[float, float]:
    """How far the camera wanders at frame f, as a part of the picture's height."""
    t, x, y = f / 30, 0.0, 0.0
    if "handheld" in camera:
        x += .005 * math.sin(t * 1.7) + .003 * math.sin(t * 4.1 + 1) + .001 * math.sin(t * 9.7)
        y += .004 * math.sin(t * 2.3 + 2) + .0025 * math.sin(t * 5.3) + .001 * math.sin(t * 11.3)
    if "stop_motion" in camera:
        n = beat(f, camera)
        x, y = x + .0009 * math.sin(n * 12.9), y + .0009 * math.sin(n * 78.2)
    return x, y


def leaning(im: Image.Image, shots, way: int = 1) -> Image.Image:
    """The frame tilted, or leaning back or forward as if the camera stood low or high. way: -1 leans to the other side."""
    low, tilt = ("from_below" in shots) - ("from_above" in shots), 4.5 * way * ("tilted" in shots)
    if not low and not tilt:
        return im
    w, h = im.size
    corners = np.float32([(0, 0), (w, 0), (w, h), (0, h)])
    c, s = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
    grow = (c + abs(s) * max(w / h, h / w)) * 1.012  # no empty corner
    to = []
    for x, y in corners:
        x, y = (x - w / 2) * (1 + .11 * max(0, low if y > h / 2 else -low)), (y - h / 2)  # the near edge is wider
        to.append((w / 2 + (x * c - y * s) * grow, h / 2 + (x * s + y * c) * grow))
    return Image.fromarray(cv2.warpPerspective(np.asarray(im), cv2.getPerspectiveTransform(corners, np.float32(to)), (w, h), flags=cv2.INTER_LINEAR), im.mode)


def film(frame: Image.Image, mix: dict, f: int) -> Image.Image:
    """Colour, lens and film over frame f of the finished picture. The captions are added later and stay clean."""
    camera = mix.get("camera", ())
    if not (camera or mix.get("colour") or mix.get("style") == "pixel"):
        return frame
    im = frame.convert("RGB")
    w, h = im.size
    if mix.get("style") == "pixel":
        side = max(4, round(min(w, h) / 200))
        small = np.asarray(im.resize((w // side, h // side), Image.BOX)).astype(np.float32)
        small = np.round((small - 128) * 1.15 / 255 * 7 + 3.5 + (_bayer(h // side, w // side) - .5) * .5) / 7 * 255
        im = Image.fromarray(np.clip(small, 0, 255).astype(np.uint8)).resize((w, h), Image.NEAREST)
    a = None
    if "miniature" in camera:
        a = np.asarray(im)
        small = cv2.GaussianBlur(cv2.resize(a, (w // 4, h // 4), interpolation=cv2.INTER_AREA), (0, 0), min(w, h) / 4 / 90)
        k = _band(w, h)
        a = (a * (1 - k) + cv2.resize(small, (w, h)) * k).astype(np.uint8)
    if "glow" in camera:
        a = np.asarray(im) if a is None else a
        small = cv2.resize(a, (w // 8, h // 8), interpolation=cv2.INTER_AREA).astype(np.float32)
        bright = small * np.clip((small.max(axis=2, keepdims=True) - 165) / 70, 0, 1)
        halo = cv2.resize(cv2.GaussianBlur(bright, (0, 0), min(w, h) / 8 / 24), (w, h))
        a = cv2.add(a, (halo * .42).astype(np.uint8))
    if "tape" in camera:
        a = _tape(np.asarray(im) if a is None else a, f)
    if a is not None:
        im = Image.fromarray(a)
    if mix.get("colour"):
        im = coloured(im, mix["colour"])
    a = None
    if "old_film" in camera:
        a = _old(np.asarray(im), f)
    if "vignette" in camera:
        a = ((np.asarray(im) if a is None else a) * _edges(w, h, .62) >> 8).astype(np.uint8)
    if "grain" in camera or "old_film" in camera:
        a = np.asarray(im) if a is None else a
        big = _noise(w, h)[f % 4]
        y, x = f * 37 % 64, f * 23 % 64
        a = np.clip(a + big[y:y + h, x:x + w, None], 0, 255).astype(np.uint8)
    if "bars" in camera and w > h:
        a = np.array(im) if a is None else np.array(a)
        edge = round((h - w / 2.2) / 2)
        a[:edge] = a[h - edge:] = 0
    return Image.fromarray(a) if a is not None else im


@lru_cache(maxsize=2)
def _bayer(h, w):
    m = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], np.float32) / 16
    return np.tile(m, (h // 4 + 1, w // 4 + 1))[:h, :w, None]


def _tape(a, f):
    h, w = a.shape[:2]
    d = max(2, w // 300)
    y, cr, cb = cv2.split(cv2.cvtColor(a, cv2.COLOR_RGB2YCrCb))
    small = lambda x: cv2.resize(cv2.blur(cv2.resize(x, (w // 8, h // 2), interpolation=cv2.INTER_AREA), (3, 1)), (w, h))  # colours smear sideways  # noqa: E731
    cr, cb = np.roll(small(cr), d * 2, axis=1), np.roll(small(cb), d, axis=1)
    y = cv2.blur(y, (d + 1, 1))
    y[::3] = (y[::3].astype(np.uint16) * 225 >> 8).astype(np.uint8)
    at, rng, high = int((f * 5) % (h * 1.4)), np.random.default_rng(f // 2), h // 22
    if at < h - high:  # the rolling stripe
        y[at:at + high] = cv2.add(np.roll(y[at:at + high], int(rng.integers(6, 16)), axis=1), 26)
        y[at + high // 2] = cv2.add(y[at + high // 2], 50).reshape(-1)
    return cv2.cvtColor(cv2.merge([y, cr, cb]), cv2.COLOR_YCrCb2RGB)


def _old(a, f):
    h, w = a.shape[:2]
    rng = np.random.default_rng(f // 3)
    a = cv2.convertScaleAbs(a, alpha=1 + .07 * math.sin(f * 1.9) + .05 * rng.normal())
    for _ in range(int(rng.integers(0, 3))):  # scratches from top to bottom
        x = int(rng.integers(0, w))
        cv2.line(a, (x, 0), (x + int(rng.integers(-6, 7)), h), (212, 206, 196), 1, cv2.LINE_AA)
    for _ in range(int(rng.integers(2, 9))):  # dust
        at, r = (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(1, max(3, h // 220)))
        cv2.ellipse(a, at, (r * 2, r), float(rng.integers(0, 180)), 0, 360, (20, 18, 16) if rng.random() < .6 else (226, 220, 210), -1, cv2.LINE_AA)
    return a
