from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or settings.db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS channel_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    niche TEXT NOT NULL,
                    voice TEXT NOT NULL,
                    privacy TEXT NOT NULL,
                    topic TEXT,
                    topic_source TEXT,
                    title TEXT,
                    description TEXT,
                    tags_json TEXT,
                    script_json TEXT,
                    video_path TEXT,
                    thumbnail_path TEXT,
                    cover_path TEXT,
                    audio_path TEXT,
                    captions_path TEXT,
                    duration_sec REAL,
                    youtube_video_id TEXT,
                    youtube_url TEXT,
                    scheduled_publish_at TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS job_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    level TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_job_logs_job_id ON job_logs(job_id, id ASC);
                """
            )

        defaults = {
            "channel_name": settings.channel_name,
            "niche": settings.default_niche,
            "voice": settings.default_voice,
            "privacy": settings.default_privacy,
            "schedule_enabled": "true" if settings.schedule_enabled else "false",
            "schedule_cron": settings.schedule_cron,
            "schedule_timezone": settings.schedule_timezone,
            "auto_upload": "true",
            "custom_prompt_notes": "",
            "caption_style": "bold_pop",
            "target_duration_sec": "42",
        }
        for k, v in defaults.items():
            if self.get_setting(k) is None:
                self.set_setting(k, v)

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM channel_settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO channel_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, str(value), now),
            )

    def get_all_settings(self) -> dict[str, str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value FROM channel_settings").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def create_job(
        self,
        job_id: str,
        niche: str,
        voice: str,
        privacy: str,
        topic: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, status, stage, progress, niche, voice, privacy,
                    topic, created_at, updated_at
                )
                VALUES (?, 'queued', 'initializing', 0, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, niche, voice, privacy, topic, now, now),
            )
        return self.get_job(job_id) or {}

    def update_job(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        if not fields:
            return self.get_job(job_id)
        allowed = {
            "status",
            "stage",
            "progress",
            "niche",
            "voice",
            "privacy",
            "topic",
            "topic_source",
            "title",
            "description",
            "tags_json",
            "script_json",
            "video_path",
            "thumbnail_path",
            "cover_path",
            "audio_path",
            "captions_path",
            "duration_sec",
            "youtube_video_id",
            "youtube_url",
            "scheduled_publish_at",
            "error_message",
        }
        filtered = {k: v for k, v in fields.items() if k in allowed}
        if not filtered:
            return self.get_job(job_id)
        filtered["updated_at"] = utc_now_iso()
        assignments = ", ".join(f"{k} = ?" for k in filtered)
        values = list(filtered.values()) + [job_id]
        with self.connect() as conn:
            conn.execute(f"UPDATE jobs SET {assignments} WHERE id = ?", values)
        return self.get_job(job_id)

    def add_log(self, job_id: str, stage: str, message: str, level: str = "INFO") -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO job_logs (job_id, level, stage, message, created_at) VALUES (?, ?, ?, ?, ?)",
                (job_id, level, stage, message, now),
            )

    def get_logs(self, job_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, job_id, level, stage, message, created_at FROM job_logs WHERE job_id = ? ORDER BY id ASC",
                (job_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def _hydrate_job(self, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["tags"] = json.loads(item["tags_json"]) if item.get("tags_json") else []
        item["script"] = json.loads(item["script_json"]) if item.get("script_json") else None
        return item

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._hydrate_job(row) if row else None

    def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._hydrate_job(r) for r in rows]

    def list_recent_topics(self, limit: int = 100) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT topic FROM jobs WHERE topic IS NOT NULL AND topic != '' ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [r["topic"] for r in rows]

    def delete_job(self, job_id: str) -> bool:
        with self.connect() as conn:
            conn.execute("DELETE FROM job_logs WHERE job_id = ?", (job_id,))
            cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            return cur.rowcount > 0

    def get_stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()["c"]
            completed = conn.execute(
                "SELECT COUNT(*) AS c FROM jobs WHERE status IN ('completed', 'uploaded')"
            ).fetchone()["c"]
            uploaded = conn.execute(
                "SELECT COUNT(*) AS c FROM jobs WHERE youtube_video_id IS NOT NULL AND youtube_video_id != ''"
            ).fetchone()["c"]
            failed = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'failed'").fetchone()["c"]
            running = conn.execute(
                "SELECT COUNT(*) AS c FROM jobs WHERE status IN ('queued', 'running')"
            ).fetchone()["c"]
        return {
            "total_jobs": total,
            "completed_jobs": completed,
            "uploaded_videos": uploaded,
            "failed_jobs": failed,
            "active_jobs": running,
        }


db = Database()
