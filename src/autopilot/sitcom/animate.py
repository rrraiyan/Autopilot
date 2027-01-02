"""Animate an episode from its script, its staging and one recording per line.

Camera, per line (the writer's choice): "wide" shows everyone in the room, "pan" glides to a medium shot of the speaker,
"cut_zoom" cuts hard to the speaker's face and pushes in (punchlines). A line spoken by the person on a video call cuts to
the call screen; staged slide lines show the shared slide. Mouths follow the loudness of the recording; everyone blinks
and breathes; listeners show the reaction the script gives them, then settle.

A line can be followed by a pause: the picture cuts to the people who heard it (after anyone leaving has left), or to a
phone message, a banknote or a short physics shot filling the screen. People walk in and out, hold things, hand them over
and hug (acts.py). A scene can have an hour, weather, people passing and a
bed of sound (builders/dress.py). Doors, the phone's ding and the script's own sounds are added to the audio.

    python -m autopilot.sitcom.animate --episode series/bangla-comedy/episodes/ep01.json --voices out/.../voices --out out/...
"""
import argparse
import json
import math
import subprocess
import sys
import wave
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from autopilot import captions
from autopilot.builders import air, make, mix, recipes, studio
from autopilot.checks import ffmpeg_exe
from autopilot.render import Shot, render_window
from autopilot.sitcom import acts, cards, fluid, limbs, rig, sounds, stage
from autopilot.sitcom.voices import character, line_path
from autopilot.timeline import Spoken
from autopilot.voice import join_wavs

FPS, GAP, PAN = 30, 0.3, 0.6
HOLD = 2  # a listener keeps a look this many lines, then settles back to neutral
CUT = 0.15  # seconds after a line before its pause cuts away
PASSING = 62  # degrees people who pass by are turned, so that they look where they go and not at the viewer
DEPTH = 0.9  # the room slides 90% as far as the characters: a little depth
SHOTS = {  # view height in room pixels, per frame shape: how much of the room the camera takes in
    "landscape": {"wide": 1900, "medium": 1250, "close": 640},
    "vertical": {"wide": 1920, "medium": 1500, "close": 900},
}


@dataclass
class Line:
    n: int
    who: str  # cast key
    scene: int
    expression: str
    pose: str
    camera: str
    text: str
    start: float = 0.0
    end: float = 0.0
    pause: float = 0.0
    reactions: dict = field(default_factory=dict)  # cast key -> face
    show: dict = field(default_factory=dict)  # {"phone": {"from", "text"}}, {"money": amount}, {"moment": {"kind", "what"}}, {"letter": {"from", "text"}}, {"news": text}, {"card": text} or {"force": "fire", "until": line}, during the pause
    sound: str = ""
    moves: tuple[bool, bool] = (False, False)  # someone comes in before this line, someone leaves after it
    offscreen: bool = False
    act: dict = field(default_factory=dict)  # {"do": "give", "who", "to", "what"}, right after the line (see acts.py)
    holds: dict = field(default_factory=dict)  # cast key -> what they hold from this line on
    take: int = 0  # how often its recording was asked for again

    @property
    def gap(self) -> float:
        """Silence between this line and the next."""
        return GAP + self.pause

    def resting(self, t: float) -> bool:
        """Is t in this line's pause?"""
        return bool(self.pause) and t >= self.end + CUT


@dataclass
class Actor:
    """One person in one frame."""
    key: str
    expr: str
    left: str
    right: str
    talk: int = 0
    blink: bool = False
    x: float = 0.0
    step: int | None = None  # which picture of a walk
    turn: int = 0  # degrees a 3D person is turned away from the viewer
    flip: bool = False
    hugs: tuple = ()  # (the other's key, their face): both are in this one picture, and this one is on the left
    moving: bool = False

    def state(self) -> tuple:
        return self.expr, self.left, self.right, self.talk, self.blink, self.step


def words_of(show: dict) -> str:
    """The words on a letter, a news band or a card."""
    return show["letter"]["text"] if "letter" in show else str(show.get("news") or show.get("card") or "")


def pause_of(ln: dict) -> float:
    """The script's pause, but never too short to read a phone message or see a banknote."""
    show = ln.get("show") or {}
    if acts.time_of(ln):
        return max(float(ln.get("pause") or 0), acts.time_of(ln))
    if show.get("moment"):
        return max(float(ln.get("pause") or 0), float(show["moment"].get("seconds", 2.4)))
    if show.get("force"):
        return max(float(ln.get("pause") or 0), fluid.SECONDS[show["force"]])
    for kind in cards.WORDS:
        if show.get(kind):
            return max(float(ln.get("pause") or 0), cards.seconds(kind, words_of(show)))
    need = 1.2 + 0.35 * len(show["phone"]["text"].split()) if show.get("phone") else 1.5 if show else 0
    return max(float(ln.get("pause") or 0), need)


def load_lines(ep: dict, cast: dict) -> list[Line]:
    out, n = [], 0
    for s, sc in enumerate(ep["scenes"]):
        for ln in sc["lines"]:
            out.append(Line(n, character(cast, ln["who"]), s, ln["expression"], ln["pose"], ln["camera"], ln["text"],
                            pause=pause_of(ln), reactions={character(cast, w): face for w, face in (ln.get("reactions") or {}).items()},
                            show=ln.get("show") or {}, sound=ln.get("sound") or "", moves=(bool(ln.get("enter")), bool(ln.get("exit"))),
                            offscreen=bool(ln.get("offscreen")), act={k: character(cast, v) if k in ("who", "to") else v for k, v in (ln.get("act") or {}).items()},
                            holds={character(cast, w): what for w, what in (ln.get("holds") or {}).items()}, take=ln.get("take", 0)))
            n += 1
    return out


def recordings(lines: list[Line], folder: Path, cast: dict) -> list[Path]:
    """Each line's own recording; one of an older wording or take can lie beside it."""
    def of(ln):
        own = line_path(folder, ln.n, ln.who, ln.text, cast["characters"][ln.who].get("voice", ""), ln.take)
        return own if own.exists() else sorted(folder.glob(f"{ln.n:02d}_*.wav"))[-1]
    return [of(ln) for ln in lines]


def beds_of(ep: dict) -> dict:
    """Which sound and which music go on under which scene, as sounds.add wants them."""
    both = {n: "+".join(sc[k] for k in ("bed", "music") if sc.get(k)) for n, sc in enumerate(ep["scenes"])}
    return {n: names for n, names in both.items() if names}


def join_voices(lines: list[Line], wavs: list[Path], out: Path, beds: dict | None = None) -> np.ndarray:
    """One audio file with each line's gap after it; sets each line's start and end; returns per-frame loudness 0..1 of the
    voices alone, so a door never moves a mouth."""
    join_wavs(wavs, [ln.gap for ln in lines], out)
    t = 0.0
    for ln, w in zip(lines, wavs):
        with wave.open(str(w)) as f:
            ln.start, ln.end = t, t + f.getnframes() / f.getframerate()
        t = ln.end + ln.gap
    with wave.open(str(out)) as f:
        params, rate = f.getparams(), f.getframerate()
        pcm = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32)
    step = rate // FPS
    n = len(pcm) // step
    loud = np.sqrt(np.mean(pcm[: n * step].reshape(n, step) ** 2, axis=1))
    if sounds.add(pcm, rate, lines, beds):
        with wave.open(str(out), "wb") as f:
            f.setparams(params)
            f.writeframes(np.clip(pcm, -32768, 32767).astype(np.int16).tobytes())
    heard = loud[loud > 0]
    return loud / (np.percentile(heard, 90) if heard.size else 1)


def present(staging: dict, scene: int, n: int, lines: list[Line], after: bool = False) -> list[str]:
    """Who is in the room during line n, or in the pause after it."""
    st = staging["scenes"][scene]
    who = list(st.get("start", []))
    first = min(ln.n for ln in lines if ln.scene == scene)
    for k in range(first, n + 1):
        who += [w for w in st.get("enter", {}).get(str(k), []) if w not in who]
        if k < n or after:  # in this order, so that someone can leave and come back
            who = [w for w in who if w not in st.get("exit", {}).get(str(k), [])]
    return who


def last_look(lines: list[Line], key: str, n: int, heard: bool = False) -> tuple[str, str, str]:
    """A listener's face and arms: their newest reaction or own line in this scene, for HOLD lines; else neutral. A raised
    arm comes down after the next line. heard: line n has been said, so reactions to it show."""
    for ln in reversed(lines[max(0, n - HOLD): n + 1]):
        if ln.scene != lines[n].scene:
            break
        if key in ln.reactions and (ln.n < n or heard):
            return ln.reactions[key], "down", "down"
        if ln.who == key:
            if n - ln.n > 1 and ln.pose != "hip":
                return ln.expression, "down", "down"
            left = ln.pose if ln.pose in ("stop", "shrug") else "down"
            return ln.expression, left, ln.pose
    return "neutral", "down", "down"


def lay(frame: Image.Image, im: Image.Image, x: float, y: float, k: float) -> None:
    """Puts a picture, k times its size, on the frame at (x, y). Only the part that shows is sized, which is what makes films quick."""
    x, y = round(x), round(y)
    x0, y0, x1, y1 = max(0, x), max(0, y), min(frame.width, x + round(im.width * k)), min(frame.height, y + round(im.height * k))
    if x1 <= x0 or y1 <= y0:
        return
    box = ((x0 - x) / k, (y0 - y) / k, min(im.width, (x1 - x) / k), min(im.height, (y1 - y) / k))
    frame.alpha_composite(im.resize((x1 - x0, y1 - y0), Image.BILINEAR, box=box), (x0, y0))


def ease(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


class Animator:
    def __init__(self, ep: dict, cast: dict, places: Path, lines: list[Line], loud: np.ndarray, size: tuple[int, int]):
        self.ep, self.cast, self.lines, self.loud, self.size = ep, cast, lines, loud, size
        self.shape = "vertical" if size[1] > size[0] else "landscape"
        if "staging" not in ep:  # shows other than the Bangla comedy: nobody hand-writes staging
            from autopilot.shows.paint import auto_staging
            ep["staging"] = auto_staging(ep, places, cast)
        self.staging = ep["staging"]
        self.show_dir = places.parent
        self._figures, self._extras = {}, {}
        self.mix = make.mix_of(self.show_dir)  # the show's look recipe
        self.shots = self.mix.get("shots", ())
        self.rooms = {}
        # scenes without an hour, a look or other clothes share their people's pictures
        self.plain = next((n for n, sc in enumerate(ep["scenes"]) if not any(sc.get(k) for k in ("time", "look", "wear"))), 0)
        for n, st in enumerate(self.staging["scenes"]):
            st["room"] = self.dressed(n, st["place"])
            if st.get("call"):
                self.rooms.setdefault(st["call"]["place"], self.as_art(stage.load_place(places / f"{st['call']['place']}.jpg")))

    def dressed(self, scene: int, place: str) -> str:
        """Loads a scene's place at its hour; returns its name in self.rooms."""
        sc = self.ep["scenes"][scene]
        file = make.variant(self.show_dir, {**sc, "place": place})
        plain = self.show_dir / "places" / f"{place}.jpg"
        drawn_so = file != plain and file.exists()
        # a place without a picture of this hour gets the hour as a colour; a memory or a dream always does
        looks = [v for v in ("" if drawn_so else sc.get("time", ""), sc.get("look", "")) if v in air.GRADES]
        name = "|".join([file.stem if drawn_so else place, *looks])
        if name not in self.rooms:
            im = stage.load_place(file if drawn_so else plain)
            for v in looks:
                im = air.graded(im, v)
            self.rooms[name] = self.as_art(im)
        return name

    def as_art(self, room: Image.Image) -> Image.Image:
        """A room with the show's drawing style and blur on it."""
        if "blur" in self.mix.get("camera", ()):
            room = mix.far_blur(room)
        return mix.painted(room, self.mix.get("style", ""))

    def light(self, im: Image.Image, scene: int) -> Image.Image:
        """A person in the light of the scene's hour, softer than the room itself so that faces stay clear, and in the show's drawing style."""
        sc = self.ep["scenes"][scene]
        for v in (sc.get("time", ""), sc.get("look", "")):
            if v in air.GRADES:
                lit = air.graded(im, v).convert("RGBA")
                lit = Image.blend(im.convert("RGBA"), lit, 1.0 if v in ("flashback", "dream") else .45)
                lit.putalpha(im.getchannel("A"))
                im = lit
        return mix.painted(im, self.mix.get("style", ""), person=im.getextrema()[-1][0] == 0)  # a physics shot has no clear parts

    @lru_cache(maxsize=None)
    def sprite(self, key: str, expr: str, left: str, right: str, talk: int, blink: bool, scene: int = 0, turned: bool = False,
               step: int | None = None, turn: int = 0) -> Image.Image:
        c = self.cast["characters"][key]
        im = self.light(stage.sized(self.figure(key, scene, turn)(expr, talk / 3, left, right, blink=blink, step=step), c["height"]), scene)
        return studio.mirrored(im) if turned else im

    def turned(self, key: str, st: dict) -> bool:
        """People built in 3D stand turned to the right; whoever stands on the right side is mirrored, to face the others."""
        if self.cast["characters"][key].get("drawn") not in studio.LOOKS:
            return False
        return st["x"][key] > (min(st["x"].values()) + max(st["x"].values())) / 2

    def stands(self, key: str) -> float:
        """How tall someone is on screen (a 3D person's picture has air above the head)."""
        c = self.cast["characters"][key]
        return c.get("stands") or c["height"]

    def kit(self, key: str) -> bool:
        """Is this person built in 3D?"""
        return self.cast["characters"][key].get("drawn") in studio.LOOKS

    def figure(self, key: str, scene: int = 0, turn: int = 0):
        """The drawing function for a character: built from a recipe (builders/), a code-drawn rig, or a painted figure from the
        show's characters/. A scene can give someone other clothes ("wear")."""
        c = self.cast["characters"][key]
        wear = (self.ep["scenes"][scene].get("wear") or {}).get(key) if c.get("drawn") else None
        made = make.made_with(self.show_dir, self.ep["scenes"][scene]) if c.get("drawn") == "model" else {}
        name = key + (f"-{studio.stamp(wear)}" if wear else "") + (f"-{turn}" if turn else "") + (f"-{studio.stamp(made)}" if made else "")
        if name not in self._figures:
            if c.get("drawn"):
                self._figures[name] = self.built(key, {**c, "recipe": c["recipe"] | (wear or {})}, turn, made)
            elif c.get("art"):
                from autopilot.shows.paint import PaintedFigure
                self._figures[name] = limbs.Puppet(PaintedFigure(self.show_dir / c["art"], c.get("faces", [])), None)
            else:
                self._figures[name] = limbs.Puppet(rig.CAST[c["rig"]], rig.LIMBS[c["rig"]])
        return self._figures[name]

    def built(self, key: str, c: dict, turn: int = 0, made: dict | None = None):
        if c["drawn"] == "flat":
            from autopilot.builders import figure2d
            return limbs.Puppet(figure2d.draw(c["recipe"]), figure2d.limbs(c["recipe"]))
        return studio.ModelFigure(self.show_dir, key, c["recipe"], c["drawn"], turn=turn, made=made)

    def made(self, scene: int) -> dict:
        """The light and the surface that the 3D people of a scene are drawn with."""
        return make.made_with(self.show_dir, self.ep["scenes"][scene]) if any(c.get("drawn") == "model" for c in self.cast["characters"].values()) else {}

    def extras(self, scene: int) -> list[tuple[int, Image.Image, int]]:
        """The people passing behind a scene: (who, picture, height). Only for shows whose people are built."""
        n = self.ep["scenes"][scene].get("crowd", 0)
        kinds = [c["drawn"] for c in self.cast["characters"].values() if c.get("drawn")]
        if not n or not kinds:
            return []
        if scene not in self._extras:
            out = []
            for i in range(n):
                recipe = recipes.passer_by(100 + (scene * 3 + i) % 8)  # eight faces in all, so a show draws them once
                c = studio.cast_entry(recipe, kinds[0])
                im = self.built(f"_passer-{(scene * 3 + i) % 8}", c, PASSING, self.made(scene))("neutral", 0, "down", "down")
                im = self.light(stage.sized(im, round(c["height"] * .74)), scene).filter(ImageFilter.GaussianBlur(5))  # a little out of focus
                out.append((i, im, im.height))
            self._extras[scene] = out
        return self._extras[scene]

    def line_at(self, t: float) -> Line:
        return max((ln for ln in self.lines if ln.start <= t + 1e-6), key=lambda ln: ln.start, default=self.lines[0])

    def view(self, ln: Line) -> str:
        st = self.staging["scenes"][ln.scene]
        if ln.n in st.get("slide", {}).get("lines", []):
            return "slide"
        if st.get("call") and ln.who == st["call"]["who"]:
            return "call"
        return "room"

    # ---- who stands where, and what they do (acts.py) ----

    @lru_cache(maxsize=None)
    def spots(self, n: int, after: bool = False) -> dict:
        """Where everyone of the scene stands at line n, or in the pause after it once its act is over."""
        st = self.staging["scenes"][self.lines[n].scene]
        return acts.places(st["x"], self.lines, n, after, lambda k: present(self.staging, self.lines[k].scene, k, self.lines, after=False), self.near(st), self.rooms[st["room"]].width)

    def near(self, st: dict) -> float:
        return acts.NEAR["kit" if any(self.kit(k) for k in st["x"]) else "flat"]

    def width(self, ln: Line) -> float:
        return self.rooms[self.staging["scenes"][ln.scene]["room"]].width

    def coming(self, ln: Line) -> dict:
        """Who walks in as this line begins: key -> seconds it takes."""
        if not ln.moves[0]:
            return {}
        x = self.spots(ln.n)
        new = [w for w in self.staging["scenes"][ln.scene].get("enter", {}).get(str(ln.n), []) if w in x]
        return {w: acts.walk_time(acts.edge(x[w], self.width(ln)), x[w], ln.end - ln.start) for w in new}

    def going(self, ln: Line) -> dict:
        """Who walks out in the pause after this line: key -> seconds it takes."""
        if not ln.pause or ln.show:
            return {}
        x = self.spots(ln.n, True)
        out = [w for w in self.staging["scenes"][ln.scene].get("exit", {}).get(str(ln.n), []) if w in x]
        return {w: acts.walk_time(x[w], acts.edge(x[w], self.width(ln)), ln.pause - self.acting(ln)) for w in out}

    def acting(self, ln: Line) -> float:
        """Seconds of the pause that the line's act takes; 0 when one of the two is not there."""
        here = present(self.staging, ln.scene, ln.n, self.lines) if ln.act else []
        return acts.ACTS[ln.act["do"]] if ln.act and not ln.show and ln.act["who"] in here and ln.act["to"] in here else 0.0

    def everyone(self, who: list[str], x: dict, ln: Line) -> tuple[float, float, float]:
        """The whole room, seen from its middle."""
        st, high = self.staging["scenes"][ln.scene], SHOTS[self.shape]["wide"]
        xs = [x[w] for w in who if w in x] or [self.width(ln) / 2]
        return (min(xs) + max(xs)) / 2, st["floor"] - high / 2 + 40, high

    def target(self, ln: Line) -> tuple[float, float, float]:
        """Camera centre x, centre y and view height for a room line."""
        st = self.staging["scenes"][ln.scene]
        sizes, floor = SHOTS[self.shape], st["floor"]
        who = present(self.staging, ln.scene, ln.n, self.lines)
        spots = self.spots(ln.n)
        if ln.camera == "wide" or ln.who not in spots or ln.who not in who:
            return self.everyone(who, spots, ln)
        h = self.stands(ln.who)
        x = spots[ln.who]
        if ln.camera == "cut_zoom":
            return x, floor - h * 0.86, sizes["close"]
        if "close_ups" in self.shots:
            return x, floor - h * 0.84, sizes["close"] * 1.08
        if "wide_shots" in self.shots:
            return x, floor - h * 0.56, min(sizes["medium"] * 1.3, sizes["wide"])
        return x, floor - h * 0.62, sizes["medium"]

    def rest_target(self, ln: Line) -> tuple[float, float, float]:
        """Where the camera looks in the pause after a line: the one face that reacts, or everyone still in the room."""
        st, sizes, x = self.staging["scenes"][ln.scene], SHOTS[self.shape], self.spots(ln.n, True)
        who = present(self.staging, ln.scene, ln.n, self.lines, after=True)
        if self.acting(ln):  # the two of them, from the knees up
            a, b = ln.act["who"], ln.act["to"]
            return (x[a] + x[b]) / 2, st["floor"] - max(self.stands(a), self.stands(b)) * .58, sizes["medium"] * 1.12 if self.shape == "landscape" else sizes["wide"]
        faces = [w for w in ln.reactions if w in who]
        if len(faces) == 1 or faces and self.shape == "vertical":  # a 9:16 frame cannot hold the whole room
            return x[faces[0]], st["floor"] - self.stands(faces[0]) * 0.7, sizes["medium"] * 0.8
        return self.everyone(who, x, ln)

    def force(self, ln: Line) -> str:
        """Does the room burn, or stand under water, or is it full of smoke since an earlier line of this scene?"""
        past = [p for p in self.lines[: ln.n] if p.scene == ln.scene and p.show.get("force") and ln.n <= p.show.get("until", len(self.lines))]
        return past[-1].show["force"] if past else ""

    @property
    def inked(self) -> bool:
        """Does this show draw with lines, and not in soft 3D or paint?"""
        who = self.cast["characters"].values()
        return not any(c.get("drawn") == "model" or c.get("art") for c in who)

    def force_shot(self, ln: Line, r: float) -> Image.Image:
        """Fire, an explosion or water, r seconds after it breaks into the room."""
        room, (w, h) = self.rooms[self.staging["scenes"][ln.scene]["room"]], self.size
        high = min(room.height * .94, room.width * h / w)
        x = (room.width - high * w / h) / 2
        return fluid.shot(ln.show["force"], room.resize((w, h), Image.BILINEAR, box=(x, room.height - high, x + high * w / h, room.height)), r, self.inked)

    def cuts_in(self, ln: Line) -> bool:
        """A line that starts with a hard cut: a punchline, or the room changed while the camera was elsewhere."""
        before = self.lines[ln.n - 1] if ln.n else None
        return ln.camera == "cut_zoom" or "quick_cuts" in self.shots and before is not None and before.who != ln.who or ln.moves[0] or before is not None and (before.moves[1] or bool(before.show))

    def camera(self, t: float) -> tuple[float, float, float]:
        ln = self.line_at(t)
        if ln.resting(t):
            r, going = t - ln.end - CUT, self.going(ln)
            if going and self.acting(ln) <= r < self.acting(ln) + max(going.values()):  # watch them leave
                who = list(going) if self.shape == "vertical" else present(self.staging, ln.scene, ln.n, self.lines)
                return self.everyone(who, self.spots(ln.n, True), ln)
            x, y, vh = self.rest_target(ln)
            return x, y, vh * (1 - 0.05 * min(1.0, (t - ln.end - CUT) / ln.pause))
        goal = self.target(ln)
        prev = next((p for p in reversed(self.lines[: ln.n]) if p.scene == ln.scene and self.view(p) == "room"), None)
        k = min(1.0, max(0.0, (t - ln.start) / max(0.1, ln.end - ln.start + GAP)))  # 0 before the line starts
        coming = self.coming(ln)
        if coming:  # see who comes in, then go to whoever speaks
            all_ = self.everyone(list(coming) if self.shape == "vertical" else present(self.staging, ln.scene, ln.n, self.lines), self.spots(ln.n), ln)
            e = ease((t - ln.start - max(coming.values())) / PAN)
            if ln.camera != "cut_zoom" or not e:
                return tuple(p + (g - p) * e for p, g in zip(all_, goal))
        if self.cuts_in(ln) or prev is None or self.view(self.lines[ln.n - 1]) != "room":
            return goal[0], goal[1], goal[2] * (1 - 0.06 * k)  # hard cut, then a slow push in
        a = self.camera(ln.start - 1e-3) if prev.n == ln.n - 1 else self.target(prev)
        e = ease((t - ln.start) / PAN)
        return tuple(p + (g - p) * e for p, g in zip(a, goal))

    def mouth(self, key: str, ln: Line, t: float, f: int) -> int:
        if key != ln.who or not ln.start <= t <= ln.end:
            return 0
        return min(3, int(self.loud[min(f, len(self.loud) - 1)] * 3.2))

    def moved(self, ln: Line, t: float, vh: float) -> tuple[float, float]:
        """The slow moves of the look recipe: the view's height at t, and how far the camera has slid sideways (in parts of it)."""
        k = ease((t - ln.start) / max(.1, ln.end + ln.gap - ln.start))
        calm = math.sin(math.pi * min(1.0, max(0.0, (t - ln.start) / max(.1, ln.end + ln.gap - ln.start))))  # back where it was before the next line starts
        if "push_in" in self.shots:
            vh *= 1 - .13 * (k if self.cuts_next(ln) else calm)
        elif "pull_back" in self.shots:
            vh *= 1 + .16 * (k if self.cuts_next(ln) else calm)
        return vh, .07 * calm * (1 if ln.n % 2 else -1) if "drift" in self.shots else 0.0

    def cuts_next(self, ln: Line) -> bool:
        """Does the next line start with a hard cut, so that this one may end anywhere?"""
        after = self.lines[ln.n + 1] if ln.n + 1 < len(self.lines) else None
        return after is None or after.scene != ln.scene or self.cuts_in(after)

    def room_frame(self, ln: Line, t: float, f: int) -> Image.Image:
        st = self.staging["scenes"][ln.scene]
        room = self.rooms[st["room"]]
        w, h = self.size
        cx, cy, vh = self.camera(t)
        dx, dy = mix.sway(f, self.mix.get("camera", ()))
        vh, slid = self.moved(ln, t, vh)
        dx += slid
        cx, cy = cx + dx * vh, cy + dy * vh
        if w > h and "bars" in self.mix.get("camera", ()):
            vh *= 1.2  # room above the heads for the black bars
        vh = min(vh, room.height, room.width * h / w)  # the wide shot must not be wider than the painted room
        vw = vh * w / h
        mid = room.width / 2
        bx = min(max(mid + (cx - mid) * DEPTH, vw / 2), room.width - vw / 2)
        by = min(max(cy, vh / 2), room.height - vh / 2)
        frame = room.resize((w, h), Image.BILINEAR, box=(bx - vw / 2, by - vh / 2, bx + vw / 2, by + vh / 2)).convert("RGBA")
        k = h / vh
        left, top = cx - vw / 2, by - vh / 2
        self.pass_by(frame, ln, t, (left, top, k))
        force = self.force(ln)
        if force == "fire":  # flames along the back of the room, and their light on everything
            im = fluid.low_flames(f % fluid.LOOP, (round(room.width * .5), 600), self.inked)
            lay(frame, im, -left * k, (st["floor"] - 90 - 1200 - top) * k, 2 * k)
        elif force == "flood":
            fluid.surface(frame, t, (st["floor"] - 330 - top) * k, (st["floor"] - 150 - top) * k, left, k, self.inked)
        for i, a in enumerate(self.people(ln, t, f)):
            c, where = self.cast["characters"][a.key], self.where(a.key, ln.scene)
            spr = self.hug(a, where) if a.hugs else self.sprite(a.key, a.expr, a.left, a.right, a.talk, a.blink, where, a.flip, a.step, a.turn)
            breath = 4 * math.sin(2 * math.pi * t / 3.1 + i) - (9 * abs(math.sin(math.pi * a.step / acts.STEPS * 2)) if a.step is not None else 0)
            sx = (a.x - spr.width / 2 - left) * k
            sy = (st["floor"] - spr.height + breath - top) * k
            plain = not (a.hugs or a.step is not None or ":" in a.left + a.right or "take" in a.left + a.right)
            wide = self.stands(a.key) * .36 if c.get("stands") else spr.width * .8 if plain else c["height"] * .32
            sd = stage.shadow(wide * (1.7 if a.hugs else 1))
            lay(frame, sd, (a.x - left) * k - sd.width * k / 2, (st["floor"] - 40 - top) * k, k)
            if c.get("drawn") == "model" and (hour := self.sunny(ln.scene)):
                long, dx, dy = stage.sun_shadow(spr, studio.METRE, hour, (a.x - self.rooms[st["room"]].width / 2) / studio.METRE)
                lay(frame, long, (a.x + dx - left) * k, (st["floor"] + dy - top) * k, k * stage.SMALL)
            lay(frame, spr, sx, sy, k)
        if force == "fire":
            frame.alpha_composite(Image.new("RGBA", self.size, (255, 120, 30, round(34 + 9 * math.sin(f * .7) + 6 * math.sin(f * 1.9)))))
        elif force == "flood":
            fluid.body(frame, t, (st["floor"] - 150 - top) * k, left, k, self.inked)
        return air.over(frame, self.weather(ln.scene) or ("smoke" if force in ("explosion", "fire") else ""), f)

    def weather(self, scene: int) -> str:
        """What is in the air of a scene. Fog, dust and smoke that are already drawn into the room as light are not added twice."""
        what = self.ep["scenes"][scene].get("air", "") or self.mix.get("air", "")
        drawn = "--" in self.staging["scenes"][scene]["room"] and any(c.get("drawn") == "model" for c in self.cast["characters"].values())
        return "" if drawn and what in ("fog", "smoke") and self.ep["scenes"][scene].get("air") else what

    @lru_cache(maxsize=None)
    def sunny(self, scene: int) -> str:
        """The hour, when a scene is outdoors under a clear sky with the sun up; else nothing."""
        r = make.scene_recipe(self.show_dir, self.ep["scenes"][scene])
        hour = r.get("time") or "day"
        if hour == "day":
            hour = self.mix.get("light") or "day"
        return hour if r.get("kind") == "outside" and hour in stage.SUN and (r.get("air") or "clear") == "clear" and self.weather(scene) not in ("rain", "snow", "fog") else ""

    def where(self, key: str, scene: int) -> int:
        """The scene, where a person's picture depends on it (an hour, other clothes); else one scene for all that don't."""
        sc = self.ep["scenes"][scene]
        return scene if any(sc.get(k) for k in ("time", "look", "wear")) else self.plain

    @lru_cache(maxsize=None)
    def _hug(self, a: str, b: str, faces: tuple, scene: int) -> Image.Image:
        if self.kit(a) and self.kit(b):
            job = self.pair(a, b, faces, scene)
            studio.draw([job])
            with Image.open(job["out"]) as im:
                im = stage.sized(studio.on_feet(im.convert("RGBA")), self.cast["characters"][a]["height"])
        else:
            im = limbs.hug([(self.figure(k, scene), self.cast["characters"][k]["height"]) for k in (a, b)], list(faces))
        return self.light(im, scene)

    def hug(self, a: Actor, scene: int) -> Image.Image:
        return self._hug(a.key, a.hugs[0], (a.expr, a.hugs[1]), scene)

    def pair(self, a: str, b: str, faces: tuple, scene: int) -> dict:
        return studio.pair_job(self.show_dir, [self.figure(k, scene).recipe for k in (a, b)], list(faces), self.cast["characters"][a]["drawn"], self.made(scene))

    def people(self, ln: Line, t: float, f: int) -> list[Actor]:
        """Who is in the room at frame f: from left to right, and whoever moves in front."""
        st, rest = self.staging["scenes"][ln.scene], ln.resting(t)
        r = t - ln.end - CUT
        heard = t >= (ln.end if ln.pause else (ln.start + ln.end) / 2)
        busy, going = self.acting(ln) if rest else 0.0, self.going(ln) if rest else {}
        over = rest and r >= busy
        x = dict(self.spots(ln.n, over))
        here = present(self.staging, ln.scene, ln.n, self.lines, after=rest and not r < busy)
        here += [w for w in going if over and r < busy + going[w] and w not in here]
        has, out = acts.holding(self.lines, ln.n, over), []
        for i, key in enumerate(sorted(here, key=lambda q: x[q])):
            expr, la, ra = (ln.expression, "stop" if ln.pose in ("stop", "shrug") else "down", ln.pose) \
                if key == ln.who and not (rest and key in ln.reactions) else last_look(self.lines, key, ln.n, heard)
            if has.get(key):  # the free arm makes the gesture
                la, ra = ra if ra != "down" else la, f"hold:{has[key]}"
            out.append(Actor(key, expr, la, ra, self.mouth(key, ln, t, f), (f + 41 * i) % 115 < 4, x[key], flip=self.turned(key, {"x": {k: x[k] for k in st["x"]}})))
        who = {a.key: a for a in out}
        for key, took in (self.coming(ln) if not rest else {}).items():
            if key in who and t < ln.start + took:
                self.walk(who[key], acts.edge(x[key], self.width(ln)), x[key], (t - ln.start) / took)
        for key, took in going.items():
            if key in who and over:
                self.walk(who[key], x[key], acts.edge(x[key], self.width(ln)), (r - busy) / took)
        if r < busy and rest:
            out = self.together(ln, r, who, self.spots(ln.n, True))
        return [a for a in out if not a.moving] + [a for a in out if a.moving]

    def walk(self, a: Actor, start: float, end: float, at: float) -> None:
        """Puts someone on their way from start to end; at: 0..1 of the way."""
        a.x, a.moving, a.blink = start + (end - start) * at, True, False
        a.step, a.left = acts.phase(a.x - start), "down"
        a.right = a.right if ":" in a.right else "down"
        if self.kit(a.key):
            a.turn, a.flip = studio.PROFILE, end < start

    def together(self, ln: Line, r: float, who: dict, then: dict) -> list[Actor]:
        """The people of a scene, r seconds into the line's act."""
        a, b, do = who[ln.act["who"]], who[ln.act["to"]], ln.act["do"]
        goal, lead = then[a.key], acts.APPROACH[do]
        far = abs(goal - a.x) > 30
        lead = lead if far else 0
        for p in who.values():  # a third person who stood in the way steps aside meanwhile
            if p.key not in (a.key, b.key) and abs(then[p.key] - p.x) > 30:
                if r < lead:
                    self.walk(p, p.x, then[p.key], r / lead)
                else:
                    p.x = then[p.key]
        if r < lead:
            self.walk(a, a.x, goal, r / lead)
            return list(who.values())
        a.x, a.moving = goal, True
        right = a.x < b.x  # b is on a's right
        for one, faces_right in ((a, right), (b, not right)):
            if self.kit(one.key):
                one.flip = not faces_right
        if do == "hug":
            first, second = (a, b) if right else (b, a)
            near, mid = acts.ACTS[do] - lead, (a.x + b.x) / 2
            k = min(1.0, (r - lead) / .35, (near - (r - lead)) / .35)  # they close in, and let go at the end
            if k < 1:
                for one, side in ((first, -1), (second, 1)):
                    self.walk(one, one.x, mid + side * 190, max(0.0, k) * .8)
                return list(who.values())
            glad = lambda p: p.expr if p.expr in ("sad", "worried", "embarrassed", "hurt", "relieved") else "happy"  # noqa: E731
            both = Actor(first.key, glad(first), "down", "down", x=mid, hugs=(second.key, glad(second)), moving=True)
            return [p for p in who.values() if p not in (a, b)] + [both]
        if do == "give":
            what = acts.holding(self.lines, ln.n).get(a.key) or ln.act.get("what", "")
            u = r - lead
            out = min(1.0, u / .35) if u < .8 else max(0.0, 1 - (u - .8) / .35)
            mine, taken = u < .6, max(0.0, 1 - max(0.0, u - .6) / .4)
            n = round(4 * out)
            self.hand(a, right, f"give{n}:{what}" if mine else f"take{n}" if n else "down")
            m = round(4 * (min(1.0, u / .45) if mine else taken))
            self.hand(b, not right, f"take{m}" if mine and m else "down" if mine else f"give{m}:{what}" if m else f"hold:{what}")
            b.moving = not mine  # whoever has the thing is in front
            a.moving = mine
        return list(who.values())

    def hand(self, a: Actor, right: bool, pose: str) -> None:
        """Gives someone's arm on the side of the other person a pose, and the other arm rests."""
        if self.kit(a.key):  # a 3D person turns to the other, and the near arm is always the right one
            word, _, what = pose.partition(":")
            reach = word[:4] in ("give", "take") and int(word[-1]) > 1
            a.left, a.right = "down", (word[:4] if reach else "hold" if what else "down") + (f":{what}" if what else "")
            a.turn, a.blink = studio.PROFILE, False
        elif pose.startswith("hold"):
            a.left, a.right = "down", pose
        else:
            a.left, a.right = ("down", pose) if right else (pose, "down")

    def draw_ahead(self, first: int, last: int, log=print) -> None:
        """Draws every picture of the 3D people that frames [first, last) need, in one go: starting Blender for each would take hours."""
        kit = {k for k in self.cast["characters"] if self.kit(k)}
        if not kit:
            return
        want: dict[int, tuple] = {}
        pairs: dict[str, dict] = {}
        for f in sorted({mix.beat(f, self.mix.get("camera", ())) for f in range(first, last)}):
            t = f / FPS
            ln = self.line_at(t)
            view = self.view(ln)
            seen = self.people(ln, t, f) if view == "room" else []
            if view == "call":
                who = self.staging["scenes"][ln.scene]["call"]["who"]
                expr, la, ra = (ln.expression, "down", ln.pose) if ln.who == who else last_look(self.lines, who, ln.n)
                seen = [Actor(who, expr, la, ra, self.mouth(who, ln, t, f), (f % 115) < 4)]
            for a in seen:
                if a.hugs:
                    job = self.pair(a.key, a.hugs[0], (a.expr, a.hugs[1]), ln.scene)
                    pairs[job["out"]] = job
                elif a.key in kit:
                    fig = self.figure(a.key, ln.scene, a.turn)
                    want.setdefault(id(fig), (fig, set()))[1].add(a.state())
        jobs = [j for fig, states in want.values() for j in fig.jobs(sorted(states, key=str))] + list(pairs.values())
        for n, sc in enumerate(self.ep["scenes"]):
            for i in range(sc.get("crowd", 0)):
                seed = (n * 3 + i) % 8
                jobs += studio.ModelFigure(self.show_dir, f"_passer-{seed}", recipes.passer_by(100 + seed),
                                           self.cast["characters"][min(kit)]["drawn"], turn=PASSING, made=self.made(n)).jobs([("neutral", "down", "down", 0, False)])
        if any("news" in self.lines[n].show for n in {self.line_at(f / FPS).n for f in range(first, last)}) and isinstance(self.reader(), studio.ModelFigure):
            jobs += self.reader().jobs([("neutral", "down", "down", k, False) for k in range(4)])
        studio.draw(list({j["out"]: j for j in jobs}.values()), log)

    def pass_by(self, frame: Image.Image, ln: Line, t: float, view: tuple[float, float, float]) -> None:
        """People who walk across at the back of a public place."""
        st = self.staging["scenes"][ln.scene]
        room, (left, top, k) = self.rooms[st["room"]], view
        for i, im, high in self.extras(ln.scene):
            span, pace = room.width + 1200, 150 + 37 * i
            at = (i * span / 5 + t * pace) % span - 600
            x = at if i % 2 else room.width - at
            if i % 2 == 0:
                im = studio.mirrored(im)
            sx, sy = (x - im.width / 2 - left) * k, (st["floor"] - 210 - high + 7 * abs(math.sin(t * 5.2 + i)) - top) * k
            lay(frame, im, sx, sy, k)

    @lru_cache(maxsize=None)
    def call_frame(self, scene: int, expr: str, left: str, right: str, talk: int, blink: bool, muted: bool) -> Image.Image:
        st = self.staging["scenes"][scene]
        call = st["call"]
        bed = self.rooms[st["room"]]
        fan = bed.crop((round(bed.width * 0.3), 0, round(bed.width * 0.72), round(bed.height * 0.45)))  # Tahsin's camera: the ceiling
        person = self.figure(call["who"], scene)(expr, talk / 3, left, right, blink=blink)
        return stage.call_screen(self.rooms[call["place"]], person, fan, call["name"], self.size, muted)

    @lru_cache(maxsize=None)
    def slide(self, scene: int) -> Image.Image:
        s = self.staging["scenes"][scene]["slide"]
        w, h = self.size
        if w >= h:
            return stage.bar_chart_slide(s["title"], s["labels"], s["values"], s["footer"], self.size)
        # vertical: a shared screen is a landscape slide on the dark call background, as on a phone
        slide = stage.bar_chart_slide(s["title"], s["labels"], s["values"], s["footer"], (1920, 1080)).resize((w, w * 9 // 16), Image.LANCZOS)
        im = Image.new("RGBA", self.size, (28, 28, 34, 255))
        im.alpha_composite(slide, (0, (h - slide.height) // 2))
        return im

    @lru_cache(maxsize=None)
    def insert(self, n: int, talk: int = 0) -> Image.Image:
        """What fills the screen in the pause after line n. Its words are added with the captions (see render)."""
        ln = self.lines[n]
        room = self.rooms[self.staging["scenes"][ln.scene]["room"]]
        if "moment" in ln.show:
            return self.moment(n)[0]
        if "card" in ln.show:  # the place the story goes to next
            after = next((p.scene for p in self.lines[n + 1:]), ln.scene)
            return cards.card(self.rooms[self.staging["scenes"][after]["room"]], self.size)
        if "letter" in ln.show:
            return cards.letter(room, self.size)
        if "news" in ln.show:
            return cards.news(room, self.size, self.reader()("neutral", talk / 3, "down", "down"))
        return stage.phone_screen(room, self.size) if "phone" in ln.show else stage.money_screen(room, ln.show["money"], self.size)

    @lru_cache(maxsize=None)
    def reader(self):
        """The newsreader on a television, in the look of the show's people."""
        kind = next((c["drawn"] for c in self.cast["characters"].values() if c.get("drawn")), "flat")
        return self.built("_newsreader", studio.cast_entry(recipes.figure(cards.READER), kind))

    @lru_cache(maxsize=None)
    def moment(self, n: int) -> list[Image.Image]:
        """The pictures of the physics shot after line n, filling the frame; tall frames show it whole over its own blur."""
        from autopilot.builders.dress import moment_dir
        m, (w, h) = self.lines[n].show["moment"], self.size
        drawn = next((c["drawn"] for c in self.cast["characters"].values() if c.get("drawn")), "flat")
        out = []
        for file in sorted(moment_dir(self.show_dir, m, drawn).glob("*.jpg")):
            im = Image.open(file).convert("RGB")
            if h > w:
                part = im.crop((round(im.width * .14), 0, round(im.width * .86), im.height))
                back = ImageOps.fit(im, (w // 8, h // 8)).filter(ImageFilter.GaussianBlur(8)).resize((w, h), Image.BILINEAR)
                part = part.resize((w, round(part.height * w / part.width)), Image.BILINEAR)
                back.paste(part, (0, (h - part.height) // 2))
                im = back
            else:
                im = ImageOps.fit(im, (w, h), Image.BILINEAR)
            out.append(self.light(im.convert("RGBA"), self.lines[n].scene))
        return out

    def frame(self, f: int) -> Image.Image:
        """Frame f of the film, with the colour, lens and film of the show's look recipe."""
        b = mix.beat(f, self.mix.get("camera", ()))
        im = self.picture(b)
        ln = self.line_at(b / FPS)
        if self.view(ln) == "room" and not (ln.show and ln.resting(b / FPS)):  # a letter, a phone or a shared screen stays straight
            im = mix.leaning(im, self.shots, 1 if ln.scene % 2 else -1)
        return mix.film(im, self.mix, f)

    def picture(self, f: int) -> Image.Image:
        t = f / FPS
        ln = self.line_at(t)
        if "moment" in ln.show and ln.resting(t):
            shots = self.moment(ln.n)
            return shots[min(len(shots) - 1, int((t - ln.end - CUT) * 12))]  # drawn at 12 pictures a second
        if "force" in ln.show and ln.resting(t):
            return self.force_shot(ln, t - ln.end - CUT)
        if "card" in ln.show and ln.resting(t):  # out of the dark and back into it
            r, im = t - ln.end - CUT, self.insert(ln.n)
            k = min(1.0, r / .35, (ln.pause + GAP - CUT - r) / .35)
            return Image.blend(Image.new("RGBA", self.size, (0, 0, 0, 255)), im, max(0.0, k)) if k < 1 else im
        if ln.show and ln.resting(t):
            return self.insert(ln.n, (1, 3, 2, 0, 2, 1, 3, 0)[f // 4 % 8] if "news" in ln.show else 0)
        view = self.view(ln)
        if view == "room":
            return self.room_frame(ln, t, f)
        w, h = self.size
        k = min(1.0, max(0.0, (t - ln.start) / max(0.1, ln.end - ln.start + GAP)))  # 0 before the line starts
        if view == "slide":
            im, zoom, fy = self.slide(ln.scene), 1 + 0.04 * k, 0.5
        else:
            st = self.staging["scenes"][ln.scene]
            who = st["call"]["who"]
            expr, la, ra = (ln.expression, "down", ln.pose) if ln.who == who else last_look(self.lines, who, ln.n)
            muted = ln.n in st.get("muted", []) or (ln.n > 0 and self.lines[ln.n - 1].n in st.get("muted", []))
            im = self.call_frame(ln.scene, expr, la, ra, self.mouth(who, ln, t, f), (f % 115) < 4, muted)
            zoom, fy = ((1.6 + 0.1 * k), 0.36) if ln.camera == "cut_zoom" else ((1 + 0.03 * k), 0.5)
        cw, ch = w / zoom, h / zoom
        x0, y0 = (w - cw) / 2, min(max(h * fy - ch / 2, 0), h - ch)
        return im.resize((w, h), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch))


def render(anim: Animator, audio: Path, start: float, end: float, out: Path, headline: str = "", headline_for: float = 0) -> None:
    """Frames for [start, end) of the timeline, then the engine adds the matching audio, karaoke captions and, for a Short,
    its headline over the first seconds."""
    w, h = anim.size
    silent = out.with_suffix(".silent.mp4")
    enc = subprocess.Popen([ffmpeg_exe(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FPS),
                            "-i", "-", "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(silent)],
                           stdin=subprocess.PIPE)
    first, last = round(start * FPS), round(end * FPS)
    anim.draw_ahead(first, last)
    for f in range(first, last):
        enc.stdin.write(anim.frame(f).convert("RGB").tobytes())
        if (f - first) % 300 == 0:
            print(f"{out.name}: {(f - first) / FPS:.0f} of {(last - first) / FPS:.0f} s", flush=True)
    enc.stdin.close()
    enc.wait()
    said = [Spoken(section=0, text=ln.text, start=ln.start, end=ln.end) for ln in anim.lines if ln.end > start and ln.start < end]
    ass = captions.karaoke_ass(said, start, end, vertical=h > w)
    for ln in anim.lines:
        if "phone" in ln.show and start <= ln.end < end:
            ass = captions.with_message(ass, ln.show["phone"]["from"], ln.show["phone"]["text"], stage.phone_boxes(anim.size),
                                        ln.end + CUT - start, min(ln.end + ln.gap, end) - start)
        kind = next((k for k in cards.WORDS if k in ln.show), None)
        if kind and start <= ln.end < end:
            items = cards.words(kind, words_of(ln.show), ln.show["letter"].get("from", "") if kind == "letter" else "", anim.size)
            ass = captions.with_words(ass, items, ln.end + CUT - start, min(ln.end + ln.gap, end) - start, fade=kind == "card")
    if headline:
        ass = captions.with_headline(ass, headline, headline_for)
    render_window(audio, start, end, [Shot(0, end - start, silent)], [], ass, out, vertical=h > w)
    silent.unlink(missing_ok=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="autopilot.sitcom.animate")
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--cast", type=Path, default=Path("series/bangla-comedy/cast.json"))
    ap.add_argument("--places", type=Path, default=Path("series/bangla-comedy/places"))
    ap.add_argument("--voices", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", choices=["episode", "reels", "all"], default="all")
    a = ap.parse_args(argv)
    ep = json.loads(a.episode.read_text(encoding="utf-8"))
    cast = json.loads(a.cast.read_text(encoding="utf-8"))
    lines = load_lines(ep, cast)
    wavs = recordings(lines, a.voices, cast)
    a.out.mkdir(parents=True, exist_ok=True)
    audio = a.out / "episode.wav"
    loud = join_voices(lines, wavs, audio, beds_of(ep))
    total = lines[-1].end + lines[-1].gap
    if a.only in ("episode", "all"):
        render(Animator(ep, cast, a.places, lines, loud, (1920, 1080)), audio, 0, total, a.out / "episode.mp4")
    if a.only in ("reels", "all"):
        anim = Animator(ep, cast, a.places, lines, loud, (1080, 1920))
        for i, r in enumerate(ep.get("reels", []), 1):
            s, e = lines[r["from_line"]].start, lines[r["to_line"]].end + 0.6
            render(anim, audio, s, e, a.out / f"reel {i}.mp4")
    print(f"done: {total:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
