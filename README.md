# YouTube Autopilot

Give it a topic. It reads sources, writes a script, speaks it, picks and checks pictures and stock footage, draws charts and maps, adds captions, and saves a video package.
The package holds one long video, 3 to 5 vertical reels (a "Part N/M" series, each with a hook, one open question, a payoff and a cliffhanger to the next part; if the reels cannot be made, 2 or 3 Shorts cut from the long video instead), and the title, description and tags to paste into YouTube.

The current status, every decision and the next steps are in `HANDOVER.md`.
For explainer videos it never uploads anything: you watch the video and upload it yourself. It also makes drama and comedy series, run from a web dashboard; those can post to YouTube, but only after you approve each video. See "Shows and dashboard: what was added" next.

## Shows and dashboard: what was added

This part explains Prangon's work in plain words. The short version: the project started as an explainer-video maker. It can now also make **drama and comedy series with a fixed cast**, and a **private web dashboard** runs it all from a phone.

Status on 26 December 2026: the [dashboard (#7)](https://github.com/rrraiyan/youtube-autopilot/pull/7), the [shows engine (#8)](https://github.com/rrraiyan/youtube-autopilot/pull/8) and [its cloud job (#10)](https://github.com/rrraiyan/youtube-autopilot/pull/10) are all in `main`.

### How the pieces fit

1. You type an idea on the dashboard, which is a website.
2. A small program on the PC, the **watcher**, checks the dashboard every minute and picks the idea up.
3. The PC writes, checks, voices and draws the episode, then cuts 3 to 5 Shorts from it.
4. The episode and its Shorts appear on the dashboard. You approve or reject each one.
5. An approved video joins its show's publishing queue, or waits until someone adds it, as set for the show. The cloud uploads it as private with a go-live time, and YouTube makes it public then. Any approved video can also go out at once or at a chosen time.

If the PC is off, the dashboard still opens and says so. Work waits until the PC is back.

### What was added, oldest first

| When | Change | What it means |
| --- | --- | --- |
| Nov 2026 | 3D story episodes | Soft 3D characters made from a plain description, story objects, an automatic shot checker, and "fixer" agents that review and repair weak shots |
| Nov 2026 | Bangla sitcom | A writers' room (one AI writer, four AI judges), a cast and rooms, a voice for each character, Bangla text on screen, and an animator |
| 18 Dec | Logic editor and director | Before any voice is made, one AI finds and fixes story holes, and another decides how each line is played. Both use the Claude plan, with no extra key |
| 18 Dec | Better voices | Words and acting notes are sent separately, so notes are no longer read aloud |
| 18-19 Dec | Dashboard sign-in and look | Password sign-in, invite links for collaborators, one design on every page, dark mode |
| 19 Dec | Any show, any genre | Describe a comedy, horror, thriller, psychological or drama show. The engine writes its rules and cast and paints matching characters and places |
| 19 Dec | Next-episode ideas | Suggested from the story so far and the comments |
| 22 Dec | Projects | Each show has its own look, language, YouTube channel and posting times. The explainers are a project too |
| 22 Dec | Safer runs | Stopped runs are noticed. **Continue** carries on where a run stopped, and **Start over** begins again |
| 23 Dec | Shorts, calendar, results | 3 to 5 Shorts per episode, a posting calendar, views and watch time, and a count of the free allowance left today |

### Addresses

The dashboard's web address, password and invite links are **not written here**, because anyone can read this repository. Ask Prangon for them. Put the path below after the dashboard's address.

| Page | Path | What you do there |
| --- | --- | --- |
| Today | `/` | See what needs approval, what is stuck, running or posting today |
| New | `/new` | Start an episode or an explainer |
| Projects | `/projects` | Open a show: cast, places, episodes, ideas and settings |
| New show | `/projects/new` | A short chat that becomes a show. It tells you the time, the worth and the catches before anything starts |
| A series and its story | `/projects/<show>` | The story is the series: the stories already told, the one being made, and what comes after. Say yes to a story, rewrite any episode that is not made yet, or tell the writers what to change. When every episode of a story is approved, the writers suggest the next one of about 8 |
| Schedule | `/calendar` | Choose what goes on YouTube, in which order and when |
| Results | `/results` | See views and watch time |
| Library | `/library` | Everything made so far |
| Episodes | `/episodes` | Every show episode and its progress |
| Explainers | `/videos` | Explainer videos |
| Explainer topics | `/topics` | The explainer topic queue |
| Comments | `/comments` | Viewer comments and drafted replies |
| Team | `/team` | Make or switch off invite links (owner only) |
| Settings | `/settings` | Explainer settings |

To keep the menu short, some pages are tabs: viewer replies are in Results; episodes, explainers and explainer topics in Library; YouTube channels and Team in Settings.

Other places:

| What | Where |
| --- | --- |
| Code | [github.com/rrraiyan/youtube-autopilot](https://github.com/rrraiyan/youtube-autopilot) |
| Automatic jobs and test results | [Actions tab](https://github.com/rrraiyan/youtube-autopilot/actions) |
| Known problems | [Issues tab](https://github.com/rrraiyan/youtube-autopilot/issues) |
| Dashboard on your own computer | `http://localhost:8787` after `npm run dev` in `dashboard/` (Wrangler's usual address; it prints the real one) |

### Where things live

| Folder or file | What it holds |
| --- | --- |
| `dashboard/` | The website |
| `src/autopilot/sitcom/` | Making an episode: logic check, director, voices, animation, Shorts, and the watcher |
| `src/autopilot/shows/` | Creating shows: genres, cast, painted characters and places, ideas, and the plan of each story, with the question every episode leaves open and where it is answered, and the memory of what happened (`season.py`). A plan may ask for a few new people and places, built for the first episode that needs them |
| `src/autopilot/writers_room.py` | The AI writer and its judges |
| `src/autopilot/youtube.py` | Posting to YouTube and reading results |
| `src/autopilot/story3d.py` and `blender/` | 3D story episodes |
| `series/<show>/` | One folder per show: story rules, cast, places and episodes |
| `src/autopilot/languages.json`, `looks.json` | The languages and looks a show can have, read by the engine and the dashboard |
| `out/` | Finished videos and run logs. Only on the PC, not on GitHub |

### Run it on the PC

Run these in the project folder, in PowerShell.

1. Put `DASHBOARD_URL` and `DASHBOARD_ENGINE_TOKEN` in `.env`. The second must equal the dashboard's `ENGINE_TOKEN` secret.
2. Sign the Claude tool in once: `docs/claude-sign-in.md`.
3. Start the watcher: `.venv\Scripts\python.exe -m autopilot.sitcom.dashboard watch`. To start it whenever you sign in to Windows, run `scripts\install-autostart.ps1` once.
4. To post to YouTube, connect a channel once: `docs/youtube-setup.md`.

**Run the watcher on one PC only.** Two watchers on the same dashboard can start the same work twice.

To make one episode without the dashboard: `.venv\Scripts\python.exe -m autopilot.sitcom.run --episode series/bangla-comedy/episodes/ep01.json --out out/ep01`

Merging a dashboard change to `main` puts it on the live dashboard by itself, a few minutes later: `docs/dashboard-deploys.md`.

### Not finished yet

- No YouTube channel is connected. Uploads and results were tested against a stand-in, not the real YouTube.
- Mouths open and close with loudness. They do not match the words yet.
- Explainer videos cannot be played on the dashboard until the `S3_*` storage settings are set on the dashboard itself (GitHub has them since 23 December). They are still uploaded by hand.

More detail: `docs/2026-12-23-handover-for-raiyan.md`, and `docs/2026-12-23-engine-comparison.md` for how this compares with similar projects.

## Paid AIs and Fix scenes

Everything runs on free AIs unless someone picks a paid one on the dashboard's AIs page; the free one takes over if it fails,
and every call is logged with its cost. After an explainer is made, its page offers **Fix scenes**: look through the scenes,
swap the picture or clip of any of them (free: another one found, or your own file), or pay to turn it into a moving clip or
change it. Only those scenes change and the original video is kept for undo. See
[docs/improve-shots.md](docs/improve-shots.md), which also explains why shows keep their drawn animation for now.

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

To compare the niches, make one video in each and score them: see `docs/niche-test.md`. `uv run python -m autopilot.score out/<folder>` adds an AI second opinion (`scorecard.json`).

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
2. Every workflow runs on one person's own keys, so each person's free allowances and paid bills stay their own. A person's key is the secret named after the service's key with their name on the end, for example `GEMINI_API_KEY_RAIYAN` or `GROQ_API_KEY_PRANGON`. [docs/keys.md](docs/keys.md) lists every key.
   - **Own keys only:** `GEMINI_API_KEY` (required), `CLOUDFLARE_ACCOUNT_ID` with `CLOUDFLARE_AI_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN` and every paid AI key. These have no shared copy, so one person's allowance or bill is never spent on someone else's work.
   - **Own key, else the team's:** `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `PIXABAY_API_KEY`, `OPENVERSE_CLIENT_ID` with `OPENVERSE_CLIENT_SECRET`, `YOUTUBE_API_KEY`, `WIKIMEDIA_CONTACT`, and `MODAL_TOKEN_ID` with `MODAL_TOKEN_SECRET`. A run uses the person's own when it exists and the unnamed shared secret otherwise. A pair is taken together, never one of each. The logs of "Make video" and "Engine make video" list which of these are the person's own.
   - **Shared by the team:** the dashboard (`DASHBOARD_URL`, `ENGINE_TOKEN`), the file store (`S3_*`) and the YouTube channel's sign-in (`YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`, `YOUTUBE_CHANNELS`). These belong to the project, not to a person.
   - **Who a run belongs to:** the dashboard sends the name of whoever pressed the button. "Make video" and "Modal run" have a "Whose keys" box. Scheduled runs use the repository variable `DEFAULT_PERSON` (Settings, Secrets and variables, Actions, Variables), or `raiyan` when it is not set. Whoever signs in with the dashboard's password counts as `owner`, whose keys are named by the variable `OWNER_KEYS` (`PRANGON` when not set).
   - **Adding a person or a second account:** add their secrets under a new name, for example `GEMINI_API_KEY_RAIYAN2`, and give them a dashboard invite of that name. For shows, add them to the repository variable `SHOWS_PEOPLE` (see `shows-engine.yml`). No code changes.
   - **Missing keys:** a run stops at its first step and names the secret it could not find.
   There is no Pexels secret: Pexels no longer issues API keys, so Pexels is off and its empty variable in the log is normal. The "Modal run" pipeline keys live in the Modal secret `autopilot-keys` (see `cloud/README.md`). The engine workflows need more; see `docs/setup-guide.md`.
3. Open the Actions tab, choose "Make video", press "Run workflow", type the topic (and optional source URLs separated by spaces), pick the profile (default `history`), type whose keys to use (empty uses `DEFAULT_PERSON`) and run it. A run is allowed up to 5 hours (GitHub runners have 4 cores, so it is slower than a PC).
4. When it finishes, open the run and download the `video-package` artifact (a zip of the output, kept for 3 days).

## When a run fails

1. Open `issues.json` in the package (or read the lines the run printed). Each entry says which check failed and why.
2. If the script was rejected, no video is made, so no time is wasted. Running again writes a new script.
3. Running again is always safe: it overwrites the old package for that topic.
4. If you see a message about a missing variable, add that key (see above).
5. If the program crashes, it prints one line starting "Run failed:" and writes the same text to `issues.json`.

## The engine (dashboard and scheduled jobs)

Around the video maker sits an engine that runs on free cloud services. A small Cloudflare Worker in `dashboard/` is the phone-friendly dashboard: a queue of topics, videos waiting for your approval, and viewers' comments with drafted replies. Python jobs (`python -m autopilot.engine trends|comments|make|learn|auth`) run in GitHub Actions: they scan trends for topic ideas, read comments and draft replies, make a video each week, and turn what you say about finished videos into short rules that the next scripts are written and judged by (the Rule book page). These explainer jobs upload nothing to YouTube; approved show episodes and Shorts are posted by the PC (see "Shows and dashboard" above).

To put it online, follow `docs/setup-guide.md`.

Commands on your computer:

- Dashboard tests: `cd dashboard && npm test`
- Dashboard on your computer: `cd dashboard && npm run dev` (the assistant gives its automatic answers there: Cloudflare's AI needs the live site)
- Try the trend scanner: `uv run python -m autopilot.engine trends` (needs `DASHBOARD_URL`, `ENGINE_TOKEN` and `GEMINI_API_KEY` set)

## Licences

- Photos under CC BY-SA (a Wikimedia Commons licence) are used and credited in the description. Share-alike may oblige the video to carry the same licence. This is not legal advice. To turn it off, edit `allowed_licence` in `src/autopilot/images.py`.
- Hook examples: `YOUTUBE_API_KEY=... uv run python -m autopilot.hooks --profile history` saves the 40 most viewed recent titles (3 searches, 300 quota units) to `profiles/<name>/examples/top_titles.txt`; the writer sees them as tone and hook examples. The search terms are `[listen] queries` in `profile.toml`; picture length is `[pacing]` and the AI picture budgets are `[visuals] max_ai_images` (long video, default 30) and `max_ai_reel_images` (all reels, default 20).
- Each profile can set its voice in `profiles/<name>/profile.toml` under `[voice]` (`kokoro_voice` is a Kokoro voice name, `speed` is 1.0 for normal).

## Pictures and optional settings

- Photos come from Wikimedia Commons; the science niche tries NASA's image library first (credited as NASA; NASA asks that images not imply endorsement). A shot written `map: <country>` is drawn by code from Natural Earth data (public domain) and downloaded once into `cache/`.
- AI illustrations are optional: set `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` (free Cloudflare Workers AI). They are used only for general scenes the script describes in lower case, never for people or named places, at most 30 new pictures per video. Without both variables none are made.
- The assistant behind the comment boxes uses the same free Cloudflare allowance through the `AI` binding in `dashboard/wrangler.toml`, at most 50 answers in 24 hours. It reads the log and errors of the episode, show or explainer, and can do what that page's buttons do, never publishing, approving or deleting (`dashboard/src/assist.ts`).
- Background music, first match wins (`src/autopilot/music.py`): your own tracks in `music/<profile>/` (not stored in git); then the team's shared library in the project's Cloudflare R2 bucket, `library/music/<profile>/` (only when the five `S3_*` settings are there); then a CC0 or CC BY track from Openverse (Jamendo, ccMixter, Freesound), searched with the profile's `[music] mood`, with the artist credited in the description; else no music. One track per video (the same one when you make that video again), looped, faded and mixed under the voice.
- Example scripts: `profiles/<name>/examples/` first; when a profile has fewer than two, `library/examples/<profile>/` in the same R2 bucket fills in (text or Markdown files).
- Every category starts from `profiles/_shared.toml` (planning step, three reels, picture limits, pacing, photo style, caption look, music mood); a profile's own `profile.toml` overrides any key. The playbook's `## Pictures` section is given to the picture director and judge.
- Captions: `[captions] look` is `marker` (the channel look), `signature` or `classic`. The fonts (Archivo Black, Anton; SIL Open Font Licence) are in `assets/fonts/`, so cloud runs look the same as runs on a PC.
- `GEMINI_WRITER_MODELS` is the list of models that write and edit the script, best first (default `gemini-helium,gemini-4-hydrogen,gemini-3.8-flash,gemini-3.6-flash,gemini-3-flash-preview`). `GEMINI_CHEAP_MODELS` is the same for planning, checks and the picture judge (default `gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-flash-lite-latest`). When one is busy or used up, the next answers.
- `GEMINI_DECISION_MODEL` is the picture judge's spare, with its own free allowance (default `gemini-decision-2`; set it empty to switch it off).
- `WIKIMEDIA_CONTACT` (an email or web address) is added to the User-Agent of research and photo requests, as Wikimedia asks of automated programs.
- On GitHub the workflows pass only the keys listed above in "Run it on GitHub", so cloud runs make AI illustrations only when the two Cloudflare secrets are set. Cloudflare's free allowance (10,000 neurons a day, reset at 00:00 UTC) belongs to the account, and one render can use all of it. Cloud runs get music from the R2 library or the free-licence search (see above). Each cloud run saves its downloads for the next one.

## Known limits

- The check for a script too similar to an earlier video only looks at packages still in `out/`, which is empty on every GitHub run. A real history comes later with stored packages.

## Not in this plan

These are left out on purpose: thumbnail images, using your own voice, and uploading explainer videos.
