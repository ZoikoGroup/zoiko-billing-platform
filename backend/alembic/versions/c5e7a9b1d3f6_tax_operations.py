"""Persisted fiscal-finalize operations: tax_operations (P1-3)

New table only (tenant data, organization_id NOT NULL). Nothing existing is
touched. Downgrade drops the table; it holds only operation records created from
this revision on (the invoices and quotes they refer to are unaffected).

Revision ID: c5e7a9b1d3f6
Revises: b4d6f8a0c2e5
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5e7a9b1d3f6"
down_revision: Union[str, Sequence[str], None] = "b4d6f8a0c2e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tax_operations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("operation_id", sa.String(36), nullable=False),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("operation_type", sa.String(40), nullable=False, server_default="FINALIZE_INVOICE"),
        sa.Column("document_type", sa.String(20), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("tax_quote_id", sa.Integer(), sa.ForeignKey("tax_quotes.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("state", sa.String(30), nullable=False),
        sa.Column("correlation_id", sa.String(64), nullable=False),
        sa.Column("hold_code", sa.String(60), nullable=True),
        sa.Column("safe_error", sa.Text(), nullable=True),
        sa.Column("next_action", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("operation_id", name="uq_tax_operations_operation_id"),
    )
    op.create_index("ix_tax_operations_id", "tax_operations", ["id"])
    op.create_index("ix_tax_operations_organization_id", "tax_operations", ["organization_id"])
    op.create_index("ix_tax_operations_state", "tax_operations", ["state"])
    op.create_index("ix_tax_operations_document", "tax_operations", ["organization_id", "document_type", "document_id"])


def downgrade() -> None:
    for ix in ("ix_tax_operations_document", "ix_tax_operations_state", "ix_tax_operations_organization_id",
               "ix_tax_operations_id"):
        op.drop_index(ix, table_name="tax_operations")
    op.drop_table("tax_operations")
