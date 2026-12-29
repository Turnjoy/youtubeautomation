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

## Topic handoff

`--propose-topics` asks Gemini Flash-Lite for evergreen candidates and writes `proposed_topics.txt`. New candidates are appended to `topics.txt` unless `manual_override_queued` is set to `true` in `history.json`. After each completed video, the pipeline proposes the next topic automatically.

Episode 1A uses the locked title “Humanity Once Lived Free.” Keep episode 1A and 1B book files in `book_chapters/00_origin/`; later episodes belong in `book_chapters/01_episodes/`. The compiler combines origin files into Chapter 1 and checks that no Awakening section appears there. External services are called directly from the user's machine; availability and free-tier limits are controlled by their providers.
