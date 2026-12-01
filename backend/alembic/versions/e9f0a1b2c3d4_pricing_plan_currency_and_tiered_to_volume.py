"""Pricing plans: own currency column; TIERED plans become VOLUME

1. pricing_plans.currency: a plan carries its own currency (the edit form
   could never save one; the API used to show the product's). Backfilled from
   each plan's product so every existing plan keeps showing what it showed.
2. TIERED and VOLUME were the same calculation (price_resolver treats TIERED as
   VOLUME), so existing TIERED pricing plans / subscription plans are relabelled
   VOLUME. No tier rows or prices are touched, so no invoice amount changes.

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e9f0a1b2c3d4'
down_revision: Union[str, Sequence[str], None] = 'd8e9f0a1b2c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return insp.has_table(table) and column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has_column("pricing_plans", "currency"):
        op.add_column("pricing_plans", sa.Column("currency", sa.String(length=3), nullable=True))
    op.execute(
        "UPDATE pricing_plans SET currency = "
        "(SELECT products.currency FROM products WHERE products.id = pricing_plans.product_id) "
        "WHERE currency IS NULL"
    )
    # The column stores the enum NAME (CaseInsensitiveEnum), read back case-insensitively.
    for table in ("pricing_plans", "subscription_plans"):
        if _has_column(table, "pricing_model"):
            op.execute(f"UPDATE {table} SET pricing_model = 'VOLUME' WHERE UPPER(pricing_model) = 'TIERED'")


def downgrade() -> None:
    # TIERED -> VOLUME is not reversible (the two were never distinguishable).
    if _has_column("pricing_plans", "currency"):
        op.drop_column("pricing_plans", "currency")
