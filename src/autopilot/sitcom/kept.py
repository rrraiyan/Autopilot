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
REDO = re.compile(r"voices|voices:[\w-]{1,40}|check|scenes|pictures|drawing|shorts|before")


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
    scenes, n, when = [], 0, _json(out / "stills" / "when.json", [])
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
                row |= {"still": f"stills/{n:03d}.jpg", **({"at": when[n]} if n < len(when) else {})}
            rows.append(row)
            n += 1
        scenes.append({"place": str(sc.get("place", "")), "lines": rows})
    panel = out / "room" / "script.md"
    return {**state, **({"scenes": scenes} if scenes else {}), "takes": _json(out / "turned-down" / "why.json", []),
            **({"changed": ep["changed"]} if ep.get("changed") else {}), **({"before": True} if (out / "before" / "ready.json").exists() else {}),
            **({"judges": panel.read_text(encoding="utf-8", errors="replace")[:20_000]} if panel.exists() else {})}


def _is_line(path: Path, n: int, key: str, ln: dict, cast: dict) -> bool:
    """A recording of an older wording of the line stays in the folder, but is not the line's any more."""
    from autopilot.sitcom import voices
    try:
        return path == voices.line_path(path.parent, n, key, ln["text"], cast["characters"][key]["voice"], ln.get("take", 0))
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
    who = re.sub(r"^_|_(all|part\d+|again-[0-9a-f]+)$", "", recording.stem)
    (aside / "why.json").write_text(json.dumps([*rows, {"file": f"turned-down/{name}", "who": who, "why": why[:300]}], ensure_ascii=False), encoding="utf-8")


def stills(out: Path, ep: dict, cast: dict) -> None:
    """A small picture of the finished video from the middle of every line."""
    from autopilot.checks import ffmpeg_exe
    from autopilot.sitcom import animate, shorts
    lines = animate.load_lines(ep, cast)
    shorts.timed(lines, animate.recordings(lines, out / "voices", cast))
    new = out / "stills.new"
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir()
    for ln in lines:
        subprocess.run([ffmpeg_exe(), "-y", "-nostdin", "-v", "error", "-ss", f"{(ln.start + ln.end) / 2:.2f}", "-i", str(out / "episode.mp4"), "-frames:v", "1",
                        "-vf", f"scale={STILL_WIDTH}:-2", "-q:v", "5", str(new / f"{ln.n:03d}.jpg")], check=True, timeout=120)
    (new / "when.json").write_text(json.dumps([round(ln.start, 1) for ln in lines]), encoding="utf-8")  # so that the page can play one scene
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


def undress(ep: dict, written: dict, only: int | None = None) -> None:
    """Takes out of the checked script what the art department put in (builders/dress.py), of every scene or of one.
    `written`: the script as it was before, which has the writers' own sounds."""
    sounds = {ln.get("text"): ln.get("sound", "") for sc in written.get("scenes", []) for ln in sc.get("lines", [])}
    for n, sc in enumerate(ep.get("scenes", [])):
        if only not in (None, n):
            continue
        for k in ("time", "air", "bed", "look", "music", "crowd", "wear"):
            sc.pop(k, None)
        for ln in sc.get("lines", []):
            for k in ("act", "holds"):
                ln.pop(k, None)
            if DRESSED & set(ln.get("show") or {}):
                ln["show"] = {}
            if ln.get("text") in sounds:
                ln["sound"] = sounds[ln["text"]]


def _write(path: Path, what) -> None:
    path.write_text(json.dumps(what, ensure_ascii=False, indent=1), encoding="utf-8")


BEFORE = ("ready.json", "episode.json", "for-owner.json", "shorts.json")
NUMBERED = "[0-9]*.wav"


def _keep_this(out: Path) -> None:
    """The finished version's script and recordings, so that it can come back when the new one is worse."""
    old = out / "before"
    shutil.rmtree(old, ignore_errors=True)
    (old / "voices").mkdir(parents=True)
    for f in [*(out / n for n in BEFORE), *(out / "voices").glob(NUMBERED)]:
        if f.exists():
            shutil.copyfile(f, old / f.relative_to(out))


def _swap(out: Path) -> None:
    """The version before comes back; the one of now is kept in its place, so this can be undone too."""
    old, aside = out / "before", out / "before.new"
    if not (old / "ready.json").exists():
        raise ValueError("there is no version before")
    shutil.rmtree(aside, ignore_errors=True)
    old.replace(aside)
    _keep_this(out)
    for f in [*(out / n for n in BEFORE), *(out / "voices").glob(NUMBERED)]:
        f.unlink(missing_ok=True)
    for f in aside.rglob("*"):
        if f.is_file():
            shutil.copyfile(f, out / f.relative_to(aside))
    shutil.rmtree(aside)
    now, then = (_json(d / "shorts.json", {}).get("shorts", []) for d in (out / "before", out))
    for n, s in enumerate(then):  # its file holds the newer picture
        if n >= len(now) or now[n].get("drawn") != s.get("drawn"):
            (out / f"short {n + 1}.mp4").unlink(missing_ok=True)


def _ask(out: Path, fixes: list[dict]) -> bool:
    """Puts what a person asked for some scenes and lines into the checked script. A line said again or reworded gets a new take,
    so its old recording is not used; how a scene should look is for the run to work out (rescene.py). True when a voice changes.

        {"scene": 1, "change": "more fear in her face"}     "" asks for the scene to be played in another way
        {"line": 7, "say": "slower, close to tears"}        "" asks for another take
        {"line": 7, "text": "the new words"}"""
    ep, spoken = _json(out / "ready.json", {}), False
    lines = [ln for sc in ep.get("scenes", []) for ln in sc.get("lines", [])]
    scripts = [(out / n, _json(out / n, None)) for n in ("episode.json", "for-owner.json")]
    for f in fixes:
        if f.get("change") is not None:
            if not 0 <= f["scene"] < len(ep["scenes"]):
                raise ValueError("no such scene")
            continue
        n = f["line"]
        if not 0 <= n < len(lines):
            raise ValueError("no such line")
        ln, was, spoken = lines[n], lines[n].get("text"), True
        ln["take"] = ln.get("take", 0) + 1
        if f.get("say"):
            ln["say"] = f["say"][:200]
        text = " ".join(str(f.get("text") or "").split())[:400]
        if text:
            ln["text"] = text
            for _, x in scripts:  # the same line in the script it came from
                own = [q for sc in ((x or {}).get("episode") or x or {}).get("scenes", []) for q in sc.get("lines", [])]
                if len(own) == len(lines) and own[n].get("text") == was:
                    own[n]["text"] = text
    ep["asked"] = fixes
    _write(out / "ready.json", ep)
    for path, x in scripts:
        if x:
            _write(path, x)
    return spoken


def _unused(out: Path, cast: dict | None) -> list[Path]:
    """Recordings of a line that is said again or has other words now."""
    lines = [ln for sc in _json(out / "ready.json", {}).get("scenes", []) for ln in sc.get("lines", [])]
    found = [(p, int(m[1]), m[2]) for p in (out / "voices").glob("*.wav") if (m := re.fullmatch(r"(\d+)_(.+)_[0-9a-f]{10}\.wav", p.name))]
    return [p for p, n, key in found if cast and not (n < len(lines) and _is_line(p, n, key, lines[n], cast))]


def _all(out: Path) -> set[str]:
    return {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}


def take_out(out: Path, what: str, fixes: list[dict] | None = None, cast: dict | None = None) -> list[str]:
    """Takes one part out of a finished or stopped episode, so that the next turn makes it again. Everything else stays as it is.
    Returns the names of the files removed, to be removed from the storage too: what is left there would come back.

    check          the story check and the director's notes, and what follows from them; lines whose words stay keep their recording
    voices         every recording
    voices:<key>   one character's recordings
    scenes         what `fixes` asks for, scene by scene and line by line (_ask)
    pictures       what the art department added around the talk (movement, music, weather, cards), and the video
    drawing        the video
    shorts         the choice of Shorts and the Shorts
    before         the version before the last of these, in place of the one of now"""
    if not REDO.fullmatch(what) or what == "scenes" and not fixes:
        raise ValueError("not a part of an episode")
    part, _, key = what.partition(":")
    was, ready = _all(out), out / "ready.json"
    if part in ("check", "voices", "scenes", "pictures") and drawn(out):
        _keep_this(out)
    first = {"scenes": "pictures", "before": "pictures"}.get(part, part)
    if "changed" in (now := _json(ready, {})):  # what the last change did is no news any more
        _write(ready, {k: v for k, v in now.items() if k != "changed"})
    if part == "before":
        _swap(out)
        _write(ready, {**{k: v for k, v in _json(ready, {}).items() if k != "changed"}, "asked": [{"back": True}]})
    if part in ("check", "pictures"):
        ep = _json(ready, {})
        undress(ep, _json(out / "for-owner.json", {}).get("episode", {}))
        ep.pop("dressed", None)
        if part == "check":  # the words of now are checked, whoever they are from
            from autopilot.sitcom import owner
            ep.pop("prepared_from", None)
            mine = _json(out / "episode.json", {})
            _write(out / "episode.json", {**owner.plain(ep), **{k: mine[k] for k in owner.KEYS if k in mine}})
            (out / "shorts.json").unlink(missing_ok=True)
        _write(ready, ep)
    if part == "scenes" and _ask(out, fixes):
        first = "voices"
        for p in _unused(out, cast):
            p.unlink()
    if part == "voices":
        one = re.escape(key) if key else ".+"
        for p in (out / "voices").glob("*.wav"):
            if re.fullmatch(rf"\d+_{one}_[0-9a-f]{{10}}\.wav|_{one}_(all|part\d+|again-[0-9a-f]+)\.wav", p.name):
                p.unlink()
    if part == "shorts":
        for p in [*out.glob("short *.mp4"), out / "shorts.json"]:
            p.unlink(missing_ok=True)
    else:
        (out / "drawn.txt").unlink(missing_ok=True)
    if part in ("pictures", "drawing"):  # the same script may be drawn in another way now
        (out / "cut.txt").write_text(str(cut(out) + 1), encoding="utf-8")
    if part != "check":
        (out / SAME_SCRIPT).write_text("", encoding="utf-8")
    parts.begin(folder(out))
    parts.forget(list(STAGES)[list(STAGES).index(first):])
    return sorted(was - _all(out))
