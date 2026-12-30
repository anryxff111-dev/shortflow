from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import NICHE_PRESETS, VOICE_OPTIONS, settings
from app.database import db
from app.pipeline.orchestrator import run_end_to_end_job, upload_existing_job
from app.pipeline.research import discover_topics
from app.pipeline.youtube_uploader import get_channel_status

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
scheduler = AsyncIOScheduler()
_running_tasks: set[asyncio.Task] = set()


def _track_task(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _running_tasks.add(task)
    task.add_done_callback(_running_tasks.discard)
    return task


async def _scheduled_pipeline_tick() -> None:
    logger.info("Scheduled YouTube Shorts run triggered.")
    await run_end_to_end_job(database=db)


def sync_scheduler_from_db() -> dict[str, Any]:
    enabled = db.get_setting("schedule_enabled", "false").lower() == "true"
    cron_expr = db.get_setting("schedule_cron", "0 13,21 * * *") or "0 13,21 * * *"
    tz_name = db.get_setting("schedule_timezone", "UTC") or "UTC"

    if scheduler.get_job("auto_short_job"):
        scheduler.remove_job("auto_short_job")

    next_run: str | None = None
    if enabled:
        trigger = CronTrigger.from_crontab(cron_expr, timezone=tz_name)
        job = scheduler.add_job(
            _scheduled_pipeline_tick,
            trigger=trigger,
            id="auto_short_job",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        if job.next_run_time:
            next_run = job.next_run_time.isoformat()

    return {
        "enabled": enabled,
        "cron": cron_expr,
        "timezone": tz_name,
        "next_run_time": next_run,
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    scheduler.start()
    sync_scheduler_from_db()
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(
    title="YouTube Shorts End-to-End Automator",
    version="1.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class RunJobRequest(BaseModel):
    niche: str | None = None
    voice: str | None = None
    privacy: str | None = None
    custom_topic: str | None = None
    auto_upload: bool | None = None


class DiscoverTopicsRequest(BaseModel):
    niche: str = "tech_ai"
    limit: int = Field(default=6, ge=1, le=15)


class UploadJobRequest(BaseModel):
    privacy: str | None = None


class UpdateSettingsRequest(BaseModel):
    channel_name: str | None = None
    niche: str | None = None
    voice: str | None = None
    privacy: str | None = None
    schedule_enabled: bool | None = None
    schedule_cron: str | None = None
    schedule_timezone: str | None = None
    auto_upload: bool | None = None
    custom_prompt_notes: str | None = None
    caption_style: str | None = None
    target_duration_sec: int | None = Field(default=None, ge=20, le=58)


def _integration_status() -> dict[str, Any]:
    return {
        "ffmpeg_ready": shutil.which("ffmpeg") is not None,
        "edge_tts_ready": True,
        "llm_provider": (
            f"gemini:{settings.gemini_model}"
            if settings.effective_gemini_key()
            else (
                f"openai:{settings.openai_model}"
                if settings.effective_openai_key()
                else "smart_template (no LLM key required)"
            )
        ),
        "has_gemini_key": bool(settings.effective_gemini_key()),
        "has_openai_key": bool(settings.effective_openai_key()),
        "has_pexels_key": bool(settings.effective_pexels_key()),
        "has_pixabay_key": bool(settings.effective_pixabay_key()),
        "has_youtube_oauth": settings.has_youtube_oauth(),
    }


DOCS_DIR = Path(__file__).resolve().parent.parent / "docs"


@app.get("/")
async def serve_dashboard():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/home")
async def serve_branding_home():
    return FileResponse(DOCS_DIR / "index.html")


@app.get("/privacy")
async def serve_privacy_policy():
    return FileResponse(DOCS_DIR / "privacy.html")


@app.get("/terms")
async def serve_terms_of_service():
    return FileResponse(DOCS_DIR / "terms.html")


@app.get("/logo.png")
async def serve_app_logo():
    return FileResponse(DOCS_DIR / "logo-120x120.png", media_type="image/png")


@app.get("/api/health")
async def health():
    return {
        "ok": True,
        "integrations": _integration_status(),
        "stats": db.get_stats(),
    }


@app.get("/api/meta")
async def get_meta():
    sched_info = sync_scheduler_from_db()
    channel_status = await asyncio.to_thread(get_channel_status) if settings.has_youtube_oauth() else {
        "connected": False,
        "reason": "Connect YouTube Data API v3 credentials to publish directly to your channel.",
    }
    return {
        "niches": NICHE_PRESETS,
        "voices": VOICE_OPTIONS,
        "settings": db.get_all_settings(),
        "integrations": _integration_status(),
        "youtube_channel": channel_status,
        "scheduler": sched_info,
        "stats": db.get_stats(),
    }


@app.put("/api/settings")
async def update_settings(payload: UpdateSettingsRequest):
    updates = payload.model_dump(exclude_none=True)

    # Validate cron expression & timezone before saving
    if "schedule_cron" in updates or "schedule_timezone" in updates:
        test_cron = str(updates.get("schedule_cron") or db.get_setting("schedule_cron", "0 13,21 * * *"))
        test_tz = str(updates.get("schedule_timezone") or db.get_setting("schedule_timezone", "UTC"))
        try:
            CronTrigger.from_crontab(test_cron, timezone=test_tz)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid cron schedule or timezone: {exc}")

    for k, v in updates.items():
        if isinstance(v, bool):
            db.set_setting(k, "true" if v else "false")
        else:
            db.set_setting(k, str(v))

    sched_info = sync_scheduler_from_db()
    return {"settings": db.get_all_settings(), "scheduler": sched_info}


@app.post("/api/topics/discover")
async def api_discover_topics(payload: DiscoverTopicsRequest):
    recent = db.list_recent_topics(limit=100)
    topics = await discover_topics(niche=payload.niche, recent_topics=recent, limit=payload.limit)
    return {
        "topics": [
            {
                "title": t.title,
                "summary": t.summary,
                "source": t.source,
                "url": t.url,
                "score": round(t.score, 2),
            }
            for t in topics
        ]
    }


@app.get("/api/jobs")
async def api_list_jobs(limit: int = 50):
    return {
        "jobs": db.list_jobs(limit=limit),
        "stats": db.get_stats(),
    }


@app.get("/api/jobs/{job_id}")
async def api_get_job(job_id: str):
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "job": job,
        "logs": db.get_logs(job_id),
    }


@app.post("/api/jobs/run")
async def api_run_job(payload: RunJobRequest):
    all_settings = db.get_all_settings()
    chosen_niche = payload.niche or all_settings.get("niche", settings.default_niche)
    chosen_voice = payload.voice or all_settings.get("voice", settings.default_voice)
    chosen_privacy = payload.privacy or all_settings.get("privacy", settings.default_privacy)

    job_id = f"short_{uuid.uuid4().hex[:10]}"
    job = db.create_job(
        job_id=job_id,
        niche=chosen_niche,
        voice=chosen_voice,
        privacy=chosen_privacy,
        topic=payload.custom_topic,
    )
    db.add_log(job_id, "queued", "Pipeline job queued from studio dashboard.")

    _track_task(
        run_end_to_end_job(
            database=db,
            niche=chosen_niche,
            voice=chosen_voice,
            privacy=chosen_privacy,
            custom_topic=payload.custom_topic,
            auto_upload=payload.auto_upload,
            existing_job_id=job_id,
        )
    )
    return {"job": job}


@app.post("/api/jobs/{job_id}/upload")
async def api_upload_job(job_id: str, payload: UploadJobRequest):
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    try:
        updated = await upload_existing_job(job_id=job_id, privacy=payload.privacy, database=db)
        return {"job": updated}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/jobs/{job_id}")
async def api_delete_job(job_id: str):
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    db.delete_job(job_id)
    job_dir = settings.output_dir / job_id
    if job_dir.exists() and job_dir.is_dir():
        shutil.rmtree(job_dir, ignore_errors=True)
    return {"deleted": True, "job_id": job_id}


@app.get("/api/jobs/{job_id}/video")
async def api_get_video(job_id: str):
    job = db.get_job(job_id)
    if not job or not job.get("video_path"):
        raise HTTPException(status_code=404, detail="Video not ready")
    path = Path(job["video_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Video file missing")
    return FileResponse(path, media_type="video/mp4", filename=f"{job_id}.mp4")


@app.get("/api/jobs/{job_id}/thumbnail")
async def api_get_thumbnail(job_id: str):
    job = db.get_job(job_id)
    if not job or not job.get("thumbnail_path"):
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    path = Path(job["thumbnail_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Thumbnail file missing")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/jobs/{job_id}/cover")
async def api_get_cover(job_id: str):
    job = db.get_job(job_id)
    if not job or not job.get("cover_path"):
        raise HTTPException(status_code=404, detail="Cover not found")
    path = Path(job["cover_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Cover file missing")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/jobs/{job_id}/captions")
async def api_get_captions(job_id: str):
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    srt = settings.output_dir / job_id / "captions.srt"
    if not srt.exists():
        raise HTTPException(status_code=404, detail="Captions not found")
    return FileResponse(srt, media_type="text/plain", filename=f"{job_id}.srt")
