"""Add run history and leased publishing. Existing media stay in place."""

import sqlalchemy as sa
from alembic import op

revision = "0003_runs"
down_revision = "0002_remove_auth"


def upgrade():
    schema = sa.inspect(op.get_bind())
    if "active_run_id" not in {c["name"] for c in schema.get_columns("jobs")}:
        op.add_column("jobs", sa.Column("active_run_id", sa.String(36)))
    tables = schema.get_table_names()
    c = sa.Column
    if "job_runs" not in tables:
        op.create_table(
            "job_runs",
            c("id", sa.String(36), primary_key=True),
            c("job_id", sa.String(36), sa.ForeignKey("jobs.id"), nullable=False),
            c("version", sa.Integer, nullable=False),
            c("task_id", sa.String(36)),
            c("status", sa.String(24), nullable=False),
            c("stage", sa.String(64)),
            c("error_message", sa.Text),
            c("heartbeat", sa.DateTime, nullable=False),
            c("config", sa.JSON, nullable=False),
            c("output_dir", sa.String(1024), nullable=False),
            sa.UniqueConstraint("job_id", "version"),
        )
    if "schedules" not in tables:
        op.create_table(
            "schedules",
            c("id", sa.String(64), primary_key=True),
            c("job_id", sa.String(36)),
            c("status", sa.String(24), nullable=False),
            c("payload", sa.JSON, nullable=False),
            c("lease", sa.String(36)),
            c("updated_at", sa.DateTime, nullable=False),
        )
    if "publish_tasks" not in tables:
        op.create_table(
            "publish_tasks",
            c("id", sa.String(36), primary_key=True),
            c("schedule_id", sa.String(64), sa.ForeignKey("schedules.id"), nullable=False),
            c("publish_id", sa.Text),
            c("remote_status", sa.Text),
            c("status", sa.String(24), nullable=False),
        )


def downgrade():
    for name in ("publish_tasks", "schedules", "job_runs"):
        op.drop_table(name)
    op.drop_column("jobs", "active_run_id")
