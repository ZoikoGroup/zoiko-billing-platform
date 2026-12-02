"""Accounting export batches and records (P1-7)

New tables only (tenant data, organization_id NOT NULL): accounting_export_batches,
accounting_export_records. Nothing existing is touched. Downgrade drops them (records first); it loses
only the export history created from this revision on (the accounting system keeps what it received).

Revision ID: a9c1e3b5d7f2
Revises: f8b0d2e4a6c9
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9c1e3b5d7f2"
down_revision: Union[str, Sequence[str], None] = "f8b0d2e4a6c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _org():
    return sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "accounting_export_batches",
        sa.Column("id", sa.Integer(), primary_key=True), _org(),
        sa.Column("target", sa.String(40), nullable=False),
        sa.Column("batch_key", sa.String(64), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("runs", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("records_sent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reconciliation", sa.JSON(), nullable=True),
        sa.Column("reconciled", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "target", "batch_key", name="uq_accounting_export_batch_key"),
    )
    op.create_index("ix_accounting_export_batches_id", "accounting_export_batches", ["id"])
    op.create_index("ix_accounting_export_batches_organization_id", "accounting_export_batches", ["organization_id"])

    op.create_table(
        "accounting_export_records",
        sa.Column("id", sa.Integer(), primary_key=True), _org(),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("accounting_export_batches.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("target", sa.String(40), nullable=False),
        sa.Column("record_type", sa.String(30), nullable=False),
        sa.Column("record_id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("external_ref", sa.String(120), nullable=True),
        sa.Column("error_code", sa.String(60), nullable=True),
        sa.Column("supersedes_key", sa.String(64), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "target", "idempotency_key", name="uq_accounting_export_record_key"),
    )
    op.create_index("ix_accounting_export_records_id", "accounting_export_records", ["id"])
    op.create_index("ix_accounting_export_records_organization_id", "accounting_export_records", ["organization_id"])
    op.create_index("ix_accounting_export_records_batch_id", "accounting_export_records", ["batch_id"])
    op.create_index("ix_accounting_export_record_source", "accounting_export_records",
                    ["organization_id", "target", "record_type", "record_id"])


def downgrade() -> None:
    op.drop_table("accounting_export_records")
    op.drop_table("accounting_export_batches")
