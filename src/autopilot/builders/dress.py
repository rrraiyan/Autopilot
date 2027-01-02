"""The art department for one episode. One AI reads the finished script and says what each scene needs beyond the talk: the hour,
the weather, sounds, music, people passing by, other clothes, a letter or a headline to read,
and at most two moments where things break and fall, or the room burns, smokes or is flooded. Code builds all of it.

Everything here is extra. Whatever the AI gets wrong is left out, and without an AI the episode is filmed plainly.

    python -m autopilot.builders.dress --episode out/<id>/ready.json --show series/<show>
"""
import argparse
import json
import sys
from pathlib import Path

from PIL import Image

from autopilot import captions
from autopilot.builders import make, recipes, studio
from autopilot.sitcom import acts, cards, fluid, music, sounds

MOMENTS = ("shatter", "fall", "topple", "rain_of", "cover")
LOOKS = ("flashback", "dream")
MOST_MOMENTS, MOST_SOUNDS, MOST_CROWD, MOST_ACTS, MOST_HELD, MOST_SHOWN = 2, 4, 5, 5, 6, 3
PROMPT = """You are the art department of an animated show. The script below is final. Say what each scene needs around the talk, so the
viewer feels where and when it is. Add only what the story gives a reason for; an empty answer is a good answer. Change no words.

For a scene, leave out whatever stays ordinary:
- "time": {times}   - "air": {airs} (rain and snow only outside)   - "bed": a sound that goes on under it: {beds}
- "music": only where a feeling should grow, in at most half of the scenes, never under quick jokes: {moods}
- "look": flashback or dream, only if the script says it is one   - "crowd": 0 to {crowd} people passing behind, only in public places
- "wear": {{"<who>": {{fields that differ from their usual clothes or age}}}}, only if the story needs it: {wear}
Sounds after a line, at most {sounds} in all: {once}
Moments, at most {moments} in all: what the viewer sees happen right after a line that says it happens. "kind" is one of:
{breaks}  fire, explosion, flood = it breaks out in this very room, and the room burns, smokes or stands under water until line "until"; no "what"
Shown on the whole screen right after a line, at most {shown} in all, only when the script itself says it is there. Words in {tongue}:
  letter = a letter, note or paper someone reads, at most {letter} words, and "from" if it is signed; news = a television's headline, at most {news} words;
  card = time has passed before the next scene ("three years later"), at most {card} words, on the last line of a scene
{bodies}
SCRIPT (scene number, place; then line numbers)
{script}

Answer as JSON only:
{{"scenes": [{{"scene": 0, "time": "", "air": "", "bed": "", "music": "", "look": "", "crowd": 0, "wear": {{}}}}],
  "sounds": [{{"line": 0, "sound": ""}}], "moments": [{{"line": 0, "kind": "", "what": "", "until": 0}}],
  "shown": [{{"line": 0, "kind": "", "text": "", "from": ""}}]{more}}}"""
BREAKS = """  shatter = one falls and breaks, fall = one drops, topple = a pile falls over, rain_of = many rain down, cover = a cloth falls over one
  "what" is one of: {things}
"""
BODIES = """What people do with their bodies, where the words ask for it. Both must be in the room. They walk in and out by themselves: never list that.
- "acts" right after a line, at most {acts} in all: {hands}walk_to = "who" goes to stand by "to", to comfort, confront or look at something together
"""
HANDS = """give = "who" hands "what" to "to"; hug = only for a real moment of love, thanks or making up; """
HELD = """- "holds", at most {held} in all: what someone has in their hand from line "from" to line "to", when they talk about it or would have it just then
  "what" is one of: {things}
"""


def numbered(ep: dict) -> str:
    out, n = [], 0
    for s, sc in enumerate(ep["scenes"]):
        out.append(f"SCENE {s}, {sc['place']}")
        for ln in sc["lines"]:
            out.append(f"{n}. {ln['who']}: {ln['text']}")
            n += 1
    return "\n".join(out)


def prompt(ep: dict, own: dict, shots: bool = True, hands: bool = True, tongue: str = "the script's own language") -> str:
    """hands: the show's people have arms that can hold and hug (painted ones don't)."""
    say = ", ".join
    bodies = BODIES.format(acts=MOST_ACTS, hands=HANDS if hands else "") + (HELD.format(held=MOST_HELD, things=say(recipes.HAND)) if hands else "")
    more = ',\n  "acts": [{"line": 0, "do": "", "who": "", "to": "", "what": ""}]' + (', "holds": [{"from": 0, "to": 0, "who": "", "what": ""}]' if hands else "")
    return PROMPT.format(bodies=bodies, more=more, moods=say(music.MOODS), shown=MOST_SHOWN, tongue=tongue, **cards.WORDS, times=say(recipes.TIMES), airs=say(recipes.AIR), beds=say(sounds.BEDS), crowd=MOST_CROWD, sounds=MOST_SOUNDS, moments=MOST_MOMENTS,
                         once=say(k for k in sounds.ONCE if k not in sounds.OWN), breaks=BREAKS.format(things=say([*recipes.library(), *own])) if shots else "", script=numbered(ep),
                         wear="; ".join(f"{k}: {'a colour' if 'navy' in recipes.FIGURE[k] else ' '.join(recipes.FIGURE[k])}" for k in ("age", "top", "top_color", "head", "extra")))


def put_in(ep: dict, a: dict, own: dict, cast: dict, shots: bool = True, hands: bool = True) -> dict:
    """The script with the usable parts of the answer in it. shots: 3D physics shots fit this show; hands: its people can hold things. Returns what was added, in numbers."""
    from autopilot.sitcom.voices import character
    done = {"scenes": 0, "sounds": 0, "moments": 0, "shown": 0, "acts": 0}
    lines = [ln for sc in ep["scenes"] for ln in sc["lines"]]
    rows = lambda k: [x for x in a.get(k) or [] if isinstance(x, dict)] if isinstance(a.get(k), list) else []  # noqa: E731
    at = lambda x, k, n: x[k] if isinstance(x.get(k), int) and not isinstance(x.get(k), bool) and 0 <= x[k] < n else None  # noqa: E731
    for x in rows("scenes"):
        n = at(x, "scene", len(ep["scenes"]))
        if n is None:
            continue
        sc = ep["scenes"][n]
        new = {k: x[k] for k, words in (("time", recipes.TIMES), ("air", recipes.AIR), ("bed", sounds.BEDS), ("look", LOOKS), ("music", music.MOODS)) if isinstance(x.get(k), str) and x.get(k) in words}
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
        if n is not None and x.get("sound") in sounds.ONCE and x["sound"] not in sounds.OWN and not lines[n].get("sound"):
            lines[n]["sound"] = x["sound"]
            done["sounds"] += 1
    scene = [n for n, sc in enumerate(ep["scenes"]) for _ in sc["lines"]]
    for x in rows("moments")[:MOST_MOMENTS]:
        n, kind = at(x, "line", len(lines)), str(x.get("kind"))
        if n is None or lines[n].get("show"):
            continue
        if kind in fluid.KINDS:
            if any("force" in (ln.get("show") or {}) for ln, s in zip(lines, scene) if s == scene[n]):
                continue  # one disaster is enough for a room
            until = at(x, "until", len(lines))
            last = max(k for k, s in enumerate(scene) if s == scene[n])
            lines[n]["show"] = {"force": kind, "until": min(until, last) if until is not None and until > n else last}
        elif shots and kind in MOMENTS and (x.get("what") in recipes.library() or x.get("what") in own):
            lines[n]["show"] = {"moment": {"kind": kind, "what": x["what"], "seconds": 2.4}}
            if not lines[n].get("sound"):
                lines[n]["sound"] = {"shatter": "glass", "rain_of": "whoosh", "cover": "whoosh"}.get(kind, "thud")
        else:
            continue
        done["moments"] += 1
    shown(rows("shown"), ep, lines, done)
    move(rows, ep, cast, lines, hands, done)
    return done


def shown(rows: list, ep: dict, lines: list, done: dict) -> None:
    """Puts the usable letters, headlines and time cards into the script's lines."""
    last, n = {}, -1
    for s, sc in enumerate(ep["scenes"]):
        n += len(sc["lines"])
        last[n] = s
    alphabet = captions.script_fonts(" ".join(ln["text"] for ln in lines))
    for x in rows[:MOST_SHOWN]:
        n, kind, text = x.get("line"), str(x.get("kind")), " ".join(str(x.get("text") or "").split())
        if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n < len(lines) or kind not in cards.WORDS or lines[n].get("show") or not text:
            continue
        if len(text.split()) > cards.WORDS[kind] or len(text) > cards.LETTERS[kind] or captions.script_fonts(text) != alphabet:
            continue  # too long to read, or in another alphabet than the script
        if kind == "card" and (n not in last or n == len(lines) - 1):
            continue
        sender = " ".join(str(x.get("from") or "").split())
        lines[n]["show"] = {"letter": {"from": sender if len(sender) <= 24 else "", "text": text}} if kind == "letter" else {kind: text}
        done["shown"] += 1


def move(rows, ep: dict, cast: dict, lines: list, hands: bool, done: dict) -> None:
    """Puts the usable acts and things in hands into the script's lines."""
    from autopilot.sitcom.voices import character
    names = {character(cast, w): w for sc in ep["scenes"] for w in [*(sc.get("start") or []), *(ln["who"] for ln in sc["lines"]), *(w for ln in sc["lines"] for w in ln.get("enter") or [])]}
    here = acts.in_room(ep, lambda w: character(cast, w))
    scene = [n for n, sc in enumerate(ep["scenes"]) for _ in sc["lines"]]

    def key(w):
        try:
            k = character(cast, str(w))
        except (KeyError, IndexError):
            return None
        return k if k in names else None
    whole = lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v < len(lines)  # noqa: E731
    for x in rows("holds")[:MOST_HELD] if hands else []:
        k, a, b = key(x.get("who")), x.get("from"), x.get("to")
        if not k or x.get("what") not in recipes.HAND or not whole(a) or k not in here[a][0]:
            continue
        lines[a].setdefault("holds", {})[names[k]] = x["what"]
        if whole(b) and a <= b < len(lines) - 1 and scene[b + 1] == scene[a]:
            lines[b + 1].setdefault("holds", {}).setdefault(names[k], "")
        done["acts"] += 1
    last = None
    for x in sorted((x for x in rows("acts")[:MOST_ACTS] if whole(x.get("line"))), key=lambda x: x["line"]):
        n, a, b, do = x["line"], key(x.get("who")), key(x.get("to")), x.get("do")
        if do not in (acts.ACTS if hands else ("walk_to",)) or not a or not b or a == b or not {a, b} <= here[n][0] or lines[n].get("show") or n == last:
            continue
        if do == "give" and x.get("what") not in recipes.HAND:
            continue
        lines[n]["act"] = {"do": do, "who": names[a], "to": names[b], **({"what": x["what"]} if do == "give" else {})}
        if do == "give":  # what is handed over cannot be put down by its first owner
            for ln in lines[n + 1:]:
                if (ln.get("holds") or {}).get(names[a]) == "":
                    del ln["holds"][names[a]]
                    break
        last = n
        done["acts"] += 1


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
            hands = make.drawn_as(show) != "painted"
            a = ask_json(llm, prompt(ep, own, shots, hands, show.tongue), lambda x: [] if isinstance(x, dict) else ["not a JSON object"], tries=2)
            done = put_in(ep, a, own, cast, shots, hands)
            log(f"art department: {done['scenes']} scene(s) dressed, {done['sounds']} sound(s), {done['moments']} moment(s), {done['shown']} letter(s), headline(s) or card(s), {done['acts']} thing(s) done or held")
        except Exception as e:
            log(f"art department: no usable answer ({type(e).__name__}); filmed plainly")
            return ep
    ep["dressed"] = True
    return ep


def moment_dir(show_dir: Path, recipe: dict, drawn: str) -> Path:
    surface = make.mix_of(show_dir).get("surface")
    return Path(show_dir) / "moments" / f"{recipe['kind']}-{recipe['what']}-{studio.stamp(recipe, drawn == "model", *([surface] if surface else []))}"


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
            jobs.append((ln, [x | {"toon": how != "model", "surface": make.mix_of(show.dir).get("surface", "")} for x in studio.moment_jobs(m, moment_dir(show.dir, m, how), own)]))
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
