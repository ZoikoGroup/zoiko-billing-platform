"""Tenant legacy-to-governed tax migration records (17 Dec 2026, Part 3)

Additive: one new table, no change to any existing table, no data. The feature is behind the rollout flag
``tenant_regime_migration`` (off), so nothing changes for any tenant. Downgrade drops only this table.

Revision ID: b3d5f7a9c1e2
Revises: a2c4e6f8b0d3
Create Date: 2026-12-17
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3d5f7a9c1e2"
down_revision: Union[str, Sequence[str], None] = "a2c4e6f8b0d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OPEN = "status IN ('REQUESTED','APPROVED','CONFIRMED')"


def upgrade() -> None:
    if "tenant_regime_migrations" in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    op.create_table(
        "tenant_regime_migrations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("seller_entity_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("readiness", sa.JSON(), nullable=True),
        sa.Column("requested_by", sa.Integer(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approver_id", sa.Integer(), nullable=True),
        sa.Column("approval_route", sa.String(30), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by", sa.Integer(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rolled_back_by", sa.Integer(), nullable=True),
        sa.Column("rolled_back_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
    )
    op.create_index("ix_tenant_regime_migrations_organization_id", "tenant_regime_migrations", ["organization_id"])
    op.create_index("ix_tenant_regime_migrations_seller_entity_id", "tenant_regime_migrations", ["seller_entity_id"])
    op.create_index("ix_tenant_regime_migrations_status", "tenant_regime_migrations", ["status"])
    op.create_index("uq_tenant_regime_migration_one_open", "tenant_regime_migrations", ["seller_entity_id"], unique=True,
                    sqlite_where=sa.text(OPEN), postgresql_where=sa.text(OPEN))


def downgrade() -> None:
    if "tenant_regime_migrations" in set(sa.inspect(op.get_bind()).get_table_names()):
        op.drop_table("tenant_regime_migrations")
