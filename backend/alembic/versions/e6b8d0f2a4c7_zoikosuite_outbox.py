"""ZoikoSuite outbox, bindings and emergency pause log (Part 8, 14 Dec)

Additive: three new tables. Nothing writes to them while ZOIKOSUITE_OUTBOX_RECORDING is off (default). Downgrade drops
only these three tables; invoices, payments, tax lines, export history and the Part 7 tables are untouched.

Revision ID: e6b8d0f2a4c7
Revises: c8e0a2b4d6f9
Create Date: 2026-12-14
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e6b8d0f2a4c7"
down_revision: Union[str, Sequence[str], None] = "c8e0a2b4d6f9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def _org(nullable=False):
    return sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=nullable)


def upgrade() -> None:
    if not _has_table("zs_outbox"):
        op.create_table(
            "zs_outbox",
            sa.Column("id", sa.Integer(), primary_key=True), _org(),
            sa.Column("effect_id", sa.String(64), nullable=False),
            sa.Column("financial_revision", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("binding_id", sa.Integer(), nullable=True),
            sa.Column("state", sa.String(24), nullable=False, server_default="QUEUED"),
            sa.Column("envelope", sa.JSON(), nullable=False),
            sa.Column("dependency_effect_ids", sa.JSON(), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("lease_owner", sa.String(64), nullable=True),
            sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_error_code", sa.String(40), nullable=True),
            sa.Column("external_ref", sa.String(120), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("organization_id", "effect_id", "financial_revision", name="uq_zs_outbox_effect_rev"),
        )
        op.create_index("ix_zs_outbox_id", "zs_outbox", ["id"])
        op.create_index("ix_zs_outbox_organization_id", "zs_outbox", ["organization_id"])
        op.create_index("ix_zs_outbox_binding_id", "zs_outbox", ["binding_id"])
        op.create_index("ix_zs_outbox_state", "zs_outbox", ["state"])
    if not _has_table("zs_bindings"):
        op.create_table(
            "zs_bindings",
            sa.Column("id", sa.Integer(), primary_key=True), _org(),
            sa.Column("seller_entity_id", sa.Integer(), nullable=False),
            sa.Column("environment", sa.String(20), nullable=False),
            sa.Column("suite_company_ref", sa.String(120), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="DRAFT"),
            sa.Column("epoch", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("organization_id", "seller_entity_id", "environment", name="uq_zs_binding_scope"),
        )
        op.create_index("ix_zs_bindings_id", "zs_bindings", ["id"])
        op.create_index("ix_zs_bindings_organization_id", "zs_bindings", ["organization_id"])
    if not _has_table("zs_pauses"):
        op.create_table(
            "zs_pauses",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("scope", sa.String(10), nullable=False),
            sa.Column("binding_id", sa.Integer(), nullable=True),
            sa.Column("organization_id", sa.Integer(), nullable=True),
            sa.Column("paused", sa.Integer(), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("set_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("mfa_verified", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("set_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_zs_pauses_id", "zs_pauses", ["id"])
        op.create_index("ix_zs_pauses_binding_id", "zs_pauses", ["binding_id"])
        op.create_index("ix_zs_pauses_organization_id", "zs_pauses", ["organization_id"])


def downgrade() -> None:
    for table in ("zs_pauses", "zs_bindings", "zs_outbox"):
        if _has_table(table):
            op.drop_table(table)
