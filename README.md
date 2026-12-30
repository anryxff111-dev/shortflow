# ShortsFlow — End-to-End YouTube Shorts Automation

Automated global English **YouTube Shorts** production and publishing system built with Python, FastAPI, Edge-TTS, FFmpeg, APScheduler, and YouTube Data API v3.

## End-to-End Pipeline

1. **Trend Research (`app/pipeline/research.py`)** — Scans Google Trends RSS, Hacker News, Reddit, Wikipedia Featured/On-This-Day, and curated niche topic banks while automatically deduplicating against previously generated Shorts in SQLite.
2. **Script & SEO Engine (`app/pipeline/scriptwriter.py`)** — Generates high-retention 30–55s Shorts scripts, scene visual cues, SEO titles (`#Shorts`), descriptions, tags, and thumbnail headlines via Gemini API, OpenAI-compatible APIs, or the built-in structured template fallback.
3. **Neural Voiceover & Captions (`app/pipeline/voiceover.py`)** — Synthesizes global English narration with `edge-tts` (`WordBoundary` timestamps) and builds frame-accurate `.ass` (gold active-word karaoke pop-in) and `.srt` captions.
4. **9:16 Visuals & FFmpeg Render (`app/pipeline/media.py`, `app/pipeline/editor.py`)** — Fetches portrait B-roll clips from Pexels/Pixabay (with caching) or renders smooth animated 1080×1920 editorial motion graphics, mixes audio to `-14 LUFS`, and burns in captions.
5. **Thumbnails & Cover (`app/pipeline/thumbnail.py`)** — Produces both a 1080×1920 Shorts cover and a 1280×720 thumbnail.
6. **YouTube Auto-Upload & Scheduling (`app/pipeline/youtube_uploader.py`)** — Uploads via YouTube Data API v3 OAuth2 (`public`, `private`, `unlisted`, or `scheduled` with `publishAt`) and attaches custom thumbnails.
7. **Web Studio & 24/7 Automation (`app/main.py`, `.github/workflows/auto-publish.yml`)** — Manage previews, discover trends, inspect logs, and configure cron schedules via the web dashboard, Docker, or free GitHub Actions cron runs.

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Run web studio dashboard & built-in cron scheduler
python -m app.cli serve --port 8000

# Or run a single end-to-end Short from CLI
python -m app.cli run-once --niche tech_ai --no-upload
```

## Connecting Your YouTube Channel

1. In Google Cloud Console, enable **YouTube Data API v3** and create an **OAuth Desktop App** credential.
2. Download the JSON file to `data/client_secret.json` and run:
   ```bash
   python -m app.cli auth-youtube
   ```
3. Copy `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, and `YOUTUBE_REFRESH_TOKEN` into `.env` (for local/Docker) or into **GitHub Repository Secrets** for automated runs via `.github/workflows/auto-publish.yml`.
