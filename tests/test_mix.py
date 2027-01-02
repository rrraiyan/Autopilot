"""The look recipe: every ingredient exists on both sides, nothing wrong gets through, and each one changes the picture."""
import json

import numpy as np
import pytest
from PIL import Image

from autopilot.builders import air, ingredients, make, mix, studio
from autopilot.shows.show import Show
from autopilot.sitcom import stage

CHOICES = ingredients.choices()


@pytest.fixture(scope="module")
def frame():
    y, x = np.mgrid[0:180, 0:320]
    a = np.dstack([x * .7 + 20, y + 40, (x // 40 + y // 30) % 2 * 120 + 60]).astype(np.uint8)
    return Image.fromarray(a).convert("RGBA")


@pytest.fixture
def person():
    a = np.zeros((300, 180, 4), np.uint8)
    a[40:290, 50:130] = (200, 120, 90, 255)
    a[120:220, 50:130, :3] = (40, 90, 170)
    return Image.fromarray(a)


def test_the_list_and_the_code_know_the_same_ingredients():
    assert set(CHOICES) == set(ingredients.GROUPS)
    assert set(CHOICES["light"]) == set(ingredients.LIGHTS) and set(CHOICES["surface"]) == set(ingredients.SURFACES)
    assert set(CHOICES["style"]) == {*mix.STYLES, "pixel"} and set(CHOICES["air"]) <= set(air.DRAWN)
    for name in set(ingredients.LIGHTS) & set(stage.SUN):
        assert ingredients.light(name)["sun"][2] == stage.SUN[name][0]
    for r in ingredients.book()["ready"]:
        assert ingredients.tidy(r["mix"]) == {k: r["mix"][k] if k not in ingredients.MANY else [c for c in CHOICES[k] if c in r["mix"][k]] for k in r["mix"]}, r["key"]


@pytest.mark.parametrize("wrong", [None, "golden", [], {"light": "sunny"}, {"light": ["golden"]}, {"camera": "grain"}, {"camera": ["fisheye", 3]}])
def test_a_wrong_mix_is_left_out(wrong):
    assert ingredients.tidy(wrong) == {}


@pytest.mark.parametrize("group,name", [(g, n) for g in ("colour", "style", "camera", "air") for n in CHOICES[g]])
def test_every_painted_ingredient_changes_the_picture(frame, group, name):
    if group == "air":
        out = air.over(frame.copy(), name, 20)
    elif name == "blur":
        out = mix.far_blur(frame)
    elif name in ("handheld", "stop_motion"):
        assert mix.sway(7, [name]) != (0, 0) and frame is mix.film(frame, {}, 7)
        return
    else:
        out = mix.film(mix.painted(frame, name) if group == "style" else frame, {group: [name] if group == "camera" else name}, 20)
    assert out.size == frame.size and np.abs(np.asarray(out.convert("RGB")).astype(int) - np.asarray(frame.convert("RGB"))).mean() > .05


@pytest.mark.parametrize("style", list(mix.STYLES))
def test_a_person_in_another_style_keeps_their_shape(person, style):
    a, b = np.asarray(person)[..., 3] > 127, np.asarray(mix.painted(person, style, person=True))[..., 3]
    assert (b[a] > 200).all() and b[:20].max() == 0 and b[:, :20].max() == 0


def test_stop_motion_never_looks_ahead_and_holds_each_picture():
    shown = [mix.beat(f, ["stop_motion"]) for f in range(30)]
    assert all(s <= f < s + 3 for f, s in enumerate(shown)) and len(set(shown)) == 12 and mix.beat(7, []) == 7


def show_of(tmp_path, level):
    s = Show(tmp_path / "x", name="x", level=level)
    s.places.mkdir(parents=True)
    (s.places / "yard.json").write_text(json.dumps({"kind": "outside"}))
    return s


def test_light_and_surface_draw_new_3d_pictures_and_an_hour_keeps_its_light(tmp_path):
    s = show_of(tmp_path, "model")
    plain = make.variant(s.dir, {"place": "yard"})
    make.save_mix(s, {"light": "golden", "surface": "clay", "colour": "warm"})
    assert make.made_with(s.dir, {"place": "yard"}) == {"light": "golden", "surface": "clay"}
    assert make.made_with(s.dir, {"place": "yard", "time": "night"}) == {"surface": "clay"}
    assert plain == s.places / "yard.jpg" and make.variant(s.dir, {"place": "yard"}) not in (plain, make.variant(s.dir, {"place": "yard", "time": "night"}))
    asked = []
    studio_draw, studio.draw = studio.draw, lambda jobs, log=print: asked.extend(jobs)
    try:
        with pytest.raises(FileNotFoundError):  # nothing was drawn here
            make.draw_places(s, [], scenes=[{"place": "yard"}])
    finally:
        studio.draw = studio_draw
    assert asked[0]["light"] == "golden" and asked[0]["surface"] == "clay"
    make.save_mix(s, {})
    assert make.variant(s.dir, {"place": "yard"}) == plain


def test_a_drawn_show_keeps_only_what_can_be_painted(tmp_path):
    s = show_of(tmp_path, "flat")
    make.save_mix(s, {"light": "golden", "style": "comic", "camera": ["grain"]})
    assert make.mix_of(s.dir) == {"style": "comic", "camera": ["grain"]}


def test_a_person_is_drawn_again_only_for_another_light_or_surface(tmp_path):
    folder = lambda made: studio.ModelFigure(tmp_path, "rafi", {}, "model", made=made).folder  # noqa: E731
    assert folder(None) == folder({}) != folder({"light": "noir"})


def test_a_low_sun_throws_a_long_shadow_away_from_it(person):
    low, high = (stage.sun_shadow(person, 150, t, 0) for t in ("golden", "day"))
    assert low[0].width > high[0].width and low[2] < 0  # it lies behind them, to the right
    alpha = np.asarray(low[0])[..., 3]
    assert alpha.max() > 20 and low[1] + low[0].width * stage.SMALL > person.width


@pytest.mark.parametrize("shots", [["tilted"], ["from_below"], ["from_above"], ["tilted", "from_above"]])
@pytest.mark.parametrize("size", [(320, 180), (180, 320)])
def test_a_leaning_frame_shows_no_empty_corner(shots, size):
    out = mix.leaning(Image.new("RGBA", size, (200, 120, 90, 255)), shots)
    assert out.size == size and np.asarray(out).reshape(-1, 4).min(axis=0).tolist() == [200, 120, 90, 255]
