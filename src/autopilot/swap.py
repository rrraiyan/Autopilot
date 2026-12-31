"""Free fixes on the Fix scenes page: a scene's picture swapped for another one the engine finds, or for one the owner uploaded.
Nothing here is paid. The words, the voice and the timing stay; only what is on screen during one shot changes, and the credits
are written again to match (autopilot.improve puts the new shots into the video).

A swap is {"kind": "find", "words": "...", "n": 1} (n counts the tries on that shot, so asking again looks for yet another one) or
{"kind": "own", "key": "videos/12/own/3-ab12.jpg", "credit": "who made it"}.
"""
import hashlib
import json
import re
import subprocess
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from autopilot import media, rebuild
from autopilot.models import Clip
from autopilot.package import credit_lines, footage_block
from autopilot.render import STILLS, Shot

VIDEOS = (".mp4", ".mov", ".webm")
PICTURES = (".jpg", ".jpeg", ".png", ".webp")
MIN_PICTURE = 640  # pixels on the long side: anything smaller is a blur on a 1080p frame
MAX_PIXELS = 100_000_000  # a picture larger than this is refused before it is unpacked
TRIES = 3  # rounds of candidates, when earlier ones turn out to be pictures the video already has
SPARE = 0.6  # seconds past the shot's end a clip must run: a cross-fade shows it a little longer
KINDS = ("find", "own")


def clean(swap) -> dict | None:
    """A swap as it is stored and compared, or None when there is none."""
    if not isinstance(swap, dict) or swap.get("kind") not in KINDS:
        return None
    if swap["kind"] == "find":
        return {"kind": "find", "words": str(swap.get("words") or "").strip(), "n": int(swap.get("n") or 1)}
    return {"kind": "own", "key": str(swap.get("key") or ""), "credit": str(swap.get("credit") or "").strip()}


def ident(swap: dict) -> str:
    return json.dumps(clean(swap), sort_keys=True, ensure_ascii=False)


def _digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# --- the owner's own picture or clip ---

def prepare(src: Path, length: float, folder: Path) -> Path:
    """An upload as the renderer takes it: a picture as an upright JPEG, a clip as H.264 without its sound, cut to what the shot
    needs. Raises MediaError, in words the owner can act on, when it can't be used."""
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"own-{_digest(src)[:16]}"
    return _picture(src, out.with_suffix(".jpg")) if src.suffix.lower() in PICTURES else _clip(src, length, out.with_suffix(".mp4"))


def _picture(src: Path, out: Path) -> Path:
    from PIL import Image, ImageOps
    try:
        with Image.open(src) as im:
            if im.width * im.height > MAX_PIXELS:
                raise media.MediaError("your picture is too large; send one under 100 megapixels")
            upright = ImageOps.exif_transpose(im)
            if upright.mode in ("RGBA", "LA", "P"):  # see-through parts become white, not black
                upright = upright.convert("RGBA")
                back = Image.new("RGBA", upright.size, "white")
                upright = Image.alpha_composite(back, upright)
            upright = upright.convert("RGB")
    except media.MediaError:
        raise
    except Exception as e:
        raise media.MediaError("your picture could not be opened; send a JPG, PNG or WebP") from e
    if max(upright.size) < MIN_PICTURE:
        raise media.MediaError(f"your picture is only {upright.width} by {upright.height} pixels and would look blurred; send a larger one")
    upright.thumbnail((3840, 3840))
    upright.save(out, "JPEG", quality=93)
    return out


def _clip(src: Path, length: float, out: Path) -> Path:
    from autopilot.checks import ffmpeg_exe
    need = length + SPARE
    try:
        done = subprocess.run(
            [ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-protocol_whitelist", "file,pipe", "-i", str(src), "-t", f"{need + 0.4:.3f}", "-an", "-sn", "-dn", "-map", "0:v:0",
             "-vf", "scale='trunc(min(1920,iw)/2)*2':-2,fps=30,setsar=1", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(out)],
            capture_output=True, timeout=600)
        seconds = seconds_of(out) if done.returncode == 0 else 0.0
    except (OSError, subprocess.SubprocessError):
        seconds = 0.0
    if not seconds:
        raise media.MediaError("your clip could not be opened; send an MP4, MOV or WebM")
    if seconds + 0.1 < length:  # it would freeze on its last frame
        raise media.MediaError(f"your clip is {seconds:.1f} seconds and this scene is {length:.1f}; send a longer one")
    return out


def seconds_of(clip: Path) -> float:
    """How long a clip plays, from its frames; 0.0 when it can't be read."""
    from autopilot.checks import ffmpeg_exe
    r = subprocess.run([ffmpeg_exe(), "-nostdin", "-hide_banner", "-i", str(clip), "-map", "0:v:0", "-f", "null", "-progress", "pipe:1", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    times = [line.partition("=")[2] for line in r.stdout.splitlines() if line.startswith("out_time_us=")]
    return int(times[-1]) / 1e6 if times and times[-1].lstrip("-").isdigit() else 0.0


# --- another picture, found the way the video's own pictures were ---

class Finder:
    """Finds another picture for a shot with the video maker's own searches and checks: the picture must fit the words searched
    for, and the picture judge compares the candidates against what is said. One at a time, so two shots never get the same one."""

    def __init__(self, find, find_image, find_ai, judge, tall: bool = False):
        self.find, self.find_image, self.find_ai, self.judge = find, find_image, find_ai, judge

    def another(self, kit: dict, i: int, words: str, said: str, tried: list[dict]) -> dict:
        """{"clip": Clip | None, "shot": Shot | None, "status", "note"}. `tried` are the pictures this shot had in earlier tries."""
        from autopilot import pipeline
        shots, about = kit["shots"], kit["about"]
        shot = shots[i]
        description = words or shot.description
        wanted = pipeline._words(description)
        if not wanted:
            return _none("write what to look for, in English" if words else "write what to look for: this scene has no search words of its own")
        avoid = tuple(about[i].get("avoid") or ()) if not words else ()
        named = pipeline._names(description) if words else description[:1].isupper() or pipeline._names(description)
        names = pipeline._words(" ".join(_capitals(description))) if named else set()
        footage = pipeline._Footage(self.find, self.find_image, None, self.find_ai, avoid={description: list(avoid)})
        footage.used = {a["name"] for a in about if a.get("name")} | {t["name"] for t in tried if t.get("name")} | set(kit.get("taken", ()))
        seen = {_digest(s.clip) for s in shots if s.clip is not None} | {t["sha"] for t in tried if t.get("sha")}
        length = shot.end - shot.start
        pick = pipeline._Pick(replace(shot, clip=shot.clip or Path("card")), description, said, avoid, wanted, names, named)
        found: list[Clip] = []
        looser = [pick.names - pipeline._words(_capitals(description)[0])] if words and len(pick.names) > 1 else []
        for _ in range(TRIES + len(looser)):
            fresh = footage.candidates(pick, None, None)
            if not fresh:
                if not looser:
                    break
                pick.names = looser.pop()  # a sentence typed with a capital first letter: that word need not be a name
                continue
            footage.used |= {c.path.name for c in fresh}
            found += [c for c in fresh if _digest(c.path) not in seen and (c.path.suffix.lower() in STILLS or (c.seconds or 10.0) >= length + SPARE)]
            if found:
                break
        if not found:
            return _none("no other fitting picture was found; try other words, or upload your own")
        pictures = [(c, pipeline._thumb(c.path, 0.5)) for c in found]
        pictures = [(c, j) for c, j in pictures if j]
        if not pictures:
            return _none("the pictures found could not be opened; try other words")
        topic = kit["topic"]
        best = self.judge.choose(topic, said, description, [j for _, j in pictures]) if self.judge is not None else None
        checked = self.judge is not None and not self.judge.skipped
        note, status = "", "made"
        if best is None and not words and checked:
            return _none("the pictures found did not fit what is said; write what to look for, or upload your own")
        if best is None:  # the owner's own words, or no judge to ask: the closest match to the words, said to be unchecked
            best, status, note = 0, "unchecked", "the picture check could not confirm that it fits what is said" if checked else "the picture check could not be reached"
        clip = pictures[best][0]
        return {"clip": clip, "shot": footage.swap(pick, clip), "status": status, "note": note}


def _capitals(text: str) -> list[str]:
    return [w for w in re.findall(r"[A-Za-z']+", text) if w[0].isupper()]


def _none(note: str) -> dict:
    return {"clip": None, "shot": None, "status": "failed", "note": note}


# --- making the asked swaps ---

def make(kit: dict, asks: list[dict], rows: dict[int, dict], store, finder: Finder | None, own: Callable[[str], Path | None], work: Path) -> tuple[dict[int, Shot], dict[int, dict]]:
    """(the new shot of every swap that worked, the outcome of every swap), by shot. `own(key)` gives the uploaded file."""
    new, outcomes = {}, {}
    kit["taken"] = set()
    for ask in asks:
        i, swap = int(ask["i"]), clean(ask.get("swap"))
        if swap is None or i not in rows or i >= len(kit["shots"]):
            continue
        shot = kit["shots"][i]
        got = store.get("swap", i, ident(swap))
        if got is None:
            got = _make_one(kit, i, swap, rows[i], store, finder, own, work)
        path, outcome = got
        outcomes[i] = outcome
        if path is not None:
            kit["taken"].add(outcome.get("name") or "")
            new[i] = replace(shot, clip=path, crop=None, offset=float(outcome.get("offset") or 0.0), replay_move="",
                             description=swap.get("words") or shot.description, kind="photo" if path.suffix.lower() in STILLS else "video")
    return new, outcomes


def _make_one(kit, i, swap, row, store, finder, own, work) -> tuple[Path | None, dict]:
    shot = kit["shots"][i]
    if swap["kind"] == "own":
        try:
            src = own(swap["key"])
            if src is None:
                raise media.MediaError("your file could not be read back; upload it again")
            path = prepare(src, shot.end - shot.start, work)
        except media.MediaError as e:
            return None, {"status": "failed", "note": str(e)[:300]}
        outcome = {"status": "made", "note": "", "name": path.name, "author": swap["credit"], "page_url": "", "sha": _digest(path)}
    else:
        if finder is None:
            return None, {"status": "failed", "note": "the picture search could not be started"}
        try:
            got = finder.another(kit, i, swap["words"], row.get("said", ""), store.outcomes("swap", i))
        except Exception as e:  # one search that breaks must not cost the other scenes their fixes
            print(f"Picture search for shot {i} failed ({type(e).__name__}: {str(e)[:160]})")
            got = _none("the picture search stopped; try again")
        if got["clip"] is None:
            return None, {"status": got["status"], "note": got["note"]}
        clip = got["clip"]
        path = clip.path
        outcome = {"status": got["status"], "note": got["note"], "name": path.name, "author": clip.author, "page_url": clip.page_url,
                   "sha": _digest(path), "offset": got["shot"].offset}
    return store.put("swap", i, ident(swap), path, outcome), outcome


# --- the credits ---

def credits(kit: dict, outcomes: dict[int, dict], room: int) -> dict:
    """The credits after the swaps: {"before": the block the package was written with, "after": the block now, "add": the new lines}.
    A swapped-out picture loses its credit only when nothing else in the package shows it. Kits saved before credits were kept
    have only "add", so nothing owed is ever dropped."""
    new = [Clip(Path(o.get("name") or "own"), o.get("page_url") or "", o.get("author") or "") for _, o in sorted(outcomes.items())]
    listed = kit.get("credits")
    out = {"add": credit_lines(new)}
    if listed is None:
        return out
    left = {a.get("name") for j, a in enumerate(kit["about"]) if j not in outcomes}
    was = {kit["about"][j].get("name") for j in outcomes}
    clip = lambda c: Clip(Path(c["name"]), c["page_url"], c["author"])
    kept = [clip(c) for c in listed if c.get("keep") or c["name"] not in was or c["name"] in left]
    return {**out, "before": footage_block(credit_lines([clip(c) for c in listed]), room), "after": footage_block(credit_lines(kept + new), room)}


def thumb(shot: Shot, out: Path) -> bool:
    return rebuild._thumb(Path(shot.clip), out, shot.crop, shot.offset)
