"""What people do besides talking: walking in and out, holding, handing over and hugging."""
import json
from pathlib import Path

import numpy as np
import pytest

from autopilot.builders import dress, recipes, studio
from autopilot.sitcom import acts, animate, limbs, rig, sounds

COMEDY = Path(__file__).resolve().parents[1] / "series" / "bangla-comedy"
CAST = json.loads((COMEDY / "cast.json").read_text(encoding="utf-8"))


def line(who, **kw):
    return {"who": who, "text": "Some words to say", "expression": "happy", "pose": "up", "camera": "pan", **kw}


def script():
    return {"title": "t", "scenes": [
        {"place": "bedroom", "start": ["Tahsin"], "lines": [line("Tahsin"), line("Ammu", enter=["Ammu"]), line("Tahsin"), line("Ammu", exit=["Ammu"]), line("Tahsin")]},
        {"place": "bedroom", "start": ["Tahsin", "Abbu"], "lines": [line("Abbu"), line("Tahsin")]}]}


ANSWER = {"holds": [{"from": 1, "to": 1, "who": "Ammu", "what": "cup"}, {"from": 0, "to": 2, "who": "Ammu", "what": "cup"}, {"from": 5, "to": 5, "who": "Abbu", "what": "book"}, {"from": 5, "who": "Abbu", "what": "elephant"}],
          "acts": [{"line": 1, "do": "give", "who": "Ammu", "to": "Tahsin", "what": "cup"}, {"line": 0, "do": "hug", "who": "Ammu", "to": "Tahsin"}, {"line": 2, "do": "kick", "who": "Ammu", "to": "Tahsin"},
                   {"line": 6, "do": "hug", "who": "Tahsin", "to": "Abbu"}, {"line": 5, "do": "give", "who": "Abbu", "to": "Tahsin", "what": "elephant"}]}


def acted(cast=CAST, **kw):
    ep = script()
    done = dress.put_in(ep, json.loads(json.dumps(ANSWER)), {}, cast, **kw)
    return ep, done, [ln for sc in ep["scenes"] for ln in sc["lines"]]


def test_only_acts_that_can_happen_are_kept():
    ep, done, lines = acted()
    assert lines[1]["act"] == {"do": "give", "who": "Ammu", "to": "Tahsin", "what": "cup"} and lines[6]["act"]["do"] == "hug"
    assert [n for n, ln in enumerate(lines) if ln.get("act")] == [1, 6]  # Ammu is not there in line 0; nobody kicks; no elephants
    assert lines[1]["holds"] == {"Ammu": "cup"} and not lines[2].get("holds")  # she gave it away, so she does not put it down
    assert lines[5]["holds"] == {"Abbu": "book"} and lines[6]["holds"] == {"Abbu": ""} and done["acts"] == 4
    ep, done, lines = acted(hands=False)  # painted people have no arms to move
    assert done["acts"] == 0 and not any(ln.get("act") or ln.get("holds") for ln in lines)


def test_the_art_department_is_asked_only_for_what_the_people_can_do():
    with_hands, without = dress.prompt(script(), {}), dress.prompt(script(), {}, hands=False)
    assert "hug" in with_hands and "lunchbox" in with_hands and '"holds"' in with_hands
    assert "hug" not in without and "lunchbox" not in without and "walk_to" in without


def timed(ep, cast):
    lines, t = animate.load_lines(ep, cast), 0.0
    for ln in lines:
        ln.start, ln.end = t, t + 2.0
        t = ln.end + ln.gap
    return lines, t


@pytest.fixture(scope="module", params=[(320, 180), (180, 320)])
def film(request):
    ep, _, _ = acted()
    lines, total = timed(ep, CAST)
    return animate.Animator(ep, CAST, COMEDY / "places", lines, np.zeros(round(total * 30) + 9), request.param), lines, total


def who(a, t):
    return {p.key: p for p in a.people(a.line_at(t), t, round(t * 30))}


def test_someone_walks_in_gives_the_cup_and_walks_out(film):
    a, ln, _ = film
    ammu = [who(a, ln[1].start + s)["ammu"] for s in (.05, .4, 1.9)]
    assert ammu[0].x < ammu[1].x < ammu[2].x and ammu[0].x < 0 and ammu[1].step is not None and ammu[2].step is None
    assert ammu[1].right == "hold:cup"
    rest = ln[1].end + animate.CUT
    there = who(a, rest + 1.5)
    assert there["ammu"].right == "give4:cup" and there["tahsin"].left.startswith("take")
    assert abs(there["ammu"].x - there["tahsin"].x) <= acts.NEAR["flat"] + 1
    after = who(a, ln[2].start + .1)
    assert after["tahsin"].right == "hold:cup" and ":" not in after["ammu"].right and after["ammu"].x == there["ammu"].x
    gone = [who(a, ln[3].end + animate.CUT + s) for s in (.1, .6)]
    assert gone[0]["ammu"].x > gone[1]["ammu"].x and "ammu" not in who(a, ln[4].start + .1)


def test_a_hug_is_one_picture_of_two_and_then_they_stand_apart(film):
    a, ln, total = film
    t = ln[6].end + animate.CUT
    seen = [who(a, t + s) for s in np.arange(0, 3, .1)]
    hugs = [p for s in seen for p in s.values() if p.hugs]
    assert hugs and {h.key for h in hugs} | {h.hugs[0] for h in hugs} == {"tahsin", "abbu"} and not any(p.hugs for p in seen[0].values())
    assert not any(p.hugs for p in who(a, t + 3.02).values())


def test_every_frame_can_be_drawn(film):
    a, _, total = film
    for f in range(0, round(total * 30), 11):
        assert a.frame(f).size == a.size


def test_someone_in_the_way_steps_aside():
    here = ["a", "b", "c"]
    lines = [animate.Line(0, "a", 0, "neutral", "down", "pan", "x", act={"do": "give", "who": "a", "to": "c", "what": "cup"})]
    x = acts.places({"a": 600, "b": 1700, "c": 2600}, lines, 0, True, lambda n: here, 720, 3360)
    assert x["c"] - x["a"] == 720 and x["a"] - x["b"] == acts.ROOMY
    assert acts.places({"a": 600, "b": 1700, "c": 2600}, lines, 0, False, lambda n: here, 720, 3360)["a"] == 600
    assert acts.beside({"a": 600, "b": 1700}, "a", "b", ["a", "b"], 640, 3360) == 1060


def test_a_plain_script_keeps_its_timing():
    assert acts.time_of(line("Ammu")) == 0 and animate.pause_of(line("Ammu")) == 0
    assert animate.pause_of(line("Ammu", exit=["Ammu"])) == acts.LEAVE
    assert animate.pause_of(line("Ammu", exit=["Ammu"], act={"do": "hug"})) == acts.ACTS["hug"] + acts.LEAVE
    lines, _ = timed(acted()[0], CAST)
    assert ("steps", lines[1].end + .15) in sounds.when(lines)


@pytest.mark.parametrize("name", list(recipes.HAND))
def test_everything_for_the_hand_exists_in_both_styles(name):
    assert recipes.parts(recipes.HAND[name])
    empty, c = limbs.Wide().im.tobytes(), limbs.Wide()
    limbs.thing(c, name, 300, 700)
    assert c.im.tobytes() != empty


def test_a_walk_moves_the_legs_and_not_the_face():
    p = limbs.Puppet(rig.CAST["tahsin"], rig.LIMBS["tahsin"])
    a, b = p("happy", step=1), p("happy", step=4)
    assert a.size == b.size and a.crop((0, 1100, a.width, 1500)).tobytes() != b.crop((0, 1100, b.width, 1500)).tobytes()


def test_a_built_person_gets_one_picture_per_step_and_keeps_the_mouths(tmp_path):
    fig = studio.ModelFigure(tmp_path, "rafi", {}, "model", turn=studio.PROFILE)
    jobs = fig.jobs([("happy", "down", "hold:cup", 2, False, 1), ("happy", "down", "down", 2, False, None)])
    names = sorted(Path(j["out"]).name for j in jobs)
    assert names == ["happy-2.png", "happy-down-down.png", "happy-down-hold_cup-walk1.png"]
    assert [j.get("walk") for j in jobs if "walk" in j["out"]] == [round(1 / studio.WALK, 3)] and studio.WALK == acts.STEPS


@pytest.mark.parametrize("who", list(rig.CAST))
def test_everyone_of_the_comedy_has_feet_on_the_floor(who):
    """The boss was first drawn for video calls only, as a suit that ran out of the picture."""
    p = limbs.Puppet(rig.CAST[who], rig.LIMBS[who])
    for more in ({}, {"step": 1}, {"right": "hip"}, {"right": "hold:cup"}):
        a = np.asarray(p("neutral", 0, more.pop("left", "down"), more.pop("right", "down"), **more).getchannel("A"))
        assert a[1440:1460].any() and not a[1495:].any(), (who, more)
    legs = np.flatnonzero(np.asarray(p("neutral", 0, "down", "down", step=1).getchannel("A"))[1350] > 128)
    if rig.LIMBS[who].get("hem"):  # with trousers on, a step parts the legs
        assert np.diff(legs).max() > 20


@pytest.mark.parametrize("top", recipes.FIGURE["top"])
@pytest.mark.parametrize("bottom", recipes.FIGURE["bottom"])
def test_every_drawn_person_has_feet_on_the_floor(top, bottom):
    from autopilot.builders import figure2d
    a = np.asarray(figure2d.draw({"top": top, "bottom": bottom})("neutral", 0, "down", "down").getchannel("A"))
    assert a[round(a.shape[0] * .955):round(a.shape[0] * .98)].any() and not a[-3:].any()
