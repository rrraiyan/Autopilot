# Usage and reference

Setting up on a computer, making a video, and the settings behind it. For the cloud set-up see [setup-guide.md](setup-guide.md).

## Set up on your computer

1. Install [uv](https://docs.astral.sh/uv/) (a Python tool manager).
2. In this folder run `uv sync --extra voice`. This installs everything, including the speech voice.
3. Get a free Gemini key (the AI that writes the script). This one is required.
4. Optional but recommended: a free Pixabay key for stock video clips. Sign up at pixabay.com, then open pixabay.com/api/docs while logged in and the key is shown there.
   - Pexels no longer issues API keys, so this project does not use Pexels and there is no `PEXELS_API_KEY` to set. An empty Pexels key in a run's log is expected, not a missing step. (A key issued before Pexels stopped still works if you have one.)
   - With neither key, the video still works: sections use plain title cards instead of clips.
5. Recommended for a good video (all have free tiers):
   - `GROQ_API_KEY`: word timing for captions and picture cuts (otherwise a slower local model does it) and a backup writer.
   - `OPENROUTER_API_KEY`: backup writer and picture judge when Gemini's free limits run out.
   - `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN`: AI illustrations (see "Pictures and optional settings").
   - `OPENVERSE_CLIENT_ID` and `OPENVERSE_CLIENT_SECRET`: Openverse photo search without the anonymous limit.
6. Give the keys to the program as environment variables (settings your computer keeps for programs), for example `GEMINI_API_KEY`, `PIXABAY_API_KEY`. Each person uses their own keys.

   In PowerShell: `$env:GEMINI_API_KEY = "your-key"`.

### Keeping keys in a file

Create a file named `.env` in the project folder (git already ignores it) with lines like:

```
GEMINI_API_KEY=your-key
PIXABAY_API_KEY=your-key
```

Then run: `uv run --env-file .env python -m autopilot "<topic>"`

On Windows, run `$env:PYTHONUTF8="1"` in PowerShell first. After the first install use `uv run --no-sync ...`, so uv does not download torch again.

Never paste keys into chats and never commit them.

## Make a video

```
uv run --env-file .env python -m autopilot "Why Roman concrete outlasts modern concrete" --profile history
```

A full video takes about 45 to 60 minutes.

Optional: `--url https://example.com/page` (use that page as a source; repeat for more pages), `--out out` (where packages go), `--cache cache` (where downloads are kept).

To follow a niche's rules instead of the default `playbook.md`: `--profile geography` (or `history`, `science`). Each profile (a channel or a brand) is a folder in `profiles/` holding `profile.toml`, `playbook.md`, and optionally `lessons.md` and `examples/`; copy `profiles/_template/` to add one. Teach a profile with `uv run python -m autopilot.teach --profile geography "lesson text"`; the writer sees the lesson from the next video.

To compare the niches, make one video in each and score them: see [niche-test.md](niche-test.md). `uv run python -m autopilot.score out/<folder>` adds an AI second opinion (`scorecard.json`).

To make a package's video again from its saved script, with no research and no AI calls (for example after improving the visuals): `uv run python -m autopilot --from-package out/<folder> "<new name>"`.

When it finishes it prints the package folder, how many AI calls it used, how many minutes it took, any problems, and a "Degraded:" list of every fallback it had to take. It exits with code 1 if there are problems, 0 if not.

It stops on purpose rather than make a weak video when no model can check the pictures, the picture-relevance model (CLIP) cannot load, or the voice would fall back to Kokoro (set `AUTOPILOT_ALLOW_KOKORO=1` to allow that).

## What is in a package

The folder is `out/<topic-as-words-and-hyphens>/`.

| File | What it is |
| --- | --- |
| `video.mp4` | The long video |
| `short_<n>.mp4` | A vertical Short of 30 to 60 seconds: whole sentences starting at section n (it may run into the next sections), a hook card first and a "Full story on the channel" card last |
| `reel_<n>.mp4` | A standalone vertical reel (part n of N) of about 40 to 60 seconds, written as its own mini-story from the checked script and voiced in one TTS call together with the other reels. `metadata.json` lists each reel's hook, two hook variants (for manual A/B tests) and cliffhanger |
| `metadata.json` | Title, description (with source and footage credits), tags, thumbnail text, a note that the video uses AI voice, `outputs` (every video file made and its role), and the models used, picture-judge counts, voice pace and anything degraded |
| `credits.txt` | Every footage credit with its link, for a pinned comment when the description runs out of room |
| `run_log.txt` | Everything the run printed, with times; `==` lines mark each stage. Read this first when a run is slow or wrong |
| `model_calls.json` | Every AI call: role, provider, model, seconds and outcome |
| `pictures.json` | Each shot: what was said, what was searched, where the picture came from, the judge's 1 to 5 score and what replaced it |
| `shots.json` | Each shot's times, picture, camera move and crop |
| `script.json` | The full script and the quotes backing each claim |
| `issues.json` | Problems found by the checks. An empty list `[]` means none |
| `sources/` | The text of every source used |

## Run it on GitHub

1. In your GitHub repository open Settings, then Secrets and variables, then Actions.
2. Every workflow runs on one person's own keys, so each person's free allowances and paid bills stay their own. A person's key is the secret named after the service's key with their name on the end, for example `GEMINI_API_KEY_ALEX` or `GROQ_API_KEY_SAM`. [keys.md](keys.md) lists every key.
   - **Own keys only:** `GEMINI_API_KEY` (required), `CLOUDFLARE_ACCOUNT_ID` with `CLOUDFLARE_AI_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN` and every paid AI key. These have no shared copy, so one person's allowance or bill is never spent on someone else's work.
   - **Own key, else the team's:** `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `PIXABAY_API_KEY`, `OPENVERSE_CLIENT_ID` with `OPENVERSE_CLIENT_SECRET`, `YOUTUBE_API_KEY`, `WIKIMEDIA_CONTACT`, and `MODAL_TOKEN_ID` with `MODAL_TOKEN_SECRET`. A run uses the person's own when it exists and the unnamed shared secret otherwise. A pair is taken together, never one of each. The logs of "Make video" and "Engine make video" list which of these are the person's own.
   - **Shared by the team:** the dashboard (`DASHBOARD_URL`, `ENGINE_TOKEN`), the file store (`S3_*`) and the YouTube channel's sign-in (`YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`, `YOUTUBE_CHANNELS`). These belong to the project, not to a person.
   - **Who a run belongs to:** the dashboard sends the name of whoever pressed the button. "Make video" and "Modal run" have a "Whose keys" box. Scheduled runs use the repository variable `DEFAULT_PERSON` (Settings, Secrets and variables, Actions, Variables), or `raiyan` when it is not set. Whoever signs in with the dashboard's password counts as `owner`, whose keys are named by the variable `OWNER_KEYS` (`PRANGON` when not set).
   - **Adding a person or a second account:** add their secrets under a new name, for example `GEMINI_API_KEY_ALEX2`, and give them a dashboard invite of that name. For shows, add them to the repository variable `SHOWS_PEOPLE` (see `shows-engine.yml`). No code changes.
   - **Missing keys:** a run stops at its first step and names the secret it could not find.
   There is no Pexels secret: Pexels no longer issues API keys, so Pexels is off and its empty variable in the log is normal. The "Modal run" pipeline keys live in the Modal secret `autopilot-keys` (see `cloud/README.md`). The engine workflows need more; see [setup-guide.md](setup-guide.md).
3. Open the Actions tab, choose "Make video", press "Run workflow", type the topic (and optional source URLs separated by spaces), pick the profile (default `history`), type whose keys to use (empty uses `DEFAULT_PERSON`) and run it. A run is allowed up to 5 hours (GitHub runners have 4 cores, so it is slower than a PC).
4. When it finishes, open the run and download the `video-package` artifact (a zip of the output, kept for 3 days).

## When a run fails

1. Open `issues.json` in the package (or read the lines the run printed). Each entry says which check failed and why.
2. If the script was rejected, no video is made, so no time is wasted. Running again writes a new script.
3. Running again is always safe: it overwrites the old package for that topic.
4. If you see a message about a missing variable, add that key (see above).
5. If the program crashes, it prints one line starting "Run failed:" and writes the same text to `issues.json`.

## Pictures and optional settings

- Photos come from Wikimedia Commons; the science niche tries NASA's image library first (credited as NASA; NASA asks that images not imply endorsement). A shot written `map: <country>` is drawn by code from Natural Earth data (public domain) and downloaded once into `cache/`.
- AI illustrations are optional: set `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` (free Cloudflare Workers AI). They are used only for general scenes the script describes in lower case, never for people or named places, at most 30 new pictures per video. Without both variables none are made.
- Background music, first match wins (`src/autopilot/music.py`): your own tracks in `music/<profile>/` (not stored in git); then the team's shared library in the project's Cloudflare R2 bucket, `library/music/<profile>/` (only when the five `S3_*` settings are there); then a CC0 or CC BY track from Openverse (Jamendo, ccMixter, Freesound), searched with the profile's `[music] mood`, with the artist credited in the description; else no music. One track per video (the same one when you make that video again), looped, faded and mixed under the voice.
- Example scripts: `profiles/<name>/examples/` first; when a profile has fewer than two, `library/examples/<profile>/` in the same R2 bucket fills in (text or Markdown files).
- Every category starts from `profiles/_shared.toml` (planning step, three reels, picture limits, pacing, photo style, caption look, music mood); a profile's own `profile.toml` overrides any key. The playbook's `## Pictures` section is given to the picture director and judge.
- Captions: `[captions] look` is `marker` (the channel look), `signature` or `classic`. The fonts (Archivo Black, Anton; SIL Open Font Licence) are in `assets/fonts/`, so cloud runs look the same as runs on a PC.
- `GEMINI_WRITER_MODELS` is the list of models that write and edit the script, best first (default `gemini-helium,gemini-4-hydrogen,gemini-3.8-flash,gemini-3.6-flash,gemini-3-flash-preview`). `GEMINI_CHEAP_MODELS` is the same for planning, checks and the picture judge (default `gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-flash-lite-latest`). When one is busy or used up, the next answers.
- `GEMINI_DECISION_MODEL` is the picture judge's spare, with its own free allowance (default `gemini-decision-2`; set it empty to switch it off).
- `WIKIMEDIA_CONTACT` (an email or web address) is added to the User-Agent of research and photo requests, as Wikimedia asks of automated programs.
- On GitHub the workflows pass only the keys listed above in "Run it on GitHub", so cloud runs make AI illustrations only when the two Cloudflare secrets are set. Cloudflare's free allowance (10,000 neurons a day, reset at 00:00 UTC) belongs to the account, and one render can use all of it. Cloud runs get music from the R2 library or the free-licence search (see above). Each cloud run saves its downloads for the next one.

## Licences

- Photos under CC BY-SA (a Wikimedia Commons licence) are used and credited in the description. Share-alike may oblige the video to carry the same licence. This is not legal advice. To turn it off, edit `allowed_licence` in `src/autopilot/images.py`.
- Hook examples: `YOUTUBE_API_KEY=... uv run python -m autopilot.hooks --profile history` saves the 40 most viewed recent titles (3 searches, 300 quota units) to `profiles/<name>/examples/top_titles.txt`; the writer sees them as tone and hook examples. The search terms are `[listen] queries` in `profile.toml`; picture length is `[pacing]` and the AI picture budgets are `[visuals] max_ai_images` (long video, default 30) and `max_ai_reel_images` (all reels, default 20).
- Each profile can set its voice in `profiles/<name>/profile.toml` under `[voice]` (`kokoro_voice` is a Kokoro voice name, `speed` is 1.0 for normal).

## Shows on a PC

Shows normally run in the cloud. The same work can run on a Windows PC instead; use one or the other against a dashboard, not both.

1. Put `DASHBOARD_URL` and `DASHBOARD_ENGINE_TOKEN` in `.env`. The second must equal the dashboard's `ENGINE_TOKEN` secret.
2. Sign the Claude tool in once: [claude-sign-in.md](claude-sign-in.md).
3. Start the watcher: `.venv\Scripts\python.exe -m autopilot.sitcom.dashboard watch`. To start it whenever you sign in to Windows, run `scripts\install-autostart.ps1` once.
4. To post to YouTube, connect a channel once: [youtube-setup.md](youtube-setup.md).

To make one episode without the dashboard: `.venv\Scripts\python.exe -m autopilot.sitcom.run --episode series/bangla-comedy/episodes/ep01.json --out out/ep01`
