from __future__ import annotations

import asyncio
import json
import logging
import uuid
from pathlib import Path
from typing import Any

from app.config import settings
from app.database import Database, db
from app.pipeline.editor import assemble_short_video, inspect_video
from app.pipeline.media import prepare_scene_clips
from app.pipeline.research import pick_best_topic
from app.pipeline.scriptwriter import ShortScript, generate_short_script
from app.pipeline.thumbnail import generate_thumbnails
from app.pipeline.voiceover import generate_voiceover
from app.pipeline.youtube_uploader import upload_short_to_youtube

logger = logging.getLogger(__name__)


def _log(database: Database, job_id: str, stage: str, msg: str, level: str = "INFO") -> None:
    database.add_log(job_id, stage, msg, level=level)
    logger.info("[%s][%s] %s", job_id, stage, msg)


async def run_end_to_end_job(
    database: Database = db,
    niche: str | None = None,
    voice: str | None = None,
    privacy: str | None = None,
    custom_topic: str | None = None,
    auto_upload: bool | None = None,
    existing_job_id: str | None = None,
) -> dict[str, Any]:
    all_settings = database.get_all_settings()
    chosen_niche = niche or all_settings.get("niche", settings.default_niche)
    chosen_voice = voice or all_settings.get("voice", settings.default_voice)
    chosen_privacy = privacy or all_settings.get("privacy", settings.default_privacy)
    caption_style = all_settings.get("caption_style", "bold_pop")
    target_duration = int(all_settings.get("target_duration_sec", "42") or "42")
    custom_notes = all_settings.get("custom_prompt_notes", "")
    should_upload = (
        auto_upload
        if auto_upload is not None
        else all_settings.get("auto_upload", "true").lower() == "true"
    )

    job_id = existing_job_id or f"short_{uuid.uuid4().hex[:10]}"
    if existing_job_id is None:
        database.create_job(
            job_id=job_id,
            niche=chosen_niche,
            voice=chosen_voice,
            privacy=chosen_privacy,
            topic=custom_topic,
        )

    output_dir = settings.output_dir / job_id
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        # Stage 1: Topic Research
        database.update_job(job_id, status="running", stage="research", progress=10)
        _log(database, job_id, "research", f"Discovering trending topic for niche '{chosen_niche}'...")
        recent_topics = database.list_recent_topics(limit=100)
        candidate = await pick_best_topic(
            niche=chosen_niche,
            recent_topics=recent_topics,
            custom_topic=custom_topic,
        )
        database.update_job(
            job_id,
            topic=candidate.title,
            topic_source=candidate.source,
            progress=22,
        )
        _log(database, job_id, "research", f"Selected topic ({candidate.source}): {candidate.title}")

        # Stage 2: Script & SEO Generation
        database.update_job(job_id, stage="script", progress=30)
        _log(database, job_id, "script", "Writing viral Shorts script, scene cues, and SEO metadata...")
        script: ShortScript = await generate_short_script(
            candidate=candidate,
            niche=chosen_niche,
            target_duration_sec=target_duration,
            custom_notes=custom_notes,
        )
        database.update_job(
            job_id,
            title=script.title,
            description=script.description,
            tags_json=json.dumps(script.tags),
            script_json=script.model_dump_json(),
            progress=42,
        )
        _log(
            database,
            job_id,
            "script",
            f"Generated {len(script.scenes)} scenes using '{script.provider_used}'. Title: {script.title}",
        )

        # Stage 3: Voiceover & Dynamic Captions
        database.update_job(job_id, stage="voiceover", progress=50)
        _log(database, job_id, "voiceover", f"Synthesizing voiceover ({chosen_voice}) + word timestamps...")
        voice_rate = "+17%" if script.layout_mode == "ranking" else "+5%"
        vo = await generate_voiceover(
            scenes=script.scenes,
            output_dir=output_dir,
            voice=chosen_voice,
            caption_style=caption_style,
            rate=voice_rate,
        )
        database.update_job(
            job_id,
            audio_path=str(vo.audio_path),
            captions_path=str(vo.ass_path),
            duration_sec=round(vo.total_duration, 2),
            progress=65,
        )
        _log(
            database,
            job_id,
            "voiceover",
            f"Voiceover ready ({vo.total_duration:.1f}s, {len(vo.word_timings)} timed words via {vo.engine_used}).",
        )

        # Stage 4: Visuals & B-Roll Preparation
        database.update_job(job_id, stage="media", progress=70)
        _log(database, job_id, "media", "Preparing 9:16 vertical clips, viral ranking overlays, and reaction pops...")
        durations = [seg.duration for seg in vo.scene_segments]
        scene_clips, media_source = await prepare_scene_clips(
            scenes=script.scenes,
            durations=durations,
            output_dir=output_dir,
            niche=chosen_niche,
            topic=script.topic,
            layout_mode=script.layout_mode,
            banner_top=script.banner_top,
            banner_highlight=script.banner_highlight,
            banner_subhook=script.banner_subhook,
        )
        _log(database, job_id, "media", f"Prepared {len(scene_clips)} vertical clips ({media_source}).")

        # Stage 5: FFmpeg Video Assembly
        database.update_job(job_id, stage="editing", progress=80)
        _log(database, job_id, "editing", "Assembling 1080x1920 MP4 with BGM, SFX, and dynamic captions...")
        final_mp4 = output_dir / "short.mp4"
        scene_starts = [seg.start for seg in vo.scene_segments]
        await asyncio.to_thread(
            assemble_short_video,
            scene_clips,
            vo.audio_path,
            vo.ass_path,
            final_mp4,
            None,
            scene_starts,
            True,
            script.layout_mode == "ranking",
        )
        probe_info = inspect_video(final_mp4)
        actual_dur = float(probe_info.get("format", {}).get("duration", vo.total_duration))
        database.update_job(
            job_id,
            video_path=str(final_mp4),
            duration_sec=round(actual_dur, 2),
            progress=88,
        )
        _log(database, job_id, "editing", f"Rendered final MP4 ({actual_dur:.1f}s, 1080x1920).")

        # Stage 6: Thumbnail & Cover Generation
        database.update_job(job_id, stage="thumbnail", progress=91)
        thumb_path, cover_path = await asyncio.to_thread(
            generate_thumbnails,
            final_mp4,
            script.thumbnail_headline,
            chosen_niche,
            output_dir,
        )
        database.update_job(
            job_id,
            thumbnail_path=str(thumb_path),
            cover_path=str(cover_path),
            progress=94,
        )
        _log(database, job_id, "thumbnail", "Generated 16:9 thumbnail and 9:16 Shorts cover.")

        # Persist complete metadata package
        (output_dir / "metadata.json").write_text(
            json.dumps(
                {
                    "job_id": job_id,
                    "niche": chosen_niche,
                    "voice": chosen_voice,
                    "privacy": chosen_privacy,
                    "topic": candidate.title,
                    "topic_source": candidate.source,
                    "duration_sec": round(actual_dur, 2),
                    "script": script.model_dump(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # Stage 7: YouTube Upload
        if should_upload:
            database.update_job(job_id, stage="upload", progress=96)
            _log(database, job_id, "upload", "Checking YouTube Data API v3 upload...")
            outcome = await asyncio.to_thread(
                upload_short_to_youtube,
                final_mp4,
                script.title,
                script.description,
                script.tags,
                chosen_niche,
                chosen_privacy,
                thumb_path,
            )
            if outcome.uploaded:
                database.update_job(
                    job_id,
                    status="uploaded",
                    stage="done",
                    progress=100,
                    youtube_video_id=outcome.video_id,
                    youtube_url=outcome.url,
                    scheduled_publish_at=outcome.publish_at,
                )
                _log(database, job_id, "upload", outcome.message)
            else:
                database.update_job(
                    job_id,
                    status="completed",
                    stage="ready_for_upload",
                    progress=100,
                )
                _log(database, job_id, "upload", outcome.message, level="WARN")
        else:
            database.update_job(
                job_id,
                status="completed",
                stage="ready_for_upload",
                progress=100,
            )
            _log(database, job_id, "upload", "Auto-upload skipped (saved locally as ready).")

        return database.get_job(job_id) or {}

    except Exception as exc:
        logger.exception("Pipeline failed for job %s", job_id)
        _log(database, job_id, "error", f"Pipeline error: {exc}", level="ERROR")
        database.update_job(
            job_id,
            status="failed",
            stage="failed",
            error_message=str(exc),
        )
        return database.get_job(job_id) or {}


async def upload_existing_job(job_id: str, privacy: str | None = None, database: Database = db) -> dict[str, Any]:
    job = database.get_job(job_id)
    if not job:
        raise ValueError(f"Job '{job_id}' not found")
    video_path = Path(job.get("video_path") or "")
    if not video_path.exists():
        raise FileNotFoundError("Rendered video file does not exist for this job")

    chosen_privacy = privacy or job.get("privacy") or "scheduled"
    thumb = Path(job["thumbnail_path"]) if job.get("thumbnail_path") else None
    _log(database, job_id, "upload", f"Starting YouTube upload (privacy={chosen_privacy})...")

    outcome = await asyncio.to_thread(
        upload_short_to_youtube,
        video_path,
        job.get("title") or job.get("topic") or "Automated Short #Shorts",
        job.get("description") or "#Shorts",
        job.get("tags") or ["shorts"],
        job.get("niche") or "tech_ai",
        chosen_privacy,
        thumb,
    )
    if outcome.uploaded:
        database.update_job(
            job_id,
            status="uploaded",
            stage="done",
            progress=100,
            privacy=chosen_privacy,
            youtube_video_id=outcome.video_id,
            youtube_url=outcome.url,
            scheduled_publish_at=outcome.publish_at,
        )
        _log(database, job_id, "upload", outcome.message)
    else:
        _log(database, job_id, "upload", outcome.message, level="WARN")
    return database.get_job(job_id) or {}
