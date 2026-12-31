"""Free scene fixes: another picture found with the video's own searches, or the owner's upload; only that scene changes, the
credits follow, and nothing that can't be used ever reaches the video."""
import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from autopilot import choices, improve, media, rebuild, swap, trace
from autopilot.checks import ffmpeg_exe
from autopilot.models import Clip
from autopilot.package import footage_block
from autopilot.render import Shot
from autopilot.timeline import Spoken


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(trace, "_add", lambda kind, **f: None)
    monkeypatch.setattr(choices, "picked", lambda job: "")


def picture(path, colour=(40, 90, 160), size=(1280, 720)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path)
    return path


def clip(path, seconds, size="320x180"):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={seconds}", "-f", "lavfi", "-i", "sine", "-shortest", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def package(tmp_path, monkeypatch, credits=True, elsewhere=()):
    src = tmp_path / "src"
    a, b, c = picture(src / "commons_a.jpg"), picture(src / "commons_b.jpg", (200, 90, 10)), picture(src / "pixabay_c.jpg", (9, 99, 9))
    shots = [Shot(0, 5, a, description="old lighthouse tower", kind="photo"), Shot(5, 10, b, description="wooden fishing harbour", kind="photo"),
             Shot(10, 14, c, description="map: Cornwall", kind="map"), Shot(14, 17, None, description="")]
    clips = [Clip(a, "https://commons.wikimedia.org/a", "Ann (CC BY 4.0, Wikimedia)"), Clip(b, "https://commons.wikimedia.org/b", "Bo (CC BY-SA 4.0, Wikimedia)")]
    n = src / "n.wav"
    n.write_bytes(b"RIFF")
    spoken = [Spoken(0, "The light still turns.", 0.2, 4.8), Spoken(1, "Ships came home.", 5.2, 9.8), Spoken(1, "And that was that.", 14.1, 16.5)]
    folder = rebuild.save_kit(tmp_path / "pkg" / "improve", n, spoken, [(0.0, 5.0), (5.0, 17.0)], shots, [], False, [], "lighthouses", clips=clips)
    if credits:
        rebuild.save_credits(folder, clips, elsewhere)
    got = {}

    def render_long(work, narration, spoken, bounds, shots, overlays, text_overlays):
        got["shots"] = shots
        work.mkdir(parents=True, exist_ok=True)
        (work / "video.mp4").write_bytes(b"v")
        return work / "video.mp4"
    monkeypatch.setattr("autopilot.pipeline.render_long", render_long)
    monkeypatch.setattr(improve, "check", lambda video: [])
    return folder, got


class Judge:
    skipped = ""

    def __init__(self, best=0):
        self.best, self.asked = best, []

    def choose(self, topic, said, description, jpegs):
        self.asked.append((said, description, len(jpegs)))
        return self.best


def searches(tmp_path, *names):
    """A photo search that offers these pictures in turn, skipping the used ones, as the real one does."""
    offers = [Clip(picture(tmp_path / "found" / f"{n}.jpg", (n_ * 40 % 250, 20, 200)), f"https://x.example/{n}", f"{n} (CC BY 2.0, Openverse)", 1e9,
                   frozenset({"old", "lighthouse", "tower", "ship", "storm"})) for n_, n in enumerate(names, 1)]
    return lambda query, words=frozenset(), used=frozenset(), avoid=(), fits=None: next((c for c in offers if c.path.name not in used), None)


def finder(tmp_path, *names, judge=None):
    return swap.Finder(lambda *a, **k: None, searches(tmp_path, *names), lambda *a, **k: None, judge or Judge())


FIND = {"kind": "find", "words": "", "n": 1}


def test_a_card_can_be_given_a_picture_and_a_map_cannot(tmp_path, monkeypatch):
    folder, _ = package(tmp_path, monkeypatch)
    rows = json.loads((folder / "plan.json").read_text())["rows"]
    assert [r["i"] for r in rows] == [0, 1, 3]
    assert rows[2]["card"] and rows[2]["said"] == "And that was that." and not rows[2]["can_move"]


def test_another_picture_is_found_and_only_that_scene_and_its_credit_change(tmp_path, monkeypatch):
    folder, got = package(tmp_path, monkeypatch)
    judge = Judge()
    r = improve.run(folder, [{"i": 0, "move": False, "change": "", "swap": FIND}], tmp_path / "out", {}, None, finder=finder(tmp_path, "one", "two", judge=judge))
    assert r["changed"] == [0] and r["video"] == "video.mp4" and r["thumbs"] == [0]
    assert judge.asked[0][:2] == ("The light still turns.", "old lighthouse tower")
    kit = rebuild.load_kit(folder)
    assert got["shots"][1:] == kit["shots"][1:]
    new = got["shots"][0]
    assert (new.start, new.end, new.kind) == (0, 5, "photo") and new.clip.read_bytes() == (tmp_path / "found" / "one.jpg").read_bytes()
    before, after = r["credits"]["before"], r["credits"]["after"]
    assert "Ann (CC BY 4.0" in before and "Ann (CC BY 4.0" not in after
    assert "one (CC BY 2.0, Openverse) - https://x.example/one" in after and "Bo (CC BY-SA 4.0" in after


def test_a_credit_stays_while_a_reel_still_shows_the_picture(tmp_path, monkeypatch):
    folder, _ = package(tmp_path, monkeypatch, elsewhere={"commons_a.jpg"})
    r = improve.run(folder, [{"i": 0, "swap": FIND}], tmp_path / "out", {}, None, finder=finder(tmp_path, "one"))
    assert "Ann (CC BY 4.0" in r["credits"]["after"]


def test_a_kit_from_before_credits_only_ever_adds_one(tmp_path, monkeypatch):
    folder, _ = package(tmp_path, monkeypatch, credits=False)
    r = improve.run(folder, [{"i": 0, "swap": FIND}], tmp_path / "out", {}, None, finder=finder(tmp_path, "one"))
    assert r["credits"] == {"add": ["one (CC BY 2.0, Openverse) - https://x.example/one"]}


def test_asking_again_gives_yet_another_picture_and_the_same_ask_the_same_one(tmp_path, monkeypatch):
    folder, got = package(tmp_path, monkeypatch)
    cache = tmp_path / "cache"
    f = finder(tmp_path, "one", "two")
    improve.run(folder, [{"i": 0, "swap": FIND}], tmp_path / "o1", {}, None, finder=f, cache=cache)
    first = got["shots"][0].clip.read_bytes()
    improve.run(folder, [{"i": 0, "swap": FIND}], tmp_path / "o2", {}, None, finder=None, cache=cache)  # no search needed: it is kept
    assert got["shots"][0].clip.read_bytes() == first
    improve.run(folder, [{"i": 0, "swap": {**FIND, "n": 2}}], tmp_path / "o3", {}, None, finder=f, cache=cache)
    assert got["shots"][0].clip.read_bytes() == (tmp_path / "found" / "two.jpg").read_bytes() != first


def test_two_scenes_never_get_the_same_picture(tmp_path, monkeypatch):
    folder, got = package(tmp_path, monkeypatch)
    words = {"kind": "find", "words": "ship in a storm", "n": 1}
    improve.run(folder, [{"i": 0, "swap": words}, {"i": 1, "swap": words}, {"i": 3, "swap": words}], tmp_path / "o", {}, None, finder=finder(tmp_path, "one", "two", "three", "four", "five", "six"))
    used = [got["shots"][i].clip.read_bytes() for i in (0, 1, 3)]
    assert len(set(used)) == 3  # the plain card has a picture now too


def test_a_picture_that_does_not_fit_what_is_said_is_not_used(tmp_path, monkeypatch):
    folder, _ = package(tmp_path, monkeypatch)
    r = improve.run(folder, [{"i": 0, "swap": FIND}], tmp_path / "o", {}, None, finder=finder(tmp_path, "one", judge=Judge(None)))
    assert r["video"] == "" and r["shots"][0]["swap"]["status"] == "failed" and "did not fit" in r["shots"][0]["swap"]["note"]


def test_the_owners_own_words_win_but_the_doubt_is_said(tmp_path, monkeypatch):
    folder, _ = package(tmp_path, monkeypatch)
    r = improve.run(folder, [{"i": 0, "swap": {"kind": "find", "words": "Old ship in a storm", "n": 1}}], tmp_path / "o", {}, None, finder=finder(tmp_path, "one", judge=Judge(None)))
    assert r["changed"] == [0] and r["shots"][0]["swap"]["status"] == "unchecked"


def test_a_name_that_is_only_a_capital_letter_still_finds(tmp_path, monkeypatch):
    folder, _ = package(tmp_path, monkeypatch)
    photos = searches(tmp_path, "one")
    first = photos("x")
    object.__setattr__(first, "tags", frozenset({"ship", "storm", "cornwall"}))
    r = improve.run(folder, [{"i": 0, "swap": {"kind": "find", "words": "Big ship storm Cornwall", "n": 1}}], tmp_path / "o", {}, None,
                    finder=swap.Finder(lambda *a, **k: None, lambda q, w=frozenset(), used=frozenset(), avoid=(), fits=None: first if first.path.name not in used and (fits is None or fits(first.tags)) else None, lambda *a, **k: None, Judge()))
    assert r["changed"] == [0]


def test_nothing_found_or_a_broken_search_keeps_the_picture_and_the_other_fixes(tmp_path, monkeypatch):
    folder, _ = package(tmp_path, monkeypatch)

    def broken(*a, **k):
        raise RuntimeError("down")
    mine = picture(tmp_path / "up.png", (1, 2, 3))
    asks = [{"i": 0, "swap": FIND}, {"i": 1, "swap": {"kind": "own", "key": "k", "credit": "Our own photo"}}]
    r = improve.run(folder, asks, tmp_path / "o", {}, None, finder=swap.Finder(broken, broken, broken, Judge()), own=lambda key: mine)
    assert r["changed"] == [1] and [o["swap"]["status"] for o in r["shots"]] == ["failed", "made"]
    assert "Our own photo" in r["credits"]["after"] and "Bo (CC" not in r["credits"]["after"]


def test_a_swapped_scene_is_not_also_moved_or_changed(tmp_path, monkeypatch):
    folder, got = package(tmp_path, monkeypatch)

    class Never:
        def move(self, *a, **k):
            raise AssertionError("nothing may be paid for")
        change = move
    r = improve.run(folder, [{"i": 0, "move": True, "change": "a gull", "swap": FIND}], tmp_path / "o", {}, None, mover=Never(), editor=Never(), finder=finder(tmp_path, "one"))
    assert r["changed"] == [0]


def test_a_picture_already_seen_never_turns_into_another_when_the_store_is_lost(tmp_path, monkeypatch):
    folder, _ = package(tmp_path, monkeypatch)
    ask = [{"i": 0, "swap": FIND}]
    r = improve.run(folder, ask, tmp_path / "o", {}, None, finder=finder(tmp_path, "one"), kept=ask, cache=tmp_path / "empty")
    assert r["lost"] == [0] and r["video"] == ""


def test_an_upload_is_made_upright_opaque_and_big_enough(tmp_path):
    see_through = tmp_path / "a.png"
    Image.new("RGBA", (800, 600), (0, 0, 0, 0)).save(see_through)
    out = swap.prepare(see_through, 4, tmp_path / "w")
    with Image.open(out) as im:
        assert im.format == "JPEG" and im.getpixel((5, 5)) == (255, 255, 255)
    turned = tmp_path / "t.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (1000, 700)).save(turned, exif=exif)
    with Image.open(swap.prepare(turned, 4, tmp_path / "w")) as im:
        assert im.size == (700, 1000)
    for bad, why in ((picture(tmp_path / "s.jpg", size=(300, 200)), "blurred"), (tmp_path / "x.jpg", "could not be opened")):
        if not bad.exists():
            bad.write_bytes(b"not a picture")
        with pytest.raises(media.MediaError, match=why):
            swap.prepare(bad, 4, tmp_path / "w")


def test_an_uploaded_clip_loses_its_sound_and_must_be_long_enough(tmp_path):
    src = clip(tmp_path / "a.mov", 4)
    out = swap.prepare(src, 2.0, tmp_path / "w")
    assert out.suffix == ".mp4" and 2.6 <= swap.seconds_of(out) <= 3.1
    probe = subprocess.run([ffmpeg_exe(), "-i", str(out)], capture_output=True, text=True).stderr
    assert "Video: h264" in probe and "Audio:" not in probe
    with pytest.raises(media.MediaError, match="4.0 seconds and this scene is 6.0"):
        swap.prepare(src, 6.0, tmp_path / "w")
    bad = tmp_path / "b.mp4"
    bad.write_bytes(b"#EXTM3U\nhttp://169.254.169.254/")
    with pytest.raises(media.MediaError, match="could not be opened"):
        swap.prepare(bad, 2.0, tmp_path / "w")


def test_credits_are_grouped_only_when_there_is_no_room():
    lines = ["ell (CC BY 2.0, Openverse) - https://x/1", "ell (CC BY 2.0, Openverse) - https://x/2"]
    assert footage_block(lines, 500).endswith("https://x/2")
    assert footage_block(lines, 40).endswith("ell (CC BY 2.0, Openverse) x2") and footage_block([]) == ""


def test_the_captions_keep_the_look_the_first_video_had(tmp_path, monkeypatch):
    from autopilot import captions
    captions.set_look("marker")
    try:
        folder, _ = package(tmp_path, monkeypatch)
        captions.set_look("classic")
        improve.run(folder, [{"i": 0, "swap": FIND}], tmp_path / "o", {}, None, finder=finder(tmp_path, "one"))
        assert captions.LOOK["name"] == "marker"
    finally:
        captions.set_look("classic")


def test_a_free_swap_never_uses_a_paid_ai_picked_on_the_dashboard(monkeypatch):
    from autopilot import choices
    monkeypatch.setattr(choices, "dashboard", lambda: type("D", (), {"_call": lambda self, p: {"choices": {"explainer.draw": "openai:gpt-image-2"}}})())
    monkeypatch.setattr(choices, "allowed", lambda j, a: True)
    monkeypatch.setattr(choices.trace, "OFF", "NOT_SET_ANYWHERE")
    assert choices.picks() == {"explainer.draw": "openai:gpt-image-2"}
    with choices.usual():
        assert choices.picks() == {}
    assert choices.picks() == {"explainer.draw": "openai:gpt-image-2"}


def test_main_sets_up_a_swap_on_the_free_ais_and_a_paid_change_on_the_picked_ones(tmp_path, monkeypatch):
    from autopilot import __main__ as maker, choices
    seen = []
    monkeypatch.setattr(maker, "build_kit", lambda p: seen.append(("kit", choices._usual)) or type("K", (), {"judge": None})())
    monkeypatch.setattr(maker, "ai_finder", lambda *a: seen.append(("draw", choices._usual)))
    monkeypatch.setattr(maker, "choose_finder", lambda *a: None)
    monkeypatch.setattr(maker, "image_finder", lambda *a: None)
    monkeypatch.setattr(improve, "run", lambda *a, **k: {"shots": [], "video": "", "changed": []})
    for asks, want in (([{"i": 0, "swap": FIND}], [("kit", True), ("draw", True)]), ([{"i": 0, "move": True}], [("kit", False)]),
                       ([{"i": 0, "swap": FIND}, {"i": 1, "change": "x"}], [("kit", True), ("kit", False), ("draw", True)])):
        seen.clear()
        (tmp_path / "asks.json").write_text(json.dumps({"shots": asks}))
        improve.main(["--kit", str(tmp_path), "--asks", str(tmp_path / "asks.json"), "--out", str(tmp_path / "o")])
        assert seen == want


def test_a_clip_with_odd_sides_is_taken(tmp_path):
    from autopilot.checks import ffmpeg_exe
    odd = tmp_path / "odd.webm"
    subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=853x481:rate=10:duration=3", "-c:v", "libvpx", str(odd)], check=True)
    assert swap.seconds_of(swap.prepare(odd, 2.0, tmp_path / "w")) > 2
