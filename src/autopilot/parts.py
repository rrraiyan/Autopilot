"""What a run has made so far, kept as it goes: the recording, the pictures, which AI did what. The dashboard shows it while the
video is still being made, and a run that stopped is continued from it instead of starting over.

The engine names a folder in AUTOPILOT_PARTS and sends what lands there to the dashboard (engine/saver.py). Without it nothing
is kept, so runs on a computer work as before. Keeping a preview must never stop a run: every function here swallows its errors.

    <folder>/state.json   {"ais": ..., "chosen": ..., "voice": ..., "takes": [...], "scenes": [...], "sources": [...]}
    <folder>/files/       what the page plays and shows: voice.mp3, reels_voice.mp3, take_1.mp3, scenes/000.jpg
    <folder>/voice/       the accepted recordings under their cache names, for Continue

An episode of a show keeps its AIs and the times of its stages here too; its recordings and pictures are in the run's own folder
(sitcom/kept.py). Its steps are programs of their own, so the file is read again whenever another one has written to it."""
import functools
import json
import os
import re
import shutil
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path

FOLDER = "AUTOPILOT_PARTS"
# which choice on the dashboard's AIs page a step of an explainer belongs to; a show's steps carry their name in choices.NAMES
JOB_OF = {"writer": "explainer.write", "checks": "explainer.check", "judge": "explainer.pictures", "Draw a picture": "explainer.draw",
          "Speak the lines": "explainer.voice", "Hear when each word is spoken": "explainer.timing", "Make the music": "explainer.music"}
MAX_TAKES = 6
_lock = threading.RLock()
_state: dict = {}
_of: tuple = ("", 0)  # the folder _state belongs to, and when its file was last written


def folder() -> Path | None:
    return Path(os.environ[FOLDER]) if os.environ.get(FOLDER) else None


def _safe(f):
    @functools.wraps(f)
    def run(*args, **kwargs):
        if folder() is None:
            return None
        try:
            with _lock:
                return f(*args, **kwargs)
        except Exception as e:
            print(f"Preview not kept ({f.__name__}: {type(e).__name__})")
            return None
    return run


def _written() -> int:
    try:
        return (folder() / "state.json").stat().st_mtime_ns
    except OSError:
        return 0


def _now() -> dict:
    global _state, _of
    if _of != (str(folder()), _written()):
        _state, _of = read(folder()), (str(folder()), _written())
    return _state


def read(where: Path) -> dict:
    try:
        return json.loads((where / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def begin(where: Path) -> None:
    """From now on this process, and those it starts, keep what they make in this folder."""
    os.environ[FOLDER] = str(where)


def _for_show() -> bool:
    return os.environ.get("AUTOPILOT_LOG_REF", "")[:2] in ("e:", "s:")


def _job(role: str) -> str | None:
    """Which choice on the dashboard's AIs page a step's AI calls belong to."""
    if not _for_show():
        return JOB_OF.get(role)
    from autopilot.choices import NAMES
    return next((job for job, name in NAMES.items() if name == role), None)


def _save() -> None:
    """state.json, replaced in one go so a reader never sees half of it."""
    global _of
    out = folder()
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / "state.tmp"
    tmp.write_text(json.dumps(_state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(out / "state.json")
    _of = (str(out), _written())


def _mp3(src: Path, name: str) -> str:
    from autopilot.checks import ffmpeg_exe
    dst = folder() / "files" / name
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp.mp3")
    subprocess.run([ffmpeg_exe(), "-y", "-nostdin", "-v", "error", "-i", str(src), "-ac", "1", "-b:a", "96k", str(tmp)], check=True, timeout=300)
    tmp.replace(dst)
    return name


@_safe
def chosen(picks: dict[str, str]) -> None:
    """The AIs picked on the dashboard for this run."""
    _now()["chosen"] = {job: ai for job, ai in picks.items() if job.startswith("show." if _for_show() else "explainer.")}
    _save()


@_safe
def used(role: str, ai: str, ok: bool, why: str = "") -> None:
    """One question to one AI: counted under its step, with the plain reason of the last failure."""
    job = _job(role)
    if job is None:
        return
    row = _now().setdefault("ais", {}).setdefault(job, {}).setdefault(ai, {"ok": 0, "failed": 0})
    row["ok" if ok else "failed"] += 1
    if not ok:
        row["why"] = why
    _save()


@_safe
def not_used(role: str, ai: str, why: str) -> None:
    """An AI that had to hand over. One that was never asked (no key) is listed too, or its absence would go unexplained."""
    job = _job(role)
    if job is None:
        return
    _now().setdefault("ais", {}).setdefault(job, {}).setdefault(ai, {"ok": 0, "failed": 0})["why"] = why
    _save()


@_safe
def stage(key: str, done: bool = False) -> None:
    """An episode's stage begins or is done. One that was finished in an earlier turn keeps its times."""
    rows = _now().setdefault("stages", {})
    if not rows.get(key, {}).get("end"):
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        rows[key] = {**rows.get(key, {"start": at}), "end": at} if done else {"start": at}
        _save()


@_safe
def forget(stages: list[str]) -> None:
    """These stages are to be done again."""
    rows = _now().setdefault("stages", {})
    for key in stages:
        rows.pop(key, None)
    _save()


@_safe
def sources(found: list) -> None:
    _now()["sources"] = [{"title": str(s.title)[:200], "url": str(s.url)[:500]} for s in found]
    _save()


@_safe
def voice(narration: Path, engine: str, name: str, seconds: float, reels: bool = False) -> None:
    """The finished recording, before any music goes under it."""
    file = _mp3(narration, "reels_voice.mp3" if reels else "voice.mp3")
    _now()["reels_voice" if reels else "voice"] = {"file": file, "engine": engine, "voice": name, "seconds": round(seconds)}
    _save()


@_safe
def keep_take(saved: Path) -> None:
    """An accepted recording, under its cache name: Continue finds it there and doesn't ask for it again."""
    dst = folder() / "voice" / saved.name
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(saved, dst)


@_safe
def rejected_take(path: Path, engine: str, why: str) -> None:
    """A recording the check turned down, so a person can hear whether the check was right."""
    takes = _now().setdefault("takes", [])
    if len(takes) >= MAX_TAKES:
        return
    takes.append({"file": _mp3(path, f"take_{len(takes) + 1}.mp3"), "engine": engine, "why": why})
    _save()


@_safe
def scenes(picks: list, credit: dict[str, str] | None = None) -> None:
    """Every scene of the long video: a small picture, what is said and what was looked for."""
    from autopilot import relevance
    out = folder() / "files" / "scenes"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    rows = []
    for n, p in enumerate(sorted(picks, key=lambda p: p.shot.start)):
        row = {"start": round(p.shot.start, 1), "end": round(p.shot.end, 1), "said": p.said[:400], "wanted": p.description[:300], "how": p.source}
        if p.score is not None:
            row["score"] = p.score
        if p.changed:
            row["changed"] = p.changed
        if p.shot.clip is not None:
            row["by"] = (credit or {}).get(str(p.shot.clip), "")[:200]
            jpeg = relevance.thumbnail(p.shot.clip, p.shot.offset)
            if jpeg:
                (out / f"{n:03d}.jpg").write_bytes(jpeg)
                row["file"] = f"scenes/{n:03d}.jpg"
        rows.append(row)
    _now()["scenes"] = rows
    _save()


def restore_voice(kit: Path, cache: Path) -> int:
    """The recordings of an earlier run back into the voice cache; how many."""
    found = [p for p in kit.glob("*.wav") if re.fullmatch(r"[0-9a-f]{40}\.wav", p.name)]
    if found:
        cache.mkdir(parents=True, exist_ok=True)
    for p in found:
        shutil.copyfile(p, cache / p.name)
    return len(found)
