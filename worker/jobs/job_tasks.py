"""Celery entry point. Editor exports follow the same run lifecycle."""

from worker.jobs.celery_app import celery_app


@celery_app.task(name="worker.jobs.job_tasks.process_video_job")
def process_video_job(job_id: str, options: dict | None = None):
    from worker.jobs.run_orchestrator import run

    return run(job_id, options, process_video_job.request.id)
