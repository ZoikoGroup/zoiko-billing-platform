"""India supply evidence slots (export LUT/bond, foreign-currency receipt, SEZ authorisation, OIDAR buyer status)

New tenant table india_supply_evidence. Data only: no tax rule reads the values yet. Additive. Downgrade drops it.

Revision ID: f9c4e6a8b0d2
Revises: e8b3d5f7a9c2
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f9c4e6a8b0d2"
down_revision: Union[str, Sequence[str], None] = "e8b3d5f7a9c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "india_supply_evidence"


def _has_table() -> bool:
    return TABLE in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _has_table():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("seller_entity_id", sa.Integer(), sa.ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("reference", sa.String(100), nullable=True),
        sa.Column("buyer_status", sa.String(30), nullable=True),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("amount", sa.String(40), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    for col in ("id", "organization_id", "kind", "customer_id", "seller_entity_id", "invoice_id"):
        op.create_index(f"ix_{TABLE}_{col}", TABLE, [col])


def downgrade() -> None:
    if _has_table():
        op.drop_table(TABLE)
