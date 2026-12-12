"""Chia video dai thanh nhieu phan (vd. 10 phut -> 2 phan x 5 phut) tai DUNG
ranh gioi cau phu de de khong bao gio cat giua cau noi, kem phu de va moc
thoi gian duoc tinh lai tu 0:00 cho tung phan.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from pipeline.domain.subtitle_types import SubtitleSegment
from pipeline.export.subtitle_export import FORMAT_WRITERS
from pipeline.infrastructure.audio_timing import probe_duration_seconds


@dataclass(frozen=True)
class VideoPart:
    part_index: int  # 1-based (1, 2, ...)
    total_parts: int
    start_sec: float
    end_sec: float
    duration_sec: float
    video_path: Path
    subtitle_txt_path: Path | None
    segment_count: int

    @property
    def label(self) -> str:
        return f"Phần {self.part_index}/{self.total_parts}"


def compute_sentence_aligned_splits(
    total_duration: float,
    segments: list[SubtitleSegment],
    num_parts: int | None = None,
    max_part_seconds: float | None = None,
) -> list[tuple[float, float]]:
    """Tinh cac khoang [start, end] chia video thanh `num_parts` (hoac moi phan
    <= `max_part_seconds`) neo vao dung ranh gioi giua 2 cau phu de gan nhat.
    """
    if total_duration <= 0:
        raise ValueError("Thời lượng video phải lớn hơn 0.")

    if num_parts is None:
        if max_part_seconds and max_part_seconds > 0:
            num_parts = max(1, int((total_duration + max_part_seconds - 0.01) // max_part_seconds))
        else:
            num_parts = 2
    num_parts = max(1, min(num_parts, 10))
    if num_parts == 1:
        return [(0.0, round(total_duration, 3))]

    # Tap cac diem cat an toan (cuoi 1 cau / dau cau ke tiep)
    candidate_cuts: list[float] = []
    for i in range(len(segments) - 1):
        mid = round(0.5 * (segments[i].end + segments[i + 1].start), 3)
        if 1.0 < mid < total_duration - 1.0:
            candidate_cuts.append(mid)

    cuts: list[float] = [0.0]
    min_part_span = max(5.0, (total_duration / num_parts) * 0.45)

    for k in range(1, num_parts):
        ideal = total_duration * (k / num_parts)
        lo = cuts[-1] + min_part_span
        hi = total_duration - (num_parts - k) * min_part_span
        valid = [c for c in candidate_cuts if lo <= c <= hi]
        if valid:
            best = min(valid, key=lambda c: abs(c - ideal))
        else:
            best = round(max(lo, min(hi, ideal)), 3) if lo <= hi else round(ideal, 3)
        cuts.append(round(best, 3))

    cuts.append(round(total_duration, 3))
    return [(cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1)]


def slice_segments_for_window(
    segments: list[SubtitleSegment],
    start_sec: float,
    end_sec: float,
) -> list[SubtitleSegment]:
    """Loc va doi moc thoi gian phu de ve 0.0 cho khoang [start_sec, end_sec]."""
    sliced: list[SubtitleSegment] = []
    span = max(0.1, end_sec - start_sec)
    for seg in segments:
        mid = 0.5 * (seg.start + seg.end)
        if mid < start_sec - 0.05 or mid > end_sec + 0.05:
            continue
        new_start = max(0.0, round(seg.start - start_sec, 3))
        new_end = min(round(span, 3), max(new_start + 0.15, round(seg.end - start_sec, 3)))
        sliced.append(
            SubtitleSegment(
                start=new_start,
                end=new_end,
                text=seg.text,
                speaker=seg.speaker,
            )
        )
    return sliced


def split_video_into_parts(
    video_path: Path,
    out_dir: Path,
    segments: list[SubtitleSegment] | None = None,
    num_parts: int | None = None,
    max_part_seconds: float | None = None,
    stem: str | None = None,
) -> list[VideoPart]:
    """Cat 1 video MP4 da long tieng thanh nhieu phan tai dung ranh gioi cau,
    re-encode chuan frame (khong lech keyframe) kem phu de .srt/.txt/.json rieng.
    """
    if not video_path.exists():
        raise FileNotFoundError(f"Không tìm thấy tệp video: {video_path}")

    total_duration = probe_duration_seconds(video_path)
    segs = list(segments or [])
    windows = compute_sentence_aligned_splits(
        total_duration=total_duration,
        segments=segs,
        num_parts=num_parts,
        max_part_seconds=max_part_seconds,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    base_stem = stem or video_path.stem
    parts: list[VideoPart] = []
    total_parts = len(windows)

    for idx, (start_sec, end_sec) in enumerate(windows, start=1):
        dur = round(end_sec - start_sec, 3)
        part_stem = f"{base_stem}.part{idx}_of_{total_parts}"
        part_mp4 = out_dir / f"{part_stem}.mp4"

        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{start_sec:.3f}",
            "-i",
            str(video_path),
            "-t",
            f"{dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "superfast",
            "-crf",
            "21",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(part_mp4),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            cmd[cmd.index("copy")] = "aac"
            subprocess.run(cmd, check=True, capture_output=True, text=True)

        part_segs = slice_segments_for_window(segs, start_sec, end_sec) if segs else []
        txt_path: Path | None = None
        if part_segs:
            for fmt, writer in FORMAT_WRITERS.items():
                p = out_dir / f"{part_stem}.{fmt}"
                p.write_text(writer(part_segs), encoding="utf-8")
                if fmt == "txt":
                    txt_path = p

        parts.append(
            VideoPart(
                part_index=idx,
                total_parts=total_parts,
                start_sec=start_sec,
                end_sec=end_sec,
                duration_sec=dur,
                video_path=part_mp4,
                subtitle_txt_path=txt_path,
                segment_count=len(part_segs),
            )
        )

    manifest = [
        {
            "part_index": p.part_index,
            "total_parts": p.total_parts,
            "label": p.label,
            "start_sec": p.start_sec,
            "end_sec": p.end_sec,
            "duration_sec": p.duration_sec,
            "video_path": str(p.video_path),
            "subtitle_txt_path": str(p.subtitle_txt_path) if p.subtitle_txt_path else None,
            "segment_count": p.segment_count,
        }
        for p in parts
    ]
    (out_dir / f"{base_stem}.parts_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return parts
