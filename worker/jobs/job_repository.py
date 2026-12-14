"""Repository cho Job - tach truy van DB ra khoi api API routers va Celery task.

Nhan session_factory qua constructor (mac dinh dung Postgres that qua
make_session_factory()) thay vi import thang mot session global - nho vay test
duoc bang SQLite in-memory ma khong can Postgres chay (xem
tests/test_job_repository.py).
"""

import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from worker.db.database import make_session_factory
from worker.db.database_models import Job, JobStatus


class JobRepository:
    def __init__(self, session_factory: Callable[[], Session] | None = None):
        self._session_factory = session_factory or make_session_factory()

    def create(
        self,
        filename: str,
        input_path: Path,
        output_dir: Path,
        job_id: str | None = None,
    ) -> Job:
        with self._session_factory() as session:
            job = Job(
                id=job_id or str(uuid.uuid4()),
                filename=filename,
                input_path=str(input_path),
                output_dir=str(output_dir),
                status=JobStatus.QUEUED,
            )
            session.add(job)
            session.commit()
            session.refresh(job)
            return job

    def get(self, job_id: str) -> Job | None:
        with self._session_factory() as session:
            return session.get(Job, job_id)

    def list_all(self) -> Sequence[Job]:
        with self._session_factory() as session:
            return session.scalars(select(Job).order_by(Job.created_at.desc())).all()

    def delete(self, job_id: str) -> None:
        with self._session_factory() as session:
            job = session.get(Job, job_id)
            if job is None:
                return
            session.delete(job)
            session.commit()

    def update_status(
        self,
        job_id: str,
        status: JobStatus,
        stage: str | None = None,
        error_message: str | None = None,
    ) -> None:
        with self._session_factory() as session:
            job = session.get(Job, job_id)
            if job is None:
                return
            job.status = status
            if stage is not None:
                job.stage = stage
            if error_message is not None:
                job.error_message = error_message
            session.commit()

    def reset_for_run(self, job_id):
        with self._session_factory() as session:
            job = session.get(Job, job_id)
            job.status = JobStatus.QUEUED
            job.error_message = None
            job.stage = None
            session.commit()
