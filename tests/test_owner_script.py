"""The owner reads a script before it is voiced: what is sent, how changes go back in, and that their words stay theirs."""
import json
import shutil
from pathlib import Path

import pytest

from autopilot import writers_room as wr
from autopilot.shows.show import load
from autopilot.sitcom import owner, prepare
from autopilot.sitcom import dashboard as pc
from autopilot.sitcom.run import FOR_OWNER, Runner

SHOW = Path(__file__).resolve().parents[1] / "series" / "bangla-comedy"
CAST = json.loads((SHOW / "cast.json").read_text(encoding="utf-8"))
BIBLE = (SHOW / "bible.md").read_text(encoding="utf-8")


def ln(who, text, **kw):
    return {"who": who, "text": text, "expression": "neutral", "pose": "down", "camera": "pan", **kw}


def script():
    return {"title": "পাঁচশো টাকা", "logline": "l", "flags": [], "reels": [{"from_line": 0, "to_line": 1}], "scenes": [{"place": "bedroom", "start": ["Tahsin"], "lines": [
        ln("Tahsin", "আমার পাঁচশো টাকা কই?"),
        ln("Ammu", "কীসের টাকা?", enter=["Ammu"], pause=1, reactions={"Tahsin": "shocked"}),
        ln("Tahsin", "এই message টা দেখো।", show={"phone": {"from": "Abbu", "text": "টাকা আমি নিসি"}}, reactions={"Ammu": "angry"}),
        ln("Ammu", "আমি আসতেসি!", exit=["Ammu"]),
        ln("Abbu", "কী হইসে?", enter=["Abbu"]),
        ln("Tahsin", "কিছু না, Abbu।")]}]}


def edit(ep, notes=()):
    return json.loads(json.dumps(owner.view(ep, CAST, notes)))


def good(ep):
    return owner.problems(ep, SHOW) == []


def test_the_reader_sees_who_is_there_and_what_happens():
    lines = edit(script())["scenes"][0]["lines"]
    assert lines[1]["before"] == "Ammu comes in" and "1 s of silence" in lines[1]["after"] and lines[1]["room"] == ["Tahsin", "Ammu"]
    assert lines[2]["phone"] == {"from": "Abbu", "text": "টাকা আমি নিসি"} and "phone" not in lines[2]["after"]
    assert lines[3]["after"] == "Ammu leaves" and lines[3]["room"] == ["Tahsin"]


def test_nothing_changed_gives_the_same_script_and_new_words_keep_the_staging():
    ep = script()
    assert good(ep) and owner.apply(ep, edit(ep), CAST) == ep
    v = edit(ep)
    v["title"], v["scenes"][0]["lines"][0]["text"], v["scenes"][0]["lines"][2]["phone"]["text"] = "নতুন নাম", " নতুন\n কথা ", "আমি নিসি"
    new = owner.apply(ep, v, CAST)
    a, b = new["scenes"][0]["lines"][0], new["scenes"][0]["lines"][2]
    assert (new["title"], a["text"], b["show"]["phone"]) == ("নতুন নাম", "নতুন কথা", {"from": "Abbu", "text": "আমি নিসি"})
    assert new["scenes"][0]["lines"][1] == ep["scenes"][0]["lines"][1] and good(new)


@pytest.mark.parametrize("gone", [[0], [1], [2], [3], [4], [5], [1, 3], [0, 1], [3, 4], [0, 2, 5], [1, 2, 3, 4]])
def test_lines_can_go_and_everyone_left_still_stands_where_they_should(gone):
    v = edit(script())
    v["scenes"][0]["lines"] = [x for x in v["scenes"][0]["lines"] if x["n"] not in gone]
    new = owner.apply(script(), v, CAST)
    assert owner.problems(new, SHOW) == []
    before = {l["text"]: h for l, h, _ in wr.in_room(script())}
    speak = {l["who"].lower() for l in wr.lines(new)}
    for l, here, _ in wr.in_room(new):  # the same people as before, but for those who no longer say anything
        assert set(here) == {w for w in before[l["text"]] if w in speak}


@pytest.mark.parametrize("after", range(-1, 6))
def test_a_line_can_be_added_anywhere_for_someone_in_the_room(after):
    v = edit(script())
    lines = v["scenes"][0]["lines"]
    who = lines[after]["room"][-1] if after >= 0 else "Tahsin"
    lines.insert(after + 1, {"n": None, "who": who, "text": "আরেকটা কথা"})
    new = owner.apply(script(), v, CAST)
    assert len(wr.lines(new)) == 7 and wr.lines(new)[after + 1]["who"] == who and owner.problems(new, SHOW) == []


def test_a_script_that_does_not_fit_is_refused():
    for spoil in (lambda s: s.pop(), lambda s: s[0]["lines"].reverse(), lambda s: s[0]["lines"].clear(), lambda s: s[0]["lines"][0].update(n=99)):
        v = edit(script())
        spoil(v["scenes"])
        with pytest.raises(owner.BadEdit):
            owner.apply(script(), v, CAST)
    v = edit(script())
    v["scenes"][0]["lines"].insert(0, {"n": None, "who": "Nabila", "text": "হাই"})  # no drawing or voice
    assert any("Nabila" in p for p in owner.problems(owner.apply(script(), v, CAST), SHOW))


# ---- a whole run, with a stand-in dashboard and the real script check ----

class Dash:
    on = True

    def __init__(self, **row):
        self.row, self.log = {"review": 1, "script_ok": 0, **row}, []

    def _call(self, path, body=None, timeout=15):
        return None if self.row is None else dict(self.row)

    def report(self, run_id, **f):
        f = {k: v for k, v in f.items() if v is not None}
        self.log.append(f)
        if "script" in f:
            f["script_ok"] = 0
        self.row.update(json.loads(json.dumps(f)))
        return {"ok": True}


class Model:
    """Answers the story check with `holes` and `changes`, and directs whatever it is given."""

    def __init__(self):
        self.answer, self.asked = {"holes": [], "changes": [], "staging_notes": [], "through_line": "t"}, []

    def complete(self, prompt):
        self.asked.append("direct" if "You are the director" in prompt else "check")
        if self.asked[-1] == "check":
            return json.dumps(self.answer, ensure_ascii=False)
        ep = self.ep()
        return json.dumps({"through_line": "t", "arcs": {k: "calm" for k in CAST["characters"]},
                           "lines": [{"line": i, "beat": "b", "delivery": "flat"} for i in range(len(wr.lines(ep)))]})


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shutil.copytree(SHOW, "series/bangla-comedy")
    show, out, model, voiced = Path("series/bangla-comedy"), Path("out/s1"), Model(), []
    out.mkdir(parents=True)
    (out / "episode.json").write_text(json.dumps({**script(), "read_first": True}, ensure_ascii=False), encoding="utf-8")

    def go(dash):
        r = Runner(out / "episode.json", out, [], sleep=lambda s: None, dashboard=dash, show=str(show))
        model.ep = lambda: json.loads(r.episode.read_text(encoding="utf-8"))

        def run(args):
            assert args[0] == "autopilot.sitcom.prepare"
            said = []
            try:
                prepare.prepare(model, model.ep(), BIBLE, CAST, out, log=said.append, show=load(show))
            except prepare.LogicHoles as e:
                return 2, f"prepare: STOPPED, {e}"
            return 0, ""
        r.run = run
        r.voices_step = lambda: voiced.append(json.loads((out / "ready.json").read_text(encoding="utf-8"))) or False  # as far as this test goes
        from autopilot import alive
        monkeypatch.setattr(alive, "hold", lambda m: True)
        model.asked.clear()
        return r.main()
    return go, model, voiced


def test_the_script_waits_and_what_was_read_is_what_is_voiced(world):
    go, model, voiced = world
    better = "আমার পাঁচশো টাকা কে নিসে?"
    model.answer = {**model.answer, "holes": [{"lines": [0], "problem": "x", "severity": "minor"}], "changes": [{"line": 0, "text": better, "why": "x"}]}
    dash = Dash()
    assert go(dash) == FOR_OWNER and voiced == []
    assert dash.row["status"] == "script_ready" and dash.row["script"]["scenes"][0]["lines"][0]["text"] == better  # after the AI's own fixes
    dash.row["script_ok"] = 1
    go(dash)
    assert model.asked == [] and wr.lines(voiced[0])[0]["text"] == better  # approved as it was: no second check, no other words
    go(dash)
    assert model.asked == [] and len(voiced) == 2  # a later turn (voices waited) goes straight on


def test_the_owners_words_are_checked_but_never_changed(world):
    go, model, voiced = world
    dash = Dash()
    go(dash)
    dash.row["script"]["scenes"][0]["lines"][0]["text"] = "টাকা গেল কই, শুনি?"
    dash.row["script_ok"] = 1
    model.answer = {**model.answer, "holes": [{"lines": [0], "problem": "Who took it?", "severity": "major"}], "changes": [{"line": 0, "text": "অন্য কথা", "why": "x"}]}
    assert go(dash) == FOR_OWNER and voiced == [] and dash.row["status"] == "script_ready"
    again = dash.row["script"]
    assert again["scenes"][0]["lines"][0]["text"] == "টাকা গেল কই, শুনি?"
    assert again["notes"] == [{"lines": [0], "problem": "Who took it?", "major": True, "try": [{"line": 0, "text": "অন্য কথা"}]}]
    dash.row["script_ok"] = 2  # voice it as it is
    go(dash)
    assert wr.lines(voiced[0])[0]["text"] == "টাকা গেল কই, শুনি?"
    assert json.loads(Path("out/s1/episode.json").read_text(encoding="utf-8"))["owner"] == "final"


def test_a_second_edit_after_a_check_that_could_not_finish_is_what_is_voiced(world):
    go, model, voiced = world
    dash = Dash()
    go(dash)
    line = dash.row["script"]["scenes"][0]["lines"][0]
    line["text"], dash.row["script"]["rev"], dash.row["script_ok"] = "প্রথম কথা", 1, 1
    works = model.complete
    model.complete = lambda prompt: (_ for _ in ()).throw(RuntimeError("limit"))
    with pytest.raises(RuntimeError):
        go(dash)
    model.complete = works
    line = dash.row["script"]["scenes"][0]["lines"][0]
    line["text"], dash.row["script"]["rev"], dash.row["script_ok"] = "দ্বিতীয় কথা", 2, 1
    go(dash)
    assert wr.lines(voiced[-1])[0]["text"] == "দ্বিতীয় কথা"


def test_a_new_title_alone_is_not_checked_again(world):
    go, model, voiced = world
    dash = Dash()
    go(dash)
    dash.row["script"]["title"], dash.row["script_ok"] = "নতুন নাম", 1
    go(dash)
    assert model.asked == [] and voiced[0]["title"] == dash.row["title"] == "নতুন নাম"


def test_an_impossible_change_comes_back_with_the_reason(world):
    go, model, voiced = world
    dash = Dash()
    go(dash)
    dash.row["script"]["scenes"][0]["lines"].insert(0, {"n": None, "who": "Nabila", "text": "হাই"})
    dash.row["script_ok"] = 1
    assert go(dash) == FOR_OWNER and voiced == [] and "Nabila" in dash.row["script"]["notes"][0]["problem"]


def test_without_an_answer_from_the_dashboard_it_is_not_voiced(world):
    go, _, voiced = world

    class Down(Dash):
        def _call(self, *a, **k):
            return None
    assert go(Down()) == 1 and voiced == []


def test_an_episode_nobody_asked_to_read_goes_straight_on(world):
    go, model, voiced = world
    Path("out/s1/episode.json").write_text(json.dumps(script(), ensure_ascii=False), encoding="utf-8")
    dash = Dash(review=0)
    go(dash)
    assert model.asked == ["check", "direct"] and len(voiced) == 1 and len(dash.row["script"]["scenes"][0]["lines"]) == 6
    assert all(r.get("status") != "script_ready" for r in dash.log)


def test_a_hole_the_ai_cannot_fix_shows_the_script_too(world):
    go, model, voiced = world
    model.answer = {**model.answer, "holes": [{"lines": [2], "problem": "Whose phone?", "severity": "major"}]}
    dash = Dash(review=0)
    assert go(dash) == 1 and dash.row["status"] == "stopped" and dash.row["script"]["notes"][0]["problem"] == "Whose phone?"
    dash.row["script_ok"] = 2
    go(dash)
    assert len(voiced) == 1


# ---- length ----

def test_the_usual_length_changes_nothing_and_a_chosen_one_changes_every_number():
    usual = wr.profile_for(None)
    assert wr.sized(usual, "") is usual and wr.sized(usual, "5-9") is usual and wr.sized(usual, "x") is usual
    same = wr.sized(usual, "60-90")
    assert {k: same[k] for k in wr.COMEDY_LIMITS} == wr.COMEDY_LIMITS and same["writer"] == wr.WRITER and same["judges"] == wr.JUDGES
    for length, words, lines in (("30-45", (52, 88), (8, 12)), ("120-180", (210, 350), (32, 48)), ("240-300", (420, 583), (64, 80)), ("102-138", (178, 268), (27, 37))):
        p = wr.sized(usual, length)
        assert (p["words"], p["lines"]) == (words, lines)
        assert "60 to 90" not in p["writer"] + "".join(p["judges"].values()) and wr.in_words(*wr.duration(length)) in p["writer"] and wr.in_words(*wr.duration(length)) in p["bible"]


def test_a_painted_show_keeps_its_usual_two_to_three_minutes(tmp_path):
    from autopilot.shows.show import Show
    usual = wr.profile_for(Show(tmp_path, name="N", genre="horror", language="english"))
    same = wr.sized(usual, "120-180")
    assert same["words"] == (wr.MIN_WORDS, wr.MAX_WORDS) and same["writer"] == usual["writer"]
    short = wr.sized(usual, "60-90")
    assert short["words"] == (120, 210) and "(60 to 90 seconds)" in short["writer"] and "1 scene (2 at most)" in short["writer"]


def test_the_writers_and_judges_are_told_the_length(monkeypatch):
    prompts = []

    class Stop(Exception):
        pass

    def ask(llm, prompt, check=None, tries=3):
        prompts.append(prompt)
        raise Stop
    monkeypatch.setattr(wr, "ask_json", ask)
    with pytest.raises(Stop):
        wr.run_room(None, None, BIBLE, "idea", profile=wr.sized(wr.profile_for(None), "120-180"))
    assert "The owner chose 2 to 3 minutes for this one episode" in prompts[0] and "210 to 350 spoken words" in prompts[0] and "32 to 48 lines" in prompts[0]


def test_the_chosen_length_reaches_the_writers_room(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cmds = []

    def run(cmd, **kw):
        cmds.append(cmd)
        Path("out/s1/room/script.json").write_text(json.dumps({"title": "T", "flags": ["religion"], "scenes": []}), encoding="utf-8")
        return type("R", (), {"returncode": 0})()

    class Next:
        def main(self):
            return 7
    assert pc.story(Dash(brief="b", length="120-180"), "s1", run=run, runner=Next()) == 7  # to be read first, so flags don't stop it before
    assert cmds[0][-2:] == ["--length", "120-180"]
    assert json.loads(Path("out/s1/episode.json").read_text(encoding="utf-8"))["read_first"] is True
