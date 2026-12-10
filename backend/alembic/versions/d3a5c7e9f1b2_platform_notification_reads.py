"""Super Admin notification read state (platform_notification_reads)

The Super Admin bell and Notifications page count unread platform
notifications (open attention items and recent platform audit events). This
table holds each Super Admin's read state: one row per item read, plus one
"all" row (source_id 0) for the last "Mark all as read".

Revision ID: d3a5c7e9f1b2
Revises: b5d7f9a1c3e6
Create Date: 2026-12-10
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d3a5c7e9f1b2"
down_revision: Union[str, Sequence[str], None] = "b5d7f9a1c3e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "platform_notification_reads"


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(TABLE):
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("read_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "source", "source_id", name="uq_platform_notification_reads_item"),
    )


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(TABLE):
        op.drop_table(TABLE)
