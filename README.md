# Awakening Studio

Local, review-first production tools for Awakening (`@Awakening-f1x`). Generation uses one Gemini API key, edge-tts, Pollinations.ai, and local FFmpeg. YouTube upload is opt-in and defaults to **unlisted**.

## Local setup

1. Install Python 3.10+ and FFmpeg (including `ffprobe`) and make both available on `PATH`.
2. Install dependencies with `python -m pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`. This project reads one key only; voice and expected YouTube channel ID are optional.
4. Generate the origin anchor with `python run.py --episode 1a --force`, then its continuation with `python run.py --episode 1b --force`. Standard episodes use `python run.py --episode 2`. A queued topic is selected automatically; `--topic "Your approved topic"` overrides it.
5. Review `logs/<slug>/final.json`, `book_chapters/`, and `output/<slug>.mp4`. The relay checkpoints completed roles locally and resumes failed work on its next run; `--batch N` can complete multiple queued topics.
6. Compile the book with `python compile_book.py`. The compiler expands chapter drafts using the same Gemini key, creates `build/style_spec.json`, and produces `build/Awakening_Volume_1.pdf` with a contents page. Volume length grows with developed chapter material over the planned 3–6 week schedule.

## Optional YouTube upload

Create a YouTube Data API OAuth 2.0 **Desktop app** credential file named `client_secret.json` in the repository root, then use `python run.py --episode 2 --upload`. Set `YOUTUBE_CLIENT_SECRET_FILE` to use a credential file stored elsewhere. The browser OAuth flow stores `token.json` locally. Upload privacy is unlisted. Set `YOUTUBE_EXPECTED_CHANNEL_ID` in `.env` to enforce an expected channel ID.

## Cloudflare YouTube monitor

The Cloudflare Worker serves the dashboard, checks channel metrics daily at 23:00 Africa/Lagos time, sends one email when a post's first-seven-day views reach 1.5x the median of at least three previously scored posts, and emails a report on the last calendar day of each month. It reports subscribers, public uploads in the last 90 days, estimated watch hours in the last 365 days, recent views, and estimated revenue when YouTube exposes revenue data. The metrics are progress indicators; YouTube Studio's Earn tab is authoritative for eligibility.

The monitor uses the YouTube Data API, YouTube Analytics API, and Gmail API. In Google Cloud, enable those APIs and make an OAuth Desktop app credential file named `client_secret.json`. Then create Worker secrets and a private dashboard token locally:

```powershell
python pipeline/authorize_worker.py --report-email you@example.com
cf deploy --secrets-file .worker-secrets.json
```

The OAuth approval requests `youtube.readonly`, `youtube.upload`, `yt-analytics.readonly`, `yt-analytics-monetary.readonly`, and `gmail.send`. Keep `.worker-secrets.json` private; it is ignored by Git. The script prints a dashboard token once. Enter that token in the dashboard to view channel metrics. The email is sent from the Google account authorized in the browser; `--report-email` is the destination.

The Worker evaluates the channel's long-form watch-hour route toward early YPP access (500 subscribers, 3 public uploads, 3,000 watch hours) and watch-page ad revenue (1,000 subscribers, 4,000 watch hours). Country and policy requirements, valid public watch hours, Shorts alternatives, and final YouTube approval are not fully represented by these API metrics. Revenue uses YouTube's estimated USD metric and can change after month-end.

The Worker deploys to a `workers.dev` URL. The original Pages hostname cannot be transferred to a Worker; keep it as a redirect or use the new Worker URL. The local video renderer remains separate because it needs FFmpeg and edge-tts.

## Local agent status office

The dashboard includes the **Boss Office**, a live control room for fifteen named pipeline roles covering topic proposals, video production, YouTube uploads, and book compilation. Roles report `running`, `passed`, or `failed` to the existing Worker KV namespace. The dashboard refreshes every 30 seconds and uses the same private `DASHBOARD_TOKEN` as the channel metrics panel. Recent failures show whether a later run by the same role on the same topic passed. Each role card has a start button; the full-team button runs video production and then the book compiler. A role start launches its pipeline group immediately on GitHub Actions and resumes from saved checkpoints. Earlier dependent roles may run first when their artifacts are missing.

Connecting with the dashboard token opens a separate Agent Reports page. It groups the latest status and recent run history under each agent and refreshes every 30 seconds. The token stays in the browser's session storage and is sent only to the same Worker's authenticated dashboard endpoint. **James Office** uses its own access token and shows role health, failure reports, and recent GitHub Actions/deployment runs.

To enable hosted **Start now** buttons, create a GitHub fine-grained personal access token restricted to `Turnjoy/youtubeautomation`, with **Actions: Read and write** permission. Add it to the Cloudflare Worker as the secret `GITHUB_ACTIONS_TOKEN`; never paste it into chat or commit it. In a regular terminal signed in to the project's Cloudflare account, run `cf workers secrets update GITHUB_ACTIONS_TOKEN --worker awakening-youtube-monitor` and enter the token when prompted. Then deploy the Worker with `npm run deploy`. Without this secret the dashboard disables hosted start buttons; status, topic, pause, resume, retry, and failure controls remain available.

James is an isolated supervisor project under `agents/james/`. Its workflow runs in the GitHub Environment named `james` and receives only `JAMES_*` secrets. It uses an OpenAI-compatible chat-completions API: set `JAMES_LLM_API_KEY`; `JAMES_LLM_BASE_URL` defaults to `https://api.groq.com/openai/v1` and `JAMES_LLM_MODEL` defaults to `llama-3.3-70b-versatile`. Set the base URL and model as Environment secrets to use another compatible provider. This provider key is separate from the Awakening pipeline's model credentials and quota.

Set `JAMES_GITHUB_TOKEN` in the `james` Environment to a fine-grained token restricted to this repository with **Actions: Read and write**, **Contents: Read and write**, and **Pull requests: Read and write**. James inspects completed relay and Worker deployment runs, retries failed jobs at most three times, and stops without code changes for configuration or quota failures. After retries it may propose a patch, validate it in an unprivileged, network-isolated copy, push a branch, and open a PR for review; it never pushes to `main`.

For the independent James Office page, set Cloudflare Worker secrets `JAMES_DASHBOARD_TOKEN` (a separate access token) and `JAMES_OFFICE_GITHUB_TOKEN` (a separate, read-only Actions token). Update them with `cf workers secrets update` and deploy the Worker. Keep all token values out of chat and source control. The `Awakening Worker Deploy` workflow also needs the existing repository secrets `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` for future automatic deployments.

To let GitHub Actions deploy the Worker, create a Cloudflare API token scoped to the correct account with **Workers Scripts: Edit**, then add it and the account ID as GitHub repository secrets named `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`. The `Awakening Worker Deploy` workflow builds, dry-runs, and deploys Worker changes on `main`; without those secrets, it reports that production deployment is not configured. Existing Worker secrets remain managed in Cloudflare and are not copied into the repository.

Set these values in `.env` for local reporting:

```dotenv
WORKER_URL=https://awakening-youtube-monitor.turnjoyawakening.workers.dev
REPORT_API_SECRET=<same private value as REPORT_API_SECRET in .worker-secrets.json>
```

The report secret is installed on the Worker by deploying `.worker-secrets.json`; keep both `.env` and `.worker-secrets.json` out of Git. Reporting runs in a small background thread, has a short network timeout, and silently skips reports when offline or unconfigured so local generation can continue. `POST /api/report` uses the report secret. `GET /api/dashboard-status` uses the dashboard token and returns the current topic, roster, recent failures, and the last 50 runs.

## Topic handoff

`--propose-topics` asks the configured Gemini model for evergreen candidates and writes `proposed_topics.txt`. New candidates are appended to `topics.txt` unless `manual_override_queued` is set to `true` in `history.json`. After each completed video, the pipeline proposes the next topic automatically.

Episode 1A uses the locked title “Humanity Once Lived Free.” Keep episode 1A and 1B book files in `book_chapters/00_origin/`; later episodes belong in `book_chapters/01_episodes/`. The compiler combines origin files into Chapter 1 and checks that no Awakening section appears there. External services are called directly from the user's machine; availability and free-tier limits are controlled by their providers.

## Daily relay and dashboard controls

`run_daily.bat` launches `python run.py --episode 2` and writes one dated log per run under `logs/scheduler/`. The local checkpoint is `state/relay_state.json`; both `state/` and `logs/` are ignored by Git. The checkpoint tracks the active topic, role progress, fallback roles, pause state, failures, topic override, and weekly completion count. Each successful role passes its saved artifact to the next dependent role. If the critic, editor, or final reviewer fails, the relay passes forward the last available artifact; local final-package validation must still pass before video upload. Book chapter writing is independent of the video path, so its failure does not block assembly or upload. Failures with no safe artifact fallback remain checkpointed for retry. The book compiler uses the same checkpoint file and caches expanded chapters so it can resume after interruption.

The dashboard can pause or resume the relay, retry a selected failed role, queue the next topic, or clear the displayed failure. Controls are authenticated with the existing dashboard token and are applied by the local runner at role boundaries. The runner needs the existing `WORKER_URL`, `REPORT_API_SECRET`, and local `.worker-secrets.json` dashboard token to sync checkpoint state and fetch controls; if the Worker is offline, local checkpointing still works and remote controls are picked up at the next connection.

The GitHub Actions workflow `.github/workflows/daily-relay.yml` runs at 05:00 UTC and on pushes to `main` or manual dispatch. Before starting the relay, it verifies the Worker reporting endpoint using `REPORT_API_SECRET`; this secret must match the Worker's secret. The Worker URL is fixed in the workflow and does not need to be a GitHub secret. The workflow installs FFmpeg, espeak-ng, and Python dependencies, then restores and saves the checkpoint, topic queue, history, book inputs, generated role artifacts, and resumable media in the Actions cache.

Gemini requests use the free-tier model chain `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, then `gemini-2.5-flash-lite`. A model quota or availability error advances to the next model; if all free-tier quotas are exhausted, the role fails with a saved checkpoint rather than enabling paid usage. Gemini 1.5 is no longer available and is not included. Do not enable billing if you need to guarantee no Gemini API charges. If Edge TTS is blocked on a hosted runner, the media role falls back to espeak-ng. Add these repository secrets: `GEMINI_API_KEY`, `REPORT_API_SECRET`, and `DASHBOARD_TOKEN`. Automatic unlisted YouTube uploads are enabled by default; add `YOUTUBE_CLIENT_SECRET_JSON` and `YOUTUBE_TOKEN_JSON` as repository secrets. Set the repository variable `UPLOAD_TO_YOUTUBE` to `false` to disable automatic uploads. OAuth JSON is materialized only in ignored runtime files and is never committed.

After assembly, the **Video Ready Collector** saves the actual MP4 as a GitHub Actions artifact for 14 days. Open the standalone **Ready Videos** page with the dashboard token to find its workflow run and download the video artifact; GitHub requires repository access to download it. The YouTube Uploader runs immediately after collection when uploads are enabled.
