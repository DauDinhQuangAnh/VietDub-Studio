"""Đọc nội dung bản dịch cho cả đăng thủ công và tự động."""

import json
from pathlib import Path

from pipeline.application.job_helpers import read_job_config


def job_credit(job_dir: Path) -> str:
    """Đọc kênh nguồn từ cấu hình đúng phiên bản, kể cả khi job cũ thiếu metadata."""
    source = (read_job_config(job_dir) or {}).get("source")
    download = source.get("download") if isinstance(source, dict) else None
    uploader = download.get("uploader") if isinstance(download, dict) else None
    return uploader.strip() if isinstance(uploader, str) else ""


def _extract_segments_text(rows: object) -> str:
    if not isinstance(rows, list):
        return ""
    lines = [
        str(row.get("text") or "").strip()
        for row in rows
        if isinstance(row, dict) and str(row.get("text") or "").strip()
    ]
    return "\n".join(lines)


def caption_text(prefix: Path, job_dir: Path | None = None) -> str:
    """Doc noi dung ban dich tieng Viet cho AI viet caption TikTok.

    Uu tien `{prefix}.txt`, sau do `{prefix}.json`, va cuoi cung lay `translated.json`
    moi nhat trong `stage_cache/` (van hoat dong ngay ca khi `burn_in=False` khong xuat
    tep phu de ra thu muc output).
    """
    txt_path = Path(f"{prefix}.txt")
    if txt_path.is_file():
        return txt_path.read_text(encoding="utf-8", errors="ignore")

    json_path = Path(f"{prefix}.json")
    if json_path.is_file():
        try:
            text = _extract_segments_text(json.loads(json_path.read_text(encoding="utf-8")))
            if text:
                return text
        except (OSError, ValueError):
            pass

    resolved_job_dir = job_dir or Path(prefix).parent.parent
    cache_root = resolved_job_dir / "stage_cache"
    if cache_root.is_dir():
        candidates = sorted(
            cache_root.glob("*/translated.json"),
            key=lambda p: p.stat().st_mtime_ns,
            reverse=True,
        )
        for cand in candidates:
            try:
                doc = json.loads(cand.read_text(encoding="utf-8"))
                text = _extract_segments_text(doc.get("data") if isinstance(doc, dict) else doc)
                if text:
                    return text
            except (OSError, ValueError):
                continue
    return ""
