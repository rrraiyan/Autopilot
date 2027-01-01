"""The art department for one episode. One AI reads the finished script and says what each scene needs beyond the talk: the hour,
the weather, sounds, people passing by, other clothes, and at most two short shots where things move by real physics. Code builds all of it.

Everything here is extra. Whatever the AI gets wrong is left out, and without an AI the episode is filmed plainly.

    python -m autopilot.builders.dress --episode out/<id>/ready.json --show series/<show>
"""
import argparse
import json
import sys
from pathlib import Path

from PIL import Image

from autopilot.builders import make, recipes, studio
from autopilot.sitcom import sounds

MOMENTS = ("shatter", "fall", "topple", "rain_of", "cover")
LOOKS = ("flashback", "dream")
MOST_MOMENTS, MOST_SOUNDS, MOST_CROWD = 2, 4, 5
PROMPT = """You are the art department of an animated show. The script below is final. Say what each scene needs around the talk, so the
viewer feels where and when it is. Add only what the story gives a reason for; an empty answer is a good answer. Change no words.

For a scene, leave out whatever stays ordinary:
- "time": {times}   - "air": {airs} (rain and snow only outside)   - "bed": a sound that goes on under it: {beds}
- "look": flashback or dream, only if the script says it is one   - "crowd": 0 to {crowd} people passing behind, only in public places
- "wear": {{"<who>": {{fields that differ from their usual clothes or age}}}}, only if the story needs it: {wear}
Sounds after a line, at most {sounds} in all: {once}
Moments, at most {moments} in all: a 2 to 3 second close shot right after a line that says it happens. "what" is one of: {things}
  shatter = one falls and breaks, fall = one drops, topple = a pile falls over, rain_of = many rain down, cover = a cloth falls over one

SCRIPT (scene number, place; then line numbers)
{script}

Answer as JSON only:
{{"scenes": [{{"scene": 0, "time": "", "air": "", "bed": "", "look": "", "crowd": 0, "wear": {{}}}}],
  "sounds": [{{"line": 0, "sound": ""}}], "moments": [{{"line": 0, "kind": "", "what": ""}}]}}"""


def numbered(ep: dict) -> str:
    out, n = [], 0
    for s, sc in enumerate(ep["scenes"]):
        out.append(f"SCENE {s}, {sc['place']}")
        for ln in sc["lines"]:
            out.append(f"{n}. {ln['who']}: {ln['text']}")
            n += 1
    return "\n".join(out)


def prompt(ep: dict, own: dict, shots: bool = True) -> str:
    say = ", ".join
    return PROMPT.format(times=say(recipes.TIMES), airs=say(recipes.AIR), beds=say(sounds.BEDS), crowd=MOST_CROWD, sounds=MOST_SOUNDS, moments=MOST_MOMENTS if shots else "0 (not in this show)",
                         once=say(k for k in sounds.ONCE if k not in ("door", "ding")), things=say([*recipes.library(), *own]), script=numbered(ep),
                         wear="; ".join(f"{k}: {'a colour' if 'navy' in recipes.FIGURE[k] else ' '.join(recipes.FIGURE[k])}" for k in ("age", "top", "top_color", "head", "extra")))


def put_in(ep: dict, a: dict, own: dict, cast: dict, shots: bool = True) -> dict:
    """The script with the usable parts of the answer in it. shots: physics shots fit this show. Returns what was added, in numbers."""
    from autopilot.sitcom.voices import character
    done = {"scenes": 0, "sounds": 0, "moments": 0}
    lines = [ln for sc in ep["scenes"] for ln in sc["lines"]]
    rows = lambda k: [x for x in a.get(k) or [] if isinstance(x, dict)] if isinstance(a.get(k), list) else []  # noqa: E731
    at = lambda x, k, n: x[k] if isinstance(x.get(k), int) and not isinstance(x.get(k), bool) and 0 <= x[k] < n else None  # noqa: E731
    for x in rows("scenes"):
        n = at(x, "scene", len(ep["scenes"]))
        if n is None:
            continue
        sc = ep["scenes"][n]
        new = {k: x[k] for k, words in (("time", recipes.TIMES), ("air", recipes.AIR), ("bed", sounds.BEDS), ("look", LOOKS)) if x.get(k) in words}
        if isinstance(x.get("crowd"), int) and not isinstance(x["crowd"], bool) and x["crowd"] > 0:
            new["crowd"] = min(x["crowd"], MOST_CROWD)
        for who, fields in (x.get("wear") or {}).items() if isinstance(x.get("wear"), dict) else []:
            try:
                key = character(cast, str(who))
            except (KeyError, IndexError):
                continue
            c = cast["characters"][key]
            if c.get("recipe") and c.get("drawn") and isinstance(fields, dict) and fields and set(fields) <= set(recipes.FIGURE) \
                    and not recipes.figure_problems(c["recipe"] | fields):
                new.setdefault("wear", {})[key] = fields
        sc |= new
        done["scenes"] += bool(new)
    for x in rows("sounds")[:MOST_SOUNDS]:
        n = at(x, "line", len(lines))
        if n is not None and x.get("sound") in sounds.ONCE and not lines[n].get("sound"):
            lines[n]["sound"] = x["sound"]
            done["sounds"] += 1
    for x in rows("moments")[:MOST_MOMENTS] if shots else []:
        n = at(x, "line", len(lines))
        known = x.get("what") in recipes.library() or x.get("what") in own
        if n is None or x.get("kind") not in MOMENTS or not known or lines[n].get("show"):
            continue
        lines[n]["show"] = {"moment": {"kind": x["kind"], "what": x["what"], "seconds": 2.4}}
        if not lines[n].get("sound"):
            lines[n]["sound"] = {"shatter": "glass", "rain_of": "whoosh", "cover": "whoosh"}.get(x["kind"], "thud")
        done["moments"] += 1
    return done


def dress(ep: dict, show, llm=None, log=print) -> dict:
    """Asks once and puts the answer into the script. Safe to call again: a dressed script is left alone."""
    if ep.get("dressed"):
        return ep
    own, cast = make.things_of(show.dir), json.loads(show.cast.read_text(encoding="utf-8"))
    if llm is not None:
        from autopilot.writers_room import ask_json
        try:
            # a shot from the 3D kit beside drawn or painted people would show two styles in one episode
            shots = make.drawn_as(show) in studio.LOOKS
            a = ask_json(llm, prompt(ep, own, shots), lambda x: [] if isinstance(x, dict) else ["not a JSON object"], tries=2)
            done = put_in(ep, a, own, cast, shots)
            log(f"art department: {done['scenes']} scene(s) dressed, {done['sounds']} sound(s), {done['moments']} physics shot(s)")
        except Exception as e:
            log(f"art department: no usable answer ({type(e).__name__}); filmed plainly")
            return ep
    ep["dressed"] = True
    return ep


def moment_dir(show_dir: Path, recipe: dict, drawn: str) -> Path:
    return Path(show_dir) / "moments" / f"{recipe['kind']}-{recipe['what']}-{studio.stamp(recipe, drawn == "model")}"


def build(ep: dict, show, log=print) -> None:
    """Draws what the script's scenes need and do not have yet: their places at that hour, and the physics shots."""
    how = make.drawn_as(show)
    try:
        make.draw_places(show, [], None, log, scenes=ep["scenes"])
    except studio.StudioError as e:
        log(f"art department: {e}; the usual pictures of the places are used")
    own, jobs = make.things_of(show.dir), []
    for ln in (ln for sc in ep["scenes"] for ln in sc["lines"]):
        m = (ln.get("show") or {}).get("moment")
        if m:
            jobs.append((ln, [x | {"toon": how != "model"} for x in studio.moment_jobs(m, moment_dir(show.dir, m, how), own)]))
    try:
        studio.draw([j for _, js in jobs for j in js], log)
    except studio.StudioError as e:
        log(f"art department: {e}; left out")
    for ln, js in jobs:
        folder = Path(js[0]["out"])
        if not all(map(studio.finished, js)):
            ln.pop("show", None)
            continue
        for png in folder.glob("*.png"):
            Image.open(png).convert("RGB").save(png.with_suffix(".jpg"), "JPEG", quality=90)
            png.unlink()


def main(argv=None) -> int:
    from autopilot import choices
    from autopilot.shows.show import load
    ap = argparse.ArgumentParser(prog="autopilot.builders.dress")
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--show", type=Path, required=True)
    a = ap.parse_args(argv)
    show, ep = load(a.show), json.loads(a.episode.read_text(encoding="utf-8"))
    log = lambda m: print(m, flush=True)  # noqa: E731
    make.ready(show, ep, choices.chain("show.create"), log)
    dress(ep, show, choices.chain("show.direct"), log)
    build(ep, show, log)
    a.episode.write_text(json.dumps(ep, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
