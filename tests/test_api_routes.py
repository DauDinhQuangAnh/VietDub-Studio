"""FastAPI tests for the local-only api."""

import io
import json
import os
import time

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
        type(
            "FakeTask",
            (),
            {"apply_async": staticmethod(lambda args, task_id: enqueued.append(args))},
        ),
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


def test_preview_forces_gtts_and_identifies_fallback(client, monkeypatch):
    from pipeline.infrastructure import edge_tts, gtts_tts

    calls = []

    def fail_edge(*args, **kwargs):
        calls.append("edge")
        raise RuntimeError("offline")

    def fake_gtts(self, text, output_path):
        calls.append((self._pitch_scale, self._speed_scale))
        output_path.write_bytes(b"test sample")

    monkeypatch.setattr(edge_tts, "EdgeTTSSynthesizer", fail_edge)
    monkeypatch.setattr(gtts_tts.GoogleTranslateTTSSynthesizer, "synthesize", fake_gtts)
    filters = []

    def encode(p, voice_filter):
        filters.append(voice_filter)
        return p.read_bytes()

    monkeypatch.setattr(edge_tts, "_wav_to_mp3_bytes", encode)
    body = {"language": "vi", "voice": "vi-preset:tiktok_review", "rate_percent": 8, "pitch_hz": 10}
    path = "/api/meta/voice-sample"
    forced = client.post(path, json={**body, "engine": "gtts"})
    assert forced.content == b"test sample"
    assert forced.headers["X-TTS-Engine"] == "gtts"
    assert calls == [(0.870, 1.123)]
    auto = client.post(path, json=body)
    assert auto.headers["X-TTS-Engine"] == "gtts"
    assert calls[1:] == ["edge", (0.870, 1.123)]
    assert all("equalizer=f=250" in f for f in filters)
    client.post(path, json={**body, "engine": "gtts", "broadcast_mastering": False})
    assert filters[-1] is None
    assert client.post(path, json={**body, "engine": "bogus"}).status_code == 422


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
            "tts_engine": "gtts",
            "tts_voice": "vi · 0.870×",
            "tts_fallback": True,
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
    from worker.db.database_models import JobStatus

    assert client.get("/api/jobs").json()[0]["tts_engine"] is None
    api_db.job_repo().update_status(job["id"], JobStatus.DONE, stage="done")
    card = client.get("/api/jobs").json()[0]
    for key in ("tts_engine", "tts_voice", "tts_fallback"):
        assert card[key] == quality_resp.json()["metrics"][key] == report["metrics"][key]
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
    from worker.jobs.run_orchestrator import _build_dub_options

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


def _finish(client, job):
    from worker.db.database_models import JobStatus

    api_db.job_repo().update_status(job["id"], JobStatus.DONE, stage="done", error_message="old")
    out = client.storage_dir / job["id"] / "output"
    out.mkdir(exist_ok=True, parents=True)
    return out


def test_04_05_13_rerun_resets_and_disarms_before_dispatch(client, monkeypatch):
    from api.routers import job_routes

    job = _create_job(client)
    out = _finish(client, job)
    path = out.parent / "job_config.json"
    opts = json.loads(path.read_text())
    opts["tiktok"] = {"auto_publish": True, "mode": "direct"}
    path.write_text(json.dumps(opts))

    def immediate(args, task_id):
        assert (out.parent / "active_task_id.txt").read_text() == task_id
        assert not args[1]["tiktok"]["auto_publish"]

    monkeypatch.setattr(job_routes.process_video_job, "apply_async", immediate)
    res = client.post(f"/api/jobs/{job['id']}/rerun")
    assert res.status_code == 200
    data = res.json()
    assert data["progress"] == 0 and data["stage"] is None and not data["error_message"]


def test_06_07_selected_version(client, monkeypatch):
    from api.routers import tiktok_routes

    job = _create_job(client)
    jid = job["id"]
    out = _finish(client, job)
    name = "video.en.dubbed.mp4"
    (out / name).write_bytes(b"v1")
    (out / "video.en.txt").write_text("one")
    assert client.post(f"/api/jobs/{jid}/rerun").status_code == 200
    from pathlib import Path

    out = Path(api_db.job_repo().get(jid).output_dir)
    out.mkdir(exist_ok=True)
    (out / name).write_bytes(b"v2")
    (out / "video.en.txt").write_text("two")
    monkeypatch.setattr(tiktok_routes, "generate_tiktok_caption", lambda text, **kw: text)
    selection = {"version": 1, "filename": name}
    url = f"/api/tiktok/jobs/{jid}"
    assert client.post(url + "/caption", json=selection).json()["caption"] == "one"
    assert (
        client.post(url + "/publish", json={**selection, "filename": "bad.mp4"}).status_code == 404
    )
    assert client.post(url + "/publish", json={**selection, "mode": "direct"}).status_code == 422
    assert client.get(f"/api/jobs/{jid}/files/{name}?version=1").content == b"v1"


def test_17_transport_error(client, monkeypatch):
    from api.routers import job_routes

    job = _create_job(client)
    _finish(client, job)

    def offline(**kw):
        raise OSError("offline")

    monkeypatch.setattr(job_routes.process_video_job, "apply_async", offline)
    path = f"/api/jobs/{job['id']}"
    assert client.post(path + "/rerun").status_code == 503
    assert client.get(path).json()["status"] == "failed"


@pytest.mark.parametrize("enabled,fault", [(False, None), (True, "translate"), (True, "missing")])
def test_01_02_03_required_outputs(client, monkeypatch, enabled, fault):
    from types import SimpleNamespace

    from pipeline.domain.subtitle_types import SubtitleSegment
    from worker.jobs import run_orchestrator as tasks

    job = _create_job(client)
    jid = job["id"]
    seg = [SubtitleSegment(0, 1, "test")]
    monkeypatch.setattr(tasks, "JobRepository", api_db.job_repo)
    monkeypatch.setattr(
        tasks.PipelineConfig,
        "from_env",
        lambda: SimpleNamespace(device="cpu", execution_mode="CLOUD_FREE_API"),
    )
    monkeypatch.setattr(tasks.TranscriptionPipeline, "run", lambda *a, **kw: (seg, "en"))

    def translate(*args, **kwargs):
        if fault == "translate":
            raise RuntimeError("translation")
        return seg

    monkeypatch.setattr(tasks, "translate_and_export", translate)
    monkeypatch.setattr(tasks, "dub_and_export", lambda **kw: kw["out_dir"] / "missing.mp4")
    options = {"dubbing": {"enabled": enabled, "target_language": "vi"}}
    if fault:
        with pytest.raises(RuntimeError):
            tasks.run(jid, options)
    else:
        tasks.run(jid, options)
    assert client.get("/api/jobs/" + jid).json()["status"] == ("failed" if fault else "done")
    assert (client.storage_dir / jid / "output" / "video.srt").exists()


def test_08_09_10_parts_survive_two_schedules_and_rerun(client, monkeypatch):
    from types import SimpleNamespace

    from pipeline.application import schedule_manager as sm

    job = _create_job(client)
    jid = job["id"]
    out = _finish(client, job)
    name = "video.vi.dubbed.mp4"
    (out / name).write_bytes(b"v1")

    def split(video_path, out_dir, **kw):
        out_dir.mkdir(parents=True)
        part = out_dir / "part1.mp4"
        part.write_bytes(video_path.read_bytes())
        return [
            SimpleNamespace(video_path=part, subtitle_txt_path=None, label="part", total_parts=1)
        ]

    monkeypatch.setattr(sm, "split_video_into_parts", split)
    monkeypatch.setattr(sm, "generate_tiktok_caption", lambda **kw: "test")
    body = {"filename": name, "version": 1, "first_publish_at": "2050-01-01T00:00:00Z"}
    paths = [
        client.post(f"/api/schedules/job/{jid}", json=body).json()["created"][0]["video_path"]
        for _ in range(2)
    ]
    assert len(set(paths)) == 2
    assert client.post(f"/api/jobs/{jid}/rerun").status_code == 200
    from pathlib import Path

    assert all(Path(p).read_bytes() == b"v1" for p in paths)
    assert client.delete(f"/api/jobs/{jid}").status_code == 409


def test_18_19_legacy_and_preview(client, monkeypatch):
    from api.routers.job_routes import _safe_options
    from worker.jobs.run_orchestrator import _build_dub_options

    opts = _safe_options({"subtitle": {"style": {"animation": "pop_scale"}}})
    dub = _build_dub_options(opts)
    assert dub.original_music_volume == 0.95
    assert dub.subtitle_style.animation == "karaoke_pop"
    assert opts["tiktok"]["mode"] == "inbox"
    monkeypatch.setattr(
        "pipeline.infrastructure.edge_tts.synthesize_sample", lambda **kw: kw["text"].encode()
    )
    assert client.post("/api/jobs/j/subtitles/preview-tts", data={"text": "abc"}).content == b"abc"


def test_stream_upload_boundaries(tmp_path):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from api.routers.job_routes import _stream_upload

    class Broken:
        calls = 0

        def read(self, size):
            assert size == 1024**2
            self.calls += 1
            if self.calls > 1:
                raise ConnectionError
            return b"abc"

    dst = tmp_path / "clip"
    for stream, error in [
        (Broken(), ConnectionError),
        (io.BytesIO(bytes(1024**2 + 1)), HTTPException),
    ]:
        with pytest.raises(error):
            _stream_upload(SimpleNamespace(file=stream), dst, 1)
        assert not list(tmp_path.iterdir())
    _stream_upload(SimpleNamespace(file=io.BytesIO(bytes(1024**2))), dst, 1)
    assert dst.stat().st_size == 1024**2


def test_job_options_contract(client):
    from api.main import app
    from pipeline.domain.job_options import normalize_options

    assert "JobOptions" in app.openapi()["components"]["schemas"]
    raw = {
        "dubbing": {"pitch_hz": 0, "rate_percent": 0},
        "audio": {"original_music_volume": 0, "ducking": False},
    }
    data = normalize_options(raw)
    assert not data["audio"]["ducking"] and not data["audio"]["original_music_volume"]
    assert not data["dubbing"]["pitch_hz"] and not data["dubbing"]["rate_percent"]
    assert data == normalize_options(data)
    assert (
        client.post(
            "/api/jobs/batch",
            json={"urls": ["https://example.com/1"], "options": {"output": {"format": "x"}}},
        ).status_code
        == 422
    )


def _write_test_dub_track(clips, duration, sample_rate, path, **kwargs):
    import numpy as np
    import soundfile as sf

    time_axis = np.arange(round(duration * sample_rate)) / sample_rate
    sf.write(path, 0.2 * np.sin(2 * np.pi * 190 * time_axis), sample_rate)


def test_20_font_only_preserves_approved_audio_and_subtitles(client, monkeypatch):
    from collections import Counter
    from pathlib import Path
    from types import SimpleNamespace

    from pipeline.application import dubbing_workflow as dub
    from pipeline.domain.subtitle_types import SubtitleSegment
    from pipeline.infrastructure import audio_timing
    from worker.jobs import run_orchestrator as tasks

    calls = Counter()

    def transcribe(*a, **k):
        calls["stt"] += 1
        return [SubtitleSegment(0, 1, "source")], "en"

    def translate(*a, **k):
        calls["translation"] += 1
        return [SubtitleSegment(0, 1, "bản đã duyệt")]

    def synthesize(*a, **kw):
        calls["tts"] += 1
        return [(0, kw["segments"][0], Path("mock"))], True

    def mix(src, track, out, **kw):
        calls["mix"] += 1
        out.write_bytes(b"clean")

    def burn(src, ass, out, **kw):
        assert src.read_bytes() == b"clean"
        assert "bản đã duyệt" in ass.read_text(encoding="utf8")
        calls["burn"] += 1
        out.write_bytes(ass.read_bytes())

    def instrumental(src, path, **kw):
        calls["music"] += 1
        path.write_bytes(b"instrumental")
        return path

    monkeypatch.setattr(tasks.PipelineConfig, "from_env", lambda: SimpleNamespace(device="cpu"))
    monkeypatch.setattr(tasks.TranscriptionPipeline, "run", transcribe)
    monkeypatch.setattr(tasks, "translate_and_export", translate)
    monkeypatch.setattr(dub, "extract_dynamic_pronunciations", lambda *a, **k: {})
    monkeypatch.setattr(dub, "synthesize_pass", synthesize)
    monkeypatch.setattr(dub, "_total_duration", lambda *a: 3)
    monkeypatch.setattr(
        dub,
        "_plan_and_fit_clips_with_adaptive_pacing",
        lambda *a, **kw: ([], dub.plan_adaptive_pacing([1], [0], 3)),
    )
    monkeypatch.setattr(dub, "build_dub_track", _write_test_dub_track)
    monkeypatch.setattr(dub, "extract_original_instrumental", instrumental)
    monkeypatch.setattr(dub, "mux_audio_into_video", mix)
    monkeypatch.setattr(dub, "burn_subtitles", burn)
    monkeypatch.setattr(
        dub,
        "evaluate_dub_quality",
        lambda **kw: {"overall_score": 99, "grade": "S", "passed": True},
    )
    for module in (dub, audio_timing):
        monkeypatch.setattr(module, "probe_video_dimensions", lambda p: (720, 1280))
    opts = {
        "subtitle": {"burn_in": True, "style": {"font": "Arial"}},
        "audio": {"preserve_original_music": True},
    }
    jid = client.post(
        "/api/jobs", data={"options": json.dumps(opts)}, files={"file": ("a.mp4", b"video")}
    ).json()["id"]
    folder = client.storage_dir / jid

    def render():
        job_id, options = client.enqueued[-1]
        tasks.run(job_id, options)
        return (Path(api_db.job_repo().get(jid).output_dir) / "a.vi.dubbed.mp4").read_bytes()

    def change():
        response = client.post(f"/api/jobs/{jid}/recreate", json={"options": opts})
        assert response.status_code == 200, response.text
        return render()

    first = render()
    opts["subtitle"]["style"]["font"] = "Montserrat"
    second = change()
    assert b"Montserrat" in second and first != second
    assert calls == {"stt": 1, "translation": 1, "tts": 1, "mix": 1, "music": 1, "burn": 2}
    opts["audio"]["original_music_volume"] = 0.6
    change()
    assert calls["mix"] == 2 and calls["tts"] == calls["music"] == 1
    next((folder / "stage_cache").rglob("dub_track.wav")).write_bytes(b"bad")
    change()
    assert calls["tts"] == 2
    opts["dubbing"] = {"pitch_hz": 12}
    change()
    assert calls["tts"] == 3 and calls["translation"] == 1
    opts["translation"] = {"glossary": "source=nguồn"}
    change()
    assert calls["translation"] == 2 and calls["stt"] == 1
    assert (folder / "output" / "a.vi.dubbed.mp4").read_bytes() == first
    edit = f"/api/jobs/{jid}/subtitles/vi?version=6"
    source = Path(api_db.job_repo().get(jid).output_dir) / "a.vi.json"
    before = source.read_bytes()
    rows = [{"start": 0, "end": 1, "text": "bản đã duyệt EDIT"}]
    assert client.put(edit, json={"segments": rows}).json()["draft"]
    assert source.read_bytes() == before and client.get(edit).json()[0]["text"].endswith("EDIT")
    assert client.post(f"/api/jobs/{jid}/render?version=6").json()["version"] == 7
    assert b"EDIT" in render()
    opts["subtitle"]["style"]["font"] = "Arial"
    assert b"EDIT" in change()
    assert calls["translation"] == 2 and calls["stt"] == 1


def test_ngrok_preflight(client):
    origin = "https://studio.ngrok-free.app"
    res = client.options(
        "/api/jobs",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "ngrok-skip-browser-warning",
        },
    )
    assert res.headers["access-control-allow-origin"] == origin


def test_openapi_options_match_typescript_contract(client):
    from pipeline.domain.generate_options import TARGET, render
    from pipeline.domain.job_options import JobOptions

    schema = app.openapi()["components"]["schemas"]
    assert set(schema["JobOptions"]["properties"]) == set(JobOptions.model_fields)
    if TARGET.is_file():
        assert TARGET.read_text(encoding="utf8") == render()


def test_api_progress_for_translation_batches(client):
    from worker.db.database_models import JobStatus

    job = _create_job(client)
    jid = job["id"]
    api_db.job_repo().update_status(jid, JobStatus.RUNNING, stage="translate")
    folder = client.storage_dir / jid / "output" / "_logs"
    folder.mkdir(parents=True, exist_ok=True)
    stages = []
    progress_file = folder / "translation.json"
    base_ns = time.time_ns()
    for step, n in enumerate((0, 20, 40, 60, 65)):
        label = f"Dịch {n}/65 câu"
        progress_file.write_text(json.dumps({"label": label, "done": n, "total": 65}))
        # Nhan "Dich 20/65" va "Dich 40/65" dai bang nhau, ghi lien trong 1 tick mtime cua
        # Windows -> cache (mtime, size) tuong tep chua doi. Dat mtime tang dan nhu khi chay that.
        stamp = base_ns + (step + 1) * 1_000_000_000
        os.utime(progress_file, ns=(stamp, stamp))
        data = client.get("/api/jobs/" + jid).json()
        assert data["stage_label"] == label and data["stage"] == "translate"
        stages.append(data["progress"])
    assert all(a < b for a, b in zip(stages, stages[1:], strict=False))
    assert stages[-1] < 1


def test_21_hook_prepared_source_reuses_stage_cache(client, monkeypatch):
    from collections import Counter
    from pathlib import Path
    from types import SimpleNamespace

    from pipeline.application import dubbing_workflow as dub
    from pipeline.domain.subtitle_types import SubtitleSegment
    from pipeline.infrastructure import audio_timing
    from pipeline.infrastructure import media_hook as mh
    from worker.jobs import run_orchestrator as tasks

    calls = Counter()
    seen = {"stt": [], "identity": [], "tts_first": [], "durations": {}, "mix": [], "music": []}

    def transcribe(_self, path, **kw):
        calls["stt"] += 1
        seen["stt"].append(Path(path).name)
        return [SubtitleSegment(2.35, 4, "source")], "en"

    def translate(*a, **k):
        calls["translation"] += 1
        seen["identity"].append(k["identity"])
        return [SubtitleSegment(2.35, 4, "bản đã duyệt")]

    def synthesize(*a, **kw):
        calls["tts"] += 1
        seen["tts_first"].append(kw["segments"][0].text)
        return [(0, kw["segments"][0], Path("mock"))], True

    def mix(src, track, out, **kw):
        calls["mix"] += 1
        seen["mix"].append(src.read_bytes())
        out.write_bytes(b"clean")

    def burn(src, ass, out, **kw):
        calls["burn"] += 1
        out.write_bytes(ass.read_bytes())

    def instrumental(src, path, **kw):
        calls["music"] += 1
        seen["music"].append(src.read_bytes())
        path.write_bytes(b"instrumental")
        return path

    def render_prepared(src, out, info, **kw):
        calls["hook_render"] += 1
        seen["durations"][out.name] = kw["teaser_duration"] + kw["main_end"] - kw["main_start"]
        out.write_bytes(f"prepared {kw['badge_text']}".encode())
        return out

    def probe(path):
        if Path(path).name in seen["durations"]:
            return mh.MediaInfo(seen["durations"][Path(path).name])
        return mh.MediaInfo(30.0, 720, 1280, "30/1", "yuv420p", True, 44100, 2)

    def stt_audio(video, out, mute):
        assert mute == 2.2
        out.write_bytes(b"wav")
        return out

    monkeypatch.setattr(mh, "probe_media_info", probe)
    monkeypatch.setattr(mh, "detect_leading_silence", lambda p: 1.65)
    monkeypatch.setattr(mh, "scene_scores", lambda *a: [])
    monkeypatch.setattr(mh, "audio_energy", lambda *a: [])
    monkeypatch.setattr(mh, "scene_cut_near", lambda *a: None)
    monkeypatch.setattr(mh, "render_prepared_source", render_prepared)
    monkeypatch.setattr(mh, "build_stt_audio", stt_audio)
    monkeypatch.setattr(tasks.PipelineConfig, "from_env", lambda: SimpleNamespace(device="cpu"))
    monkeypatch.setattr(tasks.TranscriptionPipeline, "run", transcribe)
    monkeypatch.setattr(tasks, "translate_and_export", translate)
    monkeypatch.setattr(dub, "extract_dynamic_pronunciations", lambda *a, **k: {})
    monkeypatch.setattr(dub, "synthesize_pass", synthesize)
    monkeypatch.setattr(dub, "_total_duration", lambda *a: 3)
    monkeypatch.setattr(
        dub,
        "_plan_and_fit_clips_with_adaptive_pacing",
        lambda *a, **kw: ([], dub.plan_adaptive_pacing([1], [0], 3)),
    )
    monkeypatch.setattr(dub, "build_dub_track", _write_test_dub_track)
    monkeypatch.setattr(dub, "extract_original_instrumental", instrumental)
    monkeypatch.setattr(dub, "mux_audio_into_video", mix)
    monkeypatch.setattr(dub, "burn_subtitles", burn)
    monkeypatch.setattr(
        dub,
        "evaluate_dub_quality",
        lambda **kw: {"overall_score": 99, "grade": "S", "passed": True},
    )
    for module in (dub, audio_timing):
        monkeypatch.setattr(module, "probe_video_dimensions", lambda p: (720, 1280))
    opts = {
        "source": {"trim_end_seconds": 5},
        "subtitle": {"burn_in": True, "style": {"font": "Arial"}},
        "audio": {"preserve_original_music": True},
        "hook": {
            "trim_leading_silence": True,
            "teaser_mode": "auto",
            "teaser_badge_text": "A",
            "verbal_hook_mode": "custom",
            "verbal_hook_text": "Câu hook thử",
        },
    }
    jid = client.post(
        "/api/jobs", data={"options": json.dumps(opts)}, files={"file": ("a.mp4", b"video")}
    ).json()["id"]
    folder = client.storage_dir / jid

    def render():
        job_id, options = client.enqueued[-1]
        tasks.run(job_id, options)
        return (Path(api_db.job_repo().get(jid).output_dir) / "a.vi.dubbed.mp4").read_bytes()

    def change():
        response = client.post(f"/api/jobs/{jid}/recreate", json={"options": opts})
        assert response.status_code == 200, response.text
        return render()

    first = render()
    assert "Câu hook thử".encode() in first
    subs = json.loads((Path(api_db.job_repo().get(jid).output_dir) / "a.vi.json").read_bytes())
    assert [(r["start"], r["end"], r["text"]) for r in subs] == [
        (0.0, 2.2, "Câu hook thử"),  # doc tren teaser [0, L)
        (2.35, 4, "bản đã duyệt"),  # cau 1 giu nguyen moc, khong bi de
    ]
    assert len(seen["stt"]) == 1 and seen["stt"][0].endswith("_hook_stt.wav")
    assert seen["tts_first"] == ["Câu hook thử"]
    original = Path(api_db.job_repo().get(jid).input_path)
    assert original.read_bytes() == b"video"  # video goc khong bi ghi de
    assert not list(folder.glob("_trimmed_*"))  # tep tam da don, ban dung nam trong stage_cache
    assert seen["mix"] == seen["music"] == [b"prepared A"]  # moi lop chung 1 timeline
    # Trinh sua phu de xem tren ban da dung (cung timeline voi phu de), khong phai ban goc.
    assert client.get(f"/api/jobs/{jid}/preview-source").content == b"prepared A"
    assert client.get(f"/api/jobs/{jid}/original").content == b"video"
    listed = client.get(f"/api/jobs/{jid}/files").json()["subtitles"]
    assert "hook_source.txt" not in [f["name"] for group in listed for f in group["files"]]
    assert calls == {
        "stt": 1,
        "translation": 1,
        "tts": 1,
        "mix": 1,
        "music": 1,
        "burn": 1,
        "hook_render": 1,
    }
    opts["hook"]["teaser_badge_text"] = "B"
    change()  # chi doi chu noi: dung lai nhan dien, ban dich, giong, nhac tach
    assert calls["hook_render"] == 2 and calls["mix"] == 2 and calls["burn"] == 2
    assert calls["stt"] == calls["translation"] == calls["tts"] == calls["music"] == 1
    assert seen["mix"][-1] == b"prepared B"
    assert client.get(f"/api/jobs/{jid}/preview-source?version=2").content == b"prepared B"
    assert client.get(f"/api/jobs/{jid}/preview-source?version=1").content == b"prepared A"
    opts["subtitle"]["style"]["font"] = "Montserrat"
    assert b"Montserrat" in change()  # chi doi font: van nhanh nhu cu
    assert calls["hook_render"] == 2 and calls["mix"] == 2 and calls["burn"] == 3
    opts["hook"]["verbal_hook_text"] = "Câu hook mới"
    assert "Câu hook mới".encode() in change()
    assert calls["stt"] == 1 and calls["music"] == 1 and calls["hook_render"] == 2
    assert seen["identity"][0] == seen["identity"][-1]  # dot dich Gemini dung chung khoa
    assert seen["tts_first"][-1] == "Câu hook mới"
    opts.pop("hook")
    opts["source"] = {}
    last = change()  # tat hook: quay ve khoa nguon cu, nhan dien lai tren video goc
    assert calls["stt"] == 2 and calls["hook_render"] == 2
    assert seen["stt"][-1] == original.name and b"hook" not in last.lower()
    assert seen["mix"][-1] == seen["music"][-1] == b"video"
    assert client.get(f"/api/jobs/{jid}/preview-source").content == b"video"
    assert client.get(f"/api/jobs/{jid}/preview-source?version=1").content == b"prepared A"


def test_channel_snapshot_replacement_requires_revision(client):
    url = "/api/analytics"
    snapshot = {"day": "2026-01-01", "data": {"kind": "channel", "followers": 2150}}
    first = client.put(url, json=snapshot)
    assert first.status_code == 200
    rev = first.json()["revision"]
    assert client.put(url, json=snapshot).status_code == 409
    snapshot["revision"] = rev
    snapshot["data"]["followers"] = 2200
    fresh = client.put(url, json=snapshot).json()
    assert client.get(url).json() == [fresh]
    assert fresh["data"]["followers"] == 2200
    assert client.delete(f"{url}/{rev}").status_code == 409
    assert client.delete(f"{url}/{fresh['revision']}").status_code == 200
    assert client.put(url, json=snapshot).status_code == 409
    assert client.get(url).json() == []


def test_analytics_video_by_version_and_product(client):
    job = _create_job(client)
    out = _finish(client, job)
    url = "/api/analytics"
    product = {"name": "Cable", "clicks": 25, "orders": 2, "commission": 35000}
    data = {
        "kind": "video",
        "job_id": job["id"],
        "version": 1,
        "views": 5000,
        "follows": 63,
        "products": [product],
    }
    snapshot = {"day": "2026-01-02", "data": data}
    assert client.put(url, json=snapshot).status_code == 422
    (out / "video.vi.dubbed.mp4").write_bytes(b"fake")
    assert client.put(url, json={**snapshot, "data": {**data, "version": 42}}).status_code == 404
    assert client.put(url, json=snapshot).status_code == 200
    assert client.put(url, json={**snapshot, "day": "2026-01-03"}).status_code == 200
    assert client.put(url, json={**snapshot, "day": "2099-01-01"}).status_code == 422
    for bad in [
        {"views": -1},
        {"follows": 1.4},
        {"products": [product, {**product, "name": " cable "}]},
        {"products": [{**product, "commission": -10}]},
    ]:
        assert client.put(url, json={**snapshot, "data": {**data, **bad}}).status_code == 422
    assert client.delete(f"/api/jobs/{job['id']}").status_code == 200
    history = client.get(url).json()
    assert [r["day"] for r in history] == ["2026-01-03", "2026-01-02"]
    assert all(r["title"] == job["filename"] and r["data"] == data for r in history)
