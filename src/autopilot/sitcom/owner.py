"""A script the owner reads on the dashboard before any voice is recorded, and their changes put back into it.

The dashboard gets only what a reader needs (view): who says what, and what is seen around each line. It sends the same
back with lines reworded, removed or added, and apply() writes that into the full script, moving who comes and goes so that
the staging still fits. What the owner wrote is what is voiced: from then on the story editor reports, it changes nothing.

A script carries "owner": "edited" (their words, not checked yet) or "final" (checked, or to be made as it is).
"""
import json
from pathlib import Path

from autopilot.sitcom.voices import character
from autopilot.writers_room import can_show, cast_names, in_room, profile_for, stage_notes, validate

KEYS = ("owner", "read_first")  # about the script, not part of it


class BadEdit(Exception):
    """The script that came back does not fit the one that was sent."""


def plain(ep: dict) -> dict:
    """The script without the director's notes and without KEYS: what is read, compared and checked."""
    ep = json.loads(json.dumps(ep))
    for k in ("direction", "prepared_from", *KEYS):
        ep.pop(k, None)
    for sc in ep.get("scenes", []):
        for ln in sc.get("lines", []):
            ln.pop("beat", None)
            ln.pop("delivery", None)
    return ep


def _key(cast: dict):
    def key(who):
        try:
            return character(cast, str(who))
        except (KeyError, IndexError):
            return (str(who).split() or [""])[0].lower()
    return key


def _rooms(ep: dict, key) -> tuple[list[tuple[list[str], list[str]]], dict[str, str]]:
    """Who is there during and after every line (keys), and the name the script uses for each of them. A scene without
    staging counts everyone who speaks in it as there."""
    rooms = []
    for sc in ep["scenes"]:
        if "start" in sc:
            rooms += [(here, after) for _, here, after in in_room({"scenes": [sc]}, key)]
        else:
            everyone = list(dict.fromkeys(key(ln["who"]) for ln in sc["lines"]))
            rooms += [(everyone, everyone)] * len(sc["lines"])
    names: dict[str, str] = {}
    for sc in ep["scenes"]:
        for who in [*(ln["who"] for ln in sc["lines"]), *sc.get("start", [])]:
            names.setdefault(key(who), who)
    return rooms, names


def view(ep: dict, cast: dict, notes: list[dict] = ()) -> dict:
    rooms, names = _rooms(ep, _key(cast))
    scenes, n = [], 0
    for sc in ep["scenes"]:
        rows = []
        for ln in sc["lines"]:
            phone = (ln.get("show") or {}).get("phone")
            before, after = stage_notes({**ln, "show": {}} if phone else ln)
            rows.append({"n": n, "who": ln["who"], "text": ln["text"], "mood": ln.get("expression", ""), "outside": bool(ln.get("offscreen")),
                         "before": before.strip(" []\n"), "after": after.strip(" []\n"), "room": [names.get(k, k) for k in rooms[n][1]],
                         **({"phone": {"from": phone["from"], "text": phone["text"]}} if phone else {})})
            n += 1
        scenes.append({"place": sc.get("place", ""), "room": [names.get(_key(cast)(w), w) for w in sc.get("start", [])], "lines": rows})
    return {"title": ep.get("title", ""), "flags": ep.get("flags") or [], "scenes": scenes, "notes": list(notes)}


def _text(x) -> str:
    return " ".join(str(x or "").split())[:400]


def apply(ep: dict, edit: dict, cast: dict) -> dict:
    """The full script with the owner's changes. A line that is not there any more, or is empty, is removed."""
    key = _key(cast)
    ep = plain(ep)
    rooms, names = _rooms(ep, key)
    if not isinstance(edit, dict) or not isinstance(edit.get("scenes"), list) or len(edit["scenes"]) != len(ep["scenes"]):
        raise BadEdit("the scenes do not match")
    ep["title"] = _text(edit.get("title")) or ep.get("title", "")
    first, moved, placed = 0, False, []
    for sc, theirs in zip(ep["scenes"], edit["scenes"]):
        own, last, rows = range(first, first + len(sc["lines"])), first - 1, []
        for x in theirs.get("lines", []):
            text, n = _text(x.get("text")), x.get("n")
            if not text:
                continue
            if n is None:
                there = rows[-1][2] if rows else rooms[first][0]
                rows.append(({"who": _text(x.get("who")), "text": text, "expression": "neutral", "pose": "down", "camera": "pan"}, there, there))
                moved = True
                continue
            if type(n) is not int or n not in own or n <= last:
                raise BadEdit(f"line {n} is not where it was")
            last, ln = n, sc["lines"][n - first]
            ln["text"] = text
            if (ln.get("show") or {}).get("phone") and "phone" in x:
                message = _text((x["phone"] or {}).get("text"))
                ln["show"] = {"phone": {**ln["show"]["phone"], "text": message}} if message else {}
            rows.append((ln, *rooms[n]))
        moved = moved or len([1 for r in rows if any(r[0] is ln for ln in sc["lines"])]) != len(sc["lines"])
        placed.append((sc, rows))
        first += len(sc["lines"])
    if not any(rows for _, rows in placed):
        raise BadEdit("no lines are left")
    if moved:
        _restage(placed, key, names)
        ep["reels"] = []  # they point at line numbers; the Shorts are chosen from the recording anyway
    ep["scenes"] = [{**sc, "lines": [r[0] for r in rows]} for sc, rows in placed if rows]
    for sc in ep["scenes"]:
        for ln in sc["lines"]:
            if ln.get("pause") and not ln.get("reactions") and not ln.get("show"):  # nothing would happen in the silence
                ln["pause"] = 0
    return ep


def _restage(placed, key, names) -> None:
    """Lines came or went: say again who comes in and leaves, so that everyone is where they were for the lines that stayed."""
    speak = {key(ln["who"]) for _, rows in placed for ln, _, _ in rows}  # nobody stands there without a line
    say = lambda keys: [names.get(k, k) for k in keys]  # noqa: E731
    for sc, rows in placed:
        if "start" not in sc or not rows:
            continue
        here = [[k for k in r[1] if k in speak] for r in rows]
        after = [[k for k in r[2] if k in speak] for r in rows]
        came = {key(w) for w in rows[0][0].get("enter") or []}
        there = [k for k in here[0] if k not in came]
        sc["start"] = say(there)
        for i, (ln, _, _) in enumerate(rows):
            stay = after[i] if i + 1 == len(rows) else [k for k in after[i] if k in here[i + 1]]
            ln["enter"], ln["exit"] = say(k for k in here[i] if k not in there), say(k for k in here[i] if k not in stay)
            if ln.get("reactions"):
                ln["reactions"] = {w: f for w, f in ln["reactions"].items() if key(w) in stay}
            there = stay


def problems(ep: dict, show_dir: Path) -> list[str]:
    """What would stop this script from being drawn. Its size is the owner's choice, so it is not checked."""
    from autopilot.shows.show import load
    show = load(show_dir)
    prof = {k: v for k, v in profile_for(show).items() if k not in ("lines", "people", "scenes", "pauses")}
    prof |= {"words": None, "bangla": False, "able": can_show(show_dir, show.art), "stage": all("start" in sc for sc in ep["scenes"])}
    return validate(ep, cast_names((show_dir / "bible.md").read_text(encoding="utf-8")), prof)


def notes_from(answer: dict) -> list[dict]:
    """The story editor's findings for the owner: each hole, with its suggested wording for the lines it touches."""
    better = {c["line"]: c["text"] for c in answer.get("changes", [])}
    return [{"lines": h.get("lines", []), "problem": h.get("problem", ""), "major": h.get("severity") == "major",
             "try": [{"line": n, "text": better[n]} for n in h.get("lines", []) if n in better]} for h in answer.get("holes", [])]
