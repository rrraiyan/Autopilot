"""The builders without Blender: recipes, new people and places, the art department, and how the animator uses them."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from autopilot.builders import air, dress, figure2d, make, recipes, studio
from autopilot.shows.show import Show, load
from autopilot.sitcom import animate, sounds


class AI:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def complete(self, prompt):
        self.asked.append(prompt)
        return json.dumps(self.answers.pop(0) if len(self.answers) > 1 else self.answers[0])


class Silent:
    def complete(self, prompt):
        raise RuntimeError("no allowance left")


def fake_blender(monkeypatch, fail=()):
    """Stands in for Blender: a grey picture of the right size for every job."""
    drawn = []

    def run(cmd, **kw):
        for j in json.loads(Path(cmd[-1]).read_text())["jobs"]:
            out = Path(j["out"])
            if j["kind"] in fail:
                continue
            drawn.append(j)
            if j["kind"] == "moment":
                out.mkdir(parents=True, exist_ok=True)
                for f in (1, 3, 5):
                    Image.new("RGB", (128, 72), (f * 40, 0, 0)).save(out / f"{f:04d}.png")
                (out / f"DONE{j['half']}").write_text("")
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            size = (86, 144) if j["kind"] == "figure" else (192, 108)
            if j.get("part") == "face":
                x0, y0, x1, y1 = studio.face_box(studio.size_of(j["recipe"]), 86 / 144)
                size = (int(x1 * 86) - int(x0 * 86), int(y1 * 144) - int(y0 * 144))
            Image.new("RGBA" if j["kind"] == "figure" else "RGB", size, (90, 90, 90)).save(out)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(studio, "command", lambda: ["blender"])
    monkeypatch.setattr(studio.draw, "__defaults__", (print, run))
    return drawn


def a_show(tmp_path, level="", art="painted") -> Show:
    s = Show(tmp_path / "tea", name="Tea", genre="comedy", language="english", premise="A tea stall.", art=art, look="ink", faces=["neutral", "happy"])
    s.save()
    data = json.loads((s.dir / "show.json").read_text())
    (s.dir / "show.json").write_text(json.dumps({**data, "level": level}))
    s.cast.write_text(json.dumps({"characters": {"rafi": {"art": "characters/rafi", "height": 1400, "voice": "Puck", "style": "[x]", "aliases": ["Rafi"], "look": "a young man, green shirt"}}}))
    s.bible.write_text("# Tea\n\n## Cast\n- **Rafi**: runs it.\n\nOnly Rafi have a drawing and a voice so far.\n\n## Places\n- **stall**: a stall on a road\n\n## Themes\nx\n")
    show = load(s.dir)
    show.level = level
    return show


@pytest.fixture
def levelled(monkeypatch):
    """load() that keeps the level, whether or not Show has the field yet."""
    import autopilot.shows.show as mod
    plain = mod.load

    def with_level(path):
        s = plain(path)
        f = s.dir / "show.json"
        s.level = json.loads(f.read_text()).get("level", "") if f.exists() else ""
        return s
    monkeypatch.setattr(mod, "load", with_level)


WANTS = {"characters": [{"name": "Shirin Khala", "who": "his aunt", "look": "old woman in a maroon sari, round glasses"}], "places": [{"key": "kitchen", "look": "a small kitchen at night"}]}
DESIGN = {"characters": {"shirin": {"age": "old", "body": "feminine", "top": "sari", "top_color": "maroon"}},
          "places": {"kitchen": {"kind": "room", "items": [{"what": "stove", "x": 1, "y": 2.6}, {"what": "samovar", "x": 0, "y": 2}]}}, "things": {"samovar": "cyl 0,0,.3 .3,.3,.6 gold/metal"}}


def test_every_ready_made_thing_can_be_drawn_and_wrong_words_are_named():
    assert len(recipes.library()) >= 60
    for name in recipes.library():
        assert recipes.thing(name) and 0 < recipes.height(name) < 14
    assert recipes.figure_problems({"top": "toga"}) and recipes.figure_problems({"age": "child", "beard": "full"}) and not recipes.figure_problems({})
    assert recipes.place_problems({"kind": "room", "items": [{"what": "volcano"}]}) and recipes.place_problems({"items": [{"what": "tree", "x": 40}]})
    assert recipes.things_problems({"x1": "box 0,0,0 1,1 red"}) and not recipes.things_problems({"lamp_b": "ball 0,0,1 .2,.2,.2 yellow/glow"})


def test_a_guess_from_the_description_can_always_be_drawn():
    r = make.guess_person("shirin", WANTS["characters"][0]["look"])
    assert (r["age"], r["body"], r["top"], r["top_color"], r["glasses"]) == ("old", "feminine", "sari", "maroon", "round")
    for words in ("", "a boy with curly hair", "bald bearded night guard", "???"):
        assert not recipes.figure_problems(make.guess_person("x", words))
    for key in ("cafe", "forest", "beach", "attic", "street", "hospital", "castle"):
        assert not recipes.place_problems(make.guess_place(key, ""))
    assert make.guess_place("beach", "")["kind"] == "outside" and make.guess_place("kitchen", "at night")["time"] == "night"


@pytest.mark.parametrize("level,art,how", [("toon", "painted", "toon"), ("model", "painted", "model"), ("", "rig", "flat"), ("painted", "painted", "painted")])
def test_make_adds_a_person_and_a_place_once(tmp_path, monkeypatch, levelled, level, art, how):
    drawn = fake_blender(monkeypatch)
    monkeypatch.setattr("autopilot.shows.paint._setting", lambda name: "")
    show, llm = a_show(tmp_path, level, art), AI(DESIGN)
    assert make.make(show.dir, WANTS, llm) == {"characters": ["shirin"], "places": ["kitchen"]}
    c = json.loads(show.cast.read_text())["characters"]["shirin"]
    assert c["aliases"] == ["Shirin Khala", "Shirin"] and c["voice"] != "Puck" and c["recipe"]["top"] == "sari"
    from autopilot.shows.create import VOICES
    assert "female" in VOICES[c["voice"]]
    assert c.get("drawn") == (None if how == "painted" else how) and (show.characters / "shirin" / "neutral.png").exists() == (how != "painted")
    bible = show.bible.read_text()
    assert "- **Shirin Khala**: his aunt" in bible.split("## Places")[0] and "- **kitchen**: a small kitchen" in bible and "Only Rafi, Shirin Khala have a drawing" in bible
    assert bible.index("**kitchen**") < bible.index("## Themes")
    assert (show.places / "kitchen.jpg").exists() == (how != "painted") and (show.places / "kitchen.json").exists() == (how != "painted")
    assert [j["kind"] for j in drawn] == {"painted": [], "flat": ["place"]}.get(how, ["place", "figure"])
    assert [f.stem for f in show.places.glob("*.jpg")] == ([] if how == "painted" else ["kitchen"])
    assert make.make(show.dir, WANTS, llm) == {"characters": [], "places": []} and len(llm.asked) == 1  # asking again costs nothing


def test_a_painted_room_is_recoloured_and_not_drawn_again_in_ink(tmp_path, monkeypatch, levelled):
    drawn = fake_blender(monkeypatch)
    show = a_show(tmp_path, "flat")

    def paint(p, folder, key, *a, **k):
        (folder / "places").mkdir(exist_ok=True)
        Image.new("RGB", (192, 108), (200, 180, 160)).save(folder / "places" / f"{key}.jpg")
    monkeypatch.setattr("autopilot.shows.paint.paint_place", paint)
    make.make(show.dir, WANTS, AI(DESIGN), painter=object())
    make.draw_places(show, [], scenes=[{"place": "kitchen", "time": "night"}])
    assert make.variant(show.dir, {"place": "kitchen", "time": "night"}) == show.places / "kitchen.jpg" and not drawn


def test_make_without_an_ai_and_with_bad_wants(tmp_path, monkeypatch, levelled):
    fake_blender(monkeypatch)
    show = a_show(tmp_path, "model")
    with pytest.raises(ValueError):
        make.make(show.dir, {"characters": [{"name": "শিরিন"}]}, None)
    with pytest.raises(ValueError):
        make.make(show.dir, {"places": [{"key": "../x"}]}, None)
    assert make.make(show.dir, WANTS, Silent()) == {"characters": ["shirin"], "places": ["kitchen"]}


def test_a_bad_design_is_sent_back_then_guessed(tmp_path, monkeypatch):
    bad = {"characters": {"a": {"top": "toga"}}, "places": {}}
    llm = AI(bad)
    got = make.design(llm, {"a": "a tall man in a blue coat"}, {})
    assert len(llm.asked) == 3 and "top must be one of" in llm.asked[1] and got["characters"]["a"]["top"] == "coat"


@pytest.mark.parametrize("level", ["flat", "toon", "model"])
def test_ready_gives_a_new_show_its_people_and_places(tmp_path, monkeypatch, levelled, level):
    drawn = fake_blender(monkeypatch)
    monkeypatch.setattr("autopilot.shows.paint._setting", lambda name: "")
    show = a_show(tmp_path, level)
    make.ready(show, {"scenes": [{"place": "stall", "lines": []}]}, None)
    c = json.loads(show.cast.read_text())["characters"]["rafi"]
    assert c["drawn"] == level and c["voice"] == "Puck" and (show.places / "stall.jpg").exists()
    assert make.cast_and_places(show) and (show.characters / "rafi" / "neutral.png").exists() and not make.cast_and_places(a_show(tmp_path / "b", "painted"))
    n = len(drawn)
    make.ready(show, {"scenes": [{"place": "stall", "lines": []}]}, None)
    assert len(drawn) == n


def script():
    line = lambda who, text, **kw: {"who": who, "text": text, "expression": "happy", "pose": "up", "camera": "pan", **kw}  # noqa: E731
    return {"title": "t", "scenes": [{"place": "stall", "start": ["Rafi"], "lines": [line("Rafi", "The cup is going to fall"), line("Rafi", "It fell")]},
                                     {"place": "stall", "start": ["Rafi"], "lines": [line("Rafi", "Quiet now")]}]}


DRESS = {"scenes": [{"scene": 0, "time": "night", "air": "rain", "bed": "rain", "crowd": 99, "wear": {"Rafi": {"top": "coat"}, "Ghost": {"top": "coat"}}}, {"scene": 7, "time": "night"},
                    {"scene": 1, "time": "noon", "look": "dream", "bed": "disco"}],
         "sounds": [{"line": 0, "sound": "knock"}, {"line": 1, "sound": "explosion"}, {"line": True, "sound": "knock"}],
         "moments": [{"line": 1, "kind": "shatter", "what": "cup"}, {"line": 0, "kind": "fly", "what": "cup"}]}


def dressed(tmp_path, monkeypatch, level="model", **kw):
    drawn = fake_blender(monkeypatch, **kw)
    show = a_show(tmp_path, level)
    ep = script()
    make.ready(show, ep, None)
    dress.dress(ep, show, AI(DRESS))
    dress.build(ep, show)
    return show, ep, drawn


def test_the_art_department_keeps_only_what_can_be_built(tmp_path, monkeypatch, levelled):
    show, ep, drawn = dressed(tmp_path, monkeypatch)
    a, b = ep["scenes"]
    assert (a["time"], a["air"], a["bed"], a["crowd"], a["wear"]) == ("night", "rain", "rain", dress.MOST_CROWD, {"rafi": {"top": "coat"}})
    assert b.get("look") == "dream" and "time" not in b and "bed" not in b
    assert [ln.get("sound") for ln in a["lines"]] == ["knock", "glass"] and "show" not in a["lines"][0]
    assert a["lines"][1]["show"]["moment"]["what"] == "cup" and make.variant(show.dir, a).exists() and [f.stem for f in show.places.glob('*.jpg')] == ['stall']
    assert make.variant(show.dir, b) == show.places / "stall.jpg"
    llm = AI(DRESS)
    dress.dress(ep, show, llm)
    assert not llm.asked  # a dressed script is not asked about again


def test_a_painted_show_gets_no_shots_in_another_style(tmp_path, monkeypatch, levelled):
    show, ep, drawn = dressed(tmp_path, monkeypatch, level="")
    assert ep["scenes"][0]["time"] == "night" and "wear" not in ep["scenes"][0] and not drawn
    assert not any(ln.get("show") for sc in ep["scenes"] for ln in sc["lines"])


def test_an_episode_is_filmed_plainly_when_nothing_answers(tmp_path, monkeypatch, levelled):
    show = a_show(tmp_path, "")
    ep = script()
    assert dress.dress(ep, show, Silent()) == script()


def test_a_physics_shot_that_fails_is_left_out(tmp_path, monkeypatch, levelled):
    _, ep, _ = dressed(tmp_path, monkeypatch, fail=("moment",))
    assert "show" not in ep["scenes"][0]["lines"][1]


def timed(ep, cast):
    lines = animate.load_lines(ep, cast)
    t = 0.0
    for ln in lines:
        ln.start, ln.end = t, t + 1.0
        t = ln.end + ln.gap
    return lines, t


@pytest.mark.parametrize("size", [(320, 180), (180, 320)])
def test_the_animator_draws_everything_ahead_in_one_go(tmp_path, monkeypatch, levelled, size):
    show, ep, drawn = dressed(tmp_path, monkeypatch)
    cast = json.loads(show.cast.read_text())
    lines, total = timed(ep, cast)
    a = animate.Animator(ep, cast, show.places, lines, np.ones(round(total * 30)), size)
    a.draw_ahead(0, round(total * 30))
    n = len(drawn)
    assert {(j["recipe"]["top"]) for j in drawn if j["kind"] == "figure" and "_passer" not in j["out"]} >= {"coat"}
    for f in range(0, round(total * 30), 7):
        assert a.frame(f).size == size
    assert len(drawn) == n, "a picture was drawn in the middle of filming"
    rest = a.frame(round((lines[1].end + .15 + .01) * 30) + 1).convert("RGB").getpixel((size[0] // 2, size[1] // 2))
    assert rest[1] < 30  # the physics shot, in the night's light, fills the pause


def test_people_on_the_right_face_the_middle(tmp_path, monkeypatch, levelled):
    show, ep, _ = dressed(tmp_path, monkeypatch)
    cast = json.loads(show.cast.read_text())
    a = animate.Animator(ep, cast, show.places, timed(ep, cast)[0], np.ones(99), (320, 180))
    assert a.turned("rafi", {"x": {"rafi": 900, "b": 100}}) and not a.turned("rafi", {"x": {"rafi": 100, "b": 900}}) and not a.turned("rafi", {"x": {"rafi": 500}})


def test_the_flat_style_draws_any_recipe():
    for seed in range(6):
        fig = figure2d.draw(recipes.passer_by(seed))
        a, b = fig("happy", 0, "down", "up"), fig("happy", 1, "down", "up")
        assert a.mode == "RGBA" and a.size == b.size and a.tobytes() != b.tobytes()


def test_weather_repeats_without_a_jump_and_the_hour_darkens():
    grey = Image.new("RGB", (320, 180), (150, 150, 150))
    bright = lambda im: float(np.asarray(im.convert("L")).mean())  # noqa: E731
    assert bright(air.graded(grey, "night")) < bright(air.graded(grey, "dusk")) < bright(grey) and air.graded(grey, "day") is grey
    for name in recipes.AIR[1:]:
        f = [np.asarray(air.over(grey.convert("RGBA"), name, k)).astype(float) for k in (58, 59, 60, 61)]
        step = lambda a, b: np.abs(a - b).mean()  # noqa: E731
        assert step(f[1], f[2]) <= 1.6 * max(step(f[0], f[1]), step(f[2], f[3])) + .05, name
        assert step(np.asarray(grey.convert("RGBA")).astype(float), f[0]) > 0, name


def test_sounds_and_beds_are_clean_and_stay_under_the_voices():
    for name in sounds.ONCE:
        x = sounds.make(name, 24000)
        assert np.isfinite(x).all() and .1 < np.abs(x).max() <= 1.01, name
    for name in sounds.BEDS:
        for n in (0, 1, 100, 24000):
            assert np.isfinite(sounds.bed(name, n, 24000)).all() and len(sounds.bed(name, n, 24000)) == n
    ep = script()
    lines, total = timed(ep, {"characters": {"rafi": {"aliases": ["Rafi"]}}})
    pcm = np.zeros(round(total * 24000), np.float32)
    assert sounds.add(pcm, 24000, lines, {0: "rain"})
    assert 0 < np.abs(pcm[24000:48000]).max() < 5000 and not pcm[-12000:].any()
