"""FastAPI tests for the local-only api."""

import io
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

import api.database as api_db
from api.main import app
from api.public_download_links import create_file_share_token
from worker.db.database_models import Base


@pytest.fixture()
def client(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    api_db.set_session_factory(sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))

    enqueued = []
    monkeypatch.setattr(
        "api.routers.job_routes.process_video_job",
        type("FakeTask", (), {"delay": staticmethod(lambda *args: enqueued.append(args))}),
    )

    test_client = TestClient(app)
    test_client.enqueued = enqueued
    test_client.storage_dir = tmp_path / "storage"
    yield test_client
    api_db.set_session_factory(None)


def _create_job(client: TestClient) -> dict:
    response = client.post(
        "/api/jobs",
        data={"options": json.dumps({"dubbing": {"enabled": False}})},
        files={"file": ("video.mp4", io.BytesIO(b"fake-video"), "video/mp4")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_auth_routes_are_not_exposed(client):
    assert client.post("/api/auth/register", json={}).status_code == 404
    assert client.post("/api/auth/login", json={}).status_code == 404
    assert client.get("/api/auth/me").status_code == 404


def test_create_job_is_immediately_available_without_token(client):
    job = _create_job(client)

    assert job["status"] == "queued"
    assert "user_id" not in job
    assert client.get("/api/jobs").json()[0]["id"] == job["id"]
    assert client.get(f"/api/jobs/{job['id']}").status_code == 200
    assert client.enqueued and client.enqueued[0][0] == job["id"]


def test_delete_job_without_token(client):
    job = _create_job(client)

    response = client.delete(f"/api/jobs/{job['id']}")

    assert response.status_code == 200
    assert client.get("/api/jobs").json() == []


def test_refresh_cookies_is_local_endpoint(client, monkeypatch, tmp_path):
    cookies_path = tmp_path / "cookies.txt"
    monkeypatch.setenv("YTDLP_COOKIES_FILE", str(cookies_path))
    monkeypatch.setattr("api.routers.settings_routes.refresh_cookies", lambda path: 7)

    response = client.post("/api/admin/refresh-cookies")

    assert response.status_code == 200
    assert response.json() == {"cookie_count": 7, "path": str(cookies_path)}


def test_create_and_delete_custom_voice_without_token(client, monkeypatch):
    monkeypatch.setattr(
        "api.routers.voice_routes.subprocess.run",
        lambda cmd, **kwargs: __import__("pathlib").Path(cmd[-1]).write_bytes(b"fake wav"),
    )
    monkeypatch.setattr(
        "api.routers.voice_routes.probe_reference_seconds",
        lambda path: 5.0,
    )

    created = client.post(
        "/api/voices",
        data={"name": "Giong local"},
        files={"file": ("sample.webm", io.BytesIO(b"fake audio"), "audio/webm")},
    )

    assert created.status_code == 200
    voice_id = created.json()["id"]
    assert client.get("/api/voices").json()[0]["id"] == voice_id
    assert client.delete(f"/api/voices/{voice_id}").status_code == 200


def test_public_download_still_requires_signed_file_token(client):
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("PUBLIC_LINK_SECRET", "test-public-secret")
    job = _create_job(client)
    output_dir = client.storage_dir / job["id"] / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = "video.vi.dubbed.mp4"
    (output_dir / filename).write_bytes(b"video")
    share_token = create_file_share_token(job["id"], filename)

    accepted = client.get(f"/api/public/jobs/{job['id']}/files/{filename}?token={share_token}")
    denied = client.get(f"/api/public/jobs/{job['id']}/files/{filename}?token=bad")

    assert accepted.status_code == 200
    assert accepted.content == b"video"
    assert denied.status_code == 403
    monkeypatch.undo()


def test_subtitle_animations_meta_endpoint(client):
    response = client.get("/api/meta/subtitle-animations")
    assert response.status_code == 200
    presets = response.json()
    assert [item["id"] for item in presets] == [
        "classic",
        "karaoke_pop",
        "hormozi_bold",
        "typewriter_tech",
        "cinema_fade",
        "neon_glow",
    ]


def test_job_quality_endpoint_and_files_exclusion(client):
    assert client.get("/api/jobs/nonexistent/quality").status_code == 404

    job = _create_job(client)
    assert client.get(f"/api/jobs/{job['id']}/quality").json() == {"available": False}

    output_dir = client.storage_dir / job["id"] / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "available": True,
        "schema_version": 1,
        "overall_score": 96,
        "grade": "S",
        "passed": True,
        "metrics": {
            "avg_tempo": 1.18,
            "fill_ratio_pct": 94.2,
            "max_start_lead_sec": 0.0,
            "overlap_pct": 0.0,
            "overflow_count": 0,
            "broken_endings": 0,
            "pron_false_positives": 0,
            "mean_volume_db": -14.8,
            "max_volume_db": -1.5,
            "tts_engine": "edge",
        },
        "checks": [
            {
                "name": "overlap_pct",
                "label": "Không chồng tiếng",
                "passed": True,
                "value": 0.0,
                "target": "0%",
            }
        ],
    }
    (output_dir / "quality_report.json").write_text(json.dumps(report), encoding="utf-8")

    quality_resp = client.get(f"/api/jobs/{job['id']}/quality")
    assert quality_resp.status_code == 200
    assert quality_resp.json()["overall_score"] == 96
    assert quality_resp.json()["available"] is True

    files_resp = client.get(f"/api/jobs/{job['id']}/files").json()
    all_sub_files = [f["name"] for group in files_resp["subtitles"] for f in group["files"]]
    assert "quality_report.json" not in all_sub_files


def test_batch_create_jobs_endpoint(client):
    assert (
        client.post("/api/jobs/batch", json={"urls": ["", "   "], "options": {}}).status_code == 400
    )
    too_many = [f"https://youtu.be/vid{i}" for i in range(16)]
    assert client.post("/api/jobs/batch", json={"urls": too_many, "options": {}}).status_code == 400

    resp = client.post(
        "/api/jobs/batch",
        json={
            "urls": [
                "https://www.youtube.com/watch?v=abc123",
                "invalid-link",
                " https://www.youtube.com/watch?v=abc123 ",
                "https://youtu.be/def456",
            ],
            "options": {
                "dubbing": {"enabled": True, "target_language": "vi"},
                "subtitle": {
                    "burn_in": True,
                    "style": {"animation": "karaoke_pop", "highlight_color": "#FACC15"},
                },
                "audio": {"broadcast_mastering": True},
            },
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert len(payload["created"]) == 2
    assert len(payload["errors"]) == 1
    assert payload["errors"][0]["url"] == "invalid-link"
    assert len(client.enqueued) == 2
    assert client.enqueued[0][1]["subtitle"]["style"]["animation"] == "karaoke_pop"
    assert client.enqueued[1][1]["source"]["download"]["url"] == "https://youtu.be/def456"


def test_worker_build_dub_options_filters_subtitle_style_and_defaults_mastering():
    from worker.jobs.job_tasks import _build_dub_options

    opts = _build_dub_options(
        {
            "dubbing": {"target_language": "vi", "voice": "vi-preset:tiktok_review"},
            "subtitle": {
                "burn_in": True,
                "style": {
                    "animation": "hormozi_bold",
                    "highlight_color": "#22D3EE",
                    "unknown_ui_key": "ignored",
                    "font_size": 56,
                },
            },
            "audio": {"ducking": True},
        }
    )
    assert opts.burn_subtitles is True
    assert opts.subtitle_style.animation == "hormozi_bold"
    assert opts.subtitle_style.highlight_color == "#22D3EE"
    assert opts.subtitle_style.font_size == 56
    assert opts.broadcast_mastering is True

    opts_no_master = _build_dub_options({"audio": {"broadcast_mastering": False}})
    assert opts_no_master.broadcast_mastering is False
