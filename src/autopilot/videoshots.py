"""Moving shots: one approved picture of the long video turned into a short AI video clip, directed and judged.

Used by the Improve shots page (autopilot.improve), never during the free run. For each shot:
1. The first frame is the picture the free video shows (or a picture changed on request), cropped as the video shows it and
   framed to 16:9, so the clip starts exactly where the still did.
2. A director looks at that frame, what is said over it and the shots either side, and writes the shot: one motion that suits
   the line, one camera move the picture's depth allows, the picture's own lens and light, and what must not change. It can
   also say the picture should stay still (text-heavy, a flat diagram, a crowd), and that answer is kept, so no money is spent.
3. The video AI makes the clip. A clip that is too short or shows a black frame is refused.
4. A judge looks at frames across the clip beside the first frame and answers fixed questions (did anything melt, appear or
   change identity; is there visible motion; does it match the line). A clip that fails gets one more try with the judge's
   corrected prompt; then the picture stays. Clips the judge could not look at are kept and marked unchecked.

Every paid job goes through media.Jobs with an identity made of the frame's hash, the length, the prompt and the attempt, so a
rerun or a crash never pays twice, and the director's answers are kept by frame so a rerun asks for the same clip.
"""
import hashlib
import json
import math
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from autopilot import catalog, media, trace
from autopilot.render import STILLS

MIN_SECONDS = 3.0  # shorter shots stay still: a moving shot needs time to be seen
PASS = 4  # the judge's overall score (1..5) a clip needs, with no failed check
CAMERAS = ("slow push in", "slow pull out", "gentle pan left", "gentle pan right", "slow tilt up", "slow tilt down",
           "slow orbit around the subject", "locked-off camera")
FLAT = ("slow push in", "slow pull out", "locked-off camera")  # all a flat picture (a painting, a document, a diagram) allows

DIRECTOR = """You are the director of photography on a documentary series. The picture attached is the approved first frame of
one shot; an AI video model will animate it for {seconds} seconds while the narrator says: "{said}"

This shot is {role}. The shot before shows: {before}. The shot after shows: {after}. The video is about: {topic}.

Direct the shot so it looks filmed, not generated:
- Look at the picture itself. Name its real subject and depth: a deep scene (a landscape, a street, a room) allows any slow move;
  a flat one (a painting, a map, a document, a diagram, a poster) allows only a slow push in, a slow pull out or a locked-off camera.
- Give ONE natural motion that belongs in this picture and suits the line: water, clouds, smoke, light, leaves, dust, flags, a
  slow gesture by someone already there. Small motion with parallax looks real; big motion breaks.
- Give ONE camera move from: {cameras}. It runs the whole {seconds} seconds and ends on a framing that holds.
- {role_note}
- Keep the picture's own lens, light, colours, time of day and medium (a photo stays a photo, an engraving stays an engraving).
- Never add people, faces, hands, animals, text, logos or objects that are not in the picture. Real people keep their faces;
  real buildings and places keep their shape. No cuts, no zooms that crop the subject out, no morphing.
- If the picture would animate badly (readable text, a crowd, close-up faces of real people, a dense diagram, a screenshot),
  say so: the picture then stays still, which is better than a broken clip.

Answer with JSON only: {{"animate": true or false, "why": "<one short reason>", "depth": "deep" or "flat",
"camera": "<one camera move>", "prompt": "<under 60 words: the subject, its one motion, the camera move over {seconds} seconds,
the look to keep>", "negative": "<under 25 words: what must not happen>"}}"""

JUDGE = """You check one AI video shot for a documentary. The FIRST picture is the approved still the shot was made from; the
others are frames taken across the finished clip, in order. The shot was asked to show: {prompt}
The narrator says over it: "{said}"

Answer each check with true or false:
- "identity_kept": every subject, person, building and object in the still is still the same one in every frame
- "nothing_added": no new people, faces, limbs, animals, objects, text or logos appear
- "no_warping": no melting, stretching, flicker or shapes that bend unnaturally
- "moves": there is visible, natural motion (a clip that is almost a still picture fails this)
- "matches": the motion and camera match what was asked, and nothing in the clip contradicts what the narrator says
- "no_black": no frame is black, blank or broken

Then score the whole clip 1 to 5 (5: belongs in a professional documentary; 4: good, nothing a viewer would notice; 3: something
looks off; 2: clearly broken; 1: unusable). When any check fails or the score is under 4, write a corrected prompt that avoids
the problem.

Answer with JSON only: {{"identity_kept": true, "nothing_added": true, "no_warping": true, "moves": true, "matches": true,
"no_black": true, "score": <1-5>, "problems": "<what is wrong, or empty>", "better_prompt": "<a corrected prompt, or empty>"}}"""

CHECKS = ("identity_kept", "nothing_added", "no_warping", "moves", "matches", "no_black")
ROLES = {
    "opening": ("the opening shot of the whole video", "Open the video: an establishing move that draws the viewer in."),
    "closing": ("the closing shot of the whole video", "Close the video: a resolving move, usually a slow pull out, that settles."),
    "section": ("the first shot of a new part of the video", "Start a new part: a clear, confident move that sets the scene."),
}


@dataclass
class Planned:
    index: int
    why: str  # "opening", "closing", "weak", "section", "rest"
    seconds: int
    fresh: bool = False  # the picture was a stand-in, or the shot is a stock clip


def _key(shot) -> tuple[float, float]:
    return round(shot.start, 2), round(shot.end, 2)


def _json(text: str) -> dict:
    from autopilot.providers import _json_text
    return json.loads(_json_text(text))


def plan(shots: list, mode: str, picks=(), sections=(), seconds_range=(3, 10)) -> list[Planned]:
    """Which shots can move, most important first. "key": the opening, the ending, the weak pictures (stand-ins and pictures the
    judge scored 3 or less) and each section's first shot; "all": every picture and stock clip after them. `picks` are the picture
    judge's notes (pipeline._Pick); `sections` the start times of the sections. Maps, data scenes and short shots never move."""
    if mode not in ("key", "all"):
        return []
    low, high = seconds_range
    note = {_key(p.shot): p for p in picks}

    def weak(i: int) -> bool:
        p = note.get(_key(shots[i]))
        how = str(getattr(p, "source", "") or "")
        return bool(p and (p.kind or (p.score is not None and p.score <= 3) or "fallback" in how or "bank" in how or "shown again" in how))

    def able(i: int, s) -> bool:
        if s.clip is None or s.kind in ("map", "data") or str(s.description).lower().startswith("map:") or s.end - s.start < MIN_SECONDS:
            return False
        if s.end - s.start > high:  # longer than the model makes: the clip would freeze on its last frame
            return False
        return Path(s.clip).suffix.lower() in STILLS or mode == "all" or weak(i)  # a stock clip is replaced only in "all", or when weak

    ok = [i for i, s in enumerate(shots) if able(i, s)]
    if not ok:
        return []
    order: list[tuple[int, str]] = [(ok[0], "opening")]
    if ok[-1] != ok[0]:
        order.append((ok[-1], "closing"))
    order += [(i, "weak") for i in ok if weak(i)]
    order += [(i, "section") for i in ok if any(abs(shots[i].start - a) < 0.6 for a in sections)]
    if mode == "all":
        order += [(i, "rest") for i in sorted(ok, key=lambda i: shots[i].end - shots[i].start, reverse=True)]
    seen, out = set(), []
    for i, why in order:
        if i in seen:
            continue
        seen.add(i)
        s = shots[i]
        out.append(Planned(i, why, seconds_for(s.end - s.start, (low, high)), weak(i) or Path(s.clip).suffix.lower() not in STILLS))
    return out


def seconds_for(length: float, span=(3, 10), allowed: list[int] | None = None) -> int:
    """The clip length to ask for: at least the shot's length, within what the model makes; snapped up to an allowed length."""
    want = int(min(max(math.ceil(length - 1e-6), span[0]), span[1]))
    if allowed:
        bigger = sorted(a for a in allowed if a >= want)
        return bigger[0] if bigger else max(allowed)
    return want


def first_frame(clip: Path, crop=None, offset: float = 0.0) -> bytes:
    """The shot's first frame as the video shows it: cropped, filled to 16:9 at 1920x1080, as JPEG bytes."""
    from autopilot.checks import ffmpeg_exe
    vf = []
    if crop:
        x, y, w, h = crop
        vf.append(f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y}")
    vf += ["scale=1920:1080:force_original_aspect_ratio=increase", "crop=1920:1080"]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "first.jpg"
        cmd = [ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        if Path(clip).suffix.lower() not in STILLS:
            cmd += ["-ss", f"{offset:.2f}"]
        subprocess.run([*cmd, "-i", str(clip), "-frames:v", "1", "-vf", ",".join(vf), "-q:v", "2", str(out)],
                       capture_output=True, timeout=120)
        if not out.exists() or out.stat().st_size == 0:
            raise media.MediaError("the first frame could not be made")
        return out.read_bytes()


def frames_of(clip: Path, seconds: float, count: int = 5) -> list[bytes]:
    """`count` JPEG frames spread across the clip, from just after the start to just before the end; [] when unreadable."""
    from autopilot.checks import ffmpeg_exe
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for n in range(count):
            at = max(0.05, seconds * (0.05 + 0.9 * n / max(count - 1, 1)))
            path = Path(tmp) / f"{n}.jpg"
            try:
                subprocess.run([ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(clip),
                                "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(path)], capture_output=True, timeout=60)
                if path.exists() and path.stat().st_size > 1000:
                    out.append(path.read_bytes())
            except (OSError, subprocess.SubprocessError):
                pass
    return out


def clip_seconds(path: Path) -> float:
    try:
        from autopilot.qa import _duration
        return float(_duration(path))
    except Exception:
        return 0.0


class Mover:
    """Makes moving shots with one video AI. `see` is the vision AI that directs and judges (complete_images(prompt, jpegs));
    without it each shot gets a careful plain prompt and is marked unchecked."""

    def __init__(self, ai: str, key: str, client, cache: Path, see=None, jobs=None, seconds_of=clip_seconds, dark=None, frames=frames_of):
        self.ai, self.key, self.client, self.cache, self.see = ai, key, client, cache, see
        self.provider, _, self.model = ai.partition(":")
        self.entry = catalog.model(ai) or {}
        self.fields = self.entry.get("fields") or {"image": "image_url", "prompt": "prompt", "seconds": "duration"}
        self.span = tuple((self.entry.get("seconds") or [3, 10])[:2])
        self.allowed = self.entry.get("durations")
        self.jobs = jobs or media.Jobs(cache / "jobs", client)
        self.seconds_of, self.frames = seconds_of, frames
        if dark is None:
            from autopilot.footage import is_dark_clip as dark
        self.dark = dark

    def seconds(self, length: float) -> int:
        return seconds_for(length, self.span, self.allowed)

    def price(self, seconds: int, image_url: str = "") -> float | None:
        """One clip of this length, in US dollars, before anything is sent: the price list, else the service's own quote for a
        real uploaded frame (`image_url`; uploading is free)."""
        per = (self.entry.get("price") or {}).get("per_second")
        if per is not None:
            return round(per * seconds, 4)
        if not image_url:
            return None
        return media.estimate(self.provider, self.key, self.model, self._body(image_url, "A slow push in.", "", seconds), self.client)

    def _body(self, image_url: str, prompt: str, negative: str, seconds: int) -> dict:
        body = {self.fields["image"]: image_url, self.fields.get("prompt", "prompt"): prompt[:2000]}
        if self.fields.get("seconds"):
            body[self.fields["seconds"]] = seconds
        if self.fields.get("negative") and negative:
            body[self.fields["negative"]] = negative[:500]
        return body

    def direct(self, frame: bytes, seconds: int, said: str, role: str, before: str, after: str, topic: str) -> dict:
        """The director's answer for this frame, kept by the frame's hash so a rerun asks for the same clip."""
        note = self.cache / "directions" / f"{hashlib.sha256(frame).hexdigest()[:24]}-{seconds}-{role}.json"
        try:
            return json.loads(note.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        plain = {"animate": True, "why": "", "depth": "flat", "camera": "slow push in",
                 "prompt": f"The scene in the picture, with gentle natural motion. Slow push in over {seconds} seconds. Keep the picture's look.",
                 "negative": "new people, faces, text, logos, morphing, warping, cuts"}
        if self.see is None:
            return plain
        name, line = ROLES.get(role, ("a shot inside a part of the video", "Serve the line: the move should feel motivated, never decorative."))
        try:
            with trace.doing("Direct a moving shot"):
                got = _json(self.see.complete_images(DIRECTOR.format(
                    seconds=seconds, said=said[:300] or "(no words over this shot)", role=name, role_note=line, before=before[:120] or "nothing",
                    after=after[:120] or "nothing", topic=topic[:200] or "the topic", cameras="; ".join(CAMERAS)), [frame]))
        except Exception as e:
            print(f"Shot director failed ({type(e).__name__}: {str(e)[:120]}); a plain prompt is used")
            return plain
        d = {"animate": got.get("animate") is not False, "why": str(got.get("why", ""))[:200], "depth": "flat" if got.get("depth") == "flat" else "deep",
             "camera": got.get("camera") if got.get("camera") in CAMERAS else "slow push in",
             "prompt": str(got.get("prompt") or plain["prompt"]).strip()[:600], "negative": str(got.get("negative") or plain["negative"]).strip()[:300]}
        if d["depth"] == "flat" and d["camera"] not in FLAT:
            d["camera"] = "slow push in"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(json.dumps(d), encoding="utf-8")
        return d

    def _make(self, frame: bytes, prompt: str, negative: str, seconds: int, length: float, attempt: int) -> Path:
        identity = hashlib.sha256(frame + f"|{seconds}|{prompt}|{negative}|{attempt}".encode()).hexdigest()

        def body():
            url = media.upload(self.provider, self.key, frame, "image/jpeg", self.client)
            return self._body(url, prompt, negative, seconds)

        clip = self.jobs.run(self.provider, self.key, self.model, body, "video", self.cache / "ai-video", role="Make a moving shot",
                             seconds=seconds, identity=identity)
        got = self.seconds_of(clip)
        if got and got + 0.05 < min(length, seconds):
            raise media.MediaError(f"the clip is {got:.1f} s, shorter than the {length:.1f} s shot (paid, not used)")
        if self.dark(clip, got or seconds):
            raise media.MediaError("the clip shows a black frame (paid, not used)")
        return clip

    def judge(self, clip: Path, frame: bytes, prompt: str, seconds: float, said: str = "") -> dict:
        """{"passed": bool | None (None: not looked at), "problems": str, "better_prompt": str, "score": int}"""
        if self.see is None:
            return {"passed": None, "problems": "", "better_prompt": "", "score": 0}
        seen = self.frames(clip, seconds)
        if not seen:
            return {"passed": None, "problems": "the frames could not be read", "better_prompt": "", "score": 0}
        try:
            with trace.doing("Check a moving shot"):
                v = _json(self.see.complete_images(JUDGE.format(prompt=prompt, said=said[:300] or "(nothing)"), [frame, *seen]))
        except Exception as e:
            return {"passed": None, "problems": f"the judge failed ({type(e).__name__})", "better_prompt": "", "score": 0}
        try:
            score = int(v.get("score", 0))
        except (TypeError, ValueError):
            score = 0
        failed = [c for c in CHECKS if v.get(c) is False]
        return {"passed": score >= PASS and not failed, "score": score, "better_prompt": str(v.get("better_prompt") or "").strip()[:600],
                "problems": (str(v.get("problems") or "") or ", ".join(failed))[:300]}

    def move(self, frame: bytes, length: float, said: str = "", role: str = "", before: str = "", after: str = "", topic: str = "") -> dict:
        """{"clip": Path | None, "status": "made" | "unchecked" | "kept" | "failed", "note": str, "tries": int}. "kept": the director
        chose to keep the picture still (nothing paid); "failed": the picture stays."""
        seconds = self.seconds(length)
        d = self.direct(frame, seconds, said, role, before, after, topic)
        if not d["animate"]:
            return {"clip": None, "status": "kept", "note": f"kept still: {d['why'] or 'it would not move well'}", "tries": 0}
        prompt = f"{d['prompt']} Camera: {d['camera']}, over {seconds} seconds."
        negative = d["negative"]  # sent only where the model has a field for it: named in the prompt, video models tend to draw it
        tries, last = 0, ""
        for attempt in (1, 2):
            tries += 1
            try:
                clip = self._make(frame, prompt, negative, seconds, length, attempt)
            except media.MediaError as e:
                return {"clip": None, "status": "failed", "note": str(e)[:300], "tries": tries}
            v = self.judge(clip, frame, prompt, seconds, said)
            if v["passed"] is None:
                return {"clip": clip, "status": "unchecked", "note": v["problems"] or "not checked by an AI", "tries": tries}
            if v["passed"]:
                return {"clip": clip, "status": "made", "note": "", "tries": tries}
            last = v["problems"]
            if not v["better_prompt"]:
                break
            prompt = f"{v['better_prompt']} Camera: {d['camera']}, over {seconds} seconds."
        return {"clip": None, "status": "failed", "note": f"the judge turned it down: {last}"[:300], "tries": tries}
