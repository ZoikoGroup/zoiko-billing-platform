"""Certification flag enforcement (R2-2)

1. tax_certification_scopes.seller_entity_id (nullable, FK seller_legal_entities, SET NULL): the internal key
   enforcement matches on. Existing rows keep NULL (they never match a request until one is set).
2. tax_certification_grandfathers: signed, expiring exceptions (two signatures, at most 90 days).
3. platform_settings: one enforcement-mode key per capability flag (off | audit | enforce). Defaults: audit,
   except E_INVOICE = enforce. Inserted only when missing; nothing existing is changed.

Downgrade removes the grandfather table, the column and ONLY the six setting keys added here.

Revision ID: a7c9e1f3b5d8
Revises: f6b8d0e2a4c7
Create Date: 2026-12-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7c9e1f3b5d8"
down_revision: Union[str, Sequence[str], None] = "f6b8d0e2a4c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MODES = {"payments": "audit", "tax_native": "audit", "tax_provider": "audit", "tenant_managed": "audit",
         "e_invoice": "enforce", "reporting": "audit"}


def upgrade() -> None:
    op.add_column("tax_certification_scopes", sa.Column("seller_entity_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_tax_cert_scope_seller_entity", "tax_certification_scopes", "seller_legal_entities",
                          ["seller_entity_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_tax_certification_scopes_seller_entity_id", "tax_certification_scopes", ["seller_entity_id"])

    op.create_table(
        "tax_certification_grandfathers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scope_id", sa.Integer(), sa.ForeignKey("tax_certification_scopes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("flags", sa.JSON(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("publisher_signed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("publisher_signed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("signatory_signed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("signatory_signed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("revoke_reason", sa.Text(), nullable=True),
    )
    op.create_index("ix_tax_certification_grandfathers_id", "tax_certification_grandfathers", ["id"])
    op.create_index("ix_tax_certification_grandfathers_scope_id", "tax_certification_grandfathers", ["scope_id"])
    op.create_index("ix_tax_cert_grandfathers_scope_expiry", "tax_certification_grandfathers", ["scope_id", "expires_at"])

    bind = op.get_bind()
    for flag, mode in MODES.items():
        bind.execute(sa.text(
            "INSERT INTO platform_settings (key, value, description, category, is_public, created_at, updated_at) "
            "SELECT CAST(:key AS VARCHAR), CAST(:value AS TEXT), CAST(:description AS TEXT), 'tax_certification', false, now(), now() "
            "WHERE NOT EXISTS (SELECT 1 FROM platform_settings WHERE key = CAST(:key_chk AS VARCHAR))"),
            {"key": f"tax_cert_enforce_{flag}", "key_chk": f"tax_cert_enforce_{flag}", "value": mode,
             "description": f"Certification enforcement mode for {flag.upper()} (off | audit | enforce)."})


def downgrade() -> None:
    bind = op.get_bind()
    for flag in MODES:
        bind.execute(sa.text("DELETE FROM platform_settings WHERE key = :key"), {"key": f"tax_cert_enforce_{flag}"})
    op.drop_index("ix_tax_cert_grandfathers_scope_expiry", table_name="tax_certification_grandfathers")
    op.drop_index("ix_tax_certification_grandfathers_scope_id", table_name="tax_certification_grandfathers")
    op.drop_index("ix_tax_certification_grandfathers_id", table_name="tax_certification_grandfathers")
    op.drop_table("tax_certification_grandfathers")
    op.drop_index("ix_tax_certification_scopes_seller_entity_id", table_name="tax_certification_scopes")
    op.drop_constraint("fk_tax_cert_scope_seller_entity", "tax_certification_scopes", type_="foreignkey")
    op.drop_column("tax_certification_scopes", "seller_entity_id")
