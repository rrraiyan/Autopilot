"""Describing a change for free: FLUX.2 klein on Cloudflare redraws only the part of the picture that changes, so every other
pixel stays as it was, and a free change never spends money or mixes with a paid one."""
import base64
import io
import json

import httpx
import numpy as np
import pytest
from PIL import Image

from autopilot import aiimage, choices, improve, trace, videoshots

from test_improve import FakeEditor, free_run

KEYS = {"CLOUDFLARE_ACCOUNT_ID": "acc", "CLOUDFLARE_AI_TOKEN": "tok"}


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(trace, "_add", lambda kind, **f: None)
    monkeypatch.setattr(choices, "picked", lambda job: "")
    monkeypatch.setattr(improve.usage, "count", lambda service, now=None: None)
    aiimage.USED_UP.clear()
    yield
    aiimage.USED_UP.clear()


def frame(size=(1920, 1080)):
    y, x = np.mgrid[0:size[1], 0:size[0]]
    buf = io.BytesIO()
    Image.fromarray(np.dstack([x * 255 // size[0], y * 255 // size[1], np.full_like(x, 90)]).astype(np.uint8)).save(buf, "JPEG", quality=95)
    return buf.getvalue()


def pixels(data):
    return np.array(Image.open(io.BytesIO(data)).convert("RGB")).astype(int)


class See:
    """The vision AI: writes the instruction, then gives these verdicts in turn."""

    def __init__(self, instruction, *verdicts):
        self.instruction, self.verdicts, self.asked = instruction, list(verdicts), []

    def complete_images(self, prompt, images):
        self.asked.append((prompt, len(images)))
        return json.dumps(self.instruction if len(images) == 1 else self.verdicts.pop(0))


OK = {"ok": True, "refuse": "", "warning": "", "prompt": "Paint the car red.", "box_2d": [500, 400, 700, 600]}
GOOD = {"change_made": True, "rest_kept": True, "natural": True, "no_new_text": True, "score": 5, "problems": "", "better_prompt": ""}
BAD = {**GOOD, "change_made": False, "score": 2, "problems": "still blue", "better_prompt": "Make the whole car bright red."}


def cloudflare(answers=()):
    """A stand-in for the service: a plain red picture of the size asked for, or the answers given first."""
    calls, answers = [], list(answers)

    def handler(r):
        form = r.content.decode("latin-1")
        value = lambda name: form.split(f'name="{name}"')[1].split("\r\n\r\n")[1].split("\r\n")[0]
        sent = Image.open(io.BytesIO(r.content[r.content.index(b"\xff\xd8\xff"):]))
        calls.append({"url": str(r.url), "prompt": value("prompt"), "size": (int(value("width")), int(value("height"))), "sent": sent.size, "seed": value("seed")})
        if answers:
            return answers.pop(0)
        buf = io.BytesIO()
        Image.new("RGB", calls[-1]["size"], (230, 20, 20)).save(buf, "JPEG")
        return httpx.Response(200, json={"result": {"image": base64.b64encode(buf.getvalue()).decode()}})
    return calls, httpx.Client(transport=httpx.MockTransport(handler))


def editor(tmp_path, see, client):
    e = improve.FreeEditor("acc", "tok", client, tmp_path, see)
    e.pause = 0
    return e


def test_only_the_part_that_changes_is_redrawn(tmp_path):
    calls, client = cloudflare()
    before = frame()
    got = editor(tmp_path, See(OK, GOOD), client).change(before, "make the car red")
    assert got["status"] == "made"
    a, b = pixels(before), pixels(got["picture"])
    assert b.shape == (1080, 1920, 3)
    assert abs(b[648, 960] - [230, 20, 20]).max() < 12  # the middle of the box is the new picture
    far = np.abs(a - b)[:, :400]
    assert far.max() < 12 and np.abs(a - b)[:300].max() < 12  # the rest is the same but for saving it again
    (w, h), sent = calls[0]["size"], calls[0]["sent"]
    assert w % 16 == 0 and h % 16 == 0 and 256 <= min(w, h) and max(w, h) <= 1920 and sent == (w, h) and w * h <= 1.1e6


def test_a_change_to_most_of_the_picture_redraws_all_of_it(tmp_path):
    for box in ([0, 0, 1000, 1000], [50, 20, 980, 990], None, "nonsense", [700, 400, 500, 600]):
        calls, client = cloudflare()
        got = editor(tmp_path / str(box), See({**OK, "box_2d": box}, GOOD), client).change(frame(), "make it night")
        assert got["status"] == "made" and calls[0]["size"] == (1920, 1088)
        assert abs(pixels(got["picture"])[5, 5] - [230, 20, 20]).max() < 12 and pixels(got["picture"]).shape == (1080, 1920, 3)


def test_a_part_at_the_edge_is_replaced_up_to_the_edge(tmp_path):
    _, client = cloudflare()
    got = editor(tmp_path, See({**OK, "box_2d": [800, 0, 1000, 200]}, GOOD), client).change(frame(), "make the car red")
    assert abs(pixels(got["picture"])[1078, 1] - [230, 20, 20]).max() < 20


def test_a_change_turned_down_is_tried_again_with_the_corrected_words_then_given_up(tmp_path):
    calls, client = cloudflare()
    got = editor(tmp_path, See(OK, BAD, GOOD), client).change(frame(), "make the car red")
    assert got["status"] == "made" and [c["prompt"] for c in calls] == ["Paint the car red.", "Make the whole car bright red."] and calls[0]["seed"] != calls[1]["seed"]
    calls, client = cloudflare()
    got = editor(tmp_path / "b", See(OK, BAD, BAD, BAD), client).change(frame(), "make the car red")
    assert got["status"] == "failed" and "still blue" in got["note"] and len(calls) == 3


def test_a_refused_or_unscreened_change_draws_nothing(tmp_path):
    calls, client = cloudflare()
    got = editor(tmp_path, See({"ok": False, "refuse": "it changes a real person's face"}), client).change(frame(), "make him smile")
    assert got == {"picture": None, "status": "refused", "note": "it changes a real person's face"}
    assert editor(tmp_path, None, client).change(frame(), "make the car red")["status"] == "refused" and calls == []


def test_a_used_up_allowance_is_said_in_plain_words_and_asks_no_more(tmp_path):
    calls, client = cloudflare([httpx.Response(429, json={"errors": [{"code": 4006, "message": "you have used up your daily free allocation of 10,000 neurons"}]})])
    e = editor(tmp_path, See(OK), client)
    for _ in range(2):
        got = e.change(frame(), "make the car red")
        assert got["status"] == "failed" and "free pictures for today are used up" in got["note"] and "06:00 in Dhaka" in got["note"]
    assert len(calls) == 1


def test_a_service_that_takes_only_small_pictures_is_sent_a_small_one(tmp_path):
    calls, client = cloudflare([httpx.Response(400, json={"errors": [{"message": "input image must be smaller than 512x512"}]})])
    got = editor(tmp_path, See(OK, GOOD), client).change(frame(), "make the car red")
    assert got["status"] == "made" and len(calls) == 2 and max(calls[1]["sent"]) < 512 and calls[1]["size"] == calls[0]["size"]


def test_a_busy_moment_gets_one_more_go(tmp_path):
    calls, client = cloudflare([httpx.Response(503, text="busy")])
    assert editor(tmp_path, See(OK, GOOD), client).change(frame(), "make the car red")["status"] == "made"
    assert len(calls) == 2 and calls[0]["seed"] != calls[1]["seed"]


def test_an_error_never_shows_the_token(tmp_path):
    _, client = cloudflare([httpx.Response(500, text="boom tok")] * 3)
    got = editor(tmp_path, See(OK), client).change(frame(), "make the car red")
    assert got["status"] == "failed" and "tok" not in got["note"].replace("took", "")


@pytest.fixture
def rebuilt(monkeypatch):
    monkeypatch.setattr("autopilot.pipeline.render_long", lambda work, *a: (work.mkdir(parents=True, exist_ok=True), (work / "v.mp4").write_bytes(b"v"), work / "v.mp4")[2])
    monkeypatch.setattr(videoshots, "first_frame", lambda clip, crop=None, offset=0.0: b"frame-" + clip.name.encode())
    monkeypatch.setattr(improve, "check", lambda video: [])


def test_free_and_paid_changes_each_go_to_their_own_ai(tmp_path, rebuilt):
    folder, _ = free_run(tmp_path)
    free, paid = FakeEditor(), FakeEditor()
    r = improve.run(folder, [{"i": 0, "change": "a red car", "free": True}, {"i": 1, "change": "a blue car"}], tmp_path / "o", {}, None, editor=paid, free_editor=free)
    assert free.asked == ["a red car"] and paid.asked == ["a blue car"] and r["changed"] == [0, 1]


def test_a_free_change_never_falls_to_a_paid_ai(tmp_path, rebuilt):
    folder, _ = free_run(tmp_path)
    paid = FakeEditor()
    r = improve.run(folder, [{"i": 0, "change": "a red car", "free": True}], tmp_path / "o", {"OPENAI_API_KEY": "sk"}, None, editor=paid)
    assert paid.asked == [] and r["video"] == "" and "Cloudflare" in r["shots"][0]["change"]["note"]


def test_the_same_words_made_free_and_paid_are_two_pictures(tmp_path, rebuilt):
    folder, _ = free_run(tmp_path)
    cache, ask = tmp_path / "cache", {"i": 0, "change": "a red car"}
    improve.run(folder, [{**ask, "free": True}], tmp_path / "o1", {}, None, free_editor=FakeEditor(), cache=cache)
    paid, free = FakeEditor(), FakeEditor()
    improve.run(folder, [ask], tmp_path / "o2", {}, None, editor=paid, cache=cache)
    improve.run(folder, [{**ask, "free": True}], tmp_path / "o3", {}, None, free_editor=free, cache=cache, kept=[{**ask, "free": True}])
    assert paid.asked == ["a red car"] and free.asked == []
    lost = improve.run(folder, [{**ask, "free": True}], tmp_path / "o4", {}, None, free_editor=free, cache=tmp_path / "empty", kept=[{**ask, "free": True}])
    assert lost["lost"] == [0]


def test_the_keys_decide_whether_free_changes_can_be_made(tmp_path):
    assert improve.make_free_editor(KEYS, None, tmp_path, None) is not None
    assert improve.make_free_editor({"CLOUDFLARE_AI_TOKEN": "tok"}, None, tmp_path, None) is None


def test_free_changes_are_checked_by_the_free_ais_and_paid_ones_by_the_picked(tmp_path, monkeypatch):
    from autopilot import __main__ as maker
    monkeypatch.setattr(maker, "build_kit", lambda p: type("K", (), {"judge": type("J", (), {"llm": "free" if choices._usual else "picked"})()})())
    got = {}
    monkeypatch.setattr(improve, "run", lambda *a, **k: got.update(k) or {"shots": [], "video": "", "changed": []})
    for asks, see, free_see in (([{"i": 0, "change": "x", "free": True}], None, "free"), ([{"i": 0, "change": "x"}], "picked", None),
                                ([{"i": 0, "change": "x", "free": True, "move": True}], "picked", "free")):
        (tmp_path / "asks.json").write_text(json.dumps({"shots": asks}))
        improve.main(["--kit", str(tmp_path), "--asks", str(tmp_path / "asks.json"), "--out", str(tmp_path / "o")])
        assert got["see"] == see and got["free_see"] == free_see
