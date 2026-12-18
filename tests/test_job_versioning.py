"""Unit tests cho in-place job versioning (v1, v2, v3 trong cung 1 job) va pitch profile."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pipeline.application.job_versioning import (
    compute_config_changes,
    finalize_active_version,
    get_active_version_number,
    get_version_count,
    list_job_versions,
    prepare_new_job_version,
    resolve_version_paths,
)
from pipeline.infrastructure.edge_tts import resolve_voice_profile


def _make_cfg(pitch_hz: int = 0, burn_in: bool = False, font: str = "Be Vietnam Pro") -> dict:
    return {
        "execution_mode": "CLOUD_FREE_API",
        "source": {"input_mode": "upload", "source_language": "zh"},
        "dubbing": {
            "enabled": True,
            "target_language": "vi",
            "voice": "vi-VN-NamMinhNeural",
            "rate_percent": 0,
            "pitch_hz": pitch_hz,
        },
        "translation": {"pronunciation_domains": ["it"], "max_chars_per_line": 42, "max_lines": 2},
        "subtitle": {
            "burn_in": burn_in,
            "style": {
                "font": font,
                "font_size": 48,
                "animation": "karaoke_pop" if burn_in else "classic",
                "highlight_color": "#FACC15",
                "box_width_pct": 84,
            },
        },
        "audio": {
            "original_volume": 0.12,
            "dub_volume": 1.0,
            "ducking": True,
            "broadcast_mastering": True,
        },
        "output": {"format": "mp4", "quality": "balanced"},
    }


def test_legacy_v4_without_manifest_keeps_its_number_and_output(tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    (out / "demo.mp4").write_bytes(b"video")
    cfg = {**_make_cfg(), "meta": {"version": 4}}
    (tmp_path / "job_config.json").write_text(json.dumps(cfg), encoding="utf8")
    created = datetime.now(UTC)

    def listing():
        return list_job_versions(
            tmp_path,
            out,
            job_id="test",
            filename="demo.mp4",
            active_status="done",
            active_created_at=created,
        )

    (current,) = listing()
    assert current["version"] == 4 and current["is_current"] and current["is_latest"]
    assert current["has_video"] and resolve_version_paths(tmp_path, out, 4)[2] == out
    v, _ = prepare_new_job_version(
        tmp_path,
        out,
        current_status="done",
        current_created_at=created,
        filename="demo.mp4",
        new_options=_make_cfg(),
    )
    assert v == 5
    assert resolve_version_paths(tmp_path, out, 4)[2] == out
    assert [row["version"] for row in listing()] == [4, 5]
    assert listing()[0]["has_video"]


def test_in_place_versioning_snapshots_v1_and_creates_v2(tmp_path: Path) -> None:
    job_dir = tmp_path / "job-abc"
    out_dir = job_dir / "output"
    out_dir.mkdir(parents=True)
    (out_dir / "tts_cache").mkdir()
    (out_dir / "tts_cache" / "cached.wav").write_bytes(b"wav")

    cfg_v1 = _make_cfg(pitch_hz=0, burn_in=False)
    (job_dir / "job_config.json").write_text(json.dumps(cfg_v1), encoding="utf-8")
    (job_dir / "job_logs.jsonl").write_text(
        '{"stage":"done","message":"v1 done"}\n', encoding="utf-8"
    )
    (out_dir / "demo.vi.dubbed.mp4").write_bytes(b"v1-video-bytes")

    assert get_active_version_number(job_dir) == 1
    assert get_version_count(job_dir) == 1

    cfg_v2 = _make_cfg(pitch_hz=10, burn_in=True, font="Montserrat")
    next_v, updated = prepare_new_job_version(
        job_dir,
        out_dir,
        current_status="done",
        current_created_at=datetime(2026, 12, 13, 10, 0, tzinfo=UTC),
        filename="demo.mp4",
        new_options=cfg_v2,
    )

    assert next_v == 2
    assert updated["meta"]["version"] == 2
    assert get_active_version_number(job_dir) == 2
    assert get_version_count(job_dir) == 2
    assert (out_dir / "demo.vi.dubbed.mp4").read_bytes() == b"v1-video-bytes"
    assert (out_dir / "tts_cache" / "cached.wav").exists()
    assert not (job_dir / "versions" / "v1" / "output").exists()
    out_dir = job_dir / "output_v2"
    out_dir.mkdir()
    # Simulate v2 finishing
    (out_dir / "demo.vi.dubbed.mp4").write_bytes(b"v2-video-bytes")
    finalize_active_version(job_dir, out_dir, status="done")

    v1_num, _, v1_out, _ = resolve_version_paths(job_dir, out_dir, 1)
    v2_num, _, v2_out, _ = resolve_version_paths(job_dir, out_dir, 2)
    assert v1_num == 1 and (v1_out / "demo.vi.dubbed.mp4").read_bytes() == b"v1-video-bytes"
    assert v2_num == 2 and (v2_out / "demo.vi.dubbed.mp4").read_bytes() == b"v2-video-bytes"

    versions = list_job_versions(
        job_dir,
        out_dir,
        job_id="job-abc",
        filename="demo.mp4",
        active_status="done",
        active_created_at=datetime(2026, 12, 13, 10, 0, tzinfo=UTC),
        selected_version=2,
    )
    assert [v["version"] for v in versions] == [1, 2]
    assert versions[1]["is_latest"] is True
    assert any("+10Hz" in c for c in versions[1]["changes"])
    assert any("Phụ đề cứng" in c for c in versions[1]["changes"])


def test_resolve_voice_profile_respects_positive_pitch_on_fallback() -> None:
    voice, rate, pitch, gtts_p0, _ = resolve_voice_profile("vi-VN-NamMinhNeural", 0, 0)
    _, _, pitch10, gtts_p10, _ = resolve_voice_profile("vi-VN-NamMinhNeural", 0, 10)
    assert voice == "vi-VN-NamMinhNeural"
    assert rate == 0 and pitch == 0 and pitch10 == 10
    # +10Hz van nhich nhe tong gTTS nhung khong bao gio day giong nu goc (~210 Hz) len lai.
    assert gtts_p10 > gtts_p0
    assert 0.80 < gtts_p10 < 0.90


def test_compute_config_changes_detects_diffs() -> None:
    diffs = compute_config_changes(_make_cfg(0, False), _make_cfg(10, True, "Oswald"))
    assert any("Cao độ" in d for d in diffs)
    assert any("Phụ đề cứng" in d for d in diffs)
    assert any("Oswald" in d for d in diffs)
