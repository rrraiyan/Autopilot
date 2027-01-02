"""The few sounds of an episode, made here from tones and noise so there is nothing to download or license: the door when
people come and go, the phone's ding, and the script's own "sting", "boing" or "crickets" after a joke. Scenes can also have a
bed of sound under the voices (BEDS), and the art department adds the rest of ONCE where the story has a reason for one."""
import numpy as np

from autopilot.sitcom import acts, music

LEVEL = 0.22  # of full scale: clear, but under the voices
ONCE = {"door": 0.45, "ding": 0.7, "sting": 0.9, "boing": 0.6, "crickets": 1.4, "knock": 0.8, "glass": 0.9, "thud": 0.6, "thunder": 2.6, "horn": 0.7,
        "heartbeat": 1.8, "steps": 1.6, "whoosh": 0.7, "bell": 1.6, "gasp": 0.8, "paper": 0.6, "news": 1.5,
        "fire": 2.6, "explosion": 2.6, "flood": 3.0}
OWN = ("door", "ding", "paper", "news", "fire", "explosion", "flood")  # these come by themselves with what is on screen
BEDS = ("rain", "wind", "city", "night", "crowd", "sea", "hum")
BED_LEVEL = 0.05


def _soft(x: np.ndarray, n: int) -> np.ndarray:
    return np.convolve(x, np.ones(n) / n, "same")


def make(name: str, rate: int) -> np.ndarray:
    """One sound as samples from -1 to 1."""
    length = ONCE[name]
    t = np.arange(round(length * rate)) / rate
    if name == "door":  # the latch, then the thud
        noise = _soft(np.random.default_rng(1).standard_normal(t.size), 12)
        x = noise * np.exp(-t * 90) * 0.8
        late = np.maximum(t - 0.12, 0)
        x += (t > 0.12) * (np.sin(2 * np.pi * 85 * late) + noise * 1.5) * np.exp(-late * 22)
    elif name == "ding":
        x = np.sin(2 * np.pi * 1320 * t) * np.exp(-t * 7) + (t > 0.12) * np.sin(2 * np.pi * 1760 * t) * np.exp(-np.maximum(t - 0.12, 0) * 7)
    elif name == "sting":  # dun, dun
        x = sum((t > a) * np.exp(-np.maximum(t - a, 0) * 6) * sum(np.sin(2 * np.pi * f * k * t) / k for k in (1, 2, 3))
                for a, f in ((0, 196), (0.28, 139)))
    elif name == "boing":
        x = np.sin(2 * np.pi * (180 * t + 160 * t**2) + 5 * np.sin(2 * np.pi * 14 * t) * np.exp(-t * 4)) * np.exp(-t * 5)
    elif name in EXTRA:
        x = EXTRA[name](t, np.random.default_rng(3))
    else:  # crickets
        x = np.sin(2 * np.pi * 4300 * t) * (np.sin(2 * np.pi * 28 * t) > 0) * ((t % 0.7) < 0.32) * 0.35
        return _soft(x, 4)
    return x / np.abs(x).max()


def _hits(t, times, make_one):
    return sum((t >= a) * make_one(np.maximum(t - a, 0)) for a in times)


def _thunder(t, rng):
    n = _soft(_soft(rng.standard_normal(t.size), 90), 60) * 60
    return n * (np.exp(-t * 1.5) + .7 * np.exp(-((t - .5) / .25) ** 2)) * np.minimum(t * 30, 1)


def _glass(t, rng):
    x = rng.standard_normal(t.size) * np.exp(-t * 40)
    return x + sum(np.sin(2 * np.pi * f * np.maximum(t - a, 0)) * (t > a) * np.exp(-np.maximum(t - a, 0) * 16) * .5
                   for f, a in zip(rng.uniform(2200, 6500, 14), rng.uniform(0, .35, 14)))


EXTRA = {
    "knock": lambda t, rng: _hits(t, (0, .2, .4), lambda u: np.sin(2 * np.pi * 180 * u) * np.exp(-u * 45)),
    "thud": lambda t, rng: np.sin(2 * np.pi * (70 * t - 25 * t ** 2)) * np.exp(-t * 11) + _soft(rng.standard_normal(t.size), 20) * np.exp(-t * 50),
    "steps": lambda t, rng: _hits(t, (0, .42, .84, 1.26), lambda u: np.sin(2 * np.pi * 110 * u) * np.exp(-u * 55)),
    "heartbeat": lambda t, rng: _hits(t, (0, .28, .9, 1.18), lambda u: np.sin(2 * np.pi * 55 * u) * np.exp(-u * 16)),
    "horn": lambda t, rng: (np.sign(np.sin(2 * np.pi * 415 * t)) + np.sign(np.sin(2 * np.pi * 523 * t))) * np.minimum(np.minimum(t, t[-1] - t) * 40, 1) * .5,
    "bell": lambda t, rng: sum(np.sin(2 * np.pi * f * t) * np.exp(-t * d) for f, d in ((660, 2.5), (1322, 4), (1987, 6), (2640, 9))),
    "whoosh": lambda t, rng: _soft(rng.standard_normal(t.size), 14) * np.sin(np.pi * t / t[-1]) ** 2,
    "gasp": lambda t, rng: np.diff(_soft(rng.standard_normal(t.size + 1), 6)) * np.sin(np.pi * np.minimum(t / .45, 1)) ** 2,
    "paper": lambda t, rng: np.diff(rng.standard_normal(t.size + 1)) * np.interp(t * 22, np.arange(16), rng.uniform(0, 1, 16) ** 2) * np.sin(np.pi * t / t[-1]),
    "news": lambda t, rng: sum((t > a) * np.sin(2 * np.pi * f * t) * np.exp(-np.maximum(t - a, 0) * 5) for a, f in ((0, 587), (.16, 587), (.32, 784), (.48, 1175))),
    "fire": lambda t, rng: _soft(rng.standard_normal(t.size), 30) * 1.6 * np.minimum(t, 1) + _soft((rng.random(t.size) < 14 / t.size * t[-1]) * rng.uniform(4, 16, t.size), 5) * 5,
    "explosion": lambda t, rng: (_soft(rng.standard_normal(t.size), 9) * 2 * np.exp(-t * 9) + _soft(_soft(rng.standard_normal(t.size), 60), 40) * 26 * np.exp(-t * 1.9)
                                 + 1.6 * np.sin(2 * np.pi * (62 * t - 9 * np.minimum(t, 2) ** 2)) * np.exp(-t * 3.2)) * np.minimum(t * 400, 1),
    "flood": lambda t, rng: (_soft(rng.standard_normal(t.size), 5) + _soft(rng.standard_normal(t.size), 24) * 2.2) * np.minimum(t * 3, 1) * np.minimum((t[-1] - t) * 2, 1)
    * (.8 + .2 * np.interp(t * 9, np.arange(40), rng.uniform(0, 1, 40))),
    "thunder": _thunder, "glass": _glass,
}


def bed(name: str, n: int, rate: int) -> np.ndarray:
    """A sound that goes on under a scene, n samples long."""
    if n < 4096:
        return bed(name, 4096, rate)[:n]
    rng, t = np.random.default_rng(9), np.arange(n) / rate
    noise = rng.standard_normal(n)

    def slow(every):  # a strength that wanders
        marks = int(n / rate / every) + 2
        return np.interp(t, np.arange(marks) * every, rng.uniform(.35, 1, marks))

    if name == "rain":
        x = np.diff(_soft(noise, 3), prepend=0) + .6 * _soft(noise, 8)
    elif name == "wind":
        x = _soft(_soft(noise, 40), 25) * 9 * slow(1.7)
    elif name == "sea":
        x = _soft(noise, 10) * 2 * (.35 + .65 * np.sin(np.pi * t / 4.5) ** 2)
    elif name == "night":
        x = np.sin(2 * np.pi * 4300 * t) * (np.sin(2 * np.pi * 28 * t) > 0) * ((t % .9) < .35) * .5 + _soft(noise, 60) * 1.5
    elif name == "city":
        x = _soft(_soft(noise, 70), 30) * 12 * slow(2.3)
    elif name == "crowd":  # many voices, none of them words
        x = sum(_soft(rng.standard_normal(n), w) * np.sqrt(w) * slow(.25) for w in (16, 20, 26, 34))
    else:  # hum
        x = np.sin(2 * np.pi * 100 * t) + .4 * np.sin(2 * np.pi * 200 * t)
    return x / (np.percentile(np.abs(x), 99) or 1)


def when(lines: list) -> list[tuple[str, float]]:
    """Which sound starts at which second."""
    out = []
    for ln in lines:
        after = ln.end + 0.15
        out += [("door", max(0.0, ln.start - 0.25))] if ln.moves[0] else []
        out += [(name, after) for kind, name in (("phone", "ding"), ("letter", "paper"), ("news", "news")) if kind in ln.show]
        out += [(ln.show["force"], after)] if "force" in ln.show else []
        out += [("door", after + (acts.time_of({"act": ln.act}) + 1.0 if not ln.show else 0))] if ln.moves[1] else []
        out += [("steps", after)] if ln.act else []
        out += [(ln.sound, after)] if ln.sound else []
    return out


def add(pcm: np.ndarray, rate: int, lines: list, beds: dict | None = None) -> bool:
    """Mixes the sounds into 16-bit samples in place, and muffles a voice from behind the door. beds: scene -> a BEDS name, a mood of music, or both as "rain+sad".
    False: nothing to do."""
    todo = when(lines)
    for ln in lines:
        if ln.offscreen:
            a, b = round(ln.start * rate), round(ln.end * rate)
            pcm[a:b] = _soft(pcm[a:b], max(1, rate // 3000)) * 0.8
    for name, at in todo:
        x, a = make(name, rate) * LEVEL * 32767, round(at * rate)
        x = x[: max(0, len(pcm) - a)]
        pcm[a: a + x.size] += x
    for scene, name in (beds or {}).items():
        mine = [ln for ln in lines if ln.scene == scene]
        if not mine:
            continue
        for mood in set(name.split("+")) & set(music.MOODS):
            music.under(pcm, rate, mine, mood)
        name = next((p for p in name.split("+") if p in BEDS), None)
        if not name:
            continue
        a, b = round(mine[0].start * rate), min(len(pcm), round((mine[-1].end + mine[-1].gap) * rate))
        fade = np.minimum(np.minimum(np.arange(b - a), np.arange(b - a)[::-1]) / (rate * .5), 1)
        pcm[a:b] += bed(name, b - a, rate) * fade * BED_LEVEL * 32767
    return bool(todo) or bool(beds) or any(ln.offscreen for ln in lines)
