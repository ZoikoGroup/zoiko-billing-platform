"""Tenant Finance Approver check columns (15 Dec 2026)

Additive: a new table finance_approval_requests, and nullable columns.

Detail: registrations get a check state and pending changes; activations get a tenant-check stage.
Existing rows keep NULL = no check required, so they stay effective. Downgrade drops only these columns.

Revision ID: b2d4f6a8c0e2
Revises: a1c3e5b7d9f1
Create Date: 2026-12-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b2d4f6a8c0e2"
down_revision: Union[str, Sequence[str], None] = "a1c3e5b7d9f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REG = "entity_tax_registrations"
ACT = "entity_tax_activations"


def _cols(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _add(table: str, column: sa.Column) -> None:
    if column.name not in _cols(table):
        op.add_column(table, column)


def upgrade() -> None:
    if "finance_approval_requests" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "finance_approval_requests",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("subject_ref", sa.String(120), nullable=True),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("state", sa.String(12), nullable=False, server_default="pending"),
            sa.Column("proposed_by", sa.Integer(), nullable=True),
            sa.Column("decided_by", sa.Integer(), nullable=True),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("decision_reason", sa.Text(), nullable=True),
            sa.Column("result_ref", sa.String(120), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_finance_approval_requests_organization_id", "finance_approval_requests", ["organization_id"])
        op.create_index("ix_finance_approval_requests_kind", "finance_approval_requests", ["kind"])
        op.create_index("ix_finance_approval_requests_state", "finance_approval_requests", ["state"])
    _add(REG, sa.Column("check_state", sa.String(12), nullable=True))
    _add(REG, sa.Column("pending_changes", sa.JSON(), nullable=True))
    _add(REG, sa.Column("check_proposed_by", sa.Integer(), nullable=True))
    _add(REG, sa.Column("checked_by", sa.Integer(), nullable=True))
    _add(REG, sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True))
    _add(REG, sa.Column("check_reason", sa.Text(), nullable=True))
    _add(ACT, sa.Column("tenant_check_state", sa.String(12), nullable=True))
    _add(ACT, sa.Column("tenant_checked_by", sa.Integer(), nullable=True))
    _add(ACT, sa.Column("tenant_checked_at", sa.DateTime(timezone=True), nullable=True))
    _add(ACT, sa.Column("tenant_check_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    if "finance_approval_requests" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("finance_approval_requests")
    for table, names in ((REG, ["check_state", "pending_changes", "check_proposed_by", "checked_by", "checked_at", "check_reason"]),
                         (ACT, ["tenant_check_state", "tenant_checked_by", "tenant_checked_at", "tenant_check_reason"])):
        for name in names:
            if name in _cols(table):
                with op.batch_alter_table(table) as batch:
                    batch.drop_column(name)
