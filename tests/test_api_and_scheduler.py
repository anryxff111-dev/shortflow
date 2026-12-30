from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline import youtube_uploader


def test_dashboard_and_scheduler_api():
    with TestClient(app) as client:
        r_home = client.get("/")
        assert r_home.status_code == 200
        assert "ShortsFlow Studio" in r_home.text

        assert client.get("/home").status_code == 200
        assert "Shortflow" in client.get("/privacy").text
        assert "Shortflow" in client.get("/terms").text
        assert client.get("/logo.png").status_code == 200

        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json()["integrations"]["ffmpeg_ready"] is True

        # Reject invalid cron expression
        r_bad = client.put("/api/settings", json={"schedule_cron": "invalid-cron"})
        assert r_bad.status_code == 400

        # Accept valid cron expression and verify next run is computed
        r_ok = client.put(
            "/api/settings",
            json={"schedule_enabled": True, "schedule_cron": "0 14 * * *", "schedule_timezone": "UTC"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["scheduler"]["enabled"] is True
        assert r_ok.json()["scheduler"]["next_run_time"] is not None

        # Restore default schedule state
        client.put("/api/settings", json={"schedule_enabled": False})

        r_topics = client.post("/api/topics/discover", json={"niche": "tech_ai", "limit": 3})
        assert r_topics.status_code == 200
        assert len(r_topics.json()["topics"]) >= 1

        r_jobs = client.get("/api/jobs")
        assert r_jobs.status_code == 200
        for job in r_jobs.json().get("jobs", []):
            if job.get("video_path"):
                assert client.get(f"/api/jobs/{job['id']}/video").status_code == 200
                assert client.get(f"/api/jobs/{job['id']}/thumbnail").status_code == 200
                assert client.get(f"/api/jobs/{job['id']}/cover").status_code == 200
                assert client.get(f"/api/jobs/{job['id']}/captions").status_code == 200
                break


def test_youtube_scheduled_upload_payload(tmp_path: Path, monkeypatch):
    fake_mp4 = tmp_path / "short.mp4"
    fake_mp4.write_bytes(b"0" * 1024)
    fake_thumb = tmp_path / "thumb.jpg"
    fake_thumb.write_bytes(b"1" * 512)

    captured_body = {}

    class FakeInsertReq:
        def next_chunk(self):
            return None, {"id": "abc123XYZ"}

    class FakeVideosResource:
        def insert(self, part, body, media_body):
            captured_body["part"] = part
            captured_body["body"] = body
            return FakeInsertReq()

    class FakeThumbsResource:
        def set(self, videoId, media_body):
            m = MagicMock()
            m.execute.return_value = {"items": []}
            return m

    class FakeYouTube:
        def videos(self):
            return FakeVideosResource()

        def thumbnails(self):
            return FakeThumbsResource()

    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "test-refresh-token")
    monkeypatch.setattr(youtube_uploader, "build_youtube_client", lambda: FakeYouTube())

    outcome = youtube_uploader.upload_short_to_youtube(
        video_path=fake_mp4,
        title="Quantum Chips Explained #Shorts",
        description="Quick breakdown #Shorts",
        tags=["quantum", "tech"],
        niche="tech_ai",
        privacy="scheduled",
        thumbnail_path=fake_thumb,
    )
    assert outcome.uploaded is True
    assert outcome.video_id == "abc123XYZ"
    assert outcome.url == "https://www.youtube.com/shorts/abc123XYZ"
    assert captured_body["body"]["status"]["privacyStatus"] == "private"
    assert "publishAt" in captured_body["body"]["status"]
    assert captured_body["body"]["status"]["selfDeclaredMadeForKids"] is False
    assert outcome.thumbnail_applied is True
