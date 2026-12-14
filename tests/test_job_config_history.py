"""Unit tests cho lich su cau hinh job, tom tat cau hinh va chuoi phien ban tao lai."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pipeline.application.job_helpers import (
    attach_lineage_meta,
    collect_related_versions,
    read_job_config,
    summarize_job_config,
)


@dataclass
class _FakeJob:
    id: str
    filename: str
    output_dir: str
    status: str
    created_at: datetime


def _sample_options() -> dict:
    return {
        "execution_mode": "CLOUD_FREE_API",
        "source": {
            "input_mode": "download",
            "source_language": "zh",
            "trim_seconds": 120,
            "download": {
                "url": "https://www.youtube.com/watch?v=UFITz4CQmB8",
                "quality": "1080p",
                "title": "5 phút hiểu AI Agent",
            },
        },
        "dubbing": {
            "enabled": True,
            "target_language": "vi",
            "voice": "vi-preset:tiktok_review",
            "rate_percent": 5,
            "pitch_hz": -2,
            "custom_voice_id": None,
        },
        "translation": {
            "glossary": "大模型 = mô hình ngôn ngữ lớn",
            "pronunciation": "ASIC = ây xích",
            "pronunciation_domains": ["it", "hardware"],
            "max_chars_per_line": 42,
            "max_lines": 2,
        },
        "subtitle": {
            "burn_in": True,
            "style": {
                "font": "Be Vietnam Pro",
                "font_size": 52,
                "text_color": "#FFFFFF",
                "background_color": "#000000",
                "outline_width": 2,
                "position_x": 50,
                "position_y": 80,
                "opaque_box": False,
                "animation": "karaoke_pop",
                "highlight_color": "#FACC15",
                "box_width_pct": 88,
                "font_weight": "bold",
                "italic": False,
                "uppercase": True,
            },
        },
        "audio": {
            "original_volume": 0.12,
            "dub_volume": 1.05,
            "ducking": True,
            "broadcast_mastering": True,
        },
        "output": {"format": "mp4", "quality": "high"},
        "tiktok": {
            "auto_publish": True,
            "mode": "inbox",
            "privacy_level": "SELF_ONLY",
            "convert_vertical": True,
        },
    }


def test_read_and_summarize_job_config(tmp_path: Path) -> None:
    opts = _sample_options()
    (tmp_path / "job_config.json").write_text(
        json.dumps(opts, ensure_ascii=False), encoding="utf-8"
    )

    loaded = read_job_config(tmp_path)
    assert loaded is not None
    summary = summarize_job_config(loaded)
    assert summary is not None
    assert summary["execution_mode"] == "CLOUD_FREE_API"
    assert summary["input_mode"] == "download"
    assert summary["source_url"] == "https://www.youtube.com/watch?v=UFITz4CQmB8"
    assert summary["source_language"] == "zh"
    assert summary["target_language"] == "vi"
    assert summary["trim_seconds"] == 120
    assert summary["voice"] == "vi-preset:tiktok_review"
    assert summary["burn_in"] is True
    assert summary["subtitle_animation"] == "karaoke_pop"
    assert summary["subtitle_font"] == "Be Vietnam Pro"
    assert summary["subtitle_font_size"] == 52
    assert summary["subtitle_box_width_pct"] == 88.0
    assert summary["broadcast_mastering"] is True
    assert summary["tiktok_auto_publish"] is True
    assert summary["tiktok_mode"] == "inbox"


def test_read_job_config_missing_returns_none(tmp_path: Path) -> None:
    assert read_job_config(tmp_path) is None
    assert summarize_job_config(None) is None


def test_attach_lineage_and_collect_multi_generation_versions(tmp_path: Path) -> None:
    t0 = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
    v1_opts = _sample_options()
    v2_opts = attach_lineage_meta(
        {**v1_opts, "subtitle": {**v1_opts["subtitle"], "burn_in": False}},
        parent_job_id="job-1",
        parent_filename="ai_agent.mp4",
        parent_options=v1_opts,
    )
    v3_opts = attach_lineage_meta(
        {**v2_opts, "dubbing": {**v2_opts["dubbing"], "voice": "vi-preset:podcast"}},
        parent_job_id="job-2",
        parent_filename="ai_agent.mp4",
        parent_options=v2_opts,
    )

    assert v2_opts["meta"]["root_job_id"] == "job-1"
    assert v2_opts["meta"]["parent_job_id"] == "job-1"
    assert v2_opts["meta"]["version"] == 2
    assert v3_opts["meta"]["root_job_id"] == "job-1"
    assert v3_opts["meta"]["parent_job_id"] == "job-2"
    assert v3_opts["meta"]["version"] == 3

    # Write configs on disk to verify end-to-end collection
    configs = {"job-1": v1_opts, "job-2": v2_opts, "job-3": v3_opts, "other": _sample_options()}
    jobs: list[_FakeJob] = []
    for idx, (jid, cfg) in enumerate(configs.items()):
        jdir = tmp_path / jid
        (jdir / "output").mkdir(parents=True)
        (jdir / "job_config.json").write_text(json.dumps(cfg), encoding="utf-8")
        jobs.append(
            _FakeJob(
                id=jid,
                filename=f"{jid}.mp4",
                output_dir=str(jdir / "output"),
                status="done",
                created_at=t0 + timedelta(minutes=idx * 5),
            )
        )

    versions = collect_related_versions("job-2", v2_opts, jobs)
    assert [v["job_id"] for v in versions] == ["job-1", "job-2", "job-3"]
    assert [v["version"] for v in versions] == [1, 2, 3]
    assert versions[1]["is_current"] is True
    assert versions[0]["is_current"] is False
    assert versions[2]["config_summary"]["voice"] == "vi-preset:podcast"
