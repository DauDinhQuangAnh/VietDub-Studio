"""Persistent schedule queue with compare-and-set leases and durable remote IDs."""

import uuid
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update

from pipeline.application import schedule_manager as sm
from pipeline.application.job_versioning import (
    get_active_version_number,
    get_version_count,
    list_job_versions,
    read_job_config,
    resolve_version_paths,
)
from worker.db.database import get_session_factory
from worker.db.database_models import Job, JobRun, PublishTask, Schedule


def add_item(db, item):
    db.add(Schedule(id=item["id"], job_id=item.get("job_id"), status=item["status"], payload=item))
    db.flush()
    db.add(
        PublishTask(
            id=str(uuid.uuid4()),
            schedule_id=item["id"],
            status=item["status"],
            publish_id=item.get("publish_id"),
            remote_status=item.get("tiktok_status"),
        )
    )


class ScheduleStore:
    def __init__(self, factory=get_session_factory):
        self.factory = factory

    def insert(self, item):
        with self.factory().begin() as db:
            jid = item.get("job_id")
            if (
                jid
                and not db.execute(
                    update(Job).where(Job.id == jid).values(updated_at=Job.updated_at)
                ).rowcount
            ):
                raise ValueError("Tác vụ đã bị xóa.")
            add_item(db, item)

    def list(self):
        with self.factory()() as db:
            return [
                {**s.payload, "status": s.status}
                for s in db.scalars(select(Schedule).where(Schedule.status != "deleted"))
            ]

    def delete(self, sid):
        with self.factory().begin() as db:
            result = db.execute(
                update(Schedule)
                .where(
                    Schedule.id == sid,
                    Schedule.status.in_(["pending", "done", "failed", "held", "unknown"]),
                )
                .values(status="deleted")
            )
            if not result.rowcount:
                row = db.get(Schedule, sid)
                if row and row.status != "deleted":
                    raise ValueError("Không thể hủy một lượt đã gửi.")
                return False
            db.execute(
                update(PublishTask).where(PublishTask.schedule_id == sid).values(status="deleted")
            )
            return True

    def recover(self):
        with self.factory().begin() as db:
            stale = select(Schedule.id).where(
                Schedule.status == "running",
                Schedule.updated_at < datetime.utcnow() - timedelta(minutes=15),
            )
            for sid in db.scalars(stale).all():
                if db.execute(
                    update(Schedule)
                    .where(Schedule.id == sid, Schedule.id.in_(stale))
                    .values(status="unknown", lease=None)
                ).rowcount:
                    db.execute(
                        update(PublishTask)
                        .where(PublishTask.schedule_id == sid)
                        .values(status="unknown")
                    )

    def claim(self, row):
        lease = str(uuid.uuid4())
        with self.factory().begin() as db:
            if db.execute(
                update(Schedule)
                .where(Schedule.id == row["id"], Schedule.status == row["status"])
                .values(status="running", lease=lease)
            ).rowcount:
                db.execute(
                    update(PublishTask)
                    .where(PublishTask.schedule_id == row["id"])
                    .values(status="running")
                )
                return lease

    def update(self, sid, lease, fields):
        with self.factory().begin() as db:
            if not db.execute(
                update(Schedule)
                .where(Schedule.id == sid, Schedule.status == "running", Schedule.lease == lease)
                .values(updated_at=datetime.utcnow())
            ).rowcount:
                raise ValueError("Lượt gửi hết hạn.")
            row = db.get(Schedule, sid)
            data = {**row.payload, "status": row.status, **fields}
            row.payload = data
            row.status = data["status"]
            db.execute(
                update(PublishTask)
                .where(PublishTask.schedule_id == sid)
                .values(
                    status=row.status,
                    publish_id=data.get("publish_id"),
                    remote_status=data.get("tiktok_status"),
                )
            )
            return data


def _repair_legacy_version_numbers(db):
    # Early imports labelled single-output legacy jobs v1 regardless of config.meta.version.
    # Match the old deterministic import ID. Never renumber a worker-created run.
    rows = db.execute(
        select(Job, JobRun)
        .join(JobRun, Job.active_run_id == JobRun.id)
        .where(
            JobRun.task_id.is_(None),
            JobRun.version == 1,
            JobRun.job_id == Job.id,
            JobRun.status.in_(("done", "failed")),
        )
    ).all()
    for job, run in rows:
        if run.id != str(uuid.uuid5(uuid.NAMESPACE_URL, f"vietdub/{job.id}/1")):
            continue
        root = Path(job.output_dir).parent
        try:
            current = get_active_version_number(root)
        except (TypeError, ValueError, AttributeError):
            continue  # Never prevent startup on an unreadable legacy version.
        if current < 2 or get_version_count(root) != 1:
            continue
        if db.scalar(select(JobRun.id).where(JobRun.job_id == job.id, JobRun.id != run.id)):
            continue
        run.version = current
        run.output_dir = job.output_dir
        run.config = read_job_config(root) or run.config


def import_legacy(factory, queue_file=None):
    with factory.begin() as db:
        _repair_legacy_version_numbers(db)
        for job in db.scalars(select(Job).where(Job.active_run_id.is_(None))).all():
            out = Path(job.output_dir)
            root = out.parent
            for version in list_job_versions(
                root,
                out,
                job_id=job.id,
                filename=job.filename,
                active_status=job.status.value,
                active_created_at=job.created_at,
            ):
                n = version["version"]
                rid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"vietdub/{job.id}/{n}"))
                try:
                    _, folder, path, _ = resolve_version_paths(root, out, n)
                except FileNotFoundError:
                    folder = root / "versions" / f"v{n}"
                    path = folder / "output"
                active = version["is_latest"]
                if active:
                    job.active_run_id = rid
                db.add(
                    JobRun(
                        id=rid,
                        job_id=job.id,
                        version=n,
                        status=version["status"],
                        output_dir=str(path),
                        config=read_job_config(folder) or {},
                        error_message=job.error_message if active else None,
                        stage=job.stage if active else None,
                        heartbeat=job.updated_at,
                    )
                )
        for old in sm._load_items(queue_file or sm.default_schedule_file()):
            if not old.get("id") or db.get(Schedule, old["id"]):
                continue
            if old.get("status") not in ("done", "failed"):
                old["status"] = "held"
            add_item(db, old)


sm.set_store(ScheduleStore())
