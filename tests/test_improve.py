"""Improve shots: the kit a free run saves, the offer, the rebuild that changes only the chosen shots, picture changes and
their judge, and the prices shown before anything is paid."""
import json
from dataclasses import dataclass, replace

import httpx
import pytest
from PIL import Image

from autopilot import choices, improve, media, rebuild, trace, videoshots
from autopilot.align import Word
from autopilot.render import Overlay, Shot
from autopilot.timeline import Spoken


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(trace, "_add", lambda kind, **f: None)
    monkeypatch.setattr(choices, "picked", lambda job: "")


@dataclass
class Pick:
    shot: Shot
    said: str = ""
    kind: str = ""
    source: str = "Wikimedia"
    score: int | None = 5


def picture(path, colour=(40, 90, 160)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 360), colour).save(path)
    return path


def free_run(tmp_path):
    """What a free run leaves: shots (two pictures, a map, a short picture), the narration, the timing."""
    src = tmp_path / "src"
    shots = [Shot(0, 5, picture(src / "a.jpg"), description="a lighthouse", kind="photo"),
             Shot(5, 10, picture(src / "b.jpg", (200, 120, 40)), description="a harbour at dusk", kind="photo", crop=(0.1, 0.1, 0.8, 0.8)),
             Shot(10, 14, picture(src / "m.jpg"), description="map: Cornwall", kind="map"),
             Shot(14, 16, picture(src / "a.jpg"), description="a lighthouse", kind="photo")]
    narration = src / "narration.wav"
    narration.write_bytes(b"RIFF-not-really")
    spoken = [Spoken(0, "The light still turns.", 0.2, 4.0, [Word("The", 0.2, 0.4)]), Spoken(1, "Ships came home.", 5.2, 9.0)]
    picks = [Pick(shots[0], said="The light still turns."), Pick(shots[1], said="Ships came home.", score=2)]
    folder = rebuild.save_kit(tmp_path / "pkg" / rebuild.FOLDER, narration, spoken, [(0.0, 5.0), (5.0, 16.0)], shots,
                              [Overlay(0, 3, "Lighthouses", "title")], True, picks, "lighthouses")
    return folder, shots


def test_the_kit_keeps_everything_the_long_video_was_made_from(tmp_path):
    folder, shots = free_run(tmp_path)
    kit = rebuild.load_kit(folder)
    assert [(s.start, s.end, s.kind, s.crop) for s in kit["shots"]] == [(s.start, s.end, s.kind, s.crop) for s in shots]
    assert kit["shots"][0].clip == kit["shots"][3].clip  # a picture used twice is kept once
    assert kit["spoken"][0].words[0].text == "The" and kit["bounds"] == [(0.0, 5.0), (5.0, 16.0)] and kit["topic"] == "lighthouses"
    assert kit["overlays"][0].text == "Lighthouses" and kit["narration"].exists()


def test_the_offer_lists_pictures_with_what_is_said_and_ticks_the_key_moments(tmp_path):
    folder, _ = free_run(tmp_path)
    rows = json.loads((folder / "plan.json").read_text())["rows"]
    assert [r["i"] for r in rows] == [0, 1, 3]  # never the map
    first, second, short = rows
    assert first["key"] and first["why"] == "opening" and first["said"] == "The light still turns."
    assert second["key"] and second["weak"] and second["can_move"]
    assert not short["can_move"] and not short["key"]  # two seconds: it can be changed, not moved
    assert all((folder / r["thumb"]).stat().st_size > 0 for r in rows)


def test_the_rebuild_changes_only_the_chosen_shots_and_keeps_their_place(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)
    kit = rebuild.load_kit(folder)
    got = {}

    def render_long(work, narration, spoken, bounds, shots, overlays, text_overlays):
        got.update(shots=shots, narration=narration, spoken=spoken)
        return work / "video.mp4"
    monkeypatch.setattr("autopilot.pipeline.render_long", render_long)
    new = Shot(0, 99, tmp_path / "clip.mp4", kind="video")
    rebuild.rebuild_long(kit, {1: new}, tmp_path / "work")
    assert got["shots"][1].clip == new.clip and (got["shots"][1].start, got["shots"][1].end) == (5, 10)
    assert got["shots"][0] == kit["shots"][0] and got["shots"][2] == kit["shots"][2]
    assert got["narration"] == kit["narration"] and got["spoken"] == kit["spoken"]


class See:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def complete_images(self, prompt, jpegs):
        self.asked.append((prompt, len(jpegs)))
        return self.answers.pop(0)


def openai(seen):
    import base64

    def handler(r):
        seen.append(json.loads(r.content))
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(b"edited-%d" % len(seen)).decode()}], "usage": {"input_tokens": 900, "output_tokens": 3000}})
    return httpx.Client(transport=httpx.MockTransport(handler))


PASSED = json.dumps({"change_made": True, "rest_kept": True, "natural": True, "no_new_text": True, "score": 5})
WROTE = json.dumps({"ok": True, "prompt": "Replace the oak tree on the left with a red 1960s car, same light and shadow."})


def test_a_described_change_is_written_by_the_ai_made_and_judged(tmp_path):
    seen, see = [], See(WROTE, PASSED)
    got = improve.Editor("openai:gpt-image-2.6-sunburst", "sk", openai(seen), tmp_path, see=see).change(b"frame", "make the tree a red car", "The road was quiet.", "roads")
    assert got["status"] == "made" and got["picture"] == b"edited-1"
    assert "make the tree a red car" in see.asked[0][0] and see.asked[1][1] == 2  # the original beside the edit
    assert seen[0]["prompt"].startswith("Replace the oak tree") and seen[0]["model"] == "gpt-image-2.6-sunburst"


def test_no_change_is_made_without_an_ai_to_screen_it(tmp_path):
    seen = []
    got = improve.Editor("openai:gpt-image-2.6-sunburst", "sk", openai(seen), tmp_path, see=None).change(b"frame", "a red car")
    assert got["status"] == "refused" and seen == []


def test_a_change_that_would_fake_a_real_person_is_refused_and_nothing_is_paid(tmp_path):
    seen = []
    see = See(json.dumps({"ok": False, "refuse": "it changes a real person's face"}))
    got = improve.Editor("openai:gpt-image-2.6-sunburst", "sk", openai(seen), tmp_path, see=see).change(b"frame", "make him smile")
    assert got["status"] == "refused" and seen == [] and "real person" in got["note"]


def test_a_change_turned_down_twice_keeps_the_picture(tmp_path):
    bad = json.dumps({"change_made": True, "rest_kept": False, "natural": True, "no_new_text": True, "score": 3, "problems": "the house moved", "better_prompt": "Keep the house."})
    seen = []
    got = improve.Editor("openai:gpt-image-2.6-sunburst", "sk", openai(seen), tmp_path, see=See(WROTE, bad, bad)).change(b"frame", "red car")
    assert got["status"] == "failed" and got["picture"] is None and len(seen) == 2 and seen[1]["prompt"] == "Keep the house."


class FakeMover:
    def __init__(self, clip):
        self.clip, self.asked = clip, []

    def move(self, frame, length, said="", role="", before="", after="", topic=""):
        self.asked.append((frame, length, said, role, before, after, topic))
        return {"clip": self.clip, "status": "made", "note": "", "tries": 1}


class FakeEditor:
    def __init__(self):
        self.asked = []

    def change(self, frame, ask, said="", topic=""):
        self.asked.append(ask)
        return {"picture": b"changed", "status": "made", "note": ""}


def test_asks_are_made_and_only_those_shots_change_in_the_rebuilt_video(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)
    got = {}

    def render_long(work, narration, spoken, bounds, shots, overlays, text_overlays):
        got["shots"] = shots
        work.mkdir(parents=True, exist_ok=True)
        (work / "video.mp4").write_bytes(b"v")
        return work / "video.mp4"
    monkeypatch.setattr("autopilot.pipeline.render_long", render_long)
    monkeypatch.setattr(videoshots, "first_frame", lambda clip, crop=None, offset=0.0: b"frame-" + clip.name.encode())
    monkeypatch.setattr(improve, "check", lambda video: [])
    clip = tmp_path / "moving.mp4"
    clip.write_bytes(b"mp4")
    mover = FakeMover(clip)
    result = improve.run(folder, [{"i": 0, "move": True}, {"i": 3, "change": "add a gull", "move": True}, {"i": 2, "move": True}],
                         tmp_path / "out", {}, None, mover=mover, editor=FakeEditor())
    assert result["changed"] == [0, 3] and result["video"] == "video.mp4"
    assert got["shots"][0].clip.read_bytes() == b"mp4" and got["shots"][0].kind == "video"
    assert got["shots"][3].kind == "photo" and got["shots"][3].clip.read_bytes() == b"changed"  # two seconds: changed, not moved
    assert got["shots"][1].clip.name == "1.jpg"  # untouched
    assert mover.asked[0][2] == "The light still turns." and mover.asked[0][3] == "opening" and mover.asked[0][6] == "lighthouses"
    assert [o.get("status") for o in result["shots"]][2] == "failed"  # the map can't be improved
    assert json.loads((tmp_path / "out" / "result.json").read_text())["changed"] == [0, 3]


def test_nothing_made_leaves_the_video_as_it_was(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)
    monkeypatch.setattr(videoshots, "first_frame", lambda clip, crop=None, offset=0.0: b"frame")
    result = improve.run(folder, [{"i": 0, "move": True}], tmp_path / "out", {}, None)  # no video AI connected
    assert result["video"] == "" and result["shots"][0]["move"]["status"] == "failed" and "no video AI" in result["shots"][0]["move"]["note"]


def test_the_offer_says_which_key_is_missing_and_prices_what_it_can(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)
    plan = improve.price_offer(folder, {}, None)
    assert plan["needs"] == ["video", "edit"] and "move_usd" not in plan["rows"][0]

    def handler(r):
        if r.url.path == "/files/generate-upload-url":
            return httpx.Response(200, json={"public_url": "https://files.example/t.jpg", "upload_url": "https://up.example/x"})
        if r.url.host == "up.example":
            return httpx.Response(200)
        if r.url.path.startswith("/estimate/"):
            return httpx.Response(200, json={"usd": 0.35 if json.loads(r.content)["duration"] == 5 else 0.7})
        return httpx.Response(500)
    plan = improve.price_offer(folder, {"HIGGSFIELD_API_KEY": "id:s", "OPENAI_API_KEY": "sk"}, httpx.Client(transport=httpx.MockTransport(handler)))
    assert plan["needs"] == [] and plan["edit_usd"] == pytest.approx(0.10)
    moving = [r for r in plan["rows"] if r["can_move"]]
    assert [r["move_usd"] for r in moving] == [pytest.approx(0.35), pytest.approx(0.35)] and moving[0]["seconds"] == 5


class FailingEditor:
    def change(self, frame, ask, said="", topic=""):
        return {"picture": None, "status": "refused", "note": "it changes a real person's face"}


def test_a_move_that_needed_a_failed_change_is_not_made(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)
    monkeypatch.setattr(videoshots, "first_frame", lambda clip, crop=None, offset=0.0: b"frame")
    mover = FakeMover(tmp_path / "x.mp4")
    result = improve.run(folder, [{"i": 0, "change": "make him smile", "move": True}], tmp_path / "out", {}, None, mover=mover, editor=FailingEditor())
    assert mover.asked == [] and result["video"] == "" and result["shots"][0]["move"]["status"] == "failed"


def test_a_rebuilt_video_that_fails_its_checks_is_not_used(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)

    def render_long(work, *a):
        work.mkdir(parents=True, exist_ok=True)
        (work / "video.mp4").write_bytes(b"broken")
        return work / "video.mp4"
    monkeypatch.setattr("autopilot.pipeline.render_long", render_long)
    monkeypatch.setattr(videoshots, "first_frame", lambda clip, crop=None, offset=0.0: b"frame")
    monkeypatch.setattr(improve, "check", lambda video: ["no sound"])
    clip = tmp_path / "m.mp4"
    clip.write_bytes(b"mp4")
    result = improve.run(folder, [{"i": 0, "move": True}], tmp_path / "out", {}, None, mover=FakeMover(clip))
    assert result["video"] == "" and "no sound" in result["note"]


def test_the_rebuild_replays_every_camera_move_the_free_video_used(tmp_path):
    src = tmp_path / "src"
    shots = [Shot(0, 5, picture(src / "a.jpg"), kind="photo"), Shot(5, 10, picture(src / "b.jpg"), kind="photo")]
    narration = src / "n.wav"
    narration.write_bytes(b"RIFF")
    folder = rebuild.save_kit(tmp_path / "k", narration, [], [(0.0, 10.0)], shots, [], True, [], "t", ["orbit", "dolly_in"])
    assert [s.replay_move for s in rebuild.load_kit(folder)["shots"]] == ["orbit", "dolly_in"]


def test_the_moves_are_read_back_for_the_shots_they_belong_to(tmp_path):
    from autopilot import pipeline
    from autopilot.render import moves_file
    shots = [Shot(0, 4, tmp_path / "a.jpg"), Shot(4, 9, tmp_path / "b.mp4", kind="video"), Shot(9, 14, tmp_path / "c.jpg")]
    moves_file(tmp_path / "section_0.mp4").write_text(json.dumps(["truck_left", None]))
    moves_file(tmp_path / "section_1.mp4").write_text(json.dumps(["pedestal_up"]))
    assert pipeline.long_moves(tmp_path, shots, [(0.0, 9.0), (9.0, 14.0)]) == ["truck_left", None, "pedestal_up"]


def test_a_replayed_move_is_used_as_it_is():
    from pathlib import Path
    from autopilot import motion
    got = {}

    def clip(image, seconds, size, move, out, layered=False, crop=None):
        got["move"] = move
        return out
    import pytest as _pytest
    mp = _pytest.MonkeyPatch()
    mp.setattr(motion, "parallax_clip", clip)
    try:
        motion.still_segment(Path("x.jpg"), 4.0, (1920, 1080), Path("o.mp4"), "orbit", 3, "", None, "orbit")
        assert got["move"] == "orbit"  # replayed even though it repeats the previous one
    finally:
        mp.undo()


def test_a_shot_longer_than_the_video_ai_makes_is_not_offered_to_move(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)
    monkeypatch.setattr(videoshots.Mover, "seconds", lambda self, length: 3)
    monkeypatch.setattr(videoshots.Mover, "price", lambda self, s, url="": 0.2)
    plan = improve.price_offer(folder, {"HIGGSFIELD_API_KEY": "id:s"}, None)
    assert not any(r["can_move"] for r in plan["rows"])


def test_a_later_round_reuses_what_was_made_and_pays_for_nothing_again(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)
    monkeypatch.setattr("autopilot.pipeline.render_long", lambda work, *a: (work.mkdir(parents=True, exist_ok=True), (work / "v.mp4").write_bytes(b"v"), work / "v.mp4")[2])
    monkeypatch.setattr(videoshots, "first_frame", lambda clip, crop=None, offset=0.0: b"frame-" + clip.name.encode())
    monkeypatch.setattr(improve, "check", lambda video: [])
    clip = tmp_path / "moving.mp4"
    clip.write_bytes(b"mp4")
    asks = [{"i": 0, "move": True}, {"i": 3, "change": "add a gull"}]
    cache = tmp_path / "cache"
    improve.run(folder, asks, tmp_path / "out1", {}, None, mover=FakeMover(clip), editor=FakeEditor(), cache=cache)
    clip.unlink()  # the first round's file is gone: the cache alone has to bring it back
    mover, editor = FakeMover(None), FakeEditor()
    result = improve.run(folder, asks + [{"i": 1, "change": "a boat"}], tmp_path / "out2", {}, None, mover=mover, editor=editor, cache=cache)
    assert mover.asked == [] and editor.asked == ["a boat"]  # only the new ask was made
    assert result["changed"] == [0, 1, 3] and result["shots"][0]["move"]["status"] == "made"


def test_a_failed_part_is_not_kept_so_the_next_round_tries_it_again(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)
    monkeypatch.setattr(videoshots, "first_frame", lambda clip, crop=None, offset=0.0: b"frame")
    cache = tmp_path / "cache"

    class Failing:
        def change(self, frame, ask, said="", topic=""):
            return {"picture": None, "status": "failed", "note": "turned down"}
    improve.run(folder, [{"i": 3, "change": "add a gull"}], tmp_path / "out", {}, None, editor=Failing(), cache=cache)
    assert improve.Made(cache).get("change", 3, "add a gull") is None


def test_kept_parts_missing_from_the_store_stop_the_round_before_anything_is_paid(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)
    monkeypatch.setattr(videoshots, "first_frame", lambda clip, crop=None, offset=0.0: b"frame")
    mover, editor = FakeMover(None), FakeEditor()
    kept = [{"i": 0, "move": True, "change": ""}]  # the page priced this as made before, but the store is empty
    result = improve.run(folder, [{"i": 0, "move": True}, {"i": 3, "change": "add a gull"}], tmp_path / "out", {}, None,
                         mover=mover, editor=editor, cache=tmp_path / "cache", kept=kept)
    assert "nothing was paid" in result["failed"] and mover.asked == [] and editor.asked == []
    assert json.loads((tmp_path / "out" / "result.json").read_text())["failed"] == result["failed"]


def test_kept_parts_found_in_the_store_or_no_longer_asked_for_go_ahead(tmp_path, monkeypatch):
    folder, _ = free_run(tmp_path)
    monkeypatch.setattr("autopilot.pipeline.render_long", lambda work, *a: (work.mkdir(parents=True, exist_ok=True), (work / "v.mp4").write_bytes(b"v"), work / "v.mp4")[2])
    monkeypatch.setattr(videoshots, "first_frame", lambda clip, crop=None, offset=0.0: b"frame")
    monkeypatch.setattr(improve, "check", lambda video: [])
    cache = tmp_path / "cache"
    improve.run(folder, [{"i": 3, "change": "add a gull"}], tmp_path / "out1", {}, None, editor=FakeEditor(), cache=cache)
    editor = FakeEditor()
    kept = [{"i": 3, "move": False, "change": "add a gull"}, {"i": 5, "move": False, "change": "gone from the asks"}]
    result = improve.run(folder, [{"i": 3, "change": "add a gull"}], tmp_path / "out2", {}, None, editor=editor, cache=cache, kept=kept)
    assert "failed" not in result and editor.asked == [] and result["changed"] == [3]


def test_a_kit_that_fails_to_save_never_stops_the_video_and_leaves_nothing_half_written(tmp_path, capsys):
    from autopilot import pipeline, rebuild

    def broken(folder):
        folder.mkdir(parents=True)
        (folder / "half.json").write_text("{")
        raise OSError("disk full")
    assert pipeline.save_improve_kit(tmp_path, broken) is False
    assert not (tmp_path / rebuild.FOLDER).exists() and "kit not saved" in capsys.readouterr().out
    assert pipeline.save_improve_kit(tmp_path, lambda folder: folder.mkdir(parents=True)) is True
