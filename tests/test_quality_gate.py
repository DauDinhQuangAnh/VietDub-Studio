"""Unit tests cho Automated Output Quality Gate (v3)."""

import json
from pathlib import Path

from pipeline.application.pacing_engine import ClipPlacement, PacingStats
from pipeline.application.quality_gate import (
    QUALITY_REPORT_FILENAME,
    evaluate_dub_quality,
    write_quality_report,
)
from pipeline.domain.subtitle_types import SubtitleSegment


def _sample_segments() -> list[SubtitleSegment]:
    return [
        SubtitleSegment(start=0.0, end=3.0, text="Xin chào mọi người đến với kênh công nghệ."),
        SubtitleSegment(start=3.0, end=6.5, text="Hôm nay chúng ta tìm hiểu về chip ASIC và AI."),
        SubtitleSegment(start=6.5, end=10.0, text="Cổ phiếu Đài Loan và NVIDIA đang tăng mạnh."),
    ]


def _sample_placements() -> list[ClipPlacement]:
    return [
        ClipPlacement(0, 0.0, 2.8, None, 1.0, 0.0, False),
        ClipPlacement(1, 3.0, 3.8, 3.44, 1.105, 0.0, False),
        ClipPlacement(2, 6.5, 3.4, None, 1.0, 0.0, False),
    ]


def test_quality_gate_scores_perfect_broadcast_dub_grade_s():
    stats = PacingStats(
        base_tempo=1.0,
        avg_tempo=1.035,
        max_tempo_used=1.105,
        speech_density_ratio=1.01,
        nudged_count=0,
        overflow_count=0,
    )
    report = evaluate_dub_quality(
        segments=_sample_segments(),
        placements=_sample_placements(),
        pacing_stats=stats,
        tts_engine="edge",
        prevent_overlap=True,
        total_duration=10.0,
        pronunciation_map={"AI": "ây ai", "NVIDIA": "en vi đi a"},
        volume_stats=(-14.8, -1.5),
    )

    assert report["available"] is True
    assert report["schema_version"] == 1
    assert report["overall_score"] == 100
    assert report["grade"] == "S"
    assert report["passed"] is True
    assert report["metrics"]["overlap_pct"] == 0.0
    assert report["metrics"]["broken_endings"] == 0
    assert report["metrics"]["pron_false_positives"] == 0
    assert report["metrics"]["mean_volume_db"] == -14.8
    assert report["metrics"]["max_volume_db"] == -1.5
    assert len(report["checks"]) == 8
    assert all(c["passed"] is True for c in report["checks"])


def test_quality_gate_allows_real_static_domain_glossary_without_false_alarm():
    from pipeline.application.pronunciation import resolve_pronunciation_glossary

    glossary = resolve_pronunciation_glossary("vi", "", ["it", "hardware"])
    report = evaluate_dub_quality(
        segments=_sample_segments(),
        placements=_sample_placements(),
        tts_engine="edge",
        total_duration=10.0,
        pronunciation_map=glossary,
        volume_stats=(-16.0, -1.5),
    )

    assert report["metrics"]["pron_false_positives"] == 0
    assert report["passed"] is True


def test_quality_gate_fails_on_broken_clause_and_vietnamese_pron_false_positive():
    segs = [
        SubtitleSegment(start=0.0, end=4.0, text="Nhất là Broadcom"),
        SubtitleSegment(start=4.0, end=8.0, text="đang dẫn đầu thị trường chip AI."),
    ]
    placements = [
        ClipPlacement(0, 0.0, 3.8, None, 1.0, 0.0, False),
        ClipPlacement(1, 4.0, 3.8, None, 1.0, 0.0, False),
    ]
    report = evaluate_dub_quality(
        segments=segs,
        placements=placements,
        tts_engine="edge",
        total_duration=8.0,
        pronunciation_map={"Loan": "lô-an", "AI": "ây ai"},
        volume_stats=(-15.0, -1.2),
    )

    assert report["metrics"]["broken_endings"] == 1
    assert report["metrics"]["pron_false_positives"] >= 1
    assert report["passed"] is False


def test_quality_gate_excludes_hard_cut_end_boundary_overflow():
    segs = [
        SubtitleSegment(start=0.0, end=58.3, text="Phần nội dung chính hoàn chỉnh."),
        SubtitleSegment(start=58.3, end=60.0, text="Đoạn cuối bị cắt cứng ở mốc 60 giây."),
    ]
    placements = [
        ClipPlacement(0, 0.0, 56.0, None, 1.0, 0.0, False),
        ClipPlacement(1, 58.3, 3.2, 1.94, 1.65, 0.0, True),
    ]
    report = evaluate_dub_quality(
        segments=segs,
        placements=placements,
        tts_engine="edge",
        total_duration=60.0,
        volume_stats=(-15.2, -1.5),
    )

    assert report["metrics"]["overflow_count"] == 0
    assert report["passed"] is True


def test_write_quality_report_writes_valid_json(tmp_path: Path):
    report = evaluate_dub_quality(
        segments=_sample_segments(),
        placements=_sample_placements(),
        total_duration=10.0,
        volume_stats=(-15.0, -1.5),
    )
    path = write_quality_report(report, tmp_path)

    assert path == tmp_path / QUALITY_REPORT_FILENAME
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["overall_score"] == report["overall_score"]
    assert loaded["grade"] == report["grade"]
    assert loaded["available"] is True
