"""What an episode keeps for its page, and making one part of it again (sitcom/kept.py)."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from autopilot import choices, parts, trace
from autopilot.checks import ffmpeg_exe
from autopilot.sitcom import cloud, kept, voices
from autopilot.sitcom.run import Runner
from test_shows_cloud import FakeDash, engine, world  # noqa: F401
from test_sitcom import CAST, write_wav
from test_trace import sent  # noqa: F401

LOOK = {"expression": "happy", "pose": "down", "camera": "pan"}
EP = {"title": "The phone", "scenes": [{"place": "sitting_room", "lines": [{"who": "Abbu", "text": "এক", **LOOK}, {"who": "Ammu", "text": "দুই", **LOOK}]},
                                       {"place": "kitchen", "lines": [{"who": "Abbu", "text": "তিন", **LOOK}]}]}


def recording(out, n, key, text):
    return voices.line_path(out / "voices", n, key, text, CAST["characters"][key]["voice"])


@pytest.fixture
def made(tmp_path):
    """An episode whose voices are recorded."""
    out = tmp_path / "out" / "ep1"
    (out / "voices").mkdir(parents=True)
    (out / "ready.json").write_text(json.dumps(EP), encoding="utf-8")
    for n, key, text in ((0, "abbu", "এক"), (1, "ammu", "দুই"), (2, "abbu", "তিন")):
        write_wav(recording(out, n, key, text), 1.0)
    for name in ("_abbu_all.wav", "_ammu_part1.wav"):
        write_wav(out / "voices" / name)
    return out


def test_the_page_gets_every_scene_with_each_line_its_recording_and_how_long_it_is(made):
    scenes = kept.manifest(made, CAST)["scenes"]
    assert [s["place"] for s in scenes] == ["sitting_room", "kitchen"]
    last = scenes[1]["lines"][0]
    assert last == {"n": 2, "who": "Abbu", "text": "তিন", "mood": "happy", "voice": f"voices/{recording(made, 2, 'abbu', 'তিন').name}", "key": "abbu", "seconds": 1.0}


def test_a_recording_of_an_older_wording_is_not_shown_as_the_line(made):
    changed = json.loads(json.dumps(EP))
    changed["scenes"][1]["lines"][0]["text"] = "চার"
    (made / "ready.json").write_text(json.dumps(changed), encoding="utf-8")
    assert "voice" not in kept.manifest(made, CAST)["scenes"][1]["lines"][0]


def test_an_episode_that_has_made_nothing_yet_has_an_empty_page(tmp_path):
    assert kept.manifest(tmp_path / "nothing", CAST) == {"takes": []}


def test_one_still_for_each_line_comes_from_the_finished_video(made):
    subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x180:r=10:d=6", str(made / "episode.mp4")], check=True)
    kept.stills(made, EP, CAST)
    rows = [ln for s in kept.manifest(made, CAST)["scenes"] for ln in s["lines"]]
    assert [r["still"] for r in rows] == ["stills/000.jpg", "stills/001.jpg", "stills/002.jpg"]
    assert all((made / r["still"]).stat().st_size for r in rows)


def test_the_video_is_drawn_again_only_when_something_it_is_made_of_changed(made):
    assert not kept.drawn(made)
    (made / "episode.mp4").write_bytes(b"v")
    kept.mark_drawn(made)
    assert kept.drawn(made)
    write_wav(recording(made, 0, "abbu", "এক"), 2.0)
    assert not kept.drawn(made)


@pytest.mark.parametrize("what, gone, left", [
    ("voices", {"voices": 5, "drawn.txt": 1, "short 1.mp4": 1}, ["ready.json", "shorts.json", "episode.mp4"]),
    ("voices:abbu", {"voices": 3, "drawn.txt": 1, "short 1.mp4": 1}, ["ready.json", "episode.mp4"]),
    ("pictures", {"voices": 0, "drawn.txt": 1, "short 1.mp4": 1}, ["ready.json", "shorts.json"]),
    ("drawing", {"voices": 0, "drawn.txt": 1, "short 1.mp4": 1}, ["ready.json", "shorts.json"]),
    ("shorts", {"voices": 0, "short 1.mp4": 1, "shorts.json": 1}, ["ready.json", "drawn.txt", "episode.mp4"]),
])
def test_redo_takes_out_one_part_and_never_the_script(made, what, gone, left):
    for name in ("drawn.txt", "short 1.mp4", "shorts.json", "episode.mp4"):
        (made / name).write_text("x", encoding="utf-8")
    names = kept.take_out(made, what)
    assert sum(n.startswith("voices/") for n in names) == gone.pop("voices")
    assert {n for n in names if not n.startswith("voices/")} == set(gone)
    assert all((made / n).exists() for n in left) and not any((made / n).exists() for n in names)


def test_redo_the_pictures_takes_out_what_was_added_around_the_talk_and_keeps_the_writers_own(made):
    plain = json.loads(json.dumps(EP))
    plain["scenes"][0]["lines"][0] |= {"sound": "glass", "show": {"phone": {"from": "Ammu", "text": "x"}}}
    (made / "for-owner.json").write_text(json.dumps({"v": "1", "episode": {**plain}}), encoding="utf-8")
    ep = json.loads(json.dumps(plain)) | {"dressed": True, "prepared_from": "s"}
    ep["scenes"][0] |= {"music": "tense", "time": "night", "crowd": 2}
    ep["scenes"][0]["lines"][1] |= {"sound": "thud", "show": {"force": "fire", "until": 1}, "act": {"do": "hug"}, "holds": {"Abbu": "cup"}}
    (made / "ready.json").write_text(json.dumps(ep), encoding="utf-8")
    kept.take_out(made, "pictures")
    now = json.loads((made / "ready.json").read_text(encoding="utf-8"))
    assert "dressed" not in now and now["prepared_from"] == "s" and set(now["scenes"][0]) == {"place", "lines"}
    assert now["scenes"][0]["lines"][0] == plain["scenes"][0]["lines"][0]
    assert {k: v for k, v in now["scenes"][0]["lines"][1].items() if v} == EP["scenes"][0]["lines"][1]


def test_a_redo_never_checks_the_script_again_even_when_the_rules_changed(made, monkeypatch):
    (made / "episode.json").write_text(json.dumps(EP), encoding="utf-8")
    r = Runner(made / "episode.json", made, [], sleep=lambda s: None, dashboard=Dash(), show="series/bangla-comedy")
    monkeypatch.setattr(r, "run", lambda args: pytest.fail("asked an AI"))
    kept.take_out(made, "drawing")
    assert r.prepare_step() and not (made / kept.SAME_SCRIPT).exists()
    from autopilot.sitcom.prepare import prepare
    bible = Path("series/bangla-comedy/bible.md").read_text(encoding="utf-8")
    assert prepare(None, EP, bible, CAST, made, show=r._show(), log=lambda m: None)["scenes"] == EP["scenes"]  # nor at the next turn


def test_a_new_cut_gives_new_shorts_that_have_to_be_approved_again(made):
    assert kept.cut(made) == 0
    kept.take_out(made, "shorts")
    assert kept.cut(made) == 0
    kept.take_out(made, "drawing")
    kept.take_out(made, "pictures")
    assert kept.cut(made) == 2


def test_one_characters_name_never_takes_out_anothers_recordings(made):
    write_wav(made / "voices" / "03_abbu_senior_0123456789.wav")
    assert "voices/03_abbu_senior_0123456789.wav" not in kept.take_out(made, "voices:abbu")


@pytest.mark.parametrize("what", ["", "script", "voices:../x", "voices:a b"])
def test_redo_of_anything_else_is_refused(made, what):
    with pytest.raises(ValueError):
        kept.take_out(made, what)


def test_a_recording_that_is_made_again_can_still_be_heard_with_the_reason(made):
    kept.turn_down(made, made / "voices" / "_ammu_part1.wav", "found 1 pauses for 3 lines")
    assert kept.manifest(made, CAST)["takes"] == [{"file": "turned-down/take-1.wav", "who": "ammu", "why": "found 1 pauses for 3 lines"}]
    assert (made / "turned-down/take-1.wav").exists()


class Dash:
    on = False

    def _call(self, path, body=None, timeout=15):
        return None

    def report(self, run_id, **f):
        return None


def runner(out, monkeypatch, **fails):
    """A run whose steps only say that they ran."""
    (out / "episode.json").write_text(json.dumps(EP), encoding="utf-8")
    from autopilot import alive
    monkeypatch.setattr(alive, "hold", lambda m: True)
    r, ran = Runner(out / "episode.json", out, [], sleep=lambda s: None, dashboard=Dash(), show="series/bangla-comedy"), []

    def step(name, answer=True):
        def run():
            ran.append(name)
            if name == "draw" and not fails.get(name):
                (out / "episode.mp4").write_bytes(b"v")
                kept.mark_drawn(out)
            return answer if not fails.get(name) else False
        return run
    r.prepare_step, r.voices_step, r.paint_step, r.dress_step, r.draw_step = (step(n) for n in ("prepare", "voices", "paint", "dress", "draw"))
    r.shorts_step = step("shorts", "its Shorts are ready too")
    return r, ran


def test_each_stage_has_its_times_and_the_one_that_stopped_has_no_end(made, monkeypatch):
    r, ran = runner(made, monkeypatch, draw=True)
    assert r.main() == 1
    stages = parts.read(kept.folder(made))["stages"]
    assert list(stages) == ["check", "voices", "pictures", "drawing"]
    assert all("end" in stages[k] for k in ("check", "voices", "pictures")) and "end" not in stages["drawing"]


def test_redo_the_shorts_keeps_the_video_and_redo_the_drawing_keeps_the_voices(made, monkeypatch):
    r, ran = runner(made, monkeypatch)
    assert r.main() == 0 and ran == ["prepare", "voices", "paint", "dress", "draw", "shorts"]
    first = parts.read(kept.folder(made))["stages"]
    ran.clear()
    kept.take_out(made, "shorts")
    assert r.main() == 0 and ran == ["prepare", "voices", "shorts"]
    assert parts.read(kept.folder(made))["stages"]["voices"] == first["voices"]  # its own times stay
    ran.clear()
    kept.take_out(made, "drawing")
    assert r.main() == 0 and ran == ["prepare", "voices", "paint", "dress", "draw", "shorts"]


def test_the_ais_of_an_episode_are_counted_across_its_programs(made, sent):  # noqa: F811
    parts.begin(kept.folder(made))
    parts.chosen({"show.write": choices.HAIKU, "explainer.write": choices.OPUS})
    trace.ai("Write the script", "claude", "haiku", 0.0, 1.0, False, error="401 Invalid bearer token")
    subprocess.run(["python3", "-c", "from autopilot import trace; trace.ai('Speak the lines', 'gemini', 'tts', 0.0, 1.0, True)"], check=True,
                   env={**os.environ, "PYTHONPATH": str(Path(cloud.__file__).parents[2]), "AUTOPILOT_LOG": "0"})
    trace.ai("Write the script", "gemini", "g", 0.0, 1.0, True)
    state = kept.manifest(made, CAST)
    assert state["chosen"] == {"show.write": choices.HAIKU}
    assert state["ais"]["show.voice"] == {"gemini:tts": {"ok": 1, "failed": 0}}
    assert state["ais"]["show.write"]["claude:haiku"]["why"] == "its key was refused" and state["ais"]["show.write"]["gemini:g"]["ok"] == 1


def test_steps_started_by_an_episode_are_logged_under_its_stage(sent):  # noqa: F811
    trace.step(kept.STAGES["voices"])
    trace._state["step"] = ""  # as in a program the run starts
    trace.ai("Speak the lines", "gemini", "tts", 0.0, 1.0, True)
    assert sent[-1]["step"] == "Record the voices"


# ---- in the cloud ----

def stored(world, name="story-1"):  # noqa: F811
    d = world / "bucket/shows/out" / name
    (d / "voices").mkdir(parents=True)
    (d / "episode.json").write_text(json.dumps(EP), encoding="utf-8")
    (d / "ready.json").write_text(json.dumps(EP), encoding="utf-8")
    write_wav(d / "voices" / recording(d, 0, "abbu", "এক").name)
    return d


def test_redo_removes_the_part_from_the_storage_too_and_goes_on_with_the_same_episode(world):  # noqa: F811
    stored(world)
    dash = FakeDash([{"id": "story-1", "status": "awaiting_approval", "resume": 1, "redo": "voices", "episode_file": "out/story-1/episode.json"}])
    seen = []
    e = engine(world, dash, act=lambda p, out: seen.append(list((out / "voices").glob("*.wav"))) or 0)
    dropped = []
    e.storage.drop = lambda key, names: dropped.append((key, names))
    assert e.main() == 0
    assert seen == [[]] and len(e.ran) == 1
    assert dropped == [("shows/out/story-1", [f"voices/{recording(Path('x'), 0, 'abbu', 'এক').name}"])]


def test_the_page_is_told_what_was_made_after_the_files_are_saved(world):  # noqa: F811
    stored(world)
    dash = FakeDash([{"id": "story-1", "status": "stopped", "resume": 1, "episode_file": "out/story-1/episode.json"}])
    e = engine(world, dash, act=lambda p, out: 1)
    e.main()
    sent_parts = [b for p, b in dash.calls if p == "/api/episodes/story-1/parts"]
    assert sent_parts and sent_parts[-1]["scenes"][0]["lines"][0]["who"] == "Abbu"
    assert "shows/out/story-1" in e.storage.saved


def test_a_page_that_cannot_be_updated_never_stops_an_episode(world, monkeypatch, capsys):  # noqa: F811
    stored(world)
    monkeypatch.setattr(kept, "manifest", lambda *a: 1 / 0)
    dash = FakeDash([{"id": "story-1", "status": "stopped", "resume": 1, "episode_file": "out/story-1/episode.json"}])
    assert engine(world, dash).main() == 0 and dash.eps["story-1"]["status"] == "awaiting_approval"
    assert "page could not be updated" in capsys.readouterr().out


def test_ideas_that_fail_are_said_on_the_shows_page(world, monkeypatch):  # noqa: F811
    from autopilot.shows import ideas
    monkeypatch.setattr(ideas, "suggest", lambda *a: (_ for _ in ()).throw(RuntimeError("HTTP 503")))
    dash = FakeDash(shows=[{"slug": "bangla-comedy", "status": "ready", "ideas_wanted": 1}])
    assert engine(world, dash).main() == 1
    assert [b for p, b in dash.calls if p == "/api/shows/bangla-comedy/ideas"] == [{"failed": trace.why(RuntimeError("HTTP 503"))}]
