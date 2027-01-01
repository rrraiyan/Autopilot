"""Animate an episode from its script, its staging and one recording per line.

Camera, per line (the writer's choice): "wide" shows everyone in the room, "pan" glides to a medium shot of the speaker,
"cut_zoom" cuts hard to the speaker's face and pushes in (punchlines). A line spoken by the person on a video call cuts to
the call screen; staged slide lines show the shared slide. Mouths follow the loudness of the recording; everyone blinks
and breathes; listeners show the reaction the script gives them, then settle.

A line can be followed by a pause: the picture cuts to the people who heard it (after anyone leaving has left), or to a
phone message, a banknote or a short physics shot filling the screen. A scene can have an hour, weather, people passing and a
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
from autopilot.builders import air, make, recipes, studio
from autopilot.checks import ffmpeg_exe
from autopilot.render import Shot, render_window
from autopilot.sitcom import rig, sounds, stage
from autopilot.sitcom.voices import character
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
    show: dict = field(default_factory=dict)  # {"phone": {"from", "text"}}, {"money": amount} or {"moment": {"kind", "what"}}, during the pause
    sound: str = ""
    moves: tuple[bool, bool] = (False, False)  # someone comes in before this line, someone leaves after it
    offscreen: bool = False

    @property
    def gap(self) -> float:
        """Silence between this line and the next."""
        return GAP + self.pause

    def resting(self, t: float) -> bool:
        """Is t in this line's pause?"""
        return bool(self.pause) and t >= self.end + CUT


def pause_of(ln: dict) -> float:
    """The script's pause, but never too short to read a phone message or see a banknote."""
    show = ln.get("show") or {}
    if show.get("moment"):
        return max(float(ln.get("pause") or 0), float(show["moment"].get("seconds", 2.4)))
    need = 1.2 + 0.35 * len(show["phone"]["text"].split()) if show.get("phone") else 1.5 if show else 0
    return max(float(ln.get("pause") or 0), need)


def load_lines(ep: dict, cast: dict) -> list[Line]:
    out, n = [], 0
    for s, sc in enumerate(ep["scenes"]):
        for ln in sc["lines"]:
            out.append(Line(n, character(cast, ln["who"]), s, ln["expression"], ln["pose"], ln["camera"], ln["text"],
                            pause=pause_of(ln), reactions={character(cast, w): face for w, face in (ln.get("reactions") or {}).items()},
                            show=ln.get("show") or {}, sound=ln.get("sound") or "", moves=(bool(ln.get("enter")), bool(ln.get("exit"))),
                            offscreen=bool(ln.get("offscreen"))))
            n += 1
    return out


def beds_of(ep: dict) -> dict:
    """Which sound goes on under which scene."""
    return {n: sc["bed"] for n, sc in enumerate(ep["scenes"]) if sc.get("bed")}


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
        self.rooms = {}
        # scenes without an hour, a look or other clothes share their people's pictures
        self.plain = next((n for n, sc in enumerate(ep["scenes"]) if not any(sc.get(k) for k in ("time", "look", "wear"))), 0)
        for n, st in enumerate(self.staging["scenes"]):
            st["room"] = self.dressed(n, st["place"])
            if st.get("call"):
                self.rooms.setdefault(st["call"]["place"], stage.load_place(places / f"{st['call']['place']}.jpg"))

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
            self.rooms[name] = im
        return name

    def light(self, im: Image.Image, scene: int) -> Image.Image:
        """A person in the light of the scene's hour, softer than the room itself so that faces stay clear."""
        sc = self.ep["scenes"][scene]
        for v in (sc.get("time", ""), sc.get("look", "")):
            if v in air.GRADES:
                lit = air.graded(im, v).convert("RGBA")
                lit = Image.blend(im.convert("RGBA"), lit, 1.0 if v in ("flashback", "dream") else .45)
                lit.putalpha(im.getchannel("A"))
                im = lit
        return im

    @lru_cache(maxsize=None)
    def sprite(self, key: str, expr: str, left: str, right: str, talk: int, blink: bool, scene: int = 0, turned: bool = False) -> Image.Image:
        c = self.cast["characters"][key]
        im = self.light(stage.sized(self.figure(key, scene)(expr, talk / 3, left, right, blink=blink), c["height"]), scene)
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

    def figure(self, key: str, scene: int = 0):
        """The drawing function for a character: built from a recipe (builders/), a code-drawn rig, or a painted figure from the
        show's characters/. A scene can give someone other clothes ("wear")."""
        c = self.cast["characters"][key]
        wear = (self.ep["scenes"][scene].get("wear") or {}).get(key) if c.get("drawn") else None
        if wear:
            name = f"{key}-{studio.stamp(wear)}"
            if name not in self._figures:
                self._figures[name] = self.built(key, {**c, "recipe": c["recipe"] | wear})
            return self._figures[name]
        if key not in self._figures:
            if c.get("drawn"):
                self._figures[key] = self.built(key, c)
            elif c.get("art"):
                from autopilot.shows.paint import PaintedFigure
                self._figures[key] = PaintedFigure(self.show_dir / c["art"], c.get("faces", []))
            else:
                self._figures[key] = rig.CAST[c["rig"]]
        return self._figures[key]

    def built(self, key: str, c: dict, turn: int = 0):
        if c["drawn"] == "flat":
            from autopilot.builders import figure2d
            return figure2d.draw(c["recipe"])
        return studio.ModelFigure(self.show_dir, key, c["recipe"], c["drawn"], turn=turn)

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
                im = self.built(f"_passer-{(scene * 3 + i) % 8}", c, PASSING)("neutral", 0, "down", "down")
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

    def target(self, ln: Line) -> tuple[float, float, float]:
        """Camera centre x, centre y and view height for a room line."""
        st = self.staging["scenes"][ln.scene]
        sizes, floor = SHOTS[self.shape], st["floor"]
        who = present(self.staging, ln.scene, ln.n, self.lines)
        if ln.camera == "wide" or ln.who not in st["x"] or ln.who not in who:
            xs = [st["x"][w] for w in who] or [self.rooms[st["room"]].width / 2]
            return (min(xs) + max(xs)) / 2, floor - sizes["wide"] / 2 + 40, sizes["wide"]
        h = self.stands(ln.who)
        x = st["x"][ln.who]
        if ln.camera == "cut_zoom":
            return x, floor - h * 0.86, sizes["close"]
        return x, floor - h * 0.62, sizes["medium"]

    def rest_target(self, ln: Line) -> tuple[float, float, float]:
        """Where the camera looks in the pause after a line: the one face that reacts, or everyone still in the room."""
        st, sizes = self.staging["scenes"][ln.scene], SHOTS[self.shape]
        who = present(self.staging, ln.scene, ln.n, self.lines, after=True)
        faces = [w for w in ln.reactions if w in who]
        if len(faces) == 1 or faces and self.shape == "vertical":  # a 9:16 frame cannot hold the whole room
            return st["x"][faces[0]], st["floor"] - self.stands(faces[0]) * 0.7, sizes["medium"] * 0.8
        xs = [st["x"][w] for w in who] or [self.rooms[st["room"]].width / 2]
        return (min(xs) + max(xs)) / 2, st["floor"] - sizes["wide"] / 2 + 40, sizes["wide"]

    def cuts_in(self, ln: Line) -> bool:
        """A line that starts with a hard cut: a punchline, or the room changed while the camera was elsewhere."""
        before = self.lines[ln.n - 1] if ln.n else None
        return ln.camera == "cut_zoom" or ln.moves[0] or before is not None and (before.moves[1] or bool(before.show))

    def camera(self, t: float) -> tuple[float, float, float]:
        ln = self.line_at(t)
        if ln.resting(t):
            x, y, vh = self.rest_target(ln)
            return x, y, vh * (1 - 0.05 * min(1.0, (t - ln.end - CUT) / ln.pause))
        goal = self.target(ln)
        prev = next((p for p in reversed(self.lines[: ln.n]) if p.scene == ln.scene and self.view(p) == "room"), None)
        k = min(1.0, max(0.0, (t - ln.start) / max(0.1, ln.end - ln.start + GAP)))  # 0 before the line starts
        if self.cuts_in(ln) or prev is None or self.view(self.lines[ln.n - 1]) != "room":
            return goal[0], goal[1], goal[2] * (1 - 0.06 * k)  # hard cut, then a slow push in
        a = self.camera(ln.start - 1e-3) if prev.n == ln.n - 1 else self.target(prev)
        e = ease((t - ln.start) / PAN)
        return tuple(p + (g - p) * e for p, g in zip(a, goal))

    def mouth(self, key: str, ln: Line, t: float, f: int) -> int:
        if key != ln.who or not ln.start <= t <= ln.end:
            return 0
        return min(3, int(self.loud[min(f, len(self.loud) - 1)] * 3.2))

    def room_frame(self, ln: Line, t: float, f: int) -> Image.Image:
        st = self.staging["scenes"][ln.scene]
        room = self.rooms[st["room"]]
        w, h = self.size
        cx, cy, vh = self.camera(t)
        vh = min(vh, room.height, room.width * h / w)  # the wide shot must not be wider than the painted room
        vw = vh * w / h
        mid = room.width / 2
        bx = min(max(mid + (cx - mid) * DEPTH, vw / 2), room.width - vw / 2)
        by = min(max(cy, vh / 2), room.height - vh / 2)
        frame = room.resize((w, h), Image.BILINEAR, box=(bx - vw / 2, by - vh / 2, bx + vw / 2, by + vh / 2)).convert("RGBA")
        k = h / vh
        left, top = cx - vw / 2, by - vh / 2
        self.pass_by(frame, ln, t, (left, top, k))
        for i, (key, state) in enumerate(self.people(ln, t, f)):
            spr = self.sprite(key, *state, *self.where(key, ln.scene, st))
            breath = 4 * math.sin(2 * math.pi * t / 3.1 + i)
            sx = (st["x"][key] - spr.width / 2 - left) * k
            sy = (st["floor"] - spr.height + breath - top) * k
            sd = stage.shadow(self.stands(key) * .36 if self.cast["characters"][key].get("stands") else spr.width * 0.8)
            lay(frame, sd, (st["x"][key] - left) * k - sd.width * k / 2, (st["floor"] - 40 - top) * k, k)
            lay(frame, spr, sx, sy, k)
        return air.over(frame, self.weather(ln.scene), f)

    def weather(self, scene: int) -> str:
        """What is in the air of a scene. Fog, dust and smoke that are already drawn into the room as light are not added twice."""
        what = self.ep["scenes"][scene].get("air", "")
        drawn = "--" in self.staging["scenes"][scene]["room"] and any(c.get("drawn") == "model" for c in self.cast["characters"].values())
        return "" if drawn and what in ("fog", "smoke") else what

    def where(self, key: str, scene: int, st: dict) -> tuple[int, bool]:
        """What a person's picture depends on besides face and pose: the scene only if it changes them, and the side they stand on."""
        sc = self.ep["scenes"][scene]
        return (scene if any(sc.get(k) for k in ("time", "look", "wear")) else self.plain), self.turned(key, st)

    def people(self, ln: Line, t: float, f: int) -> list[tuple[str, tuple]]:
        """Who is in the room at frame f, from left to right, each with face, left arm, right arm, mouth and blink."""
        st, rest, out = self.staging["scenes"][ln.scene], ln.resting(t), []
        heard = t >= (ln.end if ln.pause else (ln.start + ln.end) / 2)
        for i, key in enumerate(sorted(present(self.staging, ln.scene, ln.n, self.lines, after=rest), key=lambda q: st["x"][q])):
            expr, la, ra = (ln.expression, "stop" if ln.pose in ("stop", "shrug") else "down", ln.pose) \
                if key == ln.who and not (rest and key in ln.reactions) else last_look(self.lines, key, ln.n, heard)
            out.append((key, (expr, la, ra, self.mouth(key, ln, t, f), (f + 41 * i) % 115 < 4)))
        return out

    def draw_ahead(self, first: int, last: int, log=print) -> None:
        """Draws every picture of the 3D people that frames [first, last) need, in one go: starting Blender for each would take hours."""
        kit = {k for k, c in self.cast["characters"].items() if c.get("drawn") in studio.LOOKS}
        if not kit:
            return
        want: dict[int, tuple] = {}
        for f in range(first, last):
            t = f / FPS
            ln = self.line_at(t)
            view = self.view(ln)
            seen = self.people(ln, t, f) if view == "room" else []
            if view == "call":
                who = self.staging["scenes"][ln.scene]["call"]["who"]
                expr, la, ra = (ln.expression, "down", ln.pose) if ln.who == who else last_look(self.lines, who, ln.n)
                seen = [(who, (expr, la, ra, self.mouth(who, ln, t, f), (f % 115) < 4))]
            for key, state in seen:
                if key in kit:
                    fig = self.figure(key, ln.scene)
                    want.setdefault(id(fig), (fig, set()))[1].add(state)
        jobs = [j for fig, states in want.values() for j in fig.jobs(sorted(states))]
        for n, sc in enumerate(self.ep["scenes"]):
            for i in range(sc.get("crowd", 0)):
                seed = (n * 3 + i) % 8
                jobs += studio.ModelFigure(self.show_dir, f"_passer-{seed}", recipes.passer_by(100 + seed),
                                           self.cast["characters"][min(kit)]["drawn"], turn=PASSING).jobs([("neutral", "down", "down", 0, False)])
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
    def insert(self, n: int) -> Image.Image:
        """What fills the screen in the pause after line n. A message's words are added with the captions (see render)."""
        ln = self.lines[n]
        room = self.rooms[self.staging["scenes"][ln.scene]["room"]]
        if "moment" in ln.show:
            return self.moment(n)[0]
        return stage.phone_screen(room, self.size) if "phone" in ln.show else stage.money_screen(room, ln.show["money"], self.size)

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
        t = f / FPS
        ln = self.line_at(t)
        if "moment" in ln.show and ln.resting(t):
            shots = self.moment(ln.n)
            return shots[min(len(shots) - 1, int((t - ln.end - CUT) * 12))]  # drawn at 12 pictures a second
        if ln.show and ln.resting(t):
            return self.insert(ln.n)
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
    wavs = [sorted(a.voices.glob(f"{ln.n:02d}_*.wav"))[-1] for ln in lines]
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
