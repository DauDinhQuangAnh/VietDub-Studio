"""Small job-creation service used by non-web adapters.

The React/FastAPI upload flow can keep its current router behavior.  New
adapters, such as Telegram, call this module so they only enqueue a normal
pipeline job and do not touch the video-processing flow itself.
"""

import json
import uuid
from pathlib import Path
from typing import Any

from pipeline.infrastructure.media_downloader import sanitize_filename
from worker.config import AppConfig
from worker.db.database_models import JobStatus
from worker.jobs.job_repository import JobRepository
from worker.jobs.job_tasks import process_video_job

DOWNLOAD_QUALITIES = {"best", "1080p", "720p", "480p"}


class JobCreationError(ValueError):
    pass


def default_download_job_options(
    url: str,
    *,
    title: str | None = None,
    quality: str = "best",
    target_language: str = "vi",
    source_language: str | None = None,
    trim_seconds: int | None = None,
) -> dict[str, Any]:
    """Return the same options shape used by the web wizard, for URL jobs."""
    return {
        "source": {
            "trim_seconds": trim_seconds,
            "source_language": source_language,
            "input_mode": "download",
            "download": {
                "url": url,
                "quality": quality,
                "title": title,
            },
        },
        "dubbing": {
            "enabled": True,
            "target_language": target_language,
            "voice": None,
            "rate_percent": 0,
            "pitch_hz": 0,
        },
        "translation": {
            "glossary": "",
            "pronunciation": "",
            "max_chars_per_line": 42,
            "max_lines": 2,
        },
        "subtitle": {
            "burn_in": False,
            "style": {
                "font": "Arial",
                "font_size": 48,
                "text_color": "#FFFFFF",
                "background_color": "#000000",
                "outline_width": 2,
                "position_x": 50,
                "position_y": 90,
                "opaque_box": False,
            },
        },
        "audio": {"original_volume": 0, "dub_volume": 1, "ducking": False},
        "output": {"format": "mp4", "quality": "balanced"},
    }


def write_job_config(job_dir: Path, options: dict[str, Any]) -> None:
    (job_dir / "job_config.json").write_text(
        json.dumps(options, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def create_download_job(
    *,
    url: str,
    title: str | None = None,
    quality: str = "best",
    options: dict[str, Any] | None = None,
    enqueue_task=process_video_job,
    job_repo_factory=JobRepository,
) -> str:
    """Create and enqueue a URL-based pipeline job.

    This intentionally returns only the job id.  Callers that need more detail
    can read the job from JobRepository, keeping this adapter surface tiny.

    """
    if quality not in DOWNLOAD_QUALITIES:
        raise JobCreationError("Chất lượng tải video không hợp lệ.")
    if not url.strip():
        raise JobCreationError("Cần đường dẫn video.")

    job_id = str(uuid.uuid4())
    job_dir = AppConfig.from_env().storage_dir / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    filename = f"{sanitize_filename(title or 'downloaded-video')}.mp4"
    input_path = job_dir / filename

    job_options = options or default_download_job_options(url, title=title, quality=quality)
    source = job_options.setdefault("source", {})
    source["input_mode"] = "download"
    source["download"] = {"url": url, "quality": quality, "title": title}

    write_job_config(job_dir, job_options)
    repo = job_repo_factory()
    job = repo.create(
        options=job_options,
        filename=filename,
        input_path=input_path,
        output_dir=job_dir / "output",
        job_id=job_id,
    )
    dispatch(repo, enqueue_task, job_dir, job.id, job.active_run_id, job_options)
    return job_id


def dispatch(repo, task, folder, jid, rid, options):
    try:
        (folder / "active_task_id.txt").write_text(rid, encoding="utf-8")
        task.apply_async(args=(jid, options), task_id=rid)
    except Exception:
        repo.update_status(
            jid,
            JobStatus.FAILED,
            error_message="Lỗi gửi hàng đợi.",
            run_id=rid,
            expected=[JobStatus.QUEUED],
        )
        raise
