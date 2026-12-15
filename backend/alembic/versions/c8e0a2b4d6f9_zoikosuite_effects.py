"""ZoikoSuite stable effect identity, old-key map and exceptions queue (Part 7, 14 Dec)

Additive: three new tables, no change to any existing table. Nothing reads them while no code records effects, so
existing behaviour is unchanged. Downgrade drops only these three tables (they hold integration bookkeeping; invoices,
payments, tax lines and export history are untouched).

Revision ID: c8e0a2b4d6f9
Revises: d3a5c7e9f1b2
Create Date: 2026-12-14
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c8e0a2b4d6f9"
down_revision: Union[str, Sequence[str], None] = "d3a5c7e9f1b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def _org():
    return sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)


def upgrade() -> None:
    if not _has_table("zs_effects"):
        op.create_table(
            "zs_effects",
            sa.Column("id", sa.Integer(), primary_key=True), _org(),
            sa.Column("effect_id", sa.String(64), nullable=False),
            sa.Column("effect_kind", sa.String(40), nullable=False),
            sa.Column("source_type", sa.String(30), nullable=False),
            sa.Column("source_id", sa.Integer(), nullable=False),
            sa.Column("seller_entity_id", sa.Integer(), nullable=True),
            sa.Column("financial_revision", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("payload_hash", sa.String(64), nullable=False),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("organization_id", "effect_id", name="uq_zs_effect_org_effect"),
        )
        op.create_index("ix_zs_effects_id", "zs_effects", ["id"])
        op.create_index("ix_zs_effects_organization_id", "zs_effects", ["organization_id"])
        op.create_index("ix_zs_effect_source", "zs_effects", ["organization_id", "source_type", "source_id"])
    if not _has_table("zs_effect_key_map"):
        op.create_table(
            "zs_effect_key_map",
            sa.Column("id", sa.Integer(), primary_key=True), _org(),
            sa.Column("legacy_key", sa.String(64), nullable=False),
            sa.Column("effect_id", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("organization_id", "legacy_key", name="uq_zs_keymap_org_key"),
        )
        op.create_index("ix_zs_effect_key_map_id", "zs_effect_key_map", ["id"])
        op.create_index("ix_zs_effect_key_map_organization_id", "zs_effect_key_map", ["organization_id"])
    if not _has_table("zs_exceptions"):
        op.create_table(
            "zs_exceptions",
            sa.Column("id", sa.Integer(), primary_key=True), _org(),
            sa.Column("effect_id", sa.String(64), nullable=False),
            sa.Column("kind", sa.String(30), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="OPEN"),
            sa.Column("detail", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("resolved_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolution_note", sa.Text(), nullable=True),
        )
        op.create_index("ix_zs_exceptions_id", "zs_exceptions", ["id"])
        op.create_index("ix_zs_exceptions_organization_id", "zs_exceptions", ["organization_id"])
        op.create_index("ix_zs_exceptions_effect_id", "zs_exceptions", ["effect_id"])


def downgrade() -> None:
    for table in ("zs_exceptions", "zs_effect_key_map", "zs_effects"):
        if _has_table(table):
            op.drop_table(table)
