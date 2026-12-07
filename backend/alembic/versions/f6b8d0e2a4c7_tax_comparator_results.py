"""Stripe Tax comparator results (P2-6)

New table only (tenant rows, organization_id NOT NULL): tax_comparator_results holds, per quote, the status of the
comparison with Stripe Tax and the differences found. The comparator is never a source of truth; nothing else
reads this table. Downgrade drops it (loses only comparison records).

Revision ID: f6b8d0e2a4c7
Revises: e4a6b8c0d2f5
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f6b8d0e2a4c7"
down_revision: Union[str, Sequence[str], None] = "e4a6b8c0d2f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tax_comparator_results",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("tax_quote_id", sa.Integer(), sa.ForeignKey("tax_quotes.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("comparator", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("engine_tax", sa.Numeric(15, 3), nullable=True),
        sa.Column("comparator_tax", sa.Numeric(15, 3), nullable=True),
        sa.Column("difference", sa.Numeric(15, 3), nullable=True),
        sa.Column("differences", sa.JSON(), nullable=True),
        sa.Column("reason_code", sa.String(40), nullable=True),
        sa.Column("compared_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "tax_quote_id", "comparator", name="uq_tax_comparator_quote"),
    )
    for col in ("organization_id", "tax_quote_id", "comparator", "status", "compared_at"):
        op.create_index(f"ix_tax_comparator_results_{col}", "tax_comparator_results", [col])
    op.create_index("ix_tax_comparator_results_id", "tax_comparator_results", ["id"])


def downgrade() -> None:
    for col in ("id", "compared_at", "status", "comparator", "tax_quote_id", "organization_id"):
        op.drop_index(f"ix_tax_comparator_results_{col}", table_name="tax_comparator_results")
    op.drop_table("tax_comparator_results")
