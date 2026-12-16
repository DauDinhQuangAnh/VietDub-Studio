"""Pure-Python helpers for batch job creation, config history, and quality reports."""

from __future__ import annotations

import copy
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

MAX_BATCH_URLS = 15
QUALITY_REPORT_FILENAME = "quality_report.json"
JOB_CONFIG_FILENAME = "job_config.json"

_JSON_CACHE_LOCK = threading.Lock()
_JSON_CACHE: dict[str, tuple[tuple[int, int], Any]] = {}
_JSON_CACHE_MAX = 256


def _read_cached_json(path: Path) -> Any | None:
    try:
        st = path.stat()
    except OSError:
        return None
    key = str(path)
    sig = (st.st_mtime_ns, st.st_size)
    with _JSON_CACHE_LOCK:
        cached = _JSON_CACHE.get(key)
        if cached is not None and cached[0] == sig:
            return copy.deepcopy(cached[1])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    with _JSON_CACHE_LOCK:
        if len(_JSON_CACHE) >= _JSON_CACHE_MAX:
            _JSON_CACHE.clear()
        _JSON_CACHE[key] = (sig, data)
    return copy.deepcopy(data)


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
    data = _read_cached_json(output_dir / QUALITY_REPORT_FILENAME)
    if not isinstance(data, dict):
        return {"available": False}
    return {**data, "available": True}


def read_job_config(job_dir: Path) -> dict[str, Any] | None:
    """Load job_config.json from a job root directory safely."""
    data = _read_cached_json(job_dir / JOB_CONFIG_FILENAME)
    return data if isinstance(data, dict) else None


def _seconds_label(value: Any) -> str:
    """Hien thi so giay gon (vd. 30 -> '30s', 2.2 -> '2.2s', None -> 'Không')."""
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return "Không"
    return f"{seconds:g}s" if seconds > 0 else "Không"


def _clock_label(seconds: float) -> str:
    mins, secs = divmod(max(0.0, float(seconds)), 60)
    return f"{int(mins)}:{secs:04.1f}" if secs % 1 else f"{int(mins)}:{int(secs):02d}"


def hook_summary_label(summary: dict[str, Any] | None) -> str:
    """Tom tat nhom Hook 3 giay tu `summarize_job_config` thanh 1 dong tieng Viet."""
    if not isinstance(summary, dict):
        return "Tắt"
    parts: list[str] = []
    if summary.get("hook_trim_leading_silence"):
        parts.append("Cắt đầu tĩnh")
    mode = summary.get("hook_teaser_mode") or "off"
    duration = _seconds_label(summary.get("hook_teaser_duration_sec") or 2.2)
    if mode == "auto":
        parts.append(f"Teaser tự động {duration}")
    elif mode == "manual":
        start = summary.get("hook_teaser_start_sec") or 0
        parts.append(f"Teaser từ {_clock_label(start)} ({duration})")
    if mode != "off" and summary.get("hook_teaser_badge_text"):
        parts.append(f"Chữ nổi “{summary['hook_teaser_badge_text']}”")
    verbal = summary.get("hook_verbal_mode") or "off"
    if verbal == "auto_viral":
        parts.append("Câu hook AI")
    elif verbal == "custom":
        parts.append(f"Câu hook “{summary.get('hook_verbal_text') or ''}”")
    return " · ".join(parts) if parts else "Tắt"


def summarize_job_config(options: dict[str, Any] | None) -> dict[str, Any] | None:
    """Extract a compact, UI-friendly summary from a full job_config.json dict."""
    if not isinstance(options, dict):
        return None
    source = options.get("source") if isinstance(options.get("source"), dict) else {}
    download = source.get("download") if isinstance(source.get("download"), dict) else {}
    dubbing = options.get("dubbing") if isinstance(options.get("dubbing"), dict) else {}
    translation = options.get("translation") if isinstance(options.get("translation"), dict) else {}
    subtitle = options.get("subtitle") if isinstance(options.get("subtitle"), dict) else {}
    sub_style = subtitle.get("style") if isinstance(subtitle.get("style"), dict) else {}
    audio = options.get("audio") if isinstance(options.get("audio"), dict) else {}
    bgm = (
        options.get("background_music") if isinstance(options.get("background_music"), dict) else {}
    )
    output = options.get("output") if isinstance(options.get("output"), dict) else {}
    tiktok = options.get("tiktok") if isinstance(options.get("tiktok"), dict) else {}
    hook = options.get("hook") if isinstance(options.get("hook"), dict) else {}
    meta = options.get("meta") if isinstance(options.get("meta"), dict) else {}
    raw_trim_end = source.get("trim_end_seconds")
    raw_teaser_start = hook.get("teaser_start_sec")

    raw_domains = translation.get("pronunciation_domains")
    domains = [str(d) for d in raw_domains] if isinstance(raw_domains, list) else []
    raw_mastering = audio.get("broadcast_mastering")
    broadcast_mastering = True if raw_mastering is None else bool(raw_mastering)

    return {
        "execution_mode": str(options.get("execution_mode") or "CLOUD_FREE_API"),
        "input_mode": str(
            source.get("input_mode") or ("download" if download.get("url") else "upload")
        ),
        "source_url": str(download["url"]) if download.get("url") else None,
        "source_quality": str(download.get("quality") or "best") if download.get("url") else None,
        "source_language": str(source["source_language"])
        if source.get("source_language")
        else None,
        "target_language": str(dubbing.get("target_language") or "vi"),
        "trim_seconds": int(source["trim_seconds"]) if source.get("trim_seconds") else None,
        "dubbing_enabled": bool(dubbing.get("enabled", True)),
        "voice": str(dubbing["voice"]) if dubbing.get("voice") else None,
        "custom_voice_id": str(dubbing["custom_voice_id"])
        if dubbing.get("custom_voice_id")
        else None,
        "rate_percent": int(dubbing.get("rate_percent") or 0),
        "pitch_hz": int(dubbing.get("pitch_hz") or 0),
        "pronunciation_domains": domains,
        "burn_in": bool(subtitle.get("burn_in", False)),
        "subtitle_animation": str(sub_style.get("animation") or "classic"),
        "subtitle_font": str(sub_style.get("font") or "Arial"),
        "subtitle_font_size": int(sub_style.get("font_size") or 48),
        "subtitle_highlight_color": str(sub_style.get("highlight_color") or "#FACC15"),
        "subtitle_box_width_pct": float(sub_style.get("box_width_pct") or 84.0),
        "original_volume": float(audio.get("original_volume") or 0.0),
        "dub_volume": float(audio.get("dub_volume", 1.0)),
        "ducking": bool(audio.get("ducking", False)),
        "broadcast_mastering": broadcast_mastering,
        "preserve_original_music": bool(audio.get("preserve_original_music", False)),
        "original_music_volume": float(audio.get("original_music_volume", 0.95)),
        "bgm_enabled": bool(bgm.get("enabled", False)),
        "bgm_filename": str(bgm["filename"]) if bgm.get("filename") else None,
        "bgm_volume": float(bgm.get("volume", 0.22)),
        "bgm_ducking": bool(bgm.get("ducking", True)),
        "bgm_ducking_strength": str(bgm.get("ducking_strength") or "medium"),
        "bgm_trim_start_sec": float(bgm.get("trim_start_sec") or 0.0),
        "bgm_trim_end_sec": (
            float(bgm["trim_end_sec"]) if bgm.get("trim_end_sec") not in (None, "") else None
        ),
        "bgm_loop": bool(bgm.get("loop", True)),
        "output_format": str(output.get("format") or "mp4"),
        "render_quality": str(output.get("quality") or "balanced"),
        "tiktok_auto_publish": bool(tiktok.get("auto_publish", False)),
        "tiktok_mode": str(tiktok.get("mode") or "inbox") if tiktok.get("auto_publish") else None,
        "trim_end_seconds": float(raw_trim_end) if raw_trim_end else None,
        "hook_trim_leading_silence": bool(hook.get("trim_leading_silence", False)),
        "hook_teaser_mode": str(hook.get("teaser_mode") or "off"),
        "hook_teaser_duration_sec": float(hook.get("teaser_duration_sec") or 2.2),
        "hook_teaser_start_sec": (
            float(raw_teaser_start) if raw_teaser_start not in (None, "") else None
        ),
        "hook_teaser_badge_text": (
            str(hook["teaser_badge_text"]) if hook.get("teaser_badge_text") else None
        ),
        "hook_verbal_mode": str(hook.get("verbal_hook_mode") or "off"),
        "hook_verbal_text": str(hook["verbal_hook_text"]) if hook.get("verbal_hook_text") else None,
        "parent_job_id": str(meta["parent_job_id"]) if meta.get("parent_job_id") else None,
        "root_job_id": str(meta["root_job_id"]) if meta.get("root_job_id") else None,
        "parent_filename": str(meta["parent_filename"]) if meta.get("parent_filename") else None,
    }


def attach_lineage_meta(
    options: dict[str, Any],
    *,
    parent_job_id: str,
    parent_filename: str,
    parent_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Attach lineage metadata (`meta`) when recreating or rerunning a job."""
    cloned = copy.deepcopy(options) if isinstance(options, dict) else {}
    parent_meta = (
        parent_options.get("meta")
        if isinstance(parent_options, dict) and isinstance(parent_options.get("meta"), dict)
        else {}
    )
    root_job_id = str(parent_meta.get("root_job_id") or parent_job_id)
    prev_version = int(parent_meta.get("version") or 1)
    cloned["meta"] = {
        "parent_job_id": parent_job_id,
        "root_job_id": root_job_id,
        "parent_filename": parent_filename,
        "version": prev_version + 1,
        "recreated_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    return cloned


def collect_related_versions(
    target_job_id: str,
    target_options: dict[str, Any] | None,
    all_jobs: list[Any],
    config_loader=read_job_config,
) -> list[dict[str, Any]]:
    """Find all jobs in the same recreate/rerun lineage tree, ordered oldest -> newest."""
    target_meta = (
        target_options.get("meta")
        if isinstance(target_options, dict) and isinstance(target_options.get("meta"), dict)
        else {}
    )
    root_id = str(
        target_meta.get("root_job_id") or target_meta.get("parent_job_id") or target_job_id
    )

    related: list[tuple[Any, dict[str, Any] | None]] = []
    for job in all_jobs:
        jid = str(job.id)
        cfg = target_options if jid == target_job_id else config_loader(Path(job.output_dir).parent)
        meta = (
            cfg.get("meta") if isinstance(cfg, dict) and isinstance(cfg.get("meta"), dict) else {}
        )
        job_root = str(meta.get("root_job_id") or meta.get("parent_job_id") or jid)
        if (
            jid == root_id
            or job_root == root_id
            or str(meta.get("parent_job_id") or "") == target_job_id
        ):
            related.append((job, cfg))

    related.sort(key=lambda pair: pair[0].created_at)
    versions: list[dict[str, Any]] = []
    for idx, (job, cfg) in enumerate(related, start=1):
        summary = summarize_job_config(cfg)
        versions.append(
            {
                "version": idx,
                "job_id": str(job.id),
                "filename": str(job.filename),
                "status": job.status.value if hasattr(job.status, "value") else str(job.status),
                "created_at": job.created_at,
                "is_current": str(job.id) == target_job_id,
                "parent_job_id": summary.get("parent_job_id") if summary else None,
                "config_summary": summary,
            }
        )
    return versions
