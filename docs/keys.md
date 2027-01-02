# Keys

Every key is a GitHub secret (Settings, Secrets and variables, Actions). Each person adds their own with their name on
the end, for example `GROQ_API_KEY_RAIYAN`. The name matches the person's dashboard name in capitals, with anything
other than letters and digits turned into `_`. A new person needs only new secrets and a dashboard invite; for shows,
also an entry in the `SHOWS_PEOPLE` variable.

| Key | Whose | Needed for | If missing |
| --- | --- | --- | --- |
| `GEMINI_API_KEY_<NAME>` | own only | writing, judging, voice (every run) | the run stops and names it |
| `CLOUDFLARE_ACCOUNT_ID_<NAME>` + `CLOUDFLARE_AI_TOKEN_<NAME>` | own only | free AI pictures | pictures come from free libraries only |
| `CLAUDE_CODE_OAUTH_TOKEN_<NAME>` | own only | steps set to "Claude (your plan)", shows | those steps use the free AIs |
| `GROQ_API_KEY_<NAME>` | own, else team's `GROQ_API_KEY` | word timing, backup writer | a slower local model times the words |
| `OPENROUTER_API_KEY_<NAME>` | own, else team's | backup writer and judge | fewer backups when Gemini's limit runs out |
| `PIXABAY_API_KEY_<NAME>` | own, else team's | stock clips | other free libraries |
| `OPENVERSE_CLIENT_ID_<NAME>` + `OPENVERSE_CLIENT_SECRET_<NAME>` | own pair, else team's pair | free-licence pictures and music | Openverse's anonymous limit |
| `YOUTUBE_API_KEY_<NAME>` | own, else team's | trend scan, title examples, comments | those steps are skipped |
| `WIKIMEDIA_CONTACT_<NAME>` | own, else team's | the contact Wikimedia asks automated tools to give | requests go out without a contact |
| `MODAL_TOKEN_ID_<NAME>` + `MODAL_TOKEN_SECRET_<NAME>` | own pair, else team's pair | the "Modal run" workflow | that workflow can't start |
| `ANTHROPIC_API_KEY_<NAME>`, `OPENAI_API_KEY_<NAME>`, `DEEPSEEK_API_KEY_<NAME>`, `MISTRAL_API_KEY_<NAME>`, `ELEVENLABS_API_KEY_<NAME>`, `HIGGSFIELD_API_KEY_<NAME>`, `FAL_KEY_<NAME>`, `CUSTOM_AI_BASE_URL_<NAME>` + `CUSTOM_AI_API_KEY_<NAME>` | own only | a paid AI picked on the AIs page, Improve shots | that AI shows as needing a key; the free AI is used |
| `DASHBOARD_URL`, `ENGINE_TOKEN` | team | the dashboard | engine runs can't report |
| `S3_ENDPOINT`, `S3_BUCKET`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | team | the file store | videos can't be saved |
| `DASHBOARD_DEPLOY_TOKEN` | Prangon's, used for the team | putting merged dashboard changes live | the "Deploy dashboard" run is red and nothing changes |
| `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`, `YOUTUBE_CHANNELS` | team | posting to the channel | nothing is posted |

Variables (the Variables tab): `DEFAULT_PERSON` (whose keys scheduled runs use, default `raiyan`), `OWNER_KEYS`
(whose keys the dashboard password's owner uses, default `PRANGON`), `SHOWS_PEOPLE` (who the shows engine runs for).

Paid keys are never shared, because a shared paid key would bill one person for another's work. The "own, else team's"
keys are free services, so a shared copy only shares a daily limit; each person adding their own removes that.
The logs of "Make video" and "Engine make video" list which of these keys are the person's own, by name only, never a value. A pair is used only when both halves are the person's own; otherwise the team's pair is used.
