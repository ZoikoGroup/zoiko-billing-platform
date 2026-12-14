"""Pilot tenant allow-list and daily pilot reconciliation (Part C, UK / AU Wave 1)

Additive: two new tables, no change to any existing table. Nothing reads them until a scope has a pilot row, so
existing behaviour is unchanged. Downgrade drops the two tables (their content is pilot bookkeeping only; invoices,
tax lines and documents are untouched).

Revision ID: b6d8f0a2c4e7
Revises: a4c6e8b0d2f3
Create Date: 2026-12-09
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b6d8f0a2c4e7"
down_revision: Union[str, Sequence[str], None] = "a4c6e8b0d2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def _fk(col, target, nullable=True, ondelete="SET NULL"):
    return sa.Column(col, sa.Integer(), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    if not _has_table("tax_pilot_tenants"):
        op.create_table(
            "tax_pilot_tenants",
            sa.Column("id", sa.Integer(), primary_key=True),
            _fk("scope_id", "tax_certification_scopes.id", False, "CASCADE"),
            _fk("organization_id", "organizations.id", False, "RESTRICT"),
            sa.Column("reason", sa.Text(), nullable=False),
            _fk("created_by", "users.id"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            _fk("publisher_signed_by", "users.id"),
            sa.Column("publisher_signed_at", sa.DateTime(timezone=True), nullable=True),
            _fk("signatory_signed_by", "users.id"),
            sa.Column("signatory_signed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            _fk("revoked_by", "users.id"),
            sa.Column("revoke_reason", sa.Text(), nullable=True),
        )
        op.create_index("ix_tax_pilot_tenants_id", "tax_pilot_tenants", ["id"])
        op.create_index("ix_tax_pilot_tenants_scope_id", "tax_pilot_tenants", ["scope_id"])
        op.create_index("ix_tax_pilot_tenants_organization_id", "tax_pilot_tenants", ["organization_id"])
        op.create_index("ix_tax_pilot_tenants_scope_org", "tax_pilot_tenants", ["scope_id", "organization_id"])
    if not _has_table("tax_pilot_reconciliations"):
        op.create_table(
            "tax_pilot_reconciliations",
            sa.Column("id", sa.Integer(), primary_key=True),
            _fk("scope_id", "tax_certification_scopes.id", False, "CASCADE"),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("totals", sa.JSON(), nullable=False),
            sa.Column("exceptions", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("scope_id", "day", name="uq_tax_pilot_recon_scope_day"),
        )
        op.create_index("ix_tax_pilot_reconciliations_id", "tax_pilot_reconciliations", ["id"])
        op.create_index("ix_tax_pilot_reconciliations_scope_id", "tax_pilot_reconciliations", ["scope_id"])


def downgrade() -> None:
    for table in ("tax_pilot_reconciliations", "tax_pilot_tenants"):
        if _has_table(table):
            op.drop_table(table)
