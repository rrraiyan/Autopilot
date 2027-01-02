"""Letters, TV news, time cards and music under a scene."""
import json
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from autopilot import captions
from autopilot.builders import dress
from autopilot.sitcom import animate, cards, music, sounds

CAST = {"characters": {"a": {"rig": "tahsin", "height": 1500}, "b": {"rig": "ammu", "height": 1300}}}


def script(text="Look at this now."):
    line = lambda w: {"who": w, "text": text, "expression": "neutral", "pose": "down", "camera": "pan", "reactions": {}}  # noqa: E731
    return {"scenes": [{"place": "home", "start": ["A", "B"], "lines": [line("A"), line("B")]}, {"place": "street", "start": ["A"], "lines": [line("A"), line("A")]}]}


def put(ep, *rows, **more):
    return dress.put_in(ep, {"shown": list(rows), **more}, {}, CAST)


def test_usable_screens_go_into_the_script():
    ep = script()
    done = put(ep, {"line": 0, "kind": "letter", "text": "Come  home soon.", "from": "Mum"}, {"line": 1, "kind": "card", "text": "Three years later"}, {"line": 2, "kind": "news", "text": "Big storm tonight"})
    assert done["shown"] == 3
    assert ep["scenes"][0]["lines"][0]["show"] == {"letter": {"from": "Mum", "text": "Come home soon."}}
    assert ep["scenes"][0]["lines"][1]["show"] == {"card": "Three years later"}
    assert animate.load_lines(ep, CAST)[2].pause == pytest.approx(cards.seconds("news", "Big storm tonight"))


@pytest.mark.parametrize("row", [
    {"line": 0, "kind": "card", "text": "Later"},  # not the end of a scene
    {"line": 3, "kind": "card", "text": "Later"},  # nothing comes after it
    {"line": 0, "kind": "news", "text": "one two three four five six seven eight nine ten"},
    {"line": 0, "kind": "letter", "text": "x" * 200}, {"line": 0, "kind": "letter", "text": "  "}, {"line": 9, "kind": "letter", "text": "Hi"},
    {"line": True, "kind": "letter", "text": "Hi"}, {"line": 0, "kind": "map", "text": "Hi"}, {"line": 0, "kind": ["news"], "text": "Hi"},
    {"line": 0, "kind": "letter", "text": "তাড়াতাড়ি আয়"}])  # another alphabet than the script
def test_unusable_screens_are_left_out(row):
    ep = script()
    before = json.dumps(ep)
    assert put(ep, row)["shown"] == 0 and json.dumps(ep) == before


def test_a_screen_the_writer_chose_stays_and_there_are_not_too_many():
    ep = script()
    ep["scenes"][0]["lines"][0]["show"] = {"money": 500}
    assert put(ep, {"line": 0, "kind": "news", "text": "Storm"})["shown"] == 0
    assert ep["scenes"][0]["lines"][0]["show"] == {"money": 500}
    assert put(script(), *({"line": n, "kind": "news", "text": "Storm"} for n in range(4)))["shown"] == dress.MOST_SHOWN


def test_an_act_gives_way_to_what_fills_the_screen():
    ep = script()
    done = put(ep, {"line": 0, "kind": "news", "text": "Storm"}, acts=[{"line": 0, "do": "hug", "who": "A", "to": "B"}])
    assert done["shown"] == 1 and done["acts"] == 0


def test_the_prompt_asks_for_them_in_the_shows_language():
    p = dress.prompt(script(), {}, tongue="Hindi")
    assert "Words in Hindi" in p and '"shown"' in p and "mystery" in p
    once = next(row for row in p.splitlines() if row.startswith("Sounds after a line"))
    assert "thunder" in once and not any(own in once.replace(",", "").split() for own in sounds.OWN)


@pytest.mark.parametrize("size", [(1920, 1080), (1080, 1920)])
@pytest.mark.parametrize("kind", list(cards.WORDS))
def test_every_screen_fills_the_frame_and_keeps_its_words_inside(kind, size):
    room, reader = Image.new("RGB", (2400, 1920), (200, 180, 150)), Image.new("RGBA", (400, 900), (90, 60, 40, 255))
    im = cards.news(room, size, reader) if kind == "news" else getattr(cards, kind)(room, size)
    assert im.size == size
    for (x0, y0, x1, y1), words, high, _ in cards.words(kind, "a b", "Mum", size):
        assert 0 <= x0 < x1 <= size[0] and 0 <= y0 and y1 <= size[1] and y1 - y0 > high, words
    ass = captions.with_words(captions.karaoke_ass([], 0, 5, vertical=size[0] < size[1]), cards.words(kind, "তিন বছর পরে", "", size), 1, 3, fade=True)
    assert "তিন বছর পরে" in ass and "\\fad" in ass and ass.count("Style: Message") == 1


def test_every_mood_is_a_tune_of_its_own():
    tunes = {m: music.tune(m, 6, 8000) for m in music.MOODS}
    for m, x in tunes.items():
        assert x.size == 48000 and np.isfinite(x).all() and .5 < np.abs(x).max() <= 1 and abs(x[0]) < .01 and abs(x[-1]) < .01, m
        assert np.allclose(x, music.tune(m, 6, 8000))
    assert not np.allclose(tunes["sad"], tunes["warm"])


def test_music_steps_back_while_someone_speaks_and_stays_in_its_scene():
    lines = [SimpleNamespace(scene=0, start=4, end=8, gap=4, offscreen=False, moves=(False, False), show={}, act={}, sound=""),
             SimpleNamespace(scene=1, start=12, end=14, gap=1, offscreen=False, moves=(False, False), show={}, act={}, sound="")]
    lines[0].start = 4
    pcm = np.zeros(15 * 8000, np.float32)
    music.under(pcm, 8000, [SimpleNamespace(start=0, end=0, gap=0), lines[0]], "sad")
    rms = lambda a, b: np.sqrt(np.mean(pcm[round(a * 8000):round(b * 8000)] ** 2))  # noqa: E731
    assert rms(4.5, 7.5) < .75 * rms(1.5, 3.5) and rms(4.5, 7.5) > 0
    assert not pcm[12 * 8000:].any()


def test_a_scene_can_have_a_bed_and_music():
    ep = script()
    done = put(ep, scenes=[{"scene": 0, "bed": "rain", "music": "sad"}, {"scene": 1, "music": ["sad"]}])
    assert done["scenes"] == 1 and animate.beds_of(ep) == {0: "rain+sad"}
    lines = [SimpleNamespace(scene=0, start=0, end=3, gap=0, offscreen=False, moves=(False, False), show={}, act={}, sound="")]
    both, rain = np.zeros(24000, np.float32), np.zeros(24000, np.float32)
    assert sounds.add(both, 8000, lines, {0: "rain+sad"}) and sounds.add(rain, 8000, lines, {0: "rain"})
    assert not np.allclose(both, rain)
