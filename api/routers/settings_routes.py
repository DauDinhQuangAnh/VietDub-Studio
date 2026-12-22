"""Cau hinh va quan ly may local: cookie tai video, don cache trung gian va danh sach job."""

import asyncio
import os
from contextlib import suppress
from pathlib import Path

from fastapi import APIRouter, HTTPException

from api.api_schemas import JobOut
from api.database import job_repo
from pipeline.infrastructure.browser_cookie_manager import (
    DEFAULT_COOKIES_PATH,
    refresh_cookies,
)
from worker.config import AppConfig
from worker.db.database_models import JobStatus

router = APIRouter(prefix="/admin", tags=["admin"])

_CACHE_MEDIA_SUFFIXES = frozenset(
    {".mp4", ".wav", ".mp3", ".flac", ".ogg", ".m4a", ".mkv", ".webm", ".aac", ".pcm", ".tmp"}
)
_CLEANABLE_JOB_STATUSES = frozenset({JobStatus.DONE, JobStatus.FAILED})


def _iter_reclaimable_cache_files(stage_cache_dir: Path) -> list[Path]:
    """Liet ke cac tep media dung luong lon trong stage_cache de don dep.

    Giu nguyen cac tep JSON nho (`transcript.json`, `translated.json`) de tinh nang
    AI viet caption TikTok va chay lai nhanh khong phai goi lai STT/Dich.
    """
    if not stage_cache_dir.is_dir():
        return []
    files: list[Path] = []
    for path in stage_cache_dir.rglob("*"):
        if path.is_file() and path.suffix.lower() in _CACHE_MEDIA_SUFFIXES:
            files.append(path)
    return files


def _scan_stage_cache() -> tuple[list[tuple[str, Path, list[Path]]], int, int]:
    """Quet stage_cache cua cac tac vu da xong/loi (tuyet doi bo qua tac vu dang chay)."""
    storage_root = Path(AppConfig.from_env().storage_dir).resolve()
    jobs = job_repo().list_all()
    targets: list[tuple[str, Path, list[Path]]] = []
    reclaimable_bytes = 0
    reclaimable_files = 0

    for job in jobs:
        if job.status not in _CLEANABLE_JOB_STATUSES:
            continue
        stage_cache_dir = (storage_root / job.id / "stage_cache").resolve()
        if not stage_cache_dir.is_relative_to(storage_root) or not stage_cache_dir.is_dir():
            continue
        files = _iter_reclaimable_cache_files(stage_cache_dir)
        if not files:
            continue
        job_bytes = 0
        for fp in files:
            try:
                job_bytes += fp.stat().st_size
            except OSError:
                continue
        if job_bytes > 0:
            targets.append((job.id, stage_cache_dir, files))
            reclaimable_bytes += job_bytes
            reclaimable_files += len(files)

    return targets, reclaimable_bytes, reclaimable_files


@router.get("/jobs", response_model=list[JobOut])
def list_all_jobs() -> list[JobOut]:
    return [JobOut.from_job(j) for j in job_repo().list_all()]


@router.get("/stage-cache")
def get_stage_cache_stats() -> dict:
    """Thong ke dung luong cache media trung gian co the giai phong an toan."""
    targets, reclaimable_bytes, reclaimable_files = _scan_stage_cache()
    return {
        "job_count": len(targets),
        "file_count": reclaimable_files,
        "reclaimable_bytes": reclaimable_bytes,
    }


@router.post("/cleanup-cache")
def cleanup_stage_cache() -> dict:
    """Don dep cac tep media trung gian (WAV/MP4/TTS cache) trong `stage_cache/`
    cua cac tac vu da hoan thanh hoac that bai.

    Khong bao gio cham vao: tac vu dang cho/dang chay, video thanh pham `output*/`,
    cau hinh tac vu, ban dich JSON, mo hinh giong offline, cookie hay token TikTok.
    """
    targets, _, _ = _scan_stage_cache()
    cleaned_jobs = 0
    removed_files = 0
    freed_bytes = 0

    for _job_id, stage_cache_dir, files in targets:
        job_removed = 0
        for fp in files:
            try:
                size = fp.stat().st_size
                fp.unlink(missing_ok=True)
                freed_bytes += size
                removed_files += 1
                job_removed += 1
            except OSError:
                continue
        if job_removed > 0:
            cleaned_jobs += 1
        # Don cac thu muc con rong trong stage_cache (vi du tts_cache/)
        for sub in sorted(stage_cache_dir.rglob("*"), reverse=True):
            if sub.is_dir():
                with suppress(OSError):
                    sub.rmdir()

    return {
        "cleaned_jobs": cleaned_jobs,
        "removed_files": removed_files,
        "freed_bytes": freed_bytes,
    }


@router.post("/refresh-cookies")
async def refresh_cookies_endpoint() -> dict:
    """Chay AN (headless) lai profile trinh duyet da dang nhap tu truoc
    (`python -m pipeline.infrastructure.browser_cookie_manager --setup` -
    phai chay 1 lan thu cong truoc, script nay khong the tu dang nhap).
    Chay trong thread rieng (asyncio.to_thread) vi Playwright sync API chan
    (blocking), tranh treo event loop cua FastAPI.
    """
    cookies_path = Path(os.environ.get("YTDLP_COOKIES_FILE", str(DEFAULT_COOKIES_PATH)))
    try:
        count = await asyncio.to_thread(refresh_cookies, cookies_path)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                f"Không làm mới được cookie: {exc}. Nếu chưa khởi tạo đăng nhập, "
                "hãy chạy lệnh sau trên máy tính (không chạy qua giao diện): "
                "python -m pipeline.infrastructure.browser_cookie_manager --setup"
            ),
        ) from exc
    return {"cookie_count": count, "path": str(cookies_path)}
