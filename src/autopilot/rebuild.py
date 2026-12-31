"""The kit that lets a finished long video be rebuilt with some of its shots improved, and the rebuild itself.

The free run saves, beside the package, everything the long video was rendered from: the finished narration (voice and music),
when every word is said, the section bounds, the on-screen text, and every shot with its picture or clip. It also writes the
offer for the Fix scenes page: one row per shot that can be improved, with what is said over it, why it is a key moment, and
a small picture. Nothing here is paid and nothing changes the free video.

A later run (python -m autopilot.improve) changes only the shots that were asked for and renders the long video again from the
same narration and timing, so the words, captions, music and every other shot stay exactly as they were.

    improve/kit.json        the timeline: bounds, sentences with word times, overlays, shots (file names inside improve/files)
    improve/narration.flac  the finished narration, music mixed in
    improve/files/          every picture and clip the long video uses, once each
    improve/plan.json       the offer: rows the Fix scenes page shows
    improve/thumbs/         one small picture per row
"""
import json
import shutil
import subprocess
from dataclasses import asdict, replace
from pathlib import Path

from autopilot import captions
from autopilot.align import Word
from autopilot.render import STILLS, Overlay, Shot
from autopilot.timeline import Spoken

FOLDER = "improve"
KIT_VERSION = 1
MIN_MOVE = 3.0  # shorter shots can be changed, not moved: a moving shot needs time to be seen


def _thumb(src: Path, out: Path, crop=None, offset: float = 0.0) -> bool:
    """A 320-pixel-wide JPEG of a picture, or of a clip at the moment the video shows it."""
    from autopilot.checks import ffmpeg_exe
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = "scale=320:-2"
    if crop:
        x, y, w, h = crop
        vf = f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y}," + vf
    try:
        seek = [] if Path(src).suffix.lower() in STILLS else ["-ss", f"{offset:.2f}"]
        subprocess.run([ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *seek, "-i", str(src), "-frames:v", "1",
                        "-vf", vf, "-q:v", "5", str(out)], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.exists() and out.stat().st_size > 0


def _key(shot) -> tuple[float, float]:
    return round(shot.start, 2), round(shot.end, 2)


def _audio(narration: Path, out: Path) -> None:
    """The finished narration, losslessly compressed (a third of the size); a plain copy when it can't be compressed."""
    from autopilot.checks import ffmpeg_exe
    try:
        subprocess.run([ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(narration), "-c:a", "flac", str(out)],
                       capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        pass
    if not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        shutil.copy2(narration, out.with_suffix(narration.suffix))


def _said(spoken, shot) -> str:
    """The sentences heard while the shot is on screen."""
    return " ".join(x.text for x in spoken if x.start < shot.end and x.end > shot.start)[:300]


def offer(shots: list[Shot], picks, sections: list[float], spoken=()) -> list[dict]:
    """The rows of the Fix scenes page, in time order: every shot, except maps and data scenes, which are drawn from real
    data. A shot left with a plain card is a row too (`card`): it can be given a picture. `key` marks the key moments, ticked at first: the opening, the ending, the weakest pictures and
    each section's first shot."""
    from autopilot.videoshots import plan
    note = {_key(p.shot): p for p in picks}
    ranked = {p.index: p for p in plan(shots, "all", picks, sections)}
    key = {p.index for p in plan(shots, "key", picks, sections)}
    rows = []
    for i, s in enumerate(shots):
        if s.kind in ("map", "data") or str(s.description).lower().startswith("map:"):
            continue
        p = note.get(_key(s))
        why = ranked[i].why if i in ranked else ""
        if s.clip is None:  # no picture was found for it: it can only be given one
            rows.append({"i": i, "start": round(s.start, 2), "end": round(s.end, 2), "said": _said(spoken, s), "shows": "", "still": True,
                         "can_move": False, "key": False, "why": "", "weak": True, "card": True, "thumb": ""})
            continue
        rows.append({
            "i": i, "start": round(s.start, 2), "end": round(s.end, 2), "said": str(getattr(p, "said", "") or _said(spoken, s))[:300],
            "shows": s.description[:200], "still": Path(s.clip).suffix.lower() in STILLS,
            "can_move": i in ranked, "key": i in key, "why": why if i in key else "",
            "weak": bool(i in ranked and ranked[i].fresh and Path(s.clip).suffix.lower() in STILLS), "thumb": f"thumbs/{i}.jpg",
        })
    return rows


def save_kit(folder: Path, narration: Path, spoken: list[Spoken], bounds, shots: list[Shot], overlays: list[Overlay],
             text_overlays: bool, picks, topic: str, moves: list | None = None, clips=()) -> Path:
    """Write the kit and the offer into `folder` (cleared first). `moves` are the camera moves the long video used, one per
    shot (pipeline.long_moves), so the rebuild replays them and every unchanged shot looks exactly as it did. `clips` say who made
    each picture, so swapping one can put the credits right."""
    shutil.rmtree(folder, ignore_errors=True)
    files = folder / "files"
    files.mkdir(parents=True)
    names: dict[Path, str] = {}
    made_by = {Path(c.path): c for c in clips}
    avoid = {_key(p.shot): list(getattr(p, "avoid", ()) or ()) for p in picks}
    saved = []
    for n, s in enumerate(shots):
        name = None
        if s.clip is not None:
            src = Path(s.clip)
            if src not in names:
                names[src] = f"{len(names)}{src.suffix.lower()}"
                shutil.copy2(src, files / names[src])
            name = names[src]
        saved.append({"start": s.start, "end": s.end, "file": name, "offset": s.offset, "description": s.description,
                      "crop": list(s.crop) if s.crop else None, "kind": s.kind, "move": (moves[n] if moves and n < len(moves) else None) or "",
                      **({"name": Path(s.clip).name} if s.clip is not None else {}), **({"avoid": avoid[_key(s)]} if avoid.get(_key(s)) else {}),
                      **({"author": c.author, "page_url": c.page_url} if s.clip is not None and (c := made_by.get(Path(s.clip))) else {})})
    _audio(narration, folder / "narration.flac")
    rows = offer(shots, picks, [a for a, _ in bounds], spoken)
    for r in rows:
        s = shots[r["i"]]
        if s.clip is not None and not _thumb(Path(s.clip), folder / r["thumb"], s.crop, s.offset):
            r["thumb"] = ""
    kit = {
        "version": KIT_VERSION, "topic": topic, "bounds": [list(b) for b in bounds], "text_overlays": text_overlays,
        "look": captions.LOOK["name"], "spoken": [{**asdict(x), "words": [asdict(w) for w in x.words]} for x in spoken],
        "overlays": [asdict(o) for o in overlays], "shots": saved,
    }
    (folder / "kit.json").write_text(json.dumps(kit, ensure_ascii=False), encoding="utf-8")
    (folder / "plan.json").write_text(json.dumps({"version": KIT_VERSION, "rows": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    return folder


def load_kit(folder: Path) -> dict:
    """The kit as render_long takes it: narration, spoken, bounds, shots (with paths inside the kit), overlays, text_overlays."""
    kit = json.loads((folder / "kit.json").read_text(encoding="utf-8"))
    if kit.get("version") != KIT_VERSION:
        raise ValueError(f"this video's kit is version {kit.get('version')}; this build reads version {KIT_VERSION}")
    return {
        "topic": kit.get("topic", ""),
        "narration": next((folder / n for n in ("narration.flac", "narration.wav") if (folder / n).exists()), folder / "narration.flac"),
        "spoken": [Spoken(x["section"], x["text"], x["start"], x["end"], [Word(**w) for w in x.get("words", [])]) for x in kit["spoken"]],
        "bounds": [tuple(b) for b in kit["bounds"]],
        "shots": [Shot(s["start"], s["end"], folder / "files" / s["file"] if s["file"] else None, s["offset"], s["description"],
                       tuple(s["crop"]) if s["crop"] else None, s["kind"], replay_move=s.get("move", "")) for s in kit["shots"]],
        "overlays": [Overlay(**o) for o in kit["overlays"]],
        "text_overlays": kit["text_overlays"],
        "look": kit.get("look"),
        "about": [{k: s.get(k) for k in ("name", "author", "page_url", "avoid")} for s in kit["shots"]],  # all None in kits saved before this
        "credits": _credits(folder),
    }


CREDITS = "credits.json"


def save_credits(folder: Path, clips, elsewhere=()) -> None:
    """Every picture the finished package credits, so the credits can be written again after a swap. `elsewhere` names those also
    shown outside the long video's own shots (a Reel, a Short, behind a data scene): their credit stays whatever is swapped.
    Saved once the whole package is made; without it a swap only adds credits and never takes one away."""
    if (folder / "kit.json").exists():
        (folder / CREDITS).write_text(json.dumps([{"name": Path(c.path).name, "author": c.author, "page_url": c.page_url,
             "keep": Path(c.path).name in elsewhere} for c in clips if c], ensure_ascii=False), encoding="utf-8")


def _credits(folder: Path) -> list[dict] | None:
    try:
        return json.loads((folder / CREDITS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def rebuild_long(kit: dict, changed: dict[int, Shot], work: Path) -> Path:
    """The long video rendered again with the shots in `changed` (shot index -> its new shot) and everything else as it was."""
    from autopilot.pipeline import render_long
    if kit.get("look"):  # the captions are drawn again: in the look the first video had, whatever the channel uses now
        captions.set_look(kit["look"])
    shots = [changed.get(i, s) for i, s in enumerate(kit["shots"])]
    for i, s in changed.items():  # a new shot keeps its place on the timeline whatever it says
        shots[i] = replace(s, start=kit["shots"][i].start, end=kit["shots"][i].end)
    work.mkdir(parents=True, exist_ok=True)
    return render_long(work, kit["narration"], kit["spoken"], kit["bounds"], shots, kit["overlays"], kit["text_overlays"])
