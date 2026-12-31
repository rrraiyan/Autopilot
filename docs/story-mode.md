# Story mode

Short animated episodes with recurring characters. The included series is "Lighthouse Tales": two keepers, Elias and Tom, as carved and painted wooden figurines. An episode runs about 60 to 75 seconds, with a hook, a twist and a two-choice ending ("A or B? Comment below") that the next part follows.

The code is in `src/autopilot/story.py` (writer, series bible, shots, voice, captions, render) and `src/autopilot/story_images.py` (picture client and checks). The series lives in `profiles/lighthouse-tales/`.

## Set up

1. Install `uv`, then run `uv sync --extra voice`.
2. Copy `.env.example` to `.env` and fill in at least `GEMINI_API_KEY`, `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN`. `GROQ_API_KEY` is optional.
3. Check: `uv run pytest -q tests/test_story.py` should pass.

## Make an episode

1. **Character pictures (once per series):** `uv run --env-file .env python -m autopilot.story --refs-only`
   They are saved in `profiles/lighthouse-tales/refs/`. Check them against the descriptions in `series.toml`; delete one and run again to redraw it. Every later episode reuses them, so commit the pair you keep.
2. **Episode:** `uv run --env-file .env python -m autopilot.story --premise "the lighthouse lamp lights itself at dusk though both keepers are downstairs"`
   The package lands in `out/story/ep1-.../`: `episode.mp4`, `contact.jpg` (one frame per shot), `script.json` and `metadata.json`.
3. **Check** `contact.jpg` and the `checks` in `metadata.json`: the right number of figures, the right outfits, a sensible size, and no stray figures.
4. **Log it in the series bible:** `uv run python -m autopilot.story --log out/story/<episode folder>/script.json`, or add `--update-bible` to step 2.
5. **Next part:** `--continue-with A` or `--continue-with B`.

To run it on Modal: `PYTHONUTF8=1 uv run --with modal modal run --detach cloud/modal_app.py --profile lighthouse-tales --story --topic "<premise>"` (see [cloud/README.md](../cloud/README.md)).

For the version with 3D characters, see `src/autopilot/story3d.py` and `blender/`.

## Limits

- One episode needs about 20 to 35 pictures. A run stops at 35 picture calls (`--max-images` changes it), and Cloudflare's free allowance covers about one episode a day.
- Pictures are cached in `cache/story/`, so running the same shot again costs nothing.
- Layered character motion can show a faint double edge around a head. A plain slow zoom avoids it.
