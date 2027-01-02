"""One story from a short chat: the season's free checks, its planning, what each episode's writers are told, and the memory."""
import copy
import json
import subprocess
from pathlib import Path

import pytest

from autopilot import captions
from autopilot import writers_room as wr
from autopilot.shows import languages, season
from autopilot.shows.show import Show, load
from autopilot.sitcom import dashboard as pc
from autopilot.sitcom import prepare

ABLE = {"cast": {"characters": {"rafi": {"aliases": ["Rafi"]}, "mina": {"aliases": ["Mina"]}}}, "places": ["gate"], "most": 4}


def plan(first=1, n=4):
    last = first + n - 1
    return {"title": "The Empty Plate", "heart": "h", "question": "q", "ending": "Everyone knew.",
            "lead": {"name": "Rafi", "wants": "respect", "needs": "to be known", "believes": "love is a prize"},
            "people": [{"name": "Mina", "wants": "truth", "hides": "a job", "changes": "judge to ally"}],
            "threads": [{"id": f"t{i}", "what": f"thing {i}", "opens": first + min(i, n - 2), "grows": [], "pays": last, "how": "it pays"} for i in range(3)],
            "episodes": [{"n": k, "title": f"Step {k}", "when": "next day", "pitch": f"Pitch {k}. More.", "because": f"cause {k}", "changes": f"change {k}", "feels": "f",
                          "leaves": {"question": f"Why {k}?", "answered": k + 1} if k < last else None, "cast": ["Rafi"], "places": ["gate"]} for k in range(first, last + 1)], "asks": []}


def memory(text="It happened. In detail.", **kw):
    return {"happened": text, "changed": [], "knows": [], "secrets": [], "open": [], "details": [], "callbacks": [], "missed": [], **kw}


def made(step, **kw):
    return {"id": f"e{step}", "step": step, "title": f"Step {step}", "brief": "idea", "status": "approved", "memory": memory(f"Event {step}. Long tail {step}."), "comments": [], **kw}


class FakeLLM:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def complete(self, prompt):
        self.prompts.append(prompt)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return json.dumps(a, ensure_ascii=False)


@pytest.fixture
def show(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = Show(tmp_path / "series" / "gate", name="Gate", genre="drama", language="tamil", lead="Rafi", premise="A guard.", faces=["neutral"])
    s.save()
    s.bible.write_text("## Cast\n**Rafi**: guard.\n**Mina**: nurse.\n## Places\n- **gate**: a gate at night\n", encoding="utf-8")
    s.cast.write_text(json.dumps({"characters": {"rafi": {"aliases": ["Rafi"]}, "mina": {"aliases": ["Mina"]}}}), encoding="utf-8")
    return s


def verdict(score, v="pass", notes=()):
    return {"score": score, "verdict": v, "notes": list(notes), "retell": "r", "best": "b"}


# ---- what can be counted ----

def test_a_good_plan_passes():
    assert season.check(plan(), 1, 4, ABLE, "Rafi") == []


@pytest.mark.parametrize("change,problem", [
    (lambda p: p["episodes"].pop(), "numbered 1 to 4"),
    (lambda p: p["episodes"][1].update(because=" "), "episode 2 is missing because"),
    (lambda p: p["episodes"][1].update(cast=["Shuvo"]), "episode 2: "),
    (lambda p: p["episodes"][1].update(places=["moon"]), "episode 2: "),
    (lambda p: p["episodes"][1].update(title="Step 1"), "same title"),
    (lambda p: p["threads"][0].update(opens=4), "pay off in a later one"),
    (lambda p: p["threads"][0].update(grows=[4]), "between its planting and its payoff"),
    (lambda p: [t.update(pays=3) for t in p["threads"][:2]] and p["threads"].pop(), "no thread pays off in the last"),
    (lambda p: p["threads"][1].update(opens=1), "episode 2 touches no thread"),
    (lambda p: p["episodes"][-1].update(cast=["Mina"]), "Rafi must be in the first and the last"),
    (lambda p: p["episodes"][0].pop("leaves"), 'episode 1 needs "leaves"'),
    (lambda p: p["episodes"][1]["leaves"].update(answered=2), "episode 2 leaves must be answered in a later"),
    (lambda p: p["episodes"][1]["leaves"].update(answered=5), "episode 2 leaves must be answered in a later"),
    (lambda p: p["episodes"][3].update(leaves={"question": "And now?", "answered": 5}), "the last, so it leaves no question"),
    (lambda p: [e["leaves"].update(answered=4) for e in p["episodes"][:3]], "episodes 2 and 3 answer none"),
    (lambda p: p.update(asks=[{"question": "q"}]), "asks: at most 3"),
    (lambda p: p.update(bolder=[{"idea": "x"}]), "bolder: at most 2"),
])
def test_what_breaks_a_story_is_counted(change, problem):
    p = plan()
    change(p)
    assert any(problem in x for x in season.check(p, 1, 4, ABLE, "Rafi")), season.check(p, 1, 4, ABLE, "Rafi")


def test_a_thread_nobody_sees_for_long_is_a_problem():
    p = plan(n=6)
    assert any("viewers forget it" in x for x in season.check(p, 1, 6, ABLE, "Rafi"))


def test_a_question_may_not_wait_for_ever():
    p = plan(n=6)
    p["episodes"][0]["leaves"]["answered"] = 6
    assert any("waits 5 episodes" in x for x in season.check(p, 1, 6, ABLE, "Rafi"))


def test_each_writer_gets_the_questions_of_their_episode_and_an_older_plan_has_none():
    p = plan()
    p["episodes"][0]["leaves"]["answered"] = 3
    two, three, last = (season.for_writer({"season": p, "episodes": [made(1)]}, n) for n in (2, 3, 4))
    assert "STILL OPEN: Why 1?" in two and "LEAVE THEM ASKING: Why 2?" in two and "ANSWER: " not in two
    assert three.count("ANSWER: since") == 2 and "ANSWER: since episode 3" in last and "LEAVE THEM" not in last
    assert "Leaves the viewer asking: Why 1? (answered in episode 3)" in season.plan_text(p)
    old = plan()
    for e in old["episodes"]:
        e.pop("leaves")
    told = season.for_writer({"season": old, "episodes": [made(1)]}, 2)
    assert "LEAVE THEM" not in told and "STILL OPEN" not in told and "viewer asking" not in season.plan_text(old)
    # changed later: what is made stays without a question, what is new has one
    new = plan()
    assert season.check(new, 1, 4, ABLE, "Rafi", old["episodes"][:2], old["threads"]) == []


def test_made_episodes_come_back_as_they_were_and_their_threads_must_still_pay():
    old, new = plan(), plan()
    new["episodes"][0].update(title="Rewritten history")
    assert season.check(new, 1, 4, ABLE, "Rafi", old["episodes"][:1], old["threads"]) == []
    assert new["episodes"][0]["title"] == "Step 1"
    new["threads"][0]["id"] = "other"
    problems = season.check(new, 1, 4, ABLE, "Rafi", old["episodes"][:1], old["threads"])
    assert any("t0 was planted in episode 1" in x for x in problems) and any("other cannot be planted" in x for x in problems)


# ---- planning ----

def test_the_plan_is_judged_and_rewritten_and_the_best_round_is_kept(show):
    better = plan() | {"title": "Better"}
    writer, critic = FakeLLM(plan(), better, plan() | {"title": "Worse"}), FakeLLM(verdict(5, "fix", ["2 and 3 can swap"]), verdict(7, "fix", ["nearly"]), verdict(6, "fix"))
    got = season.plan_season(writer, critic, show, {"talk": "Answer: a guard who lies", "season_length": 4})
    assert (got["title"], got["editor"]["score"], got["editor"]["passed"], got["number"]) == ("Better", 7, False, 1)
    assert "a guard who lies" in writer.prompts[0] and "2 and 3 can swap" in writer.prompts[1] and "Rafi, Mina" in writer.prompts[0]


def test_a_failed_rewrite_keeps_the_judged_plan(show):
    got = season.plan_season(FakeLLM(plan(), RuntimeError("busy")), FakeLLM(verdict(5, "fix", ["x"])), show, {"talk": "t", "season_length": 4})
    assert got["title"] == "The Empty Plate" and not got["editor"]["passed"]


def test_a_change_keeps_what_is_made_and_the_next_season_goes_on_from_the_ending(show):
    old = {**plan(), "number": 1}
    writer = FakeLLM(plan())
    season.plan_season(writer, FakeLLM(verdict(9)), show, {"talk": "t", "season": old, "season_note": "Mina first", "episodes": [made(1)]})
    assert "Mina first" in writer.prompts[0] and "Episodes 1 are already made" in writer.prompts[0] and "Event 1." in writer.prompts[0]
    writer = FakeLLM(plan(first=5))
    got = season.plan_season(writer, FakeLLM(verdict(9)), show, {"talk": "t", "season": old, "season_length": 4, "episodes": [made(n) for n in (1, 2, 3, 4)]})
    assert got["number"] == 2 and [e["n"] for e in got["episodes"]] == [5, 6, 7, 8] and "Everyone knew." in writer.prompts[0]


def test_the_next_story_knows_every_story_before_it_and_what_the_owner_wants_in_it(show):
    first, second = {**plan(), "number": 1, "title": "The Plate"}, {**plan(first=5), "number": 2, "title": "The Kite", "ending": "He let go."}
    writer = FakeLLM(plan(first=9))
    got = season.plan_season(writer, FakeLLM(verdict(9)), show, {"talk": "t", "season": second, "arcs": [first], "season_next": 1, "season_note": "A wedding", "season_length": 4,
                                                                 "episodes": [made(n) for n in range(1, 9)]})
    assert got["number"] == 3 and [e["n"] for e in got["episodes"]] == [9, 10, 11, 12]
    told = writer.prompts[0]
    assert '1. "The Plate"' in told and '2. "The Kite"' in told and "ended like this: He let go." in told and "A wedding" in told and "YOUR PLAN SO FAR" not in told
    writer = FakeLLM(plan())  # another first story in place of one that wasn't wanted
    assert season.plan_season(writer, FakeLLM(verdict(9)), show, {"talk": "t", "season": None, "season_next": 1, "season_note": "Lighter", "season_length": 4, "episodes": []})["number"] == 1
    assert "Lighter" in writer.prompts[0]


def test_what_the_owner_wrote_by_hand_is_to_be_kept(show):
    old = plan()
    old["episodes"][2]["own"] = True
    writer = FakeLLM(plan())
    season.plan_season(writer, FakeLLM(verdict(9)), show, {"talk": "t", "season": old, "season_note": "fit the rest", "episodes": []})
    assert 'marked "own"' in writer.prompts[0]


def test_an_episode_of_an_earlier_story_is_written_from_its_own_story():
    context = {"season": plan(first=5), "arcs": [{**plan(), "heart": "the first heart"}], "episodes": [made(1)]}
    told = season.for_writer(context, 2)
    assert "the first heart" in told and "because: cause 2" in told and "runs to episode 4" in told


# ---- what the writers are told ----

def test_the_story_so_far_leaves_out_what_was_rejected_or_made_again():
    eps = [made(2), made(1, id="old"), made(1, id="new", memory=memory("The new one.")), made(3, status="rejected")]
    assert [e["id"] for e in season.told({"episodes": eps})] == ["new", "e2"]


def test_old_episodes_are_told_short_and_facts_are_kept():
    eps = [made(n) for n in range(1, 9)]
    eps[0]["memory"] = memory("Event 1. Long tail 1.", details=["the envelope is blue"], secrets=["an old secret"], knows=[{"who": "Mina", "what": "the job is gone"}])
    text = season.tell(eps)
    assert "Long tail 1" not in text and "Long tail 8" in text
    assert "the envelope is blue (ep 1)" in text and "Mina: the job is gone (ep 1)" in text and "an old secret" not in text


def test_each_step_is_told_its_cause_its_threads_and_what_comes_next_but_not_itself():
    context = {"season": plan(), "episodes": [made(1), made(2)]}
    text = season.for_writer(context, 2, run_id="e2")
    for words in ("because: cause 2", "change 2", "PLANT: thing 1", "Next comes \"Step 3\"", "Event 1.", "Everyone knew.", "Mina wants truth, and hides a job", "For you alone: it pays off in episode 4"):
        assert words in text
    assert "Event 2" not in text
    again = season.for_writer(context, 1, run_id="e1")  # made again after the next one exists
    assert "set AFTER this one" in again and "Event 2." in again and "(nothing yet: this is the beginning)" in again


def test_a_one_off_knows_the_story_and_may_not_move_it():
    assert "must not move the season" in season.for_writer({"season": plan(), "episodes": [made(1)]}, 0)
    assert season.for_writer({"season": None, "episodes": []}, 0) == ""


def test_the_continuity_judge_reads_the_story_and_the_others_know_what_is_planted_on_purpose():
    ep = json.loads(Path("series/bangla-comedy/episodes/ep01.json").read_text(encoding="utf-8"))
    llm = FakeLLM(*[verdict(9) | {"fixes": []} for _ in range(len(wr.JUDGES) + 1)])
    got = wr.judge(llm, "bible", ep, {**wr.profile_for(None), "story": "THE STORY SO FAR: the envelope is blue"})
    assert "continuity" in got and sum("the envelope is blue" in p for p in llm.prompts) >= 2
    viewer = next(p for p, name in zip(llm.prompts, got) if name == "viewer")
    assert "the envelope is blue" not in viewer  # a stranger stays a stranger


def test_the_story_reaches_the_logic_editor_but_not_the_stamp(tmp_path, monkeypatch):
    seen = []

    def fix(llm, ep, bible, rounds, show):
        seen.append(bible)
        raise InterruptedError
    monkeypatch.setattr(prepare.logic, "fix", fix)
    with pytest.raises(InterruptedError):
        prepare.prepare(None, {"title": "t", "scenes": []}, "B", {"characters": {}}, tmp_path, log=lambda m: None, story="the envelope is blue")
    assert "the envelope is blue" in seen[0]
    assert "story" not in prepare.stamp_of.__code__.co_varnames  # the rest of the run works the stamp out without it


# ---- the memory ----

def test_a_memory_is_checked_and_kept_short(show):
    llm = FakeLLM({"happened": ""}, memory("x" * 2000, details=["d" * 900]))
    m = season.remember(llm, show, {"title": "t", "logline": "l", "scenes": [{"place": "gate", "lines": [{"who": "Rafi", "text": "hi"}]}]}, "the plan")
    assert len(m["happened"]) == 900 and len(m["details"][0]) == 300 and "the plan" in llm.prompts[0]
    assert season.check_memory(memory(knows=[{"who": "Mina"}])) and season.check_memory(memory(open=["x"] * 7)) and not season.check_memory(memory())


# ---- through the dashboard ----

class Dash:
    def __init__(self, context, info=None):
        self.context, self.info, self.sent, self.reports = context, info or {}, [], []

    def _call(self, path, body=None, timeout=15):
        if body is not None:
            self.sent.append((path, body))
            return {"ok": True}
        return self.context if path.endswith("/context") else self.info

    def report(self, run_id, **f):
        self.reports.append(f)
        return {"ok": True}


def test_the_season_goes_back_with_the_wish_it_answers_and_a_failure_is_told(show):
    dash = Dash({"talk": "t", "season_length": 4, "season_asked": "then", "episodes": []})
    assert pc.make_season(dash, "gate", FakeLLM(plan()), FakeLLM(verdict(9))) == 0
    path, body = dash.sent[-1]
    assert path == "/api/shows/gate/season" and body["asked"] == "then" and body["season"]["editor"]["passed"]
    dash = Dash({"talk": "t", "season_length": 4, "season_asked": "then"})
    assert pc.make_season(dash, "gate", FakeLLM(RuntimeError("out of allowance")), FakeLLM()) == 1
    assert dash.sent[-1][1]["failed"] and dash.sent[-1][1]["asked"] == "then"


def test_a_step_is_never_written_blind(show):
    written = []

    def write(cmd, **k):
        written.append(cmd)
        return subprocess.CompletedProcess(cmd, 1)
    dash = Dash({}, {"brief": "Step 2", "series": "gate", "step": 2})
    assert pc.story(dash, "s1", run=write) == 1
    assert not written and "storyline could not be read" in dash.reports[-1]["detail"]
    Path("out/s2").mkdir(parents=True)
    Path("out/s2/room.log").write_text("x", encoding="utf-8")
    dash = Dash({"season": plan(), "episodes": [made(1)]}, {"brief": "Step 2", "series": "gate", "step": 2})
    pc.story(dash, "s2", run=write)
    told = Path(written[-1][written[-1].index("--story") + 1]).read_text(encoding="utf-8")
    assert "because: cause 2" in told and "Event 1." in told


# ---- any language ----

def test_every_language_has_speech_a_code_and_letters_the_captions_can_draw():
    for key, x in languages.ALL.items():
        assert x["code"] and languages.speech(key)
        if x["script"] not in ("LATIN", "BENGALI"):
            assert languages.in_script(x["native"], key), key
            assert captions.script_fonts(x["native"]) or x["script"] in captions.SCRIPTS, key
    assert not languages.in_script("office meeting", "tamil") and languages.in_script("office", "swahili")


def test_a_script_in_the_wrong_language_goes_back(show):
    prof = wr.profile_for(show)
    ep = {"title": "t", "logline": "l", "scenes": [{"place": "gate", "start": ["Rafi"], "lines": [{"who": "Rafi", "text": "hello there", "expression": "neutral", "pose": "down", "camera": "wide"}] * 4}]}
    assert any("Tamil's own script" in p for p in wr.validate(copy.deepcopy(ep), ["Rafi"], prof))
    for ln in ep["scenes"][0]["lines"]:
        ln["text"] = "வணக்கம் office"
    assert not any("own script" in p for p in wr.validate(ep, ["Rafi"], prof))


def test_the_look_picked_in_the_chat_stays_with_the_show(show):
    show.level = "painted"
    show.save()
    assert load(show.dir).level == "painted"


# ---- new people and places ----

SHIRIN = {"name": "Shirin Khala", "who": "his aunt", "look": "old, maroon sari"}
ROOF = {"key": "roof_top", "look": "a roof with washing lines"}


def plan_with_new(**new):
    p = plan()
    p["new"] = {"characters": [dict(SHIRIN)], "places": [dict(ROOF)], **new}
    p["episodes"][1]["cast"].append("Shirin")
    p["episodes"][2]["places"] = ["roof_top"]
    return p


def test_a_season_may_ask_for_someone_new_only_where_they_can_be_built():
    able = {**ABLE, "new": True}
    p = plan_with_new()
    assert season.check(p, 1, 4, able, "Rafi") == [] and ABLE["places"] == ["gate"] and len(ABLE["cast"]["characters"]) == 2
    assert season.needed(p, 1) == {"characters": [], "places": []}
    assert season.needed(p, 2)["characters"][0]["name"] == "Shirin Khala" and season.needed(p, 3)["places"] == [ROOF]
    assert "to be built: Shirin Khala" in season.plan_text(p)
    assert any("'Shirin' has no drawing" in x for x in season.check(plan_with_new(), 1, 4, ABLE, "Rafi"))


@pytest.mark.parametrize("new,problem", [
    ({"characters": [{**SHIRIN, "name": "শিরিন"}]}, "Latin letters"),
    ({"characters": [SHIRIN, {**SHIRIN, "name": "Mina Begum"}]}, "first name of someone else"),
    ({"characters": [SHIRIN, {**SHIRIN, "name": "Tuli"}]}, "Tuli is in no episode"),
    ({"places": [ROOF, {**ROOF, "key": "Old Yard"}]}, "lowercase words"),
    ({"places": [ROOF, {**ROOF, "key": "yard"}, {**ROOF, "key": "lane"}]}, "at most 2 new places"),
    ({"places": "roof"}, "needs a list"),
])
def test_what_cannot_be_built_is_sent_back(new, problem):
    found = season.check(plan_with_new(**new), 1, 4, {**ABLE, "new": True}, "Rafi")
    assert any(problem in x for x in found), found


def test_whoever_is_there_already_is_not_asked_for_again():
    p = plan()
    p["new"] = {"characters": [{**SHIRIN, "name": "Mina"}], "places": [{**ROOF, "key": "gate"}]}
    assert season.check(p, 1, 4, {**ABLE, "new": True}, "Rafi") == [] and p["new"] == {"characters": [], "places": []}


class Builder:
    KIT_LEVELS = {"toon": "toon"}

    def __init__(self, fail=""):
        self.asked, self.fail = [], fail

    def make(self, show_dir, wants, llm, log=print):
        if self.fail:
            raise ValueError(self.fail)
        self.asked.append(wants)
        return {"characters": [c["name"] for c in wants["characters"]], "places": [w["key"] for w in wants["places"]]}

    def drawn_as(self, show):
        return show.level or "painted"

    def cast_and_places(self, show, llm, log=print):
        self.asked.append("everyone")
        return True


def test_new_people_are_built_before_the_episode_that_needs_them_is_written(show, monkeypatch):
    b, order = Builder(), []
    monkeypatch.setattr(season, "builder", lambda: b)
    monkeypatch.setattr(pc, "send_pictures", lambda *a: order.append("pictures"))

    def write(cmd, **k):
        order.append("write")
        return subprocess.CompletedProcess(cmd, 1)
    for n in (1, 2):
        (Path("out") / f"n{n}").mkdir(parents=True)
        (Path("out") / f"n{n}" / "room.log").write_text("x", encoding="utf-8")
        pc.story(Dash({"season": plan_with_new(), "episodes": []}, {"brief": "b", "series": "gate", "step": n}), f"n{n}", run=write)
    assert order == ["write", "pictures", "write"] and b.asked == [{"characters": [SHIRIN], "places": []}]
    monkeypatch.setattr(season, "builder", lambda: Builder("no Blender"))
    dash = Dash({"season": plan_with_new(), "episodes": []}, {"brief": "b", "series": "gate", "step": 2})
    assert pc.story(dash, "n3", run=write) == 1 and order[-1] == "write" and len(order) == 3
    assert "could not be built" in dash.reports[-1]["detail"] and "no Blender" in dash.reports[-1]["log_append"]


def test_the_planner_hears_about_new_people_only_when_there_is_a_builder(show, monkeypatch):
    for b, said in ((None, False), (Builder(), True)):
        monkeypatch.setattr(season, "builder", lambda: b)
        llm = FakeLLM(plan())
        season.plan_season(llm, FakeLLM(verdict(9)), show, {"talk": "t", "season_length": 4, "episodes": []})
        assert ("New people and places" in llm.prompts[0]) == said and ('"new": {' in llm.prompts[0]) == said


def test_a_show_in_a_built_level_is_never_painted(show, monkeypatch):
    b = Builder()
    monkeypatch.setattr(season, "builder", lambda: b)
    show.level = "toon"
    show.save()
    dash = Dash({}, {"shows": [{"slug": "gate", "name": "Gate", "genre": "drama", "premise": "p"}]})
    assert pc.build_show(dash, "gate", llm=FakeLLM(), painter=object()) == 0
    assert b.asked == ["everyone"] and dash.sent[-1][1]["status"] == "ready"
