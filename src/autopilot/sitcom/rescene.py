"""Changes single scenes of a finished episode as a person asked on its page: how it is played, lit, filmed and dressed. The words
and who says them stay; those are changed on the page itself.

    python -m autopilot.sitcom.rescene --episode out/<id>/ready.json --show series/<show>

Each scene is asked for by itself. What can't be used is asked once more, and then the scene stays as it was. What was done, and what
could not be, is kept in the script as "changed" for the page.
"""
import argparse
import json
import sys
from pathlib import Path

from autopilot.sitcom import kept, owner
from autopilot.writers_room import CAMERA, MAX_PAUSE, POSES, SOUNDS, ask_json, profile_for

PLAYED = ("expression", "pose", "camera", "pause", "reactions", "sound", "enter", "exit")
AROUND = ("time", "air", "bed", "look", "music", "crowd", "wear")
OTHER_WAY = "Play it in a clearly different way from now: other movement, faces and camera. Keep what the story needs."
PROMPT = """You direct one scene of an animated episode that is already made. The person who owns the show watched it and asks for a change.
Do what they ask, and change nothing they did not ask for. You can never change the words or who says them.

THEY ASK (scene {scene}):
{change}

THE WHOLE SCRIPT, for the story only. Lines are numbered from 0:
{script}

SCENE {scene} AS IT IS NOW:
{now}

How a line is played:
- "expression": {exprs}   - "pose" (arms): {poses}
- "camera": wide = everyone; pan = glides to the speaker; cut_zoom = hard cut to the face, for a punchline
- "pause": seconds of silence after it, 0 to {most}; only with "reactions" {{"<who>": "<expression>"}} of people who are in the room, or with something on the screen
- "sound" after it: {sounds}, or ""{staging}

Around the talk (this replaces all that the scene has of it now, so repeat what should stay):
{around}

Answer as JSON only:
{{"lines": [{{"line": 0, <only the fields of a line that change>}}], {shape},
 "did": "<what you changed, for the person who asked: one or two plain sentences in English, no field names>",
 "cannot": "<what they asked for that is not possible with the fields above, in one plain sentence; else empty>"}}"""
STAGING = """
- "enter": who comes in just before the line, "exit": who leaves just after it, lists of names. Whoever speaks must be in the room."""


def around(ep: dict, show, own: dict, shots: bool, hands: bool) -> tuple[str, str]:
    """What the art department may use, and the shape of its answer, out of its own prompt (builders/dress.py), so both stay the same."""
    from autopilot.builders import dress
    whole = dress.prompt(ep, own, shots, hands, show.tongue)
    shape = whole[whole.index('"scenes": [{'):].strip()
    return whole[whole.index('- "time":'):whole.index("SCRIPT (scene number")].strip(), shape[:-1].strip()


def now_of(ep: dict, scene: int) -> str:
    first = sum(len(sc["lines"]) for sc in ep["scenes"][:scene])
    sc = ep["scenes"][scene]
    rows = [{"line": first + i, "who": ln["who"], "text": ln["text"], **{k: ln[k] for k in (*PLAYED, "show", "act", "holds", "offscreen") if ln.get(k)}} for i, ln in enumerate(sc["lines"])]
    return json.dumps({"place": sc.get("place"), **({"in the room when it opens": sc["start"]} if "start" in sc else {}), **{k: sc[k] for k in AROUND if sc.get(k)}, "lines": rows}, ensure_ascii=False, indent=1)


def changed(ep: dict, scene: int, a: dict, written: dict, own: dict, cast: dict, shots: bool, hands: bool, sent=None, left=None) -> dict:
    """The script with the answer in this scene and nowhere else. left: gets how many of its movements and pictures could not be used."""
    from autopilot.builders import dress
    new = json.loads(json.dumps(ep))
    sc, first = new["scenes"][scene], sum(len(s["lines"]) for s in new["scenes"][:scene])
    mine = range(first, first + len(sc["lines"]))
    kept.undress(new, written, scene)
    for x in a["lines"]:
        if x.get("line") not in mine:
            continue
        ln = sc["lines"][x["line"] - first]
        ln |= {k: x[k] for k in PLAYED if k in x and (k not in ("enter", "exit") or "start" in sc and "staging" not in new)}
    for ln in sc["lines"]:
        if ln.get("pause") and not ln.get("reactions") and not ln.get("show"):
            ln["pause"] = 0
    bare = json.loads(json.dumps(new))
    for n in range(len(bare["scenes"])):
        kept.undress(bare, {}, n)
    if sent is not None:
        sent.append(bare)
    here = lambda k, at: [x for x in a.get(k) or [] if isinstance(x, dict) and x.get(at) in (mine if at != "scene" else (scene,))]  # noqa: E731
    use = {k: here(k, {"scenes": "scene", "holds": "from"}.get(k, "line")) for k in ("scenes", "sounds", "moments", "shown", "acts", "holds")}
    done = dress.put_in(new, use, own, cast, shots, hands)
    if left is not None:
        left.append(sum(len(use[k]) for k in ("moments", "shown", "acts", "holds")) - done["moments"] - done["shown"] - done["acts"])
    return new


def check(a, ep: dict, scene: int, show, *rest) -> list[str]:
    if not isinstance(a, dict) or not isinstance(a.get("lines"), list) or not all(isinstance(x, dict) for x in a["lines"]):
        return ['answer with an object that has "lines"']
    if not str(a.get("did") or "").strip() and not str(a.get("cannot") or "").strip():
        return ['say in "did" what was changed, or in "cannot" why not']
    was, now = [], []
    changed(ep, scene, {"lines": []}, *rest, sent=was)
    changed(ep, scene, a, *rest, sent=now)
    known = owner.problems(was[0], show.dir)
    return [p for p in owner.problems(now[0], show.dir) if p not in known]


def rescene(ep: dict, show, written: dict, llm, log=print) -> dict:
    """Every scene that is asked for in ep["asked"]. Returns the script, with what was done in "changed"."""
    from autopilot.builders import make, studio
    own, cast = make.things_of(show.dir), json.loads(show.cast.read_text(encoding="utf-8"))
    look = make.drawn_as(show)
    shots, hands, told = look in studio.LOOKS, look != "painted", []
    for ask in ep.get("asked") or []:
        if ask.get("change") is None:
            continue
        scene, rest = ask["scene"], (written, own, cast, shots, hands)
        uses, shape = around(ep, show, own, shots, hands)
        staged = "start" in ep["scenes"][scene] and "staging" not in ep
        prompt = PROMPT.format(scene=scene, change=ask["change"] or OTHER_WAY, script=_script(ep), now=now_of(ep, scene), exprs=", ".join(profile_for(show)["expressions"]),
                               poses=", ".join(POSES), most=MAX_PAUSE, sounds=", ".join(SOUNDS), staging=STAGING if staged else "", around=uses, shape=shape)
        try:
            a = ask_json(llm, prompt, lambda a: check(a, ep, scene, show, *rest), tries=2)  # noqa: B023
            left: list[int] = []
            new = changed(ep, scene, a, *rest, left=left)
            same = new["scenes"][scene] == ep["scenes"][scene]
            ep = new
            cannot = " ".join(x for x in (str(a.get("cannot") or "").strip()[:400], f"{left[0]} of the movements or pictures it chose didn't fit here and were left out." if left[0] else "") if x)
            told.append({"scene": scene, "asked": ask["change"], "did": "" if same else str(a.get("did") or "").strip()[:400], "cannot": cannot or ("Nothing in the scene was changed." if same else "")})
        except Exception as e:  # the other scenes still get their change
            log(f"scene {scene}: no usable answer ({type(e).__name__}); it stays as it was")
            told.append({"scene": scene, "asked": ask["change"], "did": "", "cannot": "The AI gave no usable answer, so this scene stays as it was. Ask again, or say it in other words."})
    return {**ep, "changed": told}


def _script(ep: dict) -> str:
    from autopilot.builders.dress import numbered
    return numbered(ep)


def main(argv=None) -> int:
    from autopilot import choices
    from autopilot.shows.show import load
    ap = argparse.ArgumentParser(prog="autopilot.sitcom.rescene")
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--show", type=Path, required=True)
    a = ap.parse_args(argv)
    written = a.episode.with_name("for-owner.json")
    before = json.loads(written.read_text(encoding="utf-8")).get("episode", {}) if written.exists() else {}
    ep = rescene(json.loads(a.episode.read_text(encoding="utf-8")), load(a.show), before, choices.chain("show.direct"), log=lambda m: print(m, flush=True))
    a.episode.write_text(json.dumps(ep, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
