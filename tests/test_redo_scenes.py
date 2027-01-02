"""Changing single scenes and lines of a finished episode, and taking the change back (sitcom/kept.py, sitcom/rescene.py)."""
import json
from pathlib import Path

import pytest

from autopilot.shows.show import load
from autopilot.sitcom import animate, kept, rescene, shorts, voices
from autopilot.sitcom.run import Runner
from test_kept_episode import EP, Dash, made, recording, stored  # noqa: F401
from test_shows_cloud import FakeDash, engine, world  # noqa: F401
from test_sitcom import CAST, tone_then_silence, write_wav

SHOW = Path("series/bangla-comedy")


def ready(out):
    return json.loads((out / "ready.json").read_text(encoding="utf-8"))


def finished(out):
    """As it is when the video, its Shorts and the script on the dashboard are done."""
    for name in ("episode.json", "ready.json"):
        (out / name).write_text(json.dumps({**EP, "dressed": True} if name == "ready.json" else EP), encoding="utf-8")
    (out / "for-owner.json").write_text(json.dumps({"v": "1", "episode": EP}), encoding="utf-8")
    (out / "shorts.json").write_text(json.dumps({"shorts": [{"drawn": "a"}]}), encoding="utf-8")
    for name in ("episode.mp4", "short 1.mp4"):
        (out / name).write_bytes(b"v")
    kept.mark_drawn(out)
    return out


def test_one_line_said_again_takes_out_only_its_own_recording(made):  # noqa: F811
    finished(made)
    gone = kept.take_out(made, "scenes", [{"line": 2, "say": "slower"}], CAST)
    assert gone == ["drawn.txt", f"voices/{recording(made, 2, 'abbu', 'তিন').name}"]
    ln = ready(made)["scenes"][1]["lines"][0]
    assert (ln["take"], ln["say"], ln["text"]) == (1, "slower", "তিন") and voices.delivery(ln) == "slower"
    assert "voice" not in kept.manifest(made, CAST)["scenes"][1]["lines"][0]


def test_new_words_go_into_every_copy_of_the_script(made):  # noqa: F811
    finished(made)
    kept.take_out(made, "scenes", [{"line": 0, "text": " নতুন   কথা "}], CAST)
    assert ready(made)["scenes"][0]["lines"][0]["text"] == "নতুন কথা"
    assert json.loads((made / "episode.json").read_text(encoding="utf-8"))["scenes"][0]["lines"][0]["text"] == "নতুন কথা"
    assert json.loads((made / "for-owner.json").read_text(encoding="utf-8"))["episode"]["scenes"][0]["lines"][0]["text"] == "নতুন কথা"


@pytest.mark.parametrize("fixes", [None, [], [{"line": 9, "say": ""}], [{"scene": 5, "change": "x"}]])
def test_a_change_of_something_that_is_not_there_is_refused(made, fixes):  # noqa: F811
    with pytest.raises(ValueError):
        kept.take_out(made, "scenes", fixes, CAST)


def test_only_the_lines_asked_for_are_recorded_and_the_old_recording_is_never_cut_again(made):  # noqa: F811
    kept.take_out(made, "scenes", [{"line": 2, "say": ""}], CAST)
    asked = []

    def speak(key, items, path):
        asked.append((key, items, path.name))
        tone_then_silence(path, [(1.0, 0.2)])
    ep = ready(made)
    lines, keys = [ln for sc in ep["scenes"] for ln in sc["lines"]], ["abbu", "ammu", "abbu"]
    [(key, left, whole)] = voices.missing(lines, keys, CAST, made / "voices")
    assert (key, left) == ("abbu", [2]) and whole.name.startswith("_abbu_again-")
    heard = []
    paths = voices.voice_batched(ep, CAST, made / "voices", speak, sleep=lambda s: None, listen=lambda p, w: heard.append(1) or '{"starts": [{"line": 0, "start": 0.0}], "extra": []}')
    assert [(k, [t for t, _ in items]) for k, items, _ in asked] == [("abbu", ["তিন"])] and heard == [1]
    assert all(p.exists() for p in paths) and not voices.missing(lines, keys, CAST, made / "voices")
    assert animate.recordings(animate.load_lines(ep, CAST), made / "voices", CAST) == paths


def test_the_version_before_comes_back_and_that_can_be_undone_too(made):  # noqa: F811
    finished(made)
    old = recording(made, 0, "abbu", "এক")
    sound = old.read_bytes()
    kept.take_out(made, "scenes", [{"line": 0, "text": "চার"}], CAST)
    new = recording(made, 0, "abbu", "চার").with_name(voices.line_path(Path("x"), 0, "abbu", "চার", CAST["characters"]["abbu"]["voice"], 1).name)
    write_wav(new, 2.0)
    (made / "shorts.json").write_text(json.dumps({"shorts": [{"drawn": "b"}]}), encoding="utf-8")
    assert kept.manifest(made, CAST)["before"]
    gone = kept.take_out(made, "before")
    assert ready(made)["scenes"][0]["lines"][0]["text"] == "এক" and old.read_bytes() == sound
    assert f"voices/{new.name}" in gone and "short 1.mp4" in gone  # the Short of the newer version is drawn again
    kept.take_out(made, "before")
    assert ready(made)["scenes"][0]["lines"][0]["text"] == "চার" and new.exists() and not old.exists()


def test_without_a_version_before_there_is_nothing_to_go_back_to(made):  # noqa: F811
    with pytest.raises(ValueError):
        kept.take_out(made, "before")


def test_check_again_takes_the_words_of_now_and_keeps_their_recordings(made):  # noqa: F811
    finished(made)
    (made / "episode.json").write_text(json.dumps({**EP, "owner": "final"}), encoding="utf-8")
    ep = ready(made)
    ep["prepared_from"], ep["scenes"][0]["lines"][0]["text"] = "s", "চার"
    (made / "ready.json").write_text(json.dumps(ep), encoding="utf-8")
    gone = kept.take_out(made, "check", cast=CAST)
    script = json.loads((made / "episode.json").read_text(encoding="utf-8"))
    assert script["owner"] == "final" and script["scenes"][0]["lines"][0]["text"] == "চার"
    assert "prepared_from" not in ready(made) and not (made / kept.SAME_SCRIPT).exists()
    assert gone == ["drawn.txt", "shorts.json"]


def test_a_short_whose_scene_stayed_the_same_keeps_its_stamp(made):  # noqa: F811
    def stamps():
        ep = ready(made)
        lines = animate.load_lines(ep, CAST)
        wavs = animate.recordings(lines, made / "voices", CAST)
        return [shorts.digest(*shorts.shown(ep, lines, wavs, {"from_line": n, "to_line": n})) for n in (0, 2)]
    first = stamps()
    ep = ready(made)
    ep["scenes"][1]["music"] = "sad"
    (made / "ready.json").write_text(json.dumps(ep), encoding="utf-8")
    now = stamps()
    assert now[0] == first[0] and now[1] != first[1]


# ---- what the AI may do to a scene ----

SCRIPT = {"title": "x", "scenes": [
    {"place": "sitting_room", "start": ["Abbu", "Ammu"], "music": "warm", "lines": [
        {"who": "Abbu", "text": "এক", "expression": "happy", "pose": "down", "camera": "pan", "act": {"do": "hug", "who": "Abbu", "to": "Ammu"}},
        {"who": "Ammu", "text": "দুই", "expression": "happy", "pose": "down", "camera": "pan"}]},
    {"place": "kitchen", "start": ["Abbu", "Ammu"], "music": "sad", "lines": [{"who": "Abbu", "text": "তিন", "expression": "sad", "pose": "down", "camera": "wide"}]}]}


class AI:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def complete(self, prompt):
        self.asked.append(prompt)
        return json.dumps(self.answers.pop(0))


def change(*answers, scene=0, what="make Ammu angry"):
    ai = AI(*answers)
    return rescene.rescene({**json.loads(json.dumps(SCRIPT)), "asked": [{"scene": scene, "change": what}]}, load(SHOW), {}, ai, log=lambda m: None), ai


def test_a_scene_is_changed_as_asked_and_the_others_and_the_words_stay():
    ep, ai = change({"lines": [{"line": 1, "expression": "angry", "text": "অন্য", "who": "Abbu"}, {"line": 2, "expression": "angry"}],
                     "scenes": [{"scene": 0, "music": "tense"}, {"scene": 1, "music": "tense"}], "acts": [{"line": 0, "do": "walk_to", "who": "Ammu", "to": "Abbu"}],
                     "did": "Ammu is angry now.", "cannot": ""})
    first, second = ep["scenes"]
    assert first["lines"][1]["expression"] == "angry" and first["lines"][1]["text"] == "দুই" and first["lines"][1]["who"] == "Ammu"
    assert first["music"] == "tense" and first["lines"][0]["act"]["do"] == "walk_to"
    assert second == SCRIPT["scenes"][1]
    assert ep["changed"] == [{"scene": 0, "asked": "make Ammu angry", "did": "Ammu is angry now.", "cannot": ""}]
    assert "make Ammu angry" in ai.asked[0] and "hug" in ai.asked[0]


def test_a_face_that_does_not_exist_is_asked_again_and_then_the_scene_stays():
    bad = {"lines": [{"line": 1, "expression": "furious"}], "did": "x"}
    ep, ai = change(bad, bad)
    assert len(ai.asked) == 2 and "furious" in ai.asked[1]
    assert ep["scenes"] == SCRIPT["scenes"] and ep["changed"][0]["did"] == "" and "stays as it was" in ep["changed"][0]["cannot"]


def test_what_did_not_fit_is_said_and_not_claimed():
    ep, _ = change({"lines": [{"line": 0, "pose": "up"}], "acts": [{"line": 0, "do": "fly", "who": "Abbu", "to": "Ammu"}], "did": "Abbu flies.", "cannot": ""})
    assert "1 of the movements" in ep["changed"][0]["cannot"]


def test_play_it_another_way_needs_no_words():
    ep, ai = change({"lines": [{"line": 1, "pose": "hip"}], "did": "Another pose."}, what="")
    assert rescene.OTHER_WAY in ai.asked[0] and ep["scenes"][0]["lines"][1]["pose"] == "hip"


# ---- the run ----

class Listening(Dash):
    def __init__(self):
        self.told = []

    def report(self, run_id, **f):
        self.told.append(f)
        return {}


def test_new_words_are_sent_to_the_page_without_asking_for_another_yes(made, monkeypatch):  # noqa: F811
    finished(made)
    kept.take_out(made, "scenes", [{"line": 0, "text": "চার"}], CAST)
    dash = Listening()
    r = Runner(made / "episode.json", made, [], sleep=lambda s: None, dashboard=dash, show=str(SHOW))
    monkeypatch.setattr(r, "run", lambda args: pytest.fail("asked an AI"))
    assert r.prepare_step() and r.change_step({"script_ok": 1})
    [sent] = [f for f in dash.told if "script" in f]
    assert sent["script_stays"] and sent["script"]["scenes"][0]["lines"][0]["text"] == "চার"
    assert "asked" not in ready(made) and json.loads((made / "for-owner.json").read_text(encoding="utf-8"))["taken"] == [1, 0]


def test_the_cloud_takes_what_was_asked_from_the_dashboard(world):  # noqa: F811
    d = stored(world)
    dash = FakeDash([{"id": "story-1", "status": "awaiting_approval", "resume": 1, "redo": "scenes", "fixes": [{"line": 0, "say": "angrier"}], "episode_file": "series/bangla-comedy/episodes/ep01.json"}])
    seen = []
    e = engine(world, dash, act=lambda p, out: seen.append((p, ready(out))) or 0)
    e.storage.drop = lambda key, names: None
    assert e.main() == 0
    [(script, now)] = seen
    assert script.as_posix() == "out/story-1/episode.json"  # its own copy has the newest words
    assert now["scenes"][0]["lines"][0]["say"] == "angrier"
    assert d.exists()
