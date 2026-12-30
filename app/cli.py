from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import uvicorn

from app.config import settings
from app.database import db
from app.pipeline.orchestrator import run_end_to_end_job
from app.pipeline.research import discover_topics
from app.pipeline.youtube_uploader import get_channel_status, run_interactive_oauth_setup


def main() -> None:
    parser = argparse.ArgumentParser(description="YouTube Shorts End-to-End Automation CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run-once", help="Run full Shorts pipeline once (research -> render -> upload)")
    run_p.add_argument("--niche", default=None, help="Niche key (e.g. tech_ai, science_space)")
    run_p.add_argument("--voice", default=None, help="Edge-TTS voice ID")
    run_p.add_argument("--privacy", default=None, choices=["public", "private", "unlisted", "scheduled"])
    run_p.add_argument("--topic", default=None, help="Optional custom topic override")
    run_p.add_argument("--no-upload", action="store_true", help="Render locally without calling YouTube API")

    disc_p = sub.add_parser("discover", help="Discover trending non-duplicate topics for a niche")
    disc_p.add_argument("--niche", default="tech_ai")
    disc_p.add_argument("--limit", type=int, default=6)

    serve_p = sub.add_parser("serve", help="Start Web Studio Dashboard and background cron scheduler")
    serve_p.add_argument("--host", default=settings.host)
    serve_p.add_argument("--port", type=int, default=settings.port)

    auth_p = sub.add_parser("auth-youtube", help="Authorize YouTube Data API v3 using client_secret.json")
    auth_p.add_argument("--secrets", default=str(settings.youtube_client_secrets_file))

    sub.add_parser("status", help="Inspect integration readiness and YouTube channel status")

    args = parser.parse_args()

    if args.command == "run-once":
        result = asyncio.run(
            run_end_to_end_job(
                database=db,
                niche=args.niche,
                voice=args.voice,
                privacy=args.privacy,
                custom_topic=args.topic,
                auto_upload=not args.no_upload,
            )
        )
        print(json.dumps({k: v for k, v in result.items() if k != "script_json"}, indent=2))
    elif args.command == "discover":
        topics = asyncio.run(discover_topics(niche=args.niche, recent_topics=db.list_recent_topics(), limit=args.limit))
        print(json.dumps([t.__dict__ for t in topics], indent=2))
    elif args.command == "serve":
        uvicorn.run("app.main:app", host=args.host, port=args.port, reload=False)
    elif args.command == "auth-youtube":
        creds = run_interactive_oauth_setup(Path(args.secrets))
        print("OAuth tokens saved! Add these to your .env or GitHub Actions Secrets:")
        for key, val in creds.items():
            masked = f"{val[:6]}...{val[-4:]}" if len(val) > 12 else "(empty)"
            print(f"  {key}={masked}")
    elif args.command == "status":
        print(json.dumps({"channel": get_channel_status(), "stats": db.get_stats()}, indent=2))


if __name__ == "__main__":
    main()
