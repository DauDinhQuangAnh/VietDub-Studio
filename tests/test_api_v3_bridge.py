"""Pure-Python unit tests for VietDub-Studio v3 API helpers and wiring.

These tests intentionally avoid importing SQLAlchemy so they run reliably on
Windows hosts (Smart App Control) as well as Linux/Docker CI.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

from pipeline.application.job_helpers import (
    MAX_BATCH_URLS,
    QUALITY_REPORT_FILENAME,
    build_batch_job_options,
    is_valid_media_url,
    normalize_batch_urls,
    read_quality_report,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_normalize_batch_urls_strips_drops_empty_and_dedupes():
    raw = [
        "  https://www.youtube.com/watch?v=aaa  ",
        "",
        "   ",
        "https://youtu.be/bbb",
        "https://www.youtube.com/watch?v=aaa",
        "\thttps://youtu.be/ccc\n",
    ]
    assert normalize_batch_urls(raw) == [
        "https://www.youtube.com/watch?v=aaa",
        "https://youtu.be/bbb",
        "https://youtu.be/ccc",
    ]


def test_is_valid_media_url():
    assert is_valid_media_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert is_valid_media_url("http://example.com/video.mp4")
    assert not is_valid_media_url("invalid-link")
    assert not is_valid_media_url("ftp://example.com/video.mp4")
    assert not is_valid_media_url("https://")
    assert not is_valid_media_url("javascript:alert(1)")
    assert not is_valid_media_url("")


def test_build_batch_job_options_deep_copies_and_preserves_v3_settings():
    base_options = {
        "source": {
            "source_language": "zh",
            "download": {"quality": "1080p", "url": "https://old.example/video"},
        },
        "dubbing": {"enabled": True, "target_language": "vi", "voice": "vi-preset:tiktok_review"},
        "subtitle": {
            "burn_in": True,
            "style": {
                "animation": "karaoke_pop",
                "highlight_color": "#FACC15",
                "font_size": 52,
            },
        },
        "audio": {"original_volume": 0.12, "dub_volume": 1.0, "ducking": True},
        "tiktok": {"auto_publish": True, "convert_vertical": True},
    }

    url_a = "https://www.youtube.com/watch?v=videoA"
    url_b = "https://www.youtube.com/watch?v=videoB"
    opts_a = build_batch_job_options(base_options, url_a)
    opts_b = build_batch_job_options(base_options, url_b)

    assert opts_a["source"]["input_mode"] == "download"
    assert opts_a["source"]["source_language"] == "zh"
    assert opts_a["source"]["download"] == {"url": url_a, "quality": "1080p", "title": None}
    assert opts_b["source"]["download"] == {"url": url_b, "quality": "1080p", "title": None}
    assert opts_a["subtitle"]["style"]["animation"] == "karaoke_pop"
    assert opts_a["subtitle"]["style"]["highlight_color"] == "#FACC15"
    assert opts_a["tiktok"]["convert_vertical"] is True

    # Mutating one batch copy must not affect base_options or sibling copies.
    opts_a["subtitle"]["style"]["animation"] = "neon_glow"
    assert base_options["subtitle"]["style"]["animation"] == "karaoke_pop"
    assert opts_b["subtitle"]["style"]["animation"] == "karaoke_pop"


def test_build_batch_job_options_defaults_quality_to_best():
    opts = build_batch_job_options({}, "https://youtu.be/xyz")
    assert opts == {
        "source": {
            "input_mode": "download",
            "download": {"url": "https://youtu.be/xyz", "quality": "best", "title": None},
        }
    }
    assert MAX_BATCH_URLS == 15


def test_read_quality_report_handles_missing_invalid_and_valid(tmp_path: Path):
    assert read_quality_report(tmp_path) == {"available": False}

    report_file = tmp_path / QUALITY_REPORT_FILENAME
    report_file.write_text("{broken json", encoding="utf-8")
    assert read_quality_report(tmp_path) == {"available": False}

    report_file.write_text("[]", encoding="utf-8")
    assert read_quality_report(tmp_path) == {"available": False}

    payload = {
        "schema_version": 1,
        "overall_score": 96,
        "grade": "S",
        "passed": True,
        "metrics": {"avg_tempo": 1.15, "overlap_pct": 0.0},
        "checks": [
            {"name": "overlap_pct", "passed": True, "value": 0.0, "target": "0%"},
        ],
    }
    report_file.write_text(json.dumps(payload), encoding="utf-8")
    loaded = read_quality_report(tmp_path)
    assert loaded["available"] is True
    assert loaded["overall_score"] == 96
    assert loaded["grade"] == "S"
    assert loaded["passed"] is True
    assert loaded["metrics"]["avg_tempo"] == 1.15


def test_v3_api_and_worker_modules_parse_cleanly():
    files = [
        REPO_ROOT / "api" / "api_schemas.py",
        REPO_ROOT / "pipeline" / "application" / "job_helpers.py",
        REPO_ROOT / "worker" / "jobs" / "run_orchestrator.py",
        REPO_ROOT / "api" / "routers" / "catalog_routes.py",
        REPO_ROOT / "api" / "routers" / "job_routes.py",
        REPO_ROOT / "worker" / "jobs" / "job_tasks.py",
    ]
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        assert isinstance(tree, ast.Module)
