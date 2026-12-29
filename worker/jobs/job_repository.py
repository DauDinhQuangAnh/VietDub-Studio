"""Atomic ownership transitions for SQLite and PostgreSQL."""

import threading
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from worker.db.database import get_session_factory
from worker.db.database_models import Job, JobRun, JobStatus, Schedule


class JobRepository:
    def __init__(self, session_factory: Callable[[], Session] | None = None):
        self._session_factory = session_factory or get_session_factory()

    def create(
        self,
        filename: str,
        input_path: Path,
        output_dir: Path,
        job_id: str | None = None,
        options=None,
    ) -> Job:
        with self._session_factory() as session:
            rid = str(uuid.uuid4())
            job = Job(
                active_run_id=rid,
                id=job_id or str(uuid.uuid4()),
                filename=filename,
                input_path=str(input_path),
                output_dir=str(output_dir),
                status=JobStatus.QUEUED,
            )
            session.add(job)
            session.flush()
            session.add(
                JobRun(
                    id=rid,
                    task_id=rid,
                    job_id=job.id,
                    status="queued",
                    version=1,
                    config=options or {},
                    output_dir=job.output_dir,
                )
            )
            session.commit()
            session.refresh(job)
            return job

    def get(self, job_id: str) -> Job | None:
        with self._session_factory() as session:
            return session.get(Job, job_id)

    def list_all(self) -> Sequence[Job]:
        with self._session_factory() as session:
            return session.scalars(select(Job).order_by(Job.created_at.desc())).all()

    def list_page(
        self,
        *,
        page: int = 1,
        page_size: int = 10,
        status: str = "all",
        search: str = "",
    ) -> tuple[list[Job], int, int, int, dict[str, int]]:
        page_size = max(1, min(50, int(page_size)))
        with self._session_factory() as session:
            rows = session.execute(
                select(Job.status, func.count(Job.id)).group_by(Job.status)
            ).all()
            by_status = {status_val: int(cnt) for status_val, cnt in rows}
            queued = by_status.get(JobStatus.QUEUED, 0)
            running = by_status.get(JobStatus.RUNNING, 0)
            done = by_status.get(JobStatus.DONE, 0)
            failed = by_status.get(JobStatus.FAILED, 0)
            counts = {
                "all": queued + running + done + failed,
                "active": queued + running,
                "done": done,
                "failed": failed,
            }

            conditions = []
            if status == "active":
                conditions.append(Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
            elif status == "done":
                conditions.append(Job.status == JobStatus.DONE)
            elif status == "failed":
                conditions.append(Job.status == JobStatus.FAILED)

            query_text = search.strip()
            if query_text:
                conditions.append(
                    func.lower(Job.filename).contains(query_text.lower(), autoescape=True)
                )

            total = int(session.scalar(select(func.count(Job.id)).where(*conditions)) or 0)
            total_pages = max(1, (total + page_size - 1) // page_size)
            resolved_page = max(1, min(int(page), total_pages))
            offset = (resolved_page - 1) * page_size
            items = list(
                session.scalars(
                    select(Job)
                    .where(*conditions)
                    .order_by(Job.created_at.desc(), Job.id.desc())
                    .offset(offset)
                    .limit(page_size)
                ).all()
            )
            return items, total, resolved_page, total_pages, counts

    def delete(self, job_id, run_id=None):
        with self._session_factory() as db, db.begin():
            cond = [Job.id == job_id]
            if run_id:
                cond.append(Job.active_run_id == run_id)
            if not db.execute(update(Job).where(*cond).values(updated_at=Job.updated_at)).rowcount:
                return False
            if db.scalar(
                select(Schedule.id).where(
                    Schedule.job_id == job_id, Schedule.status.not_in(["deleted", "done", "failed"])
                )
            ):
                return False
            db.execute(delete(JobRun).where(JobRun.job_id == job_id))
            db.execute(delete(Job).where(*cond))
            return True

    def reserve(self, job, options, prepare=None, input_path=None):
        rid = str(uuid.uuid4())
        folder = Path(job.output_dir).parent
        out = folder / ("output_" + rid)
        with self._session_factory() as db, db.begin():
            changed = db.execute(
                update(Job)
                .where(
                    Job.id == job.id,
                    Job.active_run_id == job.active_run_id,
                    Job.status.in_([JobStatus.DONE, JobStatus.FAILED]),
                )
                .values(
                    active_run_id=rid,
                    status=JobStatus.QUEUED,
                    stage=None,
                    error_message=None,
                    output_dir=str(out),
                    input_path=str(input_path or job.input_path),
                )
            )
            if changed.rowcount != 1:
                return None
            version = db.get(JobRun, job.active_run_id).version + 1
            run = JobRun(
                id=rid,
                task_id=rid,
                job_id=job.id,
                version=version,
                status="queued",
                config=options,
                output_dir=str(out),
            )
            db.add(run)
            db.flush()
            if prepare:
                run.config = prepare(version)
            return run

    def claim(self, job_id, rid):
        return self.update_status(
            job_id, JobStatus.RUNNING, "starting", run_id=rid, expected=[JobStatus.QUEUED]
        )

    def update_status(
        self,
        job_id,
        status,
        stage=None,
        error_message=None,
        *,
        run_id=None,
        expected=None,
        before_commit=None,
        older_than=None,
    ):
        with self._session_factory() as db, db.begin():
            if run_id is None:
                run_id = db.scalar(select(Job.active_run_id).where(Job.id == job_id))
            if not run_id:
                return False
            conditions = [
                Job.id == job_id,
                Job.active_run_id == run_id,
                Job.status.in_(expected or [JobStatus.RUNNING, JobStatus.QUEUED]),
            ]
            if older_than:
                conditions.append(Job.updated_at < older_than)
            values = {"status": status, "updated_at": datetime.utcnow()}
            if stage is not None:
                values["stage"] = stage
            if error_message is not None:
                values["error_message"] = error_message
            if db.execute(update(Job).where(*conditions).values(**values)).rowcount != 1:
                return False
            run = db.get(JobRun, run_id)
            run.status = status.value
            run.heartbeat = values["updated_at"]
            if stage is not None:
                run.stage = stage
            if error_message is not None:
                run.error_message = error_message
            if before_commit:
                before_commit(db)
            return True

    def recover(self):
        count = 0
        now = datetime.utcnow()
        running_cutoff = now - timedelta(minutes=10)
        with self._session_factory() as db:
            stale_running = db.execute(
                select(Job.id, Job.active_run_id).where(
                    Job.status == JobStatus.RUNNING, Job.updated_at < running_cutoff
                )
            ).all()
        for jid, rid in stale_running:
            count += self.update_status(
                jid,
                JobStatus.FAILED,
                run_id=rid,
                expected=[JobStatus.RUNNING],
                older_than=running_cutoff,
                error_message="Mất kết nối worker. Kiểm tra trước khi chạy lại.",
            )

        # Khong danh dau loi cac job dang xep hang (QUEUED) khi worker van dang ban chay job khac
        # hoac vua hoan thanh 1 job trong 2 phut gan nhat (tranh race khi chuyen giua 2 job).
        queued_cutoff = now - timedelta(minutes=120)
        done_grace = now - timedelta(minutes=2)
        with self._session_factory() as db:
            has_active_worker = db.scalar(
                select(Job.id)
                .where(
                    ((Job.status == JobStatus.RUNNING) & (Job.updated_at >= running_cutoff))
                    | ((Job.status == JobStatus.DONE) & (Job.updated_at >= done_grace))
                )
                .limit(1)
            )
            if has_active_worker is not None:
                return count
            stale_queued = db.execute(
                select(Job.id, Job.active_run_id).where(
                    Job.status == JobStatus.QUEUED, Job.updated_at < queued_cutoff
                )
            ).all()
        for jid, rid in stale_queued:
            count += self.update_status(
                jid,
                JobStatus.FAILED,
                run_id=rid,
                expected=[JobStatus.QUEUED],
                older_than=queued_cutoff,
                error_message="Mất kết nối worker. Kiểm tra trước khi chạy lại.",
            )
        return count

    def heartbeat(self, jid, rid):
        stop = threading.Event()

        def beat():
            while not stop.wait(30):
                try:
                    if not self.update_status(
                        jid, JobStatus.RUNNING, run_id=rid, expected=[JobStatus.RUNNING]
                    ):
                        return
                except Exception:
                    continue

        threading.Thread(target=beat, daemon=True).start()
        return stop
