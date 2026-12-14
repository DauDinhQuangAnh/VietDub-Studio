"""Celery entry point. Editor exports follow the same run lifecycle."""

import sys
from pathlib import Path

_PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from worker.jobs.celery_app import celery_app  # noqa: E402


@celery_app.task(name="worker.jobs.job_tasks.process_video_job")
def process_video_job(job_id: str, options: dict | None = None):
    if _PROJECT_ROOT not in sys.path:
        sys.path.insert(0, _PROJECT_ROOT)
    from worker.jobs.run_orchestrator import run

    return run(job_id, options, process_video_job.request.id)
