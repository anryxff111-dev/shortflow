from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from app.config import NICHE_PRESETS, settings

logger = logging.getLogger(__name__)

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
TOKEN_URI = "https://oauth2.googleapis.com/token"


@dataclass
class UploadOutcome:
    uploaded: bool
    video_id: str | None = None
    url: str | None = None
    privacy_status: str = "private"
    publish_at: str | None = None
    thumbnail_applied: bool = False
    message: str = ""


def _load_credentials() -> Credentials | None:
    cid = os.environ.get("YOUTUBE_CLIENT_ID", settings.youtube_client_id).strip()
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET", settings.youtube_client_secret).strip()
    rtok = os.environ.get("YOUTUBE_REFRESH_TOKEN", settings.youtube_refresh_token).strip()

    creds: Credentials | None = None
    if cid and csec and rtok:
        creds = Credentials(
            token=None,
            refresh_token=rtok,
            token_uri=TOKEN_URI,
            client_id=cid,
            client_secret=csec,
            scopes=YOUTUBE_SCOPES,
        )
    elif settings.youtube_token_file.exists():
        creds = Credentials.from_authorized_user_file(str(settings.youtube_token_file), YOUTUBE_SCOPES)

    if creds and not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
        elif creds.refresh_token and creds.token is None:
            creds.refresh(Request())
    return creds


def build_youtube_client():
    creds = _load_credentials()
    if creds is None:
        raise RuntimeError(
            "YouTube OAuth credentials not configured. Set YOUTUBE_CLIENT_ID, "
            "YOUTUBE_CLIENT_SECRET, and YOUTUBE_REFRESH_TOKEN or run `auth-youtube`."
        )
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def get_channel_status() -> dict[str, Any]:
    if not settings.has_youtube_oauth():
        return {
            "connected": False,
            "reason": "Missing OAuth credentials (YOUTUBE_CLIENT_ID / SECRET / REFRESH_TOKEN).",
        }
    try:
        yt = build_youtube_client()
        resp = yt.channels().list(part="snippet,statistics", mine=True).execute()
        items = resp.get("items", [])
        if not items:
            return {"connected": False, "reason": "Authenticated Google account has no YouTube channel."}
        ch = items[0]
        return {
            "connected": True,
            "channel_id": ch.get("id"),
            "title": ch.get("snippet", {}).get("title"),
            "subscribers": ch.get("statistics", {}).get("subscriberCount"),
            "video_count": ch.get("statistics", {}).get("videoCount"),
        }
    except Exception as exc:
        return {"connected": False, "reason": str(exc)}


def compute_next_publish_at(hours_ahead: int = 2) -> str:
    target = (datetime.now(timezone.utc) + timedelta(hours=hours_ahead)).replace(minute=0, second=0, microsecond=0)
    return target.isoformat().replace("+00:00", "Z")


def upload_short_to_youtube(
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    niche: str = "tech_ai",
    privacy: str = "scheduled",
    thumbnail_path: Path | None = None,
    publish_at: str | None = None,
) -> UploadOutcome:
    if not settings.has_youtube_oauth():
        return UploadOutcome(
            uploaded=False,
            privacy_status=privacy,
            message="YouTube OAuth not configured yet; video rendered locally and queued for upload.",
        )

    yt = build_youtube_client()
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["tech_ai"])
    category_id = preset.get("category_id", "28")

    status_body: dict[str, Any] = {
        "selfDeclaredMadeForKids": False,
    }
    effective_publish_at: str | None = None
    if privacy == "scheduled":
        effective_publish_at = publish_at or compute_next_publish_at(hours_ahead=2)
        status_body["privacyStatus"] = "private"
        status_body["publishAt"] = effective_publish_at
    elif privacy in ("public", "private", "unlisted"):
        status_body["privacyStatus"] = privacy
    else:
        status_body["privacyStatus"] = "private"

    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": tags[:25],
            "categoryId": category_id,
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": status_body,
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response["id"]
    url = f"https://www.youtube.com/shorts/{video_id}"

    thumb_applied = False
    if thumbnail_path and thumbnail_path.exists():
        try:
            yt.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg"),
            ).execute()
            thumb_applied = True
        except HttpError as exc:
            logger.warning("Thumbnail upload skipped (%s)", exc)

    return UploadOutcome(
        uploaded=True,
        video_id=video_id,
        url=url,
        privacy_status=status_body["privacyStatus"],
        publish_at=effective_publish_at,
        thumbnail_applied=thumb_applied,
        message=f"Uploaded successfully to YouTube ({url}).",
    )


def run_interactive_oauth_setup(client_secrets_path: Path | None = None) -> dict[str, str]:
    secrets_file = client_secrets_path or settings.youtube_client_secrets_file
    if not secrets_file.exists():
        raise FileNotFoundError(
            f"OAuth client secrets file not found at {secrets_file}. "
            "Download Desktop App OAuth JSON from Google Cloud Console."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_file), YOUTUBE_SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    settings.youtube_token_file.parent.mkdir(parents=True, exist_ok=True)
    settings.youtube_token_file.write_text(creds.to_json(), encoding="utf-8")

    payload = json.loads(creds.to_json())
    return {
        "YOUTUBE_CLIENT_ID": payload.get("client_id", ""),
        "YOUTUBE_CLIENT_SECRET": payload.get("client_secret", ""),
        "YOUTUBE_REFRESH_TOKEN": payload.get("refresh_token", ""),
    }
