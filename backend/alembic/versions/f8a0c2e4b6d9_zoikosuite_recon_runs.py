"""ZoikoSuite reconciliation runs (Part 9, 14 Dec)

Additive: one new table. Downgrade drops only it.

Revision ID: f8a0c2e4b6d9
Revises: e6b8d0f2a4c7
Create Date: 2026-12-14
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f8a0c2e4b6d9"
down_revision: Union[str, Sequence[str], None] = "e6b8d0f2a4c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("zs_recon_runs"):
        op.create_table(
            "zs_recon_runs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("layer", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("state", sa.String(24), nullable=False),
            sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
            sa.Column("totals", sa.JSON(), nullable=False),
            sa.Column("details", sa.JSON(), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_zs_recon_runs_id", "zs_recon_runs", ["id"])
        op.create_index("ix_zs_recon_runs_organization_id", "zs_recon_runs", ["organization_id"])


def downgrade() -> None:
    if _has_table("zs_recon_runs"):
        op.drop_table("zs_recon_runs")
