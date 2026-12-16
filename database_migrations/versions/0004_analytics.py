"""Daily channel and video observations entered by the creator."""

import sqlalchemy as sa
from alembic import op

revision = "0004_analytics"
down_revision = "0003_runs"


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("analytics_snapshots"):
        op.create_table(
            "analytics_snapshots",
            sa.Column("scope", sa.String(64), primary_key=True),
            sa.Column("day", sa.Date(), primary_key=True),
            sa.Column("revision", sa.String(36), nullable=False, unique=True),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("data", sa.JSON(), nullable=False),
        )


def downgrade():
    op.drop_table("analytics_snapshots")
