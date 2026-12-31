# Autopilot

An automated video studio. Give it a topic and it researches, writes, voices, illustrates, edits and checks a finished YouTube video. It also produces drama and comedy series with a recurring cast. Everything is run from a private web dashboard, and nothing is published without a person's approval.

## What it makes

- **Explainers:** one long video and 3 to 5 vertical reels from a single topic, with cited sources, captions, maps, charts, and the title, description and tags.
- **Shows:** scripted series in any genre. Each show has its own story bible, cast, voices, places and visual style, and each episode comes with its own Shorts.
- **3D story episodes:** characters built from a plain description and animated in Blender.

## How it works

```mermaid
flowchart LR
    You([You]) --> D[Dashboard<br/>Cloudflare Workers + D1]
    D -->|topics, choices, approvals| E[Engine<br/>Python on GitHub Actions]
    E --> R[Research<br/>and script] --> V[Voice<br/>and timing] --> P[Pictures<br/>and motion] --> Q[Render<br/>and checks]
    Q -->|video| S[(S3-compatible storage)]
    S --> D
    E -->|live progress, AI log, cost| D
    D -->|approved show episodes| Y([YouTube])
```

An explainer goes through these steps:

1. **Research:** a model plans the questions the video must answer, and sources are fetched and cut to the relevant passages.
2. **Script:** a writer model drafts the script with a quoted source for every claim, then edits its own weakest sections.
3. **Checks:** quotes are matched word for word, and separate reviews cover facts and policy. A rejected script is never rendered.
4. **Voice:** the narration is compared with the script word by word, and a missing sentence is voiced again.
5. **Pictures:** each shot is matched to free-licence archives, stock clips, generated images or maps drawn by code. An image model filters the candidates and a vision model scores the choice.
6. **Render and quality checks:** FFmpeg assembles the video, then loudness, black frames, repeats and shot lengths are measured.

Shows add a writers' room (one AI writer and a panel of AI judges), a story-logic editor, a director who decides how each line is played, and an animator.

## Highlights

- **Provider-independent AI.** Every step can use a different model (Gemini, Claude, OpenAI, OpenRouter, Groq and others), chosen on the dashboard. When one fails or runs out of allowance, the next takes over.
- **Built around free tiers.** The default set-up uses free allowances only. Paid models are optional, and what each run spent is logged.
- **Human in the loop.** Scripts can be read and edited before voicing, single scenes can be replaced without remaking the video, and the original is kept for undo.
- **Traceable.** Every AI call is logged with its model, duration, outcome and cost, and every picture with its source, licence and score.
- **Resumable.** Long runs are saved as they go and continue from the last finished step.
- **Per-person keys.** Each team member's work runs on their own API keys and allowances.

## Tech stack

| Area | Built with |
| --- | --- |
| Engine | Python 3.12, FFmpeg, OpenCLIP, faster-whisper, OpenCV, Pillow |
| Dashboard | TypeScript, Cloudflare Workers, D1 (SQLite) |
| 3D | Blender (Python API) |
| Cloud | GitHub Actions, Modal, S3-compatible storage |
| Tests | pytest, Vitest and type checks, run by GitHub Actions on every push |

## Repository layout

| Path | Contents |
| --- | --- |
| `src/autopilot/` | The video pipeline: research, script, voice, pictures, rendering, checks |
| `src/autopilot/engine/` | Scheduled jobs: trends, comments, making videos, learning from decisions |
| `src/autopilot/shows/`, `src/autopilot/sitcom/` | Creating shows, and making their episodes and Shorts |
| `dashboard/` | The web dashboard, its database migrations and tests |
| `blender/` | The 3D character, set and camera system |
| `cloud/` | Rendering on Modal |
| `profiles/` | One folder per channel: voice, style, pacing and picture rules |
| `series/` | One folder per show: story bible, cast and episodes |
| `tests/` | Engine tests |

## Quick start

You need [uv](https://docs.astral.sh/uv/) and a free Gemini API key.

```bash
uv sync --extra voice
cp .env.example .env        # then add GEMINI_API_KEY
uv run --env-file .env python -m autopilot "Why Roman concrete outlasts modern concrete" --profile history
```

The finished package lands in `out/`. A full video takes about 45 to 60 minutes on a PC.

To run the tests:

```bash
uv run pytest -q
cd dashboard && npm ci && npm test
```

## Documentation

- [Usage and reference](docs/usage.md): options, package contents, running on GitHub, settings
- [Cloud set-up](docs/setup-guide.md): dashboard, storage and scheduled jobs
- [API keys](docs/keys.md)
- [Scene editing and paid AIs](docs/improve-shots.md)
- [Story mode](docs/story-mode.md)
- [Connecting a YouTube channel](docs/youtube-setup.md)

## Current limits

- Explainers are uploaded by hand. Only approved show episodes and Shorts can be posted automatically, once a channel is connected.
- Characters' mouths follow the loudness of the voice, not the exact words.
- On GitHub, the check for scripts too similar to earlier videos has no history to compare with.

## Authors

[Raiyan Razi Rahman](https://github.com/rrraiyan) and [Prangon Sarwar](https://github.com/prans-code)
