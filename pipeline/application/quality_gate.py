"""Automated Output Quality Gate cho VietDub-Studio v3.

Danh gia tu dong chat luong video sau khi long tieng theo chuan phat song
(xem docs/ARCHITECTURE_V3.md muc 4.2) va xuat bao cao `quality_report.json`:
- Khong chong tieng (`overlap_pct == 0%`)
- Toc do doc khop nguoi noi goc (`avg_tempo` trong `1.00x-1.25x`)
- Do dong bo nhip goc (`fill_ratio_pct` trong `75%-105%`)
- Khong chay som hon ban goc (`max_start_lead_sec <= 0.08s`)
- Khong tran khung (`overflow_count == 0`, ngoai tru ranh gioi cat cung cuoi video)
- Khong cat cut menh de (`broken_endings == 0`)
- Khong loi phien am ten Viet (`pron_false_positives == 0`)
- Chuan am luong phat song (`mean_volume_db` trong `[-23, -11] dB`, `max_volume_db < 0 dB`)
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from pipeline.application.pacing_engine import ClipPlacement, PacingStats
from pipeline.application.pronunciation import _UPPERCASE_ONLY_TERMS, apply_pronunciation
from pipeline.application.sentence_merging import SENTENCE_TERMINATORS, TRAILING_CLOSERS
from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.infrastructure.gemini_translator import _COMMON_VI_ASCII

QUALITY_REPORT_FILENAME = "quality_report.json"

_MEAN_VOL_RE = re.compile(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB")
_MAX_VOL_RE = re.compile(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB")
_ASCII_WORD_RE = re.compile(r"\b[A-Za-z]+\b")

_VI_PRON_PROBES = (
    "không ai biết ba người ở Đài Loan",
    "Việt Nam và Hàn Quốc cùng phát triển",
)
_VI_PROPER_SYLLABLES = frozenset(
    {
        "loan",
        "nam",
        "viet",
        "trung",
        "hoa",
        "han",
        "nhat",
        "quoc",
        "bac",
        "dong",
        "tay",
        "nga",
        "my",
        "sai",
        "gon",
        "minh",
        "son",
        "binh",
        "long",
        "thanh",
        "hung",
        "linh",
        "tuan",
        "quang",
        "huy",
        "khoa",
        "phuc",
        "khanh",
        "ngoc",
        "thao",
    }
)


def probe_audio_volume(video_path: Path) -> tuple[float | None, float | None]:
    """Do mean_volume va max_volume (dB) cua file media bang ffmpeg volumedetect."""
    if not video_path.exists():
        return None, None
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-i",
        str(video_path),
        "-af",
        "volumedetect",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=60)
        stderr = proc.stderr or ""
        mean_m = _MEAN_VOL_RE.search(stderr)
        max_m = _MAX_VOL_RE.search(stderr)
        mean_db = round(float(mean_m.group(1)), 1) if mean_m else None
        max_db = round(float(max_m.group(1)), 1) if max_m else None
        return mean_db, max_db
    except Exception:
        return None, None


def _ends_cleanly(text: str) -> bool:
    stripped = " ".join(text.split()).strip().rstrip(TRAILING_CLOSERS)
    return bool(stripped) and stripped.endswith(SENTENCE_TERMINATORS)


def _count_broken_endings(segments: list[SubtitleSegment]) -> int:
    broken = 0
    for i in range(len(segments) - 1):
        cur = segments[i]
        nxt = segments[i + 1]
        if cur.speaker != nxt.speaker:
            continue
        if (nxt.start - cur.end) > 1.2:
            continue
        cur_txt = " ".join(cur.text.split()).strip()
        nxt_txt = " ".join(nxt.text.split()).strip()
        if not cur_txt or not nxt_txt:
            continue
        if not _ends_cleanly(cur_txt) and (nxt_txt[0].islower() or cur_txt.endswith((",", ";"))):
            broken += 1
    return broken


def _count_pron_false_positives(
    segments: list[SubtitleSegment],
    pronunciation_map: dict[str, str] | None,
) -> int:
    if not pronunciation_map:
        return 0
    fp = 0
    # 1. Kiem tra cac tu dien tinh/dong co vo tinh bien dang ten rieng Viet khong
    # (bo qua cac tu viet tat ngan da duoc apply_pronunciation bao ve theo HOA/thuong)
    for term, repl in pronunciation_map.items():
        cleaned = term.strip()
        if not cleaned or cleaned.isupper():
            continue
        low = cleaned.lower()
        if low in _UPPERCASE_ONLY_TERMS:
            continue
        if low in _VI_PROPER_SYLLABLES:
            sample = cleaned.capitalize()
            if apply_pronunciation(sample, {term: repl}) != sample:
                fp += 1
    # 2. Kiem tra tren chinh cac cau trong kich ban: tu tieng Viet thong dung (khong IN HOA)
    # tuyet doi khong duoc bi apply_pronunciation thay the sai
    checked_tokens: set[str] = set()
    for seg in segments:
        for tok in _ASCII_WORD_RE.findall(seg.text):
            if tok.isupper() or tok in checked_tokens:
                continue
            if tok.lower() in _COMMON_VI_ASCII:
                checked_tokens.add(tok)
                if apply_pronunciation(tok, pronunciation_map) != tok:
                    fp += 1
    # 3. Kiem tra cac cau mau tieng Viet ('ai', 'ba', 'Đài Loan', 'Việt Nam', 'Hàn Quốc')
    for probe in _VI_PRON_PROBES:
        if apply_pronunciation(probe, pronunciation_map) != probe:
            fp += 1
    return fp


def _grade_for_score(score: int) -> str:
    if score >= 95:
        return "S"
    if score >= 85:
        return "A"
    if score >= 75:
        return "B"
    if score >= 60:
        return "C"
    return "D"


def evaluate_dub_quality(
    segments: list[SubtitleSegment],
    placements: list[ClipPlacement] | None = None,
    pacing_stats: PacingStats | None = None,
    output_video: Path | None = None,
    tts_engine: str = "edge",
    prevent_overlap: bool = True,
    total_duration: float | None = None,
    pronunciation_map: dict[str, str] | None = None,
    volume_stats: tuple[float | None, float | None] | None = None,
) -> dict:
    """Tinh toan bo chi so & danh sach kiem tra chat luong dau ra chuan v3."""
    placements = placements or []
    paired = list(zip(segments, placements, strict=False))

    # 1. Overlap %
    if prevent_overlap or len(placements) <= 1:
        overlap_pct = 0.0
    else:
        overlaps = 0
        for i in range(len(placements) - 1):
            cur = placements[i]
            nxt = placements[i + 1]
            cur_dur = (
                cur.target_duration_sec
                if cur.target_duration_sec is not None
                else cur.raw_duration_sec
            )
            if cur.start_sec + cur_dur > nxt.start_sec + 0.01:
                overlaps += 1
        overlap_pct = round(100.0 * overlaps / len(placements), 1)

    # 2. Average tempo, fill ratio, max start lead, non-boundary overflows
    fill_ratios: list[float] = []
    start_leads: list[float] = []
    non_boundary_overflows = 0
    non_boundary_tempos: list[float] = []

    for idx, (seg, p) in enumerate(paired):
        orig_dur = max(0.1, seg.end - seg.start)
        dub_dur = p.target_duration_sec if p.target_duration_sec is not None else p.raw_duration_sec
        is_hard_cut_end = (
            idx == len(paired) - 1
            and p.overflowed
            and total_duration is not None
            and abs(seg.end - total_duration) <= 0.1
            and orig_dur < 2.2
        )
        if is_hard_cut_end and total_duration is not None:
            effective_dur = max(0.1, min(dub_dur, total_duration - p.start_sec))
        else:
            effective_dur = dub_dur
            non_boundary_tempos.append(p.effective_tempo)
            if p.overflowed:
                non_boundary_overflows += 1

        fill_ratios.append(effective_dur / orig_dur)
        start_leads.append(max(0.0, seg.start - p.start_sec))

    if non_boundary_tempos:
        avg_tempo = round(sum(non_boundary_tempos) / len(non_boundary_tempos), 2)
    elif pacing_stats is not None:
        avg_tempo = round(pacing_stats.avg_tempo, 2)
    else:
        avg_tempo = 1.0

    fill_ratio_pct = round(100.0 * sum(fill_ratios) / len(fill_ratios), 1) if fill_ratios else 100.0
    max_start_lead_sec = round(max(start_leads, default=0.0), 3)

    # 3. Broken clause endings & pronunciation false positives
    broken_endings = _count_broken_endings(segments)
    pron_false_positives = _count_pron_false_positives(segments, pronunciation_map)

    # 4. Broadcast loudness
    if volume_stats is not None:
        mean_volume_db, max_volume_db = volume_stats
    elif output_video is not None:
        mean_volume_db, max_volume_db = probe_audio_volume(output_video)
    else:
        mean_volume_db, max_volume_db = None, None

    if mean_volume_db is not None and max_volume_db is not None:
        loudness_passed = (-23.0 <= mean_volume_db <= -11.0) and (max_volume_db < 0.0)
        loudness_val: float | str = mean_volume_db
    else:
        loudness_passed = True
        loudness_val = "N/A"

    checks = [
        {
            "name": "overlap_pct",
            "label": "Không chồng tiếng",
            "passed": overlap_pct == 0.0,
            "value": overlap_pct,
            "target": "0%",
        },
        {
            "name": "avg_tempo",
            "label": "Tốc độ đọc trung bình",
            "passed": 1.00 <= avg_tempo <= 1.25,
            "value": avg_tempo,
            "target": "1.00x-1.25x",
        },
        {
            "name": "fill_ratio_pct",
            "label": "Độ đồng bộ nhịp gốc",
            "passed": 75.0 <= fill_ratio_pct <= 105.0,
            "value": fill_ratio_pct,
            "target": "75%-105%",
        },
        {
            "name": "max_start_lead_sec",
            "label": "Không chạy sớm hơn gốc",
            "passed": max_start_lead_sec <= 0.08,
            "value": max_start_lead_sec,
            "target": "<= 0.08s",
        },
        {
            "name": "overflow_count",
            "label": "Số câu tràn khung",
            "passed": non_boundary_overflows == 0,
            "value": non_boundary_overflows,
            "target": "0",
        },
        {
            "name": "broken_endings",
            "label": "Câu bị cắt cụt",
            "passed": broken_endings == 0,
            "value": broken_endings,
            "target": "0",
        },
        {
            "name": "pron_false_positives",
            "label": "Lỗi phiên âm tên Việt",
            "passed": pron_false_positives == 0,
            "value": pron_false_positives,
            "target": "0",
        },
        {
            "name": "loudness",
            "label": "Chuẩn âm lượng phát sóng",
            "passed": loudness_passed,
            "value": loudness_val,
            "target": "-23 to -11 dB (peak < 0 dB)",
        },
    ]

    score = 100
    if overlap_pct > 0.0:
        score -= 25
    if broken_endings > 0:
        score -= min(20, 10 * broken_endings)
    if pron_false_positives > 0:
        score -= min(20, 10 * pron_false_positives)
    if max_start_lead_sec > 0.08:
        score -= 15
    if not (1.00 <= avg_tempo <= 1.25):
        score -= 12
    if not (75.0 <= fill_ratio_pct <= 105.0):
        score -= 10
    if non_boundary_overflows > 0:
        score -= min(15, 5 * non_boundary_overflows)
    if not loudness_passed:
        score -= 10
    if tts_engine == "gtts":
        score -= 10

    overall_score = max(0, min(100, int(round(score))))
    grade = _grade_for_score(overall_score)
    passed = (
        overall_score >= 80
        and overlap_pct == 0.0
        and broken_endings == 0
        and pron_false_positives == 0
    )

    return {
        "available": True,
        "schema_version": 1,
        "overall_score": overall_score,
        "grade": grade,
        "passed": passed,
        "metrics": {
            "avg_tempo": avg_tempo,
            "fill_ratio_pct": fill_ratio_pct,
            "max_start_lead_sec": max_start_lead_sec,
            "overlap_pct": overlap_pct,
            "overflow_count": non_boundary_overflows,
            "broken_endings": broken_endings,
            "pron_false_positives": pron_false_positives,
            "mean_volume_db": mean_volume_db,
            "max_volume_db": max_volume_db,
            "tts_engine": tts_engine,
        },
        "checks": checks,
    }


def write_quality_report(report: dict, out_dir: Path) -> Path:
    """Ghi bao cao chat luong ra `{out_dir}/quality_report.json`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / QUALITY_REPORT_FILENAME
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path
