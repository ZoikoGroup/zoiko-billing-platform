"""Tenant period close, date redirects and approval limits (16 Dec 2026)

Additive: three new tables, no change to any existing table. Downgrade drops only these tables.

- tenant_period_closes: an Org Admin asks to close a month for a seller entity; a Finance Approver approves (or rejects);
  a reopen needs the same two people.
- period_date_redirects: when a document would be dated in a closed period it takes the next open date, and the original
  date is recorded here (no column is added to invoices, credit notes or debit notes).
- approval_limits: per organization and currency, the amount below which credit notes, refunds, write-offs and debit
  notes need no approval. Proposed by an Org Admin, decided by a Finance Approver. Empty = everything needs approval.

Revision ID: d6f8a0c2e4b6
Revises: c4e6a8b0d2f4
Create Date: 2026-12-16
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d6f8a0c2e4b6"
down_revision: Union[str, Sequence[str], None] = "c4e6a8b0d2f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    have = _tables()
    if "tenant_period_closes" not in have:
        op.create_table(
            "tenant_period_closes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("seller_entity_id", sa.Integer(), nullable=True),
            sa.Column("period_start", sa.Date(), nullable=False),
            sa.Column("period_end", sa.Date(), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("requested_by", sa.Integer(), nullable=False),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("request_note", sa.Text(), nullable=True),
            sa.Column("decided_by", sa.Integer(), nullable=True),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("decision_reason", sa.Text(), nullable=True),
            sa.Column("override_reason", sa.Text(), nullable=True),
            sa.Column("unresolved_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("unresolved_summary", sa.JSON(), nullable=True),
            sa.Column("reopen_requested_by", sa.Integer(), nullable=True),
            sa.Column("reopen_requested_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("reopen_reason", sa.Text(), nullable=True),
            sa.Column("history", sa.JSON(), nullable=True),
            sa.UniqueConstraint("organization_id", "seller_entity_id", "period_start", name="uq_tenant_period_close"),
        )
        op.create_index("ix_tenant_period_closes_organization_id", "tenant_period_closes", ["organization_id"])
        op.create_index("ix_tenant_period_closes_status", "tenant_period_closes", ["status"])
    if "period_date_redirects" not in have:
        op.create_table(
            "period_date_redirects",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("document_type", sa.String(30), nullable=False),
            sa.Column("document_id", sa.Integer(), nullable=False),
            sa.Column("original_date", sa.Date(), nullable=False),
            sa.Column("effective_date", sa.Date(), nullable=False),
            sa.Column("period_close_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_period_date_redirects_organization_id", "period_date_redirects", ["organization_id"])
        op.create_index("ix_period_date_redirects_document", "period_date_redirects", ["document_type", "document_id"])
    if "approval_limits" not in have:
        op.create_table(
            "approval_limits",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("state", sa.String(12), nullable=False),
            sa.Column("proposed_by", sa.Integer(), nullable=False),
            sa.Column("proposed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("decided_by", sa.Integer(), nullable=True),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("decision_reason", sa.Text(), nullable=True),
        )
        op.create_index("ix_approval_limits_organization_id", "approval_limits", ["organization_id"])
        op.create_index("ix_approval_limits_state", "approval_limits", ["state"])


def downgrade() -> None:
    have = _tables()
    for table in ("approval_limits", "period_date_redirects", "tenant_period_closes"):
        if table in have:
            op.drop_table(table)
