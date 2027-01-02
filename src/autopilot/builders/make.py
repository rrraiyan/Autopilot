"""New people and places for a show, made when the story asks for them.

    from autopilot.builders.make import make
    make(show_dir, {"characters": [{"name": "Nabila", "who": "his girlfriend, runs his calendar", "look": "short hair, kurta, tote bag"}],
                    "places": [{"key": "cafe", "look": "a busy cafe with big windows"}]}, llm)

One question to an AI covers everybody and everywhere at once; its answer is a recipe of plain words (recipes.py), and code draws
it. When no AI answers, the recipe is guessed from the description, so an episode never waits for one. Asking twice is free:
whoever and wherever exists already is left alone.
"""
import json
import random
import re
from pathlib import Path

from PIL import Image

from autopilot.builders import ingredients, recipes, studio

KIT_LEVELS = {"flat": "flat", "toon": "toon", "model": "model"}  # a show's level -> how its people and places are drawn
MOST = {"characters": 6, "places": 5}  # in one go
SCHEMA = """PERSON fields (leave out what is ordinary):
{person}
PLACE fields: {place}; "items": [{{"what", "x", "y", "z" (only when it stands on something), "turn" (degrees)}}], 5 to 14 things.
Metres. People stand at y = 0, x from -1.5 to 1.5, so keep y above 1 there. A room's back wall is at y 3.2 (its window in the middle),
its side walls at x -3 and 3. Outside, things can stand up to y 12. Flat things: rug on the floor, picture and clock on the wall (y 3.24, z 0.5).
Ready-made things: {things}
A thing that isn't ready-made goes in "things": {{"its_name": "shape x,y,z w,d,h colour/finish; ..."}}, 3 to 15 parts, standing on z = 0.
Sizes are before the turn, and a cyl stands upright: a wheel facing the viewer is "cyl .5,0,.2 .4,.4,.06 black 90,0,0".
Shapes: {shapes}. Colours: {colours}. Finishes: {finishes}."""
PROMPT = """You design people and places for an animated show, as short recipes that a program draws. Use only the words listed.
Make each person easy to tell from the others by outline and colour. Fit their age, job, family and country; no stereotypes.

THE SHOW: {premise}
ALREADY IN IT: {known}

{schema}

DESIGN THESE:
{wants}

Answer as JSON only:
{{"characters": {{"<key>": {{<person fields>}}}}, "places": {{"<key>": {{<place fields>, "items": [...]}}}}, "things": {{}}}}"""


class CannotMake(Exception):
    pass


def drawn_as(show) -> str:
    """How a show's new people are drawn: "toon" or "model" (the 3D kit), "flat" (code-drawn, as the Bangla comedy is) or "painted"."""
    return KIT_LEVELS.get(getattr(show, "level", "") or "") or ("flat" if show.art == "rig" else "painted")


def built(show) -> bool:
    """Is the whole cast made from recipes? Not in a painted show, and not in the Bangla comedy, whose first five were drawn by hand."""
    return getattr(show, "level", "") in KIT_LEVELS


def schema() -> str:
    line = lambda fields: "; ".join(f"{k}: {'a colour' if set(recipes.COLOURS) <= set(w) else ' '.join(x for x in w if x)}" for k, w in fields.items())  # noqa: E731
    return SCHEMA.format(person=line(recipes.FIGURE), place=line(recipes.PLACE), things=" ".join(recipes.library()), shapes=" ".join(recipes.SHAPES),
                         colours=" ".join(recipes.COLOURS), finishes=" ".join(recipes.FINISHES))


# ---- without an AI ----

HINTS = {  # words in a description -> fields of a recipe
    r"\b(girl|daughter)\b": {"age": "child", "body": "feminine"}, r"\b(boy|son)\b": {"age": "child", "body": "masculine"},
    r"\b(teen\w*|student)\b": {"age": "teen"}, r"\b(old|elderly|grand\w+|[67]0s)\b": {"age": "old", "hair_color": "grey"},
    r"\b(woman|girlfriend|wife|mother|ammu|aunt\w*|sister|she|her|female|lady|grandmother|queen)\b": {"body": "feminine"},
    r"\b(man|boyfriend|husband|father|abbu|uncle|brother|he|his|male|grandfather|king)\b": {"body": "masculine"},
    r"\bbeard\w*": {"beard": "full"}, r"\bm(o|ou)stache\w*": {"beard": "moustache"}, r"\bbald\b": {"hair": "bald"},
    r"\blong hair\b": {"hair": "long"}, r"\bshort hair\b": {"hair": "short"}, r"\bbob\b": {"hair": "bob"}, r"\bcurl\w*": {"hair": "curly"}, r"\bbun\b": {"hair": "bun"},
    r"\b(hijab|headscarf)\b": {"head": "headscarf"}, r"\bsunglasses\b": {"glasses": "sunglasses"}, r"\b(glasses|spectacles)\b": {"glasses": "round"},
    r"\bsari\b": {"top": "sari", "hair": "bun"}, r"\bkurta\b": {"top": "kurta"}, r"\bsuit\b": {"top": "suit"}, r"\bhoodie\b": {"top": "hoodie"}, r"\bcoat\b": {"top": "coat"},
    r"\b(police|guard|soldier|uniform)\b": {"top": "uniform", "head": "cap"}, r"\btote\b": {"extra": "tote_bag"}, r"\bapron\b": {"extra": "apron"}, r"\bscarf\b": {"extra": "scarf"},
    r"\btall\b": {"height": "tall"}, r"\bshort (man|woman|person)\b": {"height": "short"}, r"\b(slim|thin|lean)\b": {"build": "slim"}, r"\b(stocky|heavy|round|fat|plump)\b": {"build": "stocky"},
}
ROOMS = {  # a word in a place's description -> what stands in it
    "cafe|coffee|restaurant|tea stall": "table chair table chair plant picture", "office|work": "office_desk office_chair laptop whiteboard bookshelf plant",
    "kitchen": "stove kitchen_counter fridge table chair", "bed": "bed bedside_table wardrobe rug", "hospital|clinic": "hospital_bed chair clock plant",
    "class|school": "whiteboard desk chair desk chair clock", "street|road|market|bazaar": "shop street_lamp rickshaw building building",
    "grave|cemetery": "gravestone gravestone gravestone dead_tree", "forest|wood|jungle|park|garden": "tree tree tree bush bush bench", "beach|sea|shore": "palm_tree boat crate",
    "village|farm|field": "hut fence tree well cow", "palace|castle": "throne picture picture rug",
}
OUTSIDE = r"\b(street|road|market|bazaar|grave\w*|cemetery|forest|jungle|park|garden|beach|sea|shore|village|farm|field|roof\w*|outside|bridge|river|station|mountain|desert)\b"


def guess_person(key: str, text: str) -> dict:
    """A recipe from the words of a description; what it doesn't say is picked at random, always the same for the same person."""
    words, said = text.lower(), {}
    for pattern, fields in HINTS.items():
        if re.search(pattern, words):
            said = {**fields, **said}
    for colour in recipes.COLOURS:
        m = re.search(rf"\b{colour.replace('_', '.')}\s+(?:\w+\s+)?(shirt|t-?shirt|kurta|sari|dress|suit|hoodie|coat|uniform|top|sweater|jacket)\b", words)
        if m:
            said["top_color"] = colour
    r = recipes.passer_by(sum(map(ord, key)), {"age": "adult", "height": "average", **said})
    return r | ({"beard": "none"} if r["age"] == "child" or r["body"] == "feminine" else {})


def guess_place(key: str, text: str) -> dict:
    words = f"{key.replace('_', ' ')} {text}".lower()
    out = bool(re.search(OUTSIDE, words))
    things = next((v for k, v in ROOMS.items() if re.search(k, words)), "tree bush street_lamp building" if out else "sofa table plant bookshelf rug picture").split()
    rnd, items = random.Random(key), []
    for i, what in enumerate(things):
        at = {"x": round(-2.3 + 4.6 * (i + .5) / len(things), 2), "y": round(rnd.uniform(2.4, 4.5) if out else 2.5, 2)}
        big = {"building": {"y": 8 + i}, "rug": {"y": 1.4, "x": 0}, "picture": {"y": 3.24, "z": .5}, "clock": {"y": 3.24, "z": .6}, "laptop": {"z": .75}}
        items.append({"what": what, **at, **big.get(what, {})})
    night = "night" if re.search(r"\b(night|dark|midnight)\b", words) else "dusk" if re.search(r"\b(evening|sunset|dusk)\b", words) else "day"
    return {"kind": "outside" if out else "room", "floor": ("sand" if re.search("beach|sea|desert", words) else "road" if re.search("street|road|market|bazaar", words) else "grass") if out else "wood",
            "window": "wide", "horizon": "sea" if re.search("beach|sea", words) else "trees" if out and not re.search("street|road|market", words) else "city", "time": night, "items": items}


# ---- asking for recipes ----

def _check(answer, people: dict, places: dict) -> list[str]:
    if not isinstance(answer, dict):
        return ["not a JSON object"]
    own = answer.get("things") or {}
    p = recipes.things_problems(own)
    for kind, asked, wrong in (("characters", people, recipes.figure_problems), ("places", places, lambda r: recipes.place_problems(r, own))):
        got = answer.get(kind) or {}
        for key in asked:
            p += [f"{kind} '{key}': {x}" for x in (wrong(got[key]) if isinstance(got, dict) and key in got else ["missing"])]
    return p


def design(llm, people: dict[str, str], places: dict[str, str], premise: str = "", known: str = "", log=print) -> dict:
    """{"characters": {key: recipe}, "places": {key: recipe}, "things": {}} for descriptions; llm None or silent: guessed."""
    if not people and not places:
        return {"characters": {}, "places": {}, "things": {}}
    if llm is not None:
        from autopilot.writers_room import ask_json
        wants = "\n".join([f"- person {k}: {v}" for k, v in people.items()] + [f"- place {k}: {v}" for k, v in places.items()])
        try:
            a = ask_json(llm, PROMPT.format(premise=premise or "(not told)", known=known or "nobody yet", schema=schema(), wants=wants), lambda x: _check(x, people, places))
            return {"characters": {k: a["characters"][k] for k in people}, "places": {k: a["places"][k] for k in places}, "things": a.get("things") or {}}
        except Exception as e:  # no AI answered, or nothing that can be drawn
            log(f"build: no usable design from the AI ({type(e).__name__}), so the looks are worked out from the description")
    return {"characters": {k: guess_person(k, v) for k, v in people.items()}, "places": {k: guess_place(k, v) for k, v in places.items()}, "things": {}}


# ---- the show's files ----

def _read(path: Path, other):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else other


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def things_of(show_dir: Path) -> dict:
    return _read(Path(show_dir) / "places" / "things.json", {})


def voice_for(recipe: dict, taken: set[str]) -> str:
    """A voice nobody in the show has yet, of the right sex and as near in age as the list allows."""
    from autopilot.shows.create import VOICES
    r = recipes.figure(recipe)
    sex = {"feminine": "female", "masculine": "male"}.get(r["body"], "")
    want = {"child": ("youthful", "bright", "upbeat", "lively"), "teen": ("youthful", "upbeat", "lively", "casual", "breezy"), "old": ("mature", "gravelly", "gentle", "knowledgeable", "informative"),
            "young": ("casual", "breezy", "friendly", "upbeat")}.get(r["age"], ("smooth", "clear", "easy-going", "friendly", "warm", "even"))
    score = lambda v: (v in taken, bool(sex) and VOICES[v].split(", ")[1] != sex, next((i for i, w in enumerate(want) if VOICES[v].startswith(w)), 99))  # noqa: E731
    return min(VOICES, key=score)


def _bible_line(text: str, section: str, line: str) -> str:
    """Adds a line at the end of a section, and makes the section when it is missing."""
    if f"## {section}" not in text:
        return text.rstrip() + f"\n\n## {section}\n{line}\n"
    head, rest = text.split(f"## {section}", 1)
    body, sep, after = rest.partition("\n## ")
    return f"{head}## {section}{body.rstrip()}\n{line}\n" + (f"\n## {after}" if sep else "")


def _in_bible(text: str, section: str, name: str) -> bool:
    part = text.split(f"## {section}", 1)[-1].split("\n## ", 1)[0] if f"## {section}" in text else ""
    return bool(re.search(rf"\*\*[^*]*\b{re.escape(name)}\b", part, re.I))


def make(show_dir, wants: dict, llm=None, log=print, painter=None) -> dict:
    """Adds people and places to a show: cast.json, the bible, a voice each, and the pictures of the places. Returns the keys
    that were added. ValueError says what in `wants` cannot be used."""
    from autopilot.shows.show import load
    show = load(show_dir)
    how, bible = drawn_as(show), show.bible.read_text(encoding="utf-8")
    cast = json.loads(show.cast.read_text(encoding="utf-8"))
    there = {a.lower() for k, c in cast["characters"].items() for a in (k, *c.get("aliases", []))}
    people, places = {}, {}
    for c in wants.get("characters") or []:
        key = recipes.key_of(c.get("name", ""))
        if not key:
            raise ValueError(f"'{c.get('name', '')}' is not a name in plain Latin letters")
        if key not in there and str(c["name"]).lower() not in there:
            people[key] = c
    for w in wants.get("places") or []:
        key = str(w.get("key", ""))
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", key):
            raise ValueError(f"place '{key}' must be lowercase words joined by _")
        known = how == "painted" and _in_bible(bible, "Places", key)  # painted when an episode first needs it
        if not known and not (show.places / f"{key}.jpg").exists() and not (show.places / f"{key}.json").exists():
            places[key] = w
    if len(people) > MOST["characters"] or len(places) > MOST["places"]:
        raise ValueError(f"at most {MOST['characters']} people and {MOST['places']} places at a time")
    if not people and not places:
        return {"characters": [], "places": []}
    got = design(llm, {k: f"{c['name']}. {c.get('who', '')}. {c.get('look', '')}" for k, c in people.items()},
                 {k: str(w.get("look", "")) for k, w in places.items()} if how != "painted" else {}, show.premise or bible[:900],
                 "; ".join(f"{k}: {c['look'] if c.get('look') else recipes.looks_like(c['recipe']) if c.get('recipe') else k}"[:120] for k, c in cast["characters"].items()), log)
    taken = {c.get("voice") for c in cast["characters"].values()}
    for key, c in people.items():
        recipe, name = got["characters"][key], str(c["name"]).strip()
        voice = voice_for(recipe, taken)
        taken.add(voice)
        r = recipes.figure(recipe)
        speaker = f"{r['age']} {({'feminine': 'woman', 'masculine': 'man'}).get(r['body'], 'person')}" if r["age"] != "child" else "child"
        entry = {"voice": voice, "style": f"[{speaker}, {str(c.get('who', '')).strip('. ')[:90]}; native speaker of the show's language, natural and expressive]",
                 "aliases": list(dict.fromkeys([name, name.split()[0]])), "look": str(c.get("look") or recipes.looks_like(recipe))}
        entry |= {"art": f"characters/{key}", "faces": show.faces, "height": 1400, "recipe": recipe} if how == "painted" else studio.cast_entry(recipe, how) | {"art": f"characters/{key}"}
        cast["characters"][key] = entry
        if not _in_bible(bible, "Cast", name.split()[0]):
            bible = _bible_line(bible, "Cast", f"- **{name}**: {str(c.get('who') or c.get('look') or '').strip()}")
        bible = re.sub(r"(?m)^(Only [^\n]*?)( have a drawing)", lambda m: f"{m[1]}, {name}{m[2]}", bible, count=1)
    for key, w in places.items():
        if not _in_bible(bible, "Places", key):
            bible = _bible_line(bible, "Places", f"- **{key}**: {str(w.get('look', '')).strip()}")
        if key in got["places"]:  # a painted place has no recipe: its one picture is re-coloured for another hour
            _write(show.places / f"{key}.json", got["places"][key])
    if got["things"]:
        _write(show.places / "things.json", {**got["things"], **things_of(show.dir)})
    if how != "painted":
        draw_places(show, places, painter, log)
        portraits(show, {k: cast["characters"][k] for k in people}, log)
    # last, so that a stopped run starts again from nothing and not from half a person
    _write(show.cast, cast)
    show.bible.write_text(bible, encoding="utf-8")
    log(f"build: {len(people)} new person(s), {len(places)} new place(s)")
    return {"characters": list(people), "places": list(places)}


def save_mix(show, mix) -> None:
    """Keeps a show's look recipe with it. Light and surface are left out where the pictures don't come from 3D."""
    mix = ingredients.tidy(mix)
    if drawn_as(show) != "model":
        mix = {k: v for k, v in mix.items() if k not in ("light", "surface")}
    if mix or (show.dir / "mix.json").exists():
        _write(show.dir / "mix.json", mix)


def mix_of(show_dir: Path) -> dict:
    return ingredients.tidy(_read(Path(show_dir) / "mix.json", {}))


def made_with(show_dir: Path, scene: dict) -> dict:
    """The light and the surface that Blender draws a scene with. A scene that plays at another hour keeps that hour's light."""
    mix = ingredients.built(mix_of(show_dir))
    if (scene.get("time") or _read(Path(show_dir) / "places" / f"{scene.get('place')}.json", {}).get("time") or "day") != "day":
        mix.pop("light", None)
    return mix


def variant(show_dir: Path, scene: dict) -> Path:
    """The picture of a scene's place at its hour and in its weather; for a place without a recipe, the one picture it has.
    Kept in a folder of its own: every picture directly in places/ is a place the writers may use."""
    places = Path(show_dir) / "places"
    recipe, plain = places / f"{scene['place']}.json", places / f"{scene['place']}.jpg"
    base = _read(recipe, None)
    own = {k: scene[k] for k in ("time", "air") if scene.get(k) and base and scene[k] != base.get(k, recipes.PLACE[k][0])}
    extra = [i for i in scene.get("things") or [] if not recipes.place_problems({"items": [i]}, things_of(show_dir))] if base else []
    mix = made_with(show_dir, scene) if base else {}
    if not own and not extra and not mix:
        return plain
    return places / "hours" / f"{scene['place']}--{studio.stamp(base, own, extra, *([mix] if mix else []))}.jpg"


def scene_recipe(show_dir: Path, scene: dict) -> dict:
    base = _read(Path(show_dir) / "places" / f"{scene['place']}.json", {})
    return base | {k: scene[k] for k in ("time", "air") if scene.get(k)} | {"items": (list(base.get("items") or []) + list(scene.get("things") or []))[:24]}


def draw_places(show, todo, painter=None, log=print, scenes: list[dict] = ()) -> None:
    """The pictures of places that have a recipe, and of `scenes` at another hour or in other weather."""
    how, jobs, made = drawn_as(show), {}, {}
    own = things_of(show.dir)
    for key in todo:
        recipe, out = _read(show.places / f"{key}.json", None), show.places / f"{key}.jpg"
        if recipe and not out.exists():
            if how == "flat" and painted(show, key, painter, log):
                (show.places / f"{key}.json").unlink()  # so that its evening is not drawn in another style
                continue
            jobs[out] = recipe
    for sc in scenes:
        out = variant(show.dir, sc)
        if not out.exists() and out.stem != sc["place"]:
            jobs[out], made[out] = scene_recipe(show.dir, sc), made_with(show.dir, sc)
    studio.draw([studio.place_job(r, out.with_suffix(".png"), "model" if how == "model" else "toon", own) | made.get(out, {}) for out, r in jobs.items()], log)
    for out in jobs:
        _jpeg(out.with_suffix(".png"), out)


def _jpeg(png: Path, out: Path) -> None:
    Image.open(png).convert("RGB").save(out, "JPEG", quality=92)
    png.unlink()


def painted(show, key: str, painter, log) -> bool:
    """A flat cartoon's rooms are painted when the free painting service is there; else the kit draws them in ink."""
    from autopilot.shows import paint
    from autopilot.sitcom.run import places_in_bible
    p = painter or paint.Painter()
    if painter is None and not (p.account and p.token):
        return False
    try:
        paint.paint_place(p, show.dir, key, places_in_bible(show.bible.read_text(encoding="utf-8")).get(key, key.replace("_", " ")), show.look, log=log)
        return True
    except paint.PaintError as e:
        log(f"build: {key} could not be painted ({e}), so it is drawn by code")
        return False


def ready(show, ep: dict, llm=None, log=print) -> None:
    """Before an episode of a show made from recipes: a recipe for everyone in the cast and every place in the script that has
    none yet, and the pictures of those places. A show of any other kind is left alone."""
    how = drawn_as(show)
    if not built(show):
        return
    from autopilot.sitcom.run import places_in_bible
    cast = json.loads(show.cast.read_text(encoding="utf-8"))
    bible = show.bible.read_text(encoding="utf-8")
    people = {k: c.get("look") or c.get("style", k) for k, c in cast["characters"].items() if not c.get("recipe")}
    where, told = {sc["place"] for sc in ep["scenes"]}, places_in_bible(bible)
    places = {k: told.get(k, k.replace("_", " ")) for k in sorted(where) if not (show.places / f"{k}.json").exists() and not (show.places / f"{k}.jpg").exists()}
    got = design(llm, people, places, show.premise or bible[:900], "", log)
    if got["things"]:
        _write(show.places / "things.json", {**got["things"], **things_of(show.dir)})
    for k, r in got["places"].items():
        _write(show.places / f"{k}.json", r)
    changed = False
    for k, c in cast["characters"].items():
        recipe = c.get("recipe") or got["characters"].get(k)
        if c.get("drawn") != how:
            cast["characters"][k] = {x: v for x, v in c.items() if x not in ("faces", "rig")} | studio.cast_entry(recipe, how) | {"art": f"characters/{k}"}
            changed = True
    if changed:
        _write(show.cast, cast)
    draw_places(show, sorted(where), None, log)


def cast_and_places(show, llm=None, log=print) -> bool:
    """For a new show: everyone in its cast and the places in its bible, with a picture of each for the dashboard. False when the
    show is not made from recipes, so that its caller paints it instead."""
    if not built(show):
        return False
    from autopilot.sitcom.run import places_in_bible
    ready(show, {"scenes": [{"place": p} for p in list(places_in_bible(show.bible.read_text(encoding="utf-8")))[:5]]}, llm, log)
    portraits(show, json.loads(show.cast.read_text(encoding="utf-8"))["characters"], log)
    return True


def portraits(show, people: dict, log=print) -> None:
    """One plain picture of everyone who was built, where the dashboard looks for it."""
    from autopilot.builders import figure2d
    figures = {k: figure2d.draw(c["recipe"]) if c["drawn"] == "flat" else studio.ModelFigure(show.dir, k, c["recipe"], c["drawn"]) for k, c in people.items() if c.get("drawn")}
    studio.draw([j for f in figures.values() if isinstance(f, studio.ModelFigure) for j in f.jobs([("neutral", "down", "down", 0, False)])], log)
    for k, f in figures.items():
        (show.characters / k).mkdir(parents=True, exist_ok=True)
        f("neutral").save(show.characters / k / "neutral.png")
