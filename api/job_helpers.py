"""Pure-Python helpers for batch job creation and quality report loading."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

MAX_BATCH_URLS = 15
QUALITY_REPORT_FILENAME = "quality_report.json"


def normalize_batch_urls(urls: list[str]) -> list[str]:
    """Strip whitespace, drop empty entries, and deduplicate preserving order."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw_url in urls:
        url = raw_url.strip()
        if not url or url in seen:
            continue
        seen.add(url)
        cleaned.append(url)
    return cleaned


def is_valid_media_url(url: str) -> bool:
    """Validate that a media URL uses http:// or https:// with a host."""
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def build_batch_job_options(base_options: dict[str, Any], url: str) -> dict[str, Any]:
    """Deep-copy shared batch options and attach per-URL download source config."""
    job_options = copy.deepcopy(base_options) if isinstance(base_options, dict) else {}
    raw_source = job_options.get("source")
    source = dict(raw_source) if isinstance(raw_source, dict) else {}
    raw_download = source.get("download")
    quality = (
        raw_download.get("quality", "best")
        if isinstance(raw_download, dict) and raw_download.get("quality") is not None
        else "best"
    )
    source["input_mode"] = "download"
    source["download"] = {
        "url": url,
        "quality": quality,
        "title": None,
    }
    job_options["source"] = source
    return job_options


def read_quality_report(output_dir: Path) -> dict[str, Any]:
    """Load quality_report.json from a job output directory safely."""
    report_path = output_dir / QUALITY_REPORT_FILENAME
    if not report_path.is_file():
        return {"available": False}
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"available": False}
    if not isinstance(data, dict):
        return {"available": False}
    return {**data, "available": True}
