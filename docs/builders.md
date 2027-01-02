# What a story may need, and what builds it

The writers can ask for a new person or place while they plan. An AI writes a short recipe of plain words, and code draws it
(`src/autopilot/builders/`, `blender/kit/`). Every picture is drawn once and kept with the show. If no AI answers, the recipe is
guessed from the description, so an episode never waits for one.

"Built" means it works in a test episode made with stand-in voices and stand-in AI answers. "Partly" and "not yet" say what is missing.

| A story may need | What builds it | State |
|---|---|---|
| A new person: age, build, skin, hair, beard, glasses, headwear, clothes | `make.py`, one recipe of up to 20 words | Built: drawn cartoon, ink cartoon, 3D, or words for the painter |
| A voice for them | `make.voice_for`: one nobody in the show has, by sex and age | Built; no child voices exist in the list, so the youngest ones stand in |
| Feelings and mouths | Every face of every genre, four mouth shapes, a blink | Built; painted people still have one still picture per feeling |
| Other clothes, or younger and older | `wear` on a scene | Built for cartoon and 3D people; not for painted ones |
| Crowds and passers-by | `crowd` on a scene, eight made-up strangers per show | Built for cartoon and 3D shows |
| Animals and creatures | cat, dog, cow, bird, ghost as things in a place | Partly: they stand still and do not speak |
| A new place, indoors or outside | `make.py`, a recipe with floor, walls, window, horizon and things | Built |
| The same place at dawn, dusk, night or in a power cut | `time` on a scene; drawn again with its own light, or re-coloured for a painted place | Built |
| Weather and air: rain, snow, fog, dust, embers, smoke | `air.py` over any style; real light shafts in 3D places | Built |
| Furniture, vehicles, trees, shops, props | 61 ready-made things in `items.txt`; the AI can describe new ones in up to 90 simple parts | Built |
| Something breaks, falls, topples, rains down, or is covered | `moment.py`, real physics, as a shot of 2 to 3 seconds | Built for ink cartoon and 3D shows, at most two in an episode together with fire and water; left out of drawn and painted shows, where it would be a second style |
| People who walk in and out, go to someone, hold, hand over and hug | `sitcom/acts.py` (who, where, when), `sitcom/limbs.py` (2D), `blender/kit/figure.py` (3D) | Works. 13 things fit in a hand. Painted people only walk |
| People who sit, run, fight or dance | | Not yet |
| Fire, explosions and water that flow | `sitcom/fluid.py`, a small fluid solver, for every look | Works. It breaks out in the room, and the room burns, smokes or stands under water for the lines after it. People don't get wet or burnt, and nothing floats |
| Phone messages, banknotes, video calls, slides | `sitcom/stage.py` | Built before this |
| Letters, TV news, "Three years later" cards | `sitcom/cards.py`, words in the show's language | Works, at most three in an episode |
| Newspapers and maps | | Not yet |
| Memories and dreams | `look` on a scene | Built |
| Sounds: knock, glass, thud, thunder, horn, heartbeat, steps, bell, gasp and more | `sounds.py`, 15 short ones | Built, made by code |
| The sound of a place: rain, wind, city, night, crowd, sea, hum | `bed` on a scene | Built |
| Music under a scene | `sitcom/music.py`, `music` on a scene: warm, playful, sad, tense, mystery, hopeful | Works, made by code. It steps back while someone speaks |
| Camera: wide, glide, cut to a face, cut to a reaction | `animate.py` | Built before this |

`dress.py` reads the finished script once and chooses hours, weather, sounds, music, letters and headlines, crowds, clothes and physics shots. It only adds; it
never changes a word, and anything it gets wrong is left out.

Light, materials, colour, drawing styles, shots and camera effects that anyone can mix for a show are in `docs/look-recipes.md`.

How good a show can look, how long each level takes and its catches are in `src/autopilot/looks.json`.
