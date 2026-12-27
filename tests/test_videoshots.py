"""Moving shots: which shots can move, the clip length, and that the director, the judge and every failure behave."""
import json
from dataclasses import dataclass

import httpx
import pytest

from autopilot import media, trace, videoshots
from autopilot.render import Shot

AI = "higgsfield:kling-video/v4.5-preview/image-to-video"


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(trace, "_add", lambda kind, **f: None)


@dataclass
class Pick:  # the fields of pipeline._Pick the planner reads
    shot: Shot
    said: str = ""
    kind: str = ""
    source: str = "Wikimedia"
    score: int | None = 5


def still(tmp_path, name, start, end, kind="photo", description="a calm sea", suffix=".jpg"):
    tmp_path.mkdir(parents=True, exist_ok=True)
    p = tmp_path / f"{name}{suffix}"
    p.write_bytes(b"jpeg")
    return Shot(start, end, p, description=description, kind=kind)


def video(tmp_path):
    return [still(tmp_path, "a", 0, 5), still(tmp_path, "b", 5, 10), still(tmp_path, "c", 10, 12),  # c: too short to move
            still(tmp_path, "m", 12, 18, kind="map"), still(tmp_path, "clip", 18, 24, kind="video", suffix=".mp4"),
            still(tmp_path, "d", 24, 30), still(tmp_path, "e", 30, 36), still(tmp_path, "f", 36, 42), still(tmp_path, "long", 42, 60)]


def test_key_moments_are_the_opening_ending_weak_pictures_and_section_starts(tmp_path):
    shots = video(tmp_path)
    got = videoshots.plan(shots, "key", [Pick(shots[5], score=2), Pick(shots[1])], sections=[0, 30])
    assert [(p.index, p.why) for p in got] == [(0, "opening"), (7, "closing"), (5, "weak"), (6, "section")]


def test_every_picture_and_stock_clip_can_move_but_never_maps_short_or_overlong_shots(tmp_path):
    shots = video(tmp_path)
    assert {p.index for p in videoshots.plan(shots, "all")} == {0, 1, 4, 5, 6, 7}
    assert videoshots.plan(shots, "off") == []


def test_the_clip_length_covers_the_shot_and_snaps_to_what_the_model_makes():
    assert videoshots.seconds_for(4.2) == 5 and videoshots.seconds_for(2.0) == 3 and videoshots.seconds_for(14) == 10
    assert videoshots.seconds_for(4.2, (3, 10), [5, 10]) == 5 and videoshots.seconds_for(6, (3, 10), [5, 10]) == 10


def service(seen):
    def handler(r):
        p = r.url.path
        if p == "/files/generate-upload-url":
            return httpx.Response(200, json={"public_url": f"https://files.example/{len(seen)}.jpg", "upload_url": "https://up.example/x", "upload_headers": {}})
        if r.url.host == "up.example":
            return httpx.Response(200)
        if p.startswith("/estimate/"):
            return httpx.Response(200, json={"usd": "0.5"})
        if r.method == "POST":
            seen.append(json.loads(r.content))
            return httpx.Response(200, json={"request_id": "r", "status_url": f"https://api.higgsfield.ai/requests/{len(seen)}/status"})
        if p.endswith("/status"):
            return httpx.Response(200, json={"status": "completed", "video": {"url": f"https://cdn.example/{p.split('/')[2]}.mp4"}})
        return httpx.Response(200, content=b"mp4" + p.encode())
    return handler


class See:
    """A vision AI that answers in turn: directions, then verdicts."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def complete_images(self, prompt, jpegs):
        self.asked.append((prompt, len(jpegs)))
        return self.answers.pop(0)


def mover(tmp_path, seen, see=None, **kw):
    client = httpx.Client(transport=httpx.MockTransport(service(seen)))
    kw.setdefault("seconds_of", lambda p: 10.0)
    kw.setdefault("dark", lambda p, s: False)
    kw.setdefault("frames", lambda clip, s: [b"f1", b"f2"])
    return videoshots.Mover(AI, "id:secret", client, tmp_path, see=see, jobs=media.Jobs(tmp_path / "jobs", client, sleep=lambda s: None), **kw)


GOOD = json.dumps({**{c: True for c in videoshots.CHECKS}, "score": 5})
DIRECTED = json.dumps({"animate": True, "depth": "deep", "camera": "slow pull out", "prompt": "Waves roll in under a low sun.", "negative": "boats"})


def test_the_director_sees_the_frame_and_the_line_and_its_shot_is_made_and_judged(tmp_path):
    seen, see = [], See(DIRECTED, GOOD)
    got = mover(tmp_path, seen, see).move(b"frame", 4.2, "The sea has always been here.", "opening", "", "a harbour", "the ocean")
    assert got["status"] == "made" and got["clip"].suffix == ".mp4"
    direction, frames = see.asked[0]
    assert frames == 1 and "The sea has always been here." in direction and "opening shot" in direction and "a harbour" in direction
    assert seen[0]["prompt"].startswith("Waves roll in under a low sun. Camera: slow pull out, over 5 seconds.")
    assert "boats" not in seen[0]["prompt"]  # no negative field on this model: never named in the prompt
    assert seen[0]["duration"] == 5 and see.asked[1][1] == 3  # the first frame beside the clip's frames


def test_a_rerun_pays_nothing_and_asks_the_director_nothing(tmp_path):
    seen = []
    mover(tmp_path, seen, See(DIRECTED, GOOD)).move(b"frame", 4.2, "a line")
    see = See(GOOD)
    again = mover(tmp_path, seen, see).move(b"frame", 4.2, "a line")
    assert again["status"] == "made" and len(seen) == 1 and len(see.asked) == 1  # only the judge looked again


def test_a_flat_picture_never_gets_an_orbit(tmp_path):
    seen = []
    flat = json.dumps({"animate": True, "depth": "flat", "camera": "slow orbit around the subject", "prompt": "An old map.", "negative": ""})
    mover(tmp_path, seen, See(flat, GOOD)).move(b"frame", 4.2)
    assert "Camera: slow push in" in seen[0]["prompt"]


def test_the_director_can_keep_a_picture_still_and_nothing_is_paid(tmp_path):
    seen = []
    got = mover(tmp_path, seen, See(json.dumps({"animate": False, "why": "a page of text"}))).move(b"frame", 4.2)
    assert got["status"] == "kept" and got["clip"] is None and seen == []


def test_a_clip_turned_down_is_made_once_more_with_the_judges_prompt_then_the_picture_stays(tmp_path):
    bad = json.dumps({**{c: True for c in videoshots.CHECKS}, "no_warping": False, "score": 4, "problems": "the boat melts", "better_prompt": "Waves roll gently; the boat stays still."})
    seen = []
    got = mover(tmp_path, seen, See(DIRECTED, bad, GOOD)).move(b"frame", 4.2)
    assert got["status"] == "made" and len(seen) == 2 and seen[1]["prompt"].startswith("Waves roll gently; the boat stays still.")
    seen = []
    got = mover(tmp_path / "2", seen, See(DIRECTED, bad, bad)).move(b"frame", 4.2)
    assert got["status"] == "failed" and got["clip"] is None and len(seen) == 2 and "melts" in got["note"]


def test_a_clip_the_judge_could_not_look_at_is_kept_and_marked_unchecked(tmp_path):
    got = mover(tmp_path, [], See(DIRECTED), frames=lambda clip, s: []).move(b"frame", 4.2)
    assert got["status"] == "unchecked" and got["clip"] is not None


def test_a_short_or_black_clip_or_a_refused_job_keeps_the_picture(tmp_path):
    assert mover(tmp_path, [], None, seconds_of=lambda p: 2.0).move(b"frame", 4.2)["status"] == "failed"
    assert mover(tmp_path / "b", [], None, dark=lambda p, s: True).move(b"frame", 4.2)["status"] == "failed"

    def refuse(r):
        if r.url.path == "/files/generate-upload-url":
            return httpx.Response(200, json={"public_url": "u", "upload_url": "https://up.example/x"})
        if r.url.host == "up.example":
            return httpx.Response(200)
        return httpx.Response(402, json={"detail": "not enough balance"})
    client = httpx.Client(transport=httpx.MockTransport(refuse))
    m = videoshots.Mover(AI, "k", client, tmp_path / "c", jobs=media.Jobs(tmp_path / "c" / "jobs", client, sleep=lambda s: None))
    got = m.move(b"frame", 4.2)
    assert got["status"] == "failed" and "not enough balance" in got["note"]


def test_the_price_comes_from_the_services_quote_for_a_real_frame(tmp_path):
    m = mover(tmp_path, [])
    assert m.price(5, "https://files.example/a.jpg") == pytest.approx(0.5)
    assert m.price(5) is None  # no frame to quote for: unknown, never a guess
