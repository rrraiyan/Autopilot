"""What an episode has made so far, for its page on the dashboard: every stage, every scene, and for every line its recording and a
still of the video. The files themselves are in the run's folder, which the cloud engine keeps in the private storage.

It also takes one part of an episode out again (Redo on that page), so that only this part and what follows from it is made anew.
"""
import hashlib
import json
import re
import shutil
import subprocess
import wave
from pathlib import Path

from autopilot import parts

STAGES = {"script": "Write the script", "check": "Check the story", "voices": "Record the voices", "pictures": "Get the pictures ready",
          "drawing": "Draw the video", "shorts": "Make the Shorts"}
STILL_WIDTH = 480
MAX_TAKES = 6
REDO = re.compile(r"voices|voices:[\w-]{1,40}|pictures|drawing|shorts")


def folder(out: Path) -> Path:
    return out / "parts"


def _json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _seconds(path: Path) -> float:
    with wave.open(str(path)) as f:
        return f.getnframes() / f.getframerate()


def manifest(out: Path, cast: dict | None) -> dict:
    """What the page shows. File names are given from the run's folder; only files that are there are named."""
    state = parts.read(folder(out))
    ep = _json(out / "ready.json", None) or _json(out / "episode.json", None) or {}
    recorded = {int(m[1]): (p, m[2]) for p in sorted((out / "voices").glob("*.wav")) if (m := re.fullmatch(r"(\d+)_(.+)_[0-9a-f]{10}\.wav", p.name))}
    scenes, n = [], 0
    for sc in ep.get("scenes") or []:
        rows = []
        for ln in sc.get("lines") or []:
            row = {"n": n, "who": str(ln.get("who", "")), "text": str(ln.get("text", ""))[:400], "mood": str(ln.get("expression", ""))}
            if n in recorded:
                path, key = recorded[n]
                if cast is None or _is_line(path, n, key, ln, cast):
                    try:
                        row |= {"voice": f"voices/{path.name}", "key": key, "seconds": round(_seconds(path), 1)}
                    except (OSError, EOFError, wave.Error):  # being written at this moment
                        pass
            if (out / "stills" / f"{n:03d}.jpg").exists():
                row["still"] = f"stills/{n:03d}.jpg"
            rows.append(row)
            n += 1
        scenes.append({"place": str(sc.get("place", "")), "lines": rows})
    panel = out / "room" / "script.md"
    return {**state, **({"scenes": scenes} if scenes else {}), "takes": _json(out / "turned-down" / "why.json", []),
            **({"judges": panel.read_text(encoding="utf-8", errors="replace")[:20_000]} if panel.exists() else {})}


def _is_line(path: Path, n: int, key: str, ln: dict, cast: dict) -> bool:
    """A recording of an older wording of the line stays in the folder, but is not the line's any more."""
    from autopilot.sitcom import voices
    try:
        return path == voices.line_path(path.parent, n, key, ln["text"], cast["characters"][key]["voice"])
    except KeyError:
        return False


def turn_down(out: Path, recording: Path, why: str) -> None:
    """A recording that is made again is set aside with the reason, so a person can hear what was wrong with it."""
    aside = out / "turned-down"
    rows = _json(aside / "why.json", [])
    if len(rows) >= MAX_TAKES:
        recording.unlink()
        return
    aside.mkdir(exist_ok=True)
    name = f"take-{len(rows) + 1}.wav"
    recording.replace(aside / name)
    who = re.sub(r"^_|_(all|part\d+)$", "", recording.stem)
    (aside / "why.json").write_text(json.dumps([*rows, {"file": f"turned-down/{name}", "who": who, "why": why[:300]}], ensure_ascii=False), encoding="utf-8")


def stills(out: Path, ep: dict, cast: dict) -> None:
    """A small picture of the finished video from the middle of every line."""
    from autopilot.checks import ffmpeg_exe
    from autopilot.sitcom import animate, shorts
    lines = animate.load_lines(ep, cast)
    shorts.timed(lines, [sorted((out / "voices").glob(f"{ln.n:02d}_*.wav"))[-1] for ln in lines])
    new = out / "stills.new"
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir()
    for ln in lines:
        subprocess.run([ffmpeg_exe(), "-y", "-nostdin", "-v", "error", "-ss", f"{(ln.start + ln.end) / 2:.2f}", "-i", str(out / "episode.mp4"), "-frames:v", "1",
                        "-vf", f"scale={STILL_WIDTH}:-2", "-q:v", "5", str(new / f"{ln.n:03d}.jpg")], check=True, timeout=120)
    shutil.rmtree(out / "stills", ignore_errors=True)
    new.replace(out / "stills")


# ---- drawing only when something changed ----

def _stamp(out: Path) -> str:
    """What the video is drawn from: the directed script and its recordings."""
    h = hashlib.sha256((out / "ready.json").read_bytes())
    for p in sorted((out / "voices").glob("[0-9]*.wav")):
        h.update(p.name.encode() + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def drawn(out: Path) -> bool:
    """The video is there and nothing it was drawn from has changed."""
    mark = out / "drawn.txt"
    return (out / "episode.mp4").exists() and mark.exists() and mark.read_text(encoding="utf-8") == _stamp(out)


def mark_drawn(out: Path) -> None:
    (out / "drawn.txt").write_text(_stamp(out), encoding="utf-8")


# ---- redo one part ----

SAME_SCRIPT = "same-script.txt"  # there while the next turn must take the checked script as it is, whatever has changed around it
DRESSED = {"moment", "force", "letter", "news", "card"}  # what the art department shows on the screen; the writers' own are phone and money


def cut(out: Path) -> int:
    """How often the picture was made again. The Shorts carry it, so that new ones are never taken for the ones already approved."""
    return int(_json(out / "cut.txt", 0))


def _undress(out: Path) -> None:
    """Takes out of the checked script what the art department put in (builders/dress.py), so that it is asked again."""
    ep = _json(out / "ready.json", None)
    if not ep:
        return
    ep.pop("dressed", None)
    written = _json(out / "for-owner.json", {}).get("episode", {})  # the script as it was before
    sounds = {ln.get("text"): ln.get("sound", "") for sc in written.get("scenes", []) for ln in sc.get("lines", [])}
    for sc in ep.get("scenes", []):
        for k in ("time", "air", "bed", "look", "music", "crowd", "wear"):
            sc.pop(k, None)
        for ln in sc.get("lines", []):
            for k in ("act", "holds"):
                ln.pop(k, None)
            if DRESSED & set(ln.get("show") or {}):
                ln["show"] = {}
            if ln.get("text") in sounds:
                ln["sound"] = sounds[ln["text"]]
    (out / "ready.json").write_text(json.dumps(ep, ensure_ascii=False, indent=1), encoding="utf-8")

def take_out(out: Path, what: str) -> list[str]:
    """Removes one part of a finished or stopped episode from its folder, so that the next turn makes it again. The script stays as it is.
    Returns the names of the files removed, to be removed from the storage too: what is left there would come back.

    voices         every recording
    voices:<key>   one character's recordings
    pictures       what the art department added around the talk (movement, music, weather, cards), and the video
    drawing        the video
    shorts         the choice of Shorts and the Shorts"""
    if not REDO.fullmatch(what):
        raise ValueError("not a part of an episode")
    part, _, key = what.partition(":")
    gone = [p for p in out.glob("short *.mp4")]
    if part == "shorts":
        gone.append(out / "shorts.json")
    else:
        gone.append(out / "drawn.txt")
        (out / "cut.txt").write_text(str(cut(out) + 1), encoding="utf-8")
    if part == "pictures":
        _undress(out)
    if part == "voices":
        one = re.escape(key) if key else ".+"
        gone += [p for p in (out / "voices").glob("*.wav") if re.fullmatch(rf"\d+_{one}_[0-9a-f]{{10}}\.wav|_{one}_(all|part\d+)\.wav", p.name)]
    names = [p.relative_to(out).as_posix() for p in gone if p.exists()]
    for name in names:
        (out / name).unlink()
    (out / SAME_SCRIPT).write_text("", encoding="utf-8")
    first = list(STAGES).index(part)
    parts.begin(folder(out))
    parts.forget(list(STAGES)[first:])
    return names
