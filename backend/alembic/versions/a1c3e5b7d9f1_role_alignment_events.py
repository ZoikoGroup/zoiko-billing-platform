"""Role alignment would-refuse counters (15 Dec 2026)

Additive: one new table. Downgrade drops only it.

Revision ID: a1c3e5b7d9f1
Revises: d1a7e3f5b9c2
Create Date: 2026-12-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1c3e5b7d9f1"
down_revision: Union[str, Sequence[str], None] = "d1a7e3f5b9c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("role_alignment_events"):
        op.create_table(
            "role_alignment_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
            sa.Column("action", sa.String(80), nullable=False),
            sa.Column("role", sa.String(40), nullable=False),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("would_refuse_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("first_seen", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("last_seen", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("organization_id", "action", "role", "day", name="uq_role_alignment_event"),
        )
        op.create_index("ix_role_alignment_events_organization_id", "role_alignment_events", ["organization_id"])
        op.create_index("ix_role_alignment_events_action", "role_alignment_events", ["action"])


def downgrade() -> None:
    if _has_table("role_alignment_events"):
        op.drop_table("role_alignment_events")
