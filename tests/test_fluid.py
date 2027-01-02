"""Fire, explosions and water."""
import numpy as np
import pytest
from PIL import Image

from autopilot.builders import dress
from autopilot.sitcom import animate, fluid, sounds

from test_cards import CAST, script

ROOM = Image.new("RGB", (320, 180), (200, 180, 150))


def moments(ep, *rows, shots=False):
    return dress.put_in(ep, {"moments": list(rows)}, {}, CAST, shots)["moments"]


def test_a_disaster_goes_in_even_where_3d_shots_do_not_and_lasts_within_its_scene():
    ep = script()
    assert moments(ep, {"line": 0, "kind": "flood"}, {"line": 2, "kind": "fire", "until": 99}) == 2
    assert ep["scenes"][0]["lines"][0]["show"] == {"force": "flood", "until": 1}
    assert ep["scenes"][1]["lines"][0]["show"] == {"force": "fire", "until": 3}
    lines = animate.load_lines(ep, CAST)
    assert lines[0].pause == fluid.SECONDS["flood"]
    a = animate.Animator.__new__(animate.Animator)
    a.lines = lines
    assert [a.force(ln) for ln in lines] == ["", "flood", "", "fire"]


@pytest.mark.parametrize("row", [{"line": 0, "kind": "meteor"}, {"line": 9, "kind": "fire"}, {"line": 0, "kind": ["fire"]}, {"line": 0, "kind": "shatter", "what": "vase"}])
def test_what_cannot_be_shown_is_left_out(row):
    ep = script()
    assert moments(ep, row) == 0 and "show" not in ep["scenes"][0]["lines"][0]


def test_one_disaster_for_a_room():
    ep = script()
    assert moments(ep, {"line": 0, "kind": "fire"}, {"line": 1, "kind": "flood"}) == 1


def test_it_can_end_before_the_scene_does():
    ep = script()
    ep["scenes"][0]["lines"] += [dict(ep["scenes"][0]["lines"][0]), dict(ep["scenes"][0]["lines"][0])]
    moments(ep, {"line": 0, "kind": "fire", "until": 2})
    a = animate.Animator.__new__(animate.Animator)
    a.lines = animate.load_lines(ep, CAST)
    assert [a.force(ln) for ln in a.lines][:4] == ["", "fire", "fire", ""]


def test_the_gas_stays_finite_rises_and_leaves_smoke():
    seq = fluid.bursting(96, 54, 60)
    assert all(np.isfinite(h).all() and np.isfinite(s).all() for h, s in seq)
    assert seq[3][0].max() > 1 > .2 > seq[-1][0].max()
    high = lambda a: float((a.sum(1) * np.arange(54)).sum() / a.sum())  # noqa: E731
    assert high(seq[-1][1].astype(float)) < high(seq[3][1].astype(float)) and seq[-1][1].max() > .2


@pytest.mark.parametrize("size", [(320, 180), (180, 320)])
@pytest.mark.parametrize("drawn", [True, False])
@pytest.mark.parametrize("kind", fluid.KINDS)
def test_every_shot_changes_the_room_and_keeps_moving(kind, drawn, size):
    room = ROOM.resize(size)
    a, b = (np.asarray(fluid.shot(kind, room, r, drawn).convert("RGB")).astype(int) for r in (1.0, 1.4))
    assert a.shape == (size[1], size[0], 3)
    assert np.abs(a - np.asarray(room).astype(int)).mean() > 3 and np.abs(a - b).mean() > .5


def test_the_loops_have_no_jump():
    step = lambda i, j: np.abs(np.asarray(fluid.low_flames(i, (288, 105), True)).astype(int) - np.asarray(fluid.low_flames(j, (288, 105), True)).astype(int)).mean()  # noqa: E731
    usual = max(step(i, i + 1) for i in range(30, 40))
    assert step(fluid.LOOP - 1, 0) < 2 * usual
    x = np.arange(0, 3000, 50.)
    assert np.allclose(fluid.waves(x, 0, 15), fluid.waves(x, fluid.LOOP / fluid.RATE, 15), atol=1e-6)


def test_water_covers_only_what_is_below_it_and_leaves_a_close_face_dry():
    wet, dry = ROOM.convert("RGBA"), ROOM.convert("RGBA")
    fluid.body(wet, .5, 120, 0, .2, True)
    a = np.asarray(wet.convert("RGB")).astype(int) - np.asarray(ROOM).astype(int)
    assert not a[:100].any() and np.abs(a[140:]).min(axis=(0, 1)).max() > 10
    fluid.surface(dry, .5, 400, 500, 0, .2, True)
    fluid.body(dry, .5, 500, 0, .2, True)
    assert dry.tobytes() == ROOM.convert("RGBA").tobytes()


def test_each_has_its_sound_and_the_prompt_offers_it_to_every_show():
    assert set(fluid.KINDS) <= set(sounds.OWN) and all(np.isfinite(sounds.make(k, 8000)).all() for k in fluid.KINDS)
    p = dress.prompt(script(), {}, shots=False)
    assert "explosion" in p and "shatter" not in p and "shatter" in dress.prompt(script(), {})
