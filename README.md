# Awakening Studio

Local, review-first production tools for Awakening (`@Awakening-f1x`). Generation uses one Gemini API key, edge-tts, Pollinations.ai, and local FFmpeg. YouTube upload is opt-in and defaults to **unlisted**.

## Local setup

1. Install Python 3.10+ and FFmpeg (including `ffprobe`) and make both available on `PATH`.
2. Install dependencies with `python -m pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`. This project reads one key only; voice and expected YouTube channel ID are optional.
4. Generate the origin anchor with `python run.py --episode 1a --force`, then its continuation with `python run.py --episode 1b --force`. Standard episodes use `python run.py --episode 2`. A queued topic is selected automatically; `--topic "Your approved topic"` overrides it.
5. Review `logs/<slug>/final.json`, `book_chapters/`, and `output/<slug>.mp4`. The normal weekly cooldown is bypassed with `--force`; `--batch N` creates N videos.
6. Compile the book with `python compile_book.py`. The compiler expands chapter drafts using the same Gemini key, creates `build/style_spec.json`, and produces `build/Awakening_Volume_1.pdf` with a contents page. Volume length grows with developed chapter material over the planned 3–6 week schedule.

## Optional YouTube upload

Create a YouTube Data API OAuth 2.0 **Desktop app** credential file named `client_secret.json` in the repository root, then use `python run.py --episode 2 --upload`. The browser OAuth flow stores `token.json` locally. Upload privacy is unlisted. Set `YOUTUBE_EXPECTED_CHANNEL_ID` in `.env` to enforce an expected channel ID.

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

## Topic handoff

`--propose-topics` asks Gemini Flash-Lite for evergreen candidates and writes `proposed_topics.txt`. New candidates are appended to `topics.txt` unless `manual_override_queued` is set to `true` in `history.json`. After each completed video, the pipeline proposes the next topic automatically.

Episode 1A uses the locked title “Humanity Once Lived Free.” Keep episode 1A and 1B book files in `book_chapters/00_origin/`; later episodes belong in `book_chapters/01_episodes/`. The compiler combines origin files into Chapter 1 and checks that no Awakening section appears there. External services are called directly from the user's machine; availability and free-tier limits are controlled by their providers.
