"""Finalize Idempotency-Key store (21 Dec 2026, next batch B2)

Additive: one new table, no change to any existing table, no data. Today a finalize key is recorded as a row in
billing_audit_logs (no uniqueness). This table lets the DATABASE guarantee one record per (organization, invoice, key).
Nothing reads it until the code that uses it is deployed; older code ignores it. Downgrade drops only this table (keys
recorded in it are lost; a key replayed afterwards is treated as new, and the invoice-status claim still stops a second
issue).

Revision ID: e8a1c3d5f7b9
Revises: b3d5f7a9c1e2
Create Date: 2026-12-21
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e8a1c3d5f7b9"
down_revision: Union[str, Sequence[str], None] = "b3d5f7a9c1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if "invoice_finalize_keys" in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    op.create_table(
        "invoice_finalize_keys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("idempotency_key", sa.String(255), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.UniqueConstraint("organization_id", "invoice_id", "idempotency_key", name="uq_invoice_finalize_key"),
    )
    op.create_index("ix_invoice_finalize_keys_organization_id", "invoice_finalize_keys", ["organization_id"])
    op.create_index("ix_invoice_finalize_keys_invoice_id", "invoice_finalize_keys", ["invoice_id"])


def downgrade() -> None:
    if "invoice_finalize_keys" in set(sa.inspect(op.get_bind()).get_table_names()):
        op.drop_table("invoice_finalize_keys")
