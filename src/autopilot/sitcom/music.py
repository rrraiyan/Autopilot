"""Music under a scene, made here from a mood: soft plucked strings, a pad and a bass over a few chords, so there is nothing to
download, pay for or license. It is quiet, and it steps back further while someone speaks.

Each mood is a small recipe: a key, chords, a speed and which instruments play. The same mood and seed always give the same tune,
so a show keeps its own sound.
"""
import numpy as np

LEVEL, DUCKED = .085, .42  # of full scale between lines; times this while someone speaks
#        root (Hz of the scale's first note), steps of the scale, chords as scale degrees, beats a minute, how the strings play, pad, bass, bell
MOODS = {
    "warm": dict(root=196.0, scale=(0, 2, 4, 5, 7, 9, 11), chords=(0, 3, 4, 0), bpm=76, pluck=(0, 2, 4, 2), pad=.5, bass=.6, bell=.25),
    "playful": dict(root=261.6, scale=(0, 2, 4, 5, 7, 9, 11), chords=(0, 5, 3, 4), bpm=116, pluck=(0, None, 2, 4, None, 2, 4, None), pad=0, bass=.8, bell=.15, short=True),
    "sad": dict(root=174.6, scale=(0, 2, 3, 5, 7, 8, 10), chords=(0, 5, 2, 6), bpm=58, pluck=(0, 2, 4, 7), pad=.8, bass=.5, bell=.2),
    "tense": dict(root=130.8, scale=(0, 1, 3, 5, 7, 8, 10), chords=(0, 0, 1, 0), bpm=92, pluck=(0, None, 0, None, 0, None, 1, None), pad=.9, bass=.9, bell=0, short=True),
    "mystery": dict(root=146.8, scale=(0, 2, 3, 6, 7, 8, 11), chords=(0, 5, 0, 1), bpm=66, pluck=(0, None, 4, None, 2, None, 6, None), pad=.8, bass=.4, bell=.5),
    "hopeful": dict(root=220.0, scale=(0, 2, 4, 5, 7, 9, 11), chords=(0, 4, 5, 3), bpm=88, pluck=(0, 2, 4, 7, 4, 2), pad=.7, bass=.6, bell=.35),
}


def pitch(m: dict, degree: int) -> float:
    """The frequency of a step of the mood's scale; 7 is the octave."""
    octave, step = divmod(degree, len(m["scale"]))
    return m["root"] * 2 ** (octave + m["scale"][step] / 12)


def string(freq: float, seconds: float, rate: int, rng, damp: float) -> np.ndarray:
    """A plucked string (Karplus and Strong): a burst of noise that goes round and round, a little softer each time."""
    n, size = round(seconds * rate), max(8, round(rate / freq))
    stretch = (size + .5) / (rate / freq)  # the loop holds whole samples and its softening adds half a one: read it a little faster or slower to be in tune
    wave = rng.uniform(-1, 1, size)
    wave = (wave + np.roll(wave, 1) + np.roll(wave, 2)) / 3
    wave -= wave.mean()
    loops = int(n * stretch / size) + 2
    out = np.empty(loops * size)
    for k in range(loops):
        out[k * size:(k + 1) * size] = wave
        wave = damp * (.5 * wave + .5 * np.roll(wave, 1))
    out = np.interp(np.arange(n) * stretch, np.arange(out.size), out)
    return out * np.minimum(1, (n - np.arange(n)) / (rate * .05))


def pad(freqs: list[float], seconds: float, rate: int) -> np.ndarray:
    t = np.arange(round(seconds * rate)) / rate
    swell = np.sin(np.pi * np.minimum(t / (seconds * .35), 1) / 2) ** 2 * np.minimum(1, (seconds - t) / (seconds * .3))
    x = sum(np.sin(2 * np.pi * f * d * t) / h for f in freqs for d, h in ((1, 1), (1.003, 1.2), (.5, 1.6), (2, 5)))
    return x * swell / (len(freqs) * 2.6)


def tune(mood: str, seconds: float, rate: int, seed: int = 0) -> np.ndarray:
    """`seconds` of music from -1 to 1, with a soft start and end."""
    m, rng = MOODS[mood], np.random.default_rng(seed + 11)
    n, beat = max(1, round(seconds * rate)), 60 / m["bpm"]
    out = np.zeros(n + round(5 * rate))
    bar, steps = 4 * beat, m["pluck"]
    extra = bar * .35

    def put(x, at, k):
        a = round(at * rate)
        if a < n:
            x = x[: out.size - a]
            out[a:a + x.size] += x * k
    for b in range(int(seconds / bar) + 1):
        c = m["chords"][b % len(m["chords"])]
        if m["pad"]:
            put(pad([pitch(m, c + d) for d in (0, 2, 4)], bar + extra, rate), b * bar, m["pad"])
        put(string(pitch(m, c) / 2, 1.2 if m.get("short") else bar * .9, rate, rng, .994), b * bar, m["bass"])
        if m.get("short"):
            put(string(pitch(m, c + 4) / 2, .9, rate, rng, .99), b * bar + 2 * beat, m["bass"] * .7)
        for i, d in enumerate(steps):
            if d is None or (b % 4 == 3 and i >= len(steps) - 1):  # a breath at the end of every fourth bar
                continue
            at = b * bar + i * bar / len(steps) + rng.uniform(-.008, .008) + .008
            put(string(pitch(m, c + d), .5 if m.get("short") else 1.9, rate, rng, .985 if m.get("short") else .996), at, .55 * rng.uniform(.75, 1))
        if m["bell"] and b % 2 == 1:
            d = c + int(rng.choice((7, 9, 11)))
            t = np.arange(round(2.5 * rate)) / rate
            f = pitch(m, d)
            put((np.sin(2 * np.pi * f * t) + .3 * np.sin(2 * np.pi * f * 2.76 * t) * np.exp(-t * 4)) * np.exp(-t * 2.2) * np.minimum(1, t * 200), b * bar + beat * float(rng.choice((0, 1, 2))), m["bell"])
    out = room(out, rate)[:n]
    fade = np.minimum(np.minimum(np.arange(n), np.arange(n)[::-1]) / (rate * min(1.2, seconds / 3)), 1)
    return out / (np.abs(out).max() or 1) * fade


def room(x: np.ndarray, rate: int) -> np.ndarray:
    """A few soft echoes, as in a small hall."""
    out = x.copy()
    for s, k in ((.031, .3), (.047, .25), (.073, .2), (.113, .15), (.171, .1)):
        d = round(s * rate)
        out[d:] += x[:-d] * k
    return out


def under(pcm: np.ndarray, rate: int, mine: list, mood: str, seed: int = 0) -> None:
    """Mixes a mood under the lines `mine` of one scene, in place, and steps back while someone speaks."""
    a, b = round(mine[0].start * rate), min(len(pcm), round((mine[-1].end + mine[-1].gap) * rate))
    if mood not in MOODS or b - a < rate:
        return
    step = rate // 50
    marks = np.ones((b - a) // step + 2)
    for ln in mine:
        marks[max(0, round((ln.start * rate - a) / step) - 8): round((ln.end * rate - a) / step) + 8] = DUCKED
    marks = np.convolve(np.pad(marks, 12, "edge"), np.ones(25) / 25, "valid")
    pcm[a:b] += tune(mood, (b - a) / rate, rate, seed)[: b - a] * np.interp(np.arange(b - a) / step, np.arange(marks.size), marks) * LEVEL * 32767
