"""Chay THAT `alembic upgrade head` tren SQLite file tam - xac nhan baseline
tao du bang tren DB moi, idempotent khi chay lai, va "nhan nuoi" duoc DB co
san do create_all tao truoc khi du an co Alembic (kich ban may dev that)."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from api.main import _run_database_migrations
from pipeline.application import schedule_manager as sm
from worker.db.database import make_session_factory
from worker.db.database_models import Base, Job, JobRun, JobStatus, Schedule
from worker.jobs.job_repository import JobRepository
from worker.jobs.schedule_repository import ScheduleStore, import_legacy

REPO_ROOT = Path(__file__).resolve().parents[1]


def _upgrade_head(db_url: str, monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    command.upgrade(Config(str(REPO_ROOT / "alembic.ini")), "head")


def _table_names(db_url: str) -> set[str]:
    engine = sa.create_engine(db_url)
    try:
        return set(sa.inspect(engine).get_table_names())
    finally:
        engine.dispose()


def _sqlite_url(tmp_path: Path, name: str) -> str:
    return f"sqlite:///{(tmp_path / name).as_posix()}"


def test_upgrade_creates_all_tables_on_fresh_db(tmp_path, monkeypatch):
    db_url = _sqlite_url(tmp_path, "fresh.db")

    _upgrade_head(db_url, monkeypatch)

    assert {"jobs", "custom_voices", "alembic_version"} <= _table_names(db_url)


def test_upgrade_twice_is_idempotent(tmp_path, monkeypatch):
    db_url = _sqlite_url(tmp_path, "twice.db")

    _upgrade_head(db_url, monkeypatch)
    _upgrade_head(db_url, monkeypatch)  # khong duoc loi "table already exists"

    assert "jobs" in _table_names(db_url)


def test_upgrade_adopts_db_created_by_create_all(tmp_path, monkeypatch):
    db_url = _sqlite_url(tmp_path, "existing.db")
    engine = sa.create_engine(db_url)
    Base.metadata.create_all(engine)
    engine.dispose()

    _upgrade_head(db_url, monkeypatch)

    assert "alembic_version" in _table_names(db_url)


def test_upgrade_removes_legacy_auth_columns(tmp_path, monkeypatch):
    db_url = _sqlite_url(tmp_path, "legacy-auth.db")
    engine = sa.create_engine(db_url)
    sa.MetaData()
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "CREATE TABLE users "
                "(id VARCHAR(36) PRIMARY KEY, email VARCHAR(255), "
                "password_hash VARCHAR(255), created_at DATETIME)"
            )
        )
        connection.execute(
            sa.text(
                "CREATE TABLE jobs "
                "(id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(36), filename VARCHAR(255), "
                "input_path VARCHAR(1024), output_dir VARCHAR(1024), "
                "status VARCHAR(20), stage VARCHAR(64), error_message TEXT, "
                "created_at DATETIME, updated_at DATETIME)"
            )
        )
        connection.execute(
            sa.text(
                "CREATE TABLE custom_voices "
                "(id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(36), name VARCHAR(255), "
                "ref_audio_path VARCHAR(1024), created_at DATETIME)"
            )
        )
    engine.dispose()

    _upgrade_head(db_url, monkeypatch)

    engine = sa.create_engine(db_url)
    try:
        inspector = sa.inspect(engine)
        assert "users" not in inspector.get_table_names()
        assert "user_id" not in {column["name"] for column in inspector.get_columns("jobs")}
        assert "user_id" not in {
            column["name"] for column in inspector.get_columns("custom_voices")
        }
    finally:
        engine.dispose()


def test_migration_schema_matches_orm_models(tmp_path, monkeypatch):
    """Cot do migration tao phai khop cot ORM khai bao - lech nghia la quen
    cap nhat 1 trong 2 phia khi doi schema."""
    db_url = _sqlite_url(tmp_path, "parity.db")

    _upgrade_head(db_url, monkeypatch)

    engine = sa.create_engine(db_url)
    try:
        inspector = sa.inspect(engine)
        for table_name, table in Base.metadata.tables.items():
            migrated_columns = {col["name"] for col in inspector.get_columns(table_name)}
            orm_columns = {col.name for col in table.columns}
            assert migrated_columns == orm_columns, f"Lech cot o bang {table_name}"
    finally:
        engine.dispose()


def test_api_startup_applies_migrations_to_sqlite(tmp_path, monkeypatch):
    database_url = _sqlite_url(tmp_path, "api-startup.db")
    monkeypatch.setenv("DATABASE_URL", database_url)

    _run_database_migrations()

    engine = sa.create_engine(database_url)
    try:
        assert {"jobs", "custom_voices", "alembic_version"} <= set(
            sa.inspect(engine).get_table_names()
        )
        with engine.connect() as connection:
            version = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one()
        assert version == "0004_analytics"
    finally:
        engine.dispose()


def test_api_startup_creates_missing_sqlite_parent_directory(tmp_path, monkeypatch):
    database_path = tmp_path / "new_storage" / "app.db"
    database_url = _sqlite_url(tmp_path, "new_storage/app.db")
    monkeypatch.setenv("DATABASE_URL", database_url)

    _run_database_migrations()

    assert database_path.exists()


@pytest.fixture(params=["sqlite"] + (["postgres"] if os.getenv("TEST_POSTGRES_URL") else []))
def migrated(request, tmp_path, monkeypatch):
    url = (
        os.environ["TEST_POSTGRES_URL"]
        if request.param == "postgres"
        else _sqlite_url(tmp_path, "atomic.db")
    )
    _upgrade_head(url, monkeypatch)
    factory = make_session_factory(url)
    monkeypatch.setattr(sm, "_store", ScheduleStore(lambda: factory))
    yield factory
    factory.kw["bind"].dispose()


def test_repair_legacy_v4_is_idempotent_and_reserves_v5(migrated, tmp_path):
    import uuid

    root = tmp_path / "old-job"
    out = root / "output"
    out.mkdir(parents=True)
    (root / "job_config.json").write_text('{"meta":{"version":4}}')
    jid = str(uuid.uuid4())
    rid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"vietdub/{jid}/1"))
    with migrated.begin() as db:
        db.add(
            Job(
                id=jid,
                active_run_id=rid,
                status=JobStatus.DONE,
                filename="a",
                input_path=str(root / "a"),
                output_dir=str(out),
            )
        )
        db.flush()
        db.add(JobRun(id=rid, job_id=jid, version=1, status="done", output_dir="old", config={}))
    for _ in range(2):
        import_legacy(migrated, tmp_path / "empty.json")
    repo = JobRepository(migrated)
    with migrated() as db:
        assert db.get(JobRun, rid).version == 4
        assert db.get(JobRun, rid).output_dir == str(out)
    assert repo.reserve(repo.get(jid), {}).version == 5


def test_import_twice(migrated, tmp_path):
    queue = tmp_path / "legacy.json"
    queue.write_text('[{"id":"import-old","status":"pending","scheduled_at":"2020-01-01"}]')

    def check():
        import_legacy(migrated, queue)
        with migrated() as db:
            assert db.get(Schedule, "import-old").status == "held"
            return db.scalar(sa.select(sa.func.count()).select_from(JobRun))

    assert check() == check()
    with migrated() as db:
        assert not db.scalar(sa.select(Job.id).where(Job.active_run_id.is_(None)))


def test_14_15_16_17_duplicate_or_expired_run(migrated, tmp_path):
    repo = JobRepository(migrated)
    job = repo.create("a", tmp_path / "a", tmp_path / "out")
    rid = job.active_run_id
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(lambda _: repo.claim(job.id, rid), range(2))) == 1
        assert repo.update_status(job.id, JobStatus.FAILED, run_id=rid)
        runs = list(pool.map(lambda _: repo.reserve(job, {}), range(2)))
    (new,) = filter(None, runs)
    assert new.version == 2 and new.output_dir != job.output_dir
    assert not repo.claim(job.id, rid)
    assert not repo.update_status(
        job.id, JobStatus.DONE, run_id=rid, before_commit=lambda _: pytest.fail("late publish")
    )
    assert repo.claim(job.id, new.id)
    with migrated.begin() as db:
        db.get(Job, job.id).updated_at = datetime.utcnow() - timedelta(hours=3)
    assert repo.recover() >= 1
    assert repo.get(job.id).status == JobStatus.FAILED and repo.recover() == 0
    assert repo.delete(job.id)


def test_recover_keeps_queued_jobs_alive_while_worker_is_busy(migrated, tmp_path):
    repo = JobRepository(migrated)
    active = repo.create("active", tmp_path / "active", tmp_path / "out_active")
    waiting = repo.create("waiting", tmp_path / "waiting", tmp_path / "out_waiting")
    assert repo.claim(active.id, active.active_run_id)
    with migrated.begin() as db:
        db.get(Job, waiting.id).updated_at = datetime.utcnow() - timedelta(hours=3)
    # Worker van dang chay job `active` -> tuyet doi khong huy job `waiting` dang xep hang sau.
    assert repo.recover() == 0
    assert repo.get(waiting.id).status == JobStatus.QUEUED
    # Khi job `active` xong qua 2 phut va khong co worker nao nhan job `waiting` qua 2h -> thu hoi.
    assert repo.update_status(active.id, JobStatus.DONE, run_id=active.active_run_id)
    assert repo.recover() == 0
    with migrated.begin() as db:
        db.get(Job, active.id).updated_at = datetime.utcnow() - timedelta(minutes=5)
    assert repo.recover() == 1
    assert repo.get(waiting.id).status == JobStatus.FAILED
    assert repo.delete(active.id) and repo.delete(waiting.id)


def test_12_interrupted_send_only_polls(migrated, tmp_path, monkeypatch):
    import uuid

    row = sm.create_schedule(tmp_path / "clip.mp4", datetime.now(), caption=str(uuid.uuid4()))
    with ThreadPoolExecutor(2) as pool:
        leases = list(pool.map(lambda _: sm._store.claim(row), range(2)))
    (lease,) = filter(None, leases)
    sid = row["id"]
    sm._store.update(sid, lease, {"publish_id": "remote"})
    with migrated.begin() as db:
        db.get(Schedule, sid).updated_at = datetime.utcnow() - timedelta(hours=1)
    monkeypatch.setattr(sm, "publish_video_to_tiktok", lambda **kw: pytest.fail("duplicate"))
    monkeypatch.setattr(sm, "fetch_publish_status", lambda pid: {"status": "SEND_TO_USER_INBOX"})
    assert sm.run_due_schedules(only_id=sid)[0]["status"] == "done"
    assert not sm.run_due_schedules(only_id=sid)
    assert sm.delete_schedule(sid)
