# Look recipes

A show has a look (drawn, ink, 3D, painted: `looks.json`). A **look recipe** is mixed on top of it from 65 ingredients in seven groups:
light, surface, colour, drawing style, shots and angles, camera effects, and what floats in the air. The list, its plain names, its costs
and 17 ready mixes are in `src/autopilot/ingredients.json`. That file is the only place to add a name; the dashboard page reads it too.

A recipe is a small piece of JSON, kept as `mix.json` in the show's folder:

```json
{"light": "golden", "colour": "teal_orange", "shots": ["close_ups", "push_in"], "camera": ["blur", "grain", "glow", "bars"]}
```

`shots` and `camera` take as many as you like, every other group takes one. Anything unknown is left out (`ingredients.tidy`).

## What works on which look

- **Light and surface** need the 3D look, because the room and the people are drawn again. A scene at night or dusk keeps its own light.
- **Everything else** is painted over finished pictures, so it works on every look.

## Shots: what the engine does well, and what it can't

People and places are each drawn from one place, at eye height, and then put together. So:

| Shot | State |
|---|---|
| Close-up on whoever speaks, cut to a reaction, wide shot, quick cuts | Works well |
| Slow push in, pull back, sideways drift, handheld sway | Works well |
| Tilted frame | Works well |
| From below, from above | A hint of it: the picture leans, but no new side of a person or a room is seen |
| Over the shoulder, from behind, straight down, round a person | Can't be done: nobody has drawn that side |

## Use it in another project

| Copy | What it gives | What it needs |
|---|---|---|
| `src/autopilot/ingredients.json`, `src/autopilot/builders/ingredients.py` | The list, the ready mixes, and a check of any recipe | Python only. Keep the JSON one folder above the module, or change the path at the top |
| `src/autopilot/builders/mix.py` | Colour, drawing styles, lens and film effects, tilt and angles | numpy, opencv, pillow. It imports nothing else from this repository |
| `src/autopilot/builders/air.py` | Rain, snow, leaves, sparkles and the rest | numpy, pillow |
| `blender/kit/` with `ingredients.py` | Light and surfaces for 3D rooms and people | The `bpy` package, Python 3.13 |

Over any picture or video frame:

```python
recipe = ingredients.tidy({"colour": "teal_orange", "style": "comic", "shots": ["tilted"], "camera": ["grain", "bars"]})
picture = mix.painted(picture, recipe.get("style", ""))          # once per still picture, never per frame: it would flicker
for n, frame in enumerate(frames):
    frame = mix.leaning(frame, recipe.get("shots", ()))          # tilt and angles
    frame = mix.film(frame, recipe, n)                           # colour, lens, film
```

Cuts, close-ups and camera moves live in `sitcom/animate.py` (`shots`, `moved`, `cuts_next`), tied to who is speaking. Another project needs
its own version of those three.

## Limits

Surfaces are made by code (bumps, streaks and wear), not from photographs of real materials. The rest is under `cannot` in the JSON, and the
dashboard page shows it.
