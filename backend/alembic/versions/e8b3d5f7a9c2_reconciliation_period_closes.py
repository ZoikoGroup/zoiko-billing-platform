"""Reconciliation period close with maker-checker override (Task 12, spec 05)

New table reconciliation_period_closes: one row per (organization, period) recording a close, or a blocked close and
the override by a second user. Additive. Downgrade drops the table.

Revision ID: e8b3d5f7a9c2
Revises: d7a2c4e6f8b1
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e8b3d5f7a9c2"
down_revision: Union[str, Sequence[str], None] = "d7a2c4e6f8b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "reconciliation_period_closes"


def _has_table() -> bool:
    return TABLE in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _has_table():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("unresolved_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unresolved_summary", sa.JSON(), nullable=True),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("requested_at", sa.DateTime(), nullable=False),
        sa.Column("closed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("override_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("override_reason", sa.String(500), nullable=True),
        sa.Column("override_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("organization_id", "period_start", "period_end", name="uq_recon_period_org_range"),
    )
    op.create_index(f"ix_{TABLE}_id", TABLE, ["id"])
    op.create_index(f"ix_{TABLE}_organization_id", TABLE, ["organization_id"])


def downgrade() -> None:
    if _has_table():
        op.drop_table(TABLE)
