"""Contract, quotation, subscription, discount and price money columns widened to 3 decimals (R2-6)

Continues P2-5 (e4a6b8c0d2f5). The remaining NUMERIC(14,2) money columns of the quote -> contract -> subscription
-> invoice chain become NUMERIC(15,3): same integer digits, one more decimal, so every existing 2-decimal value
is kept exactly and a 3-decimal currency (KWD, BHD, OMR, JOD, TND) is no longer cut to 2 decimals. Unit prices
(NUMERIC(16,4)), percentages, quantities and exchange rates already had room and are not touched. Rounding is
done in code per currency (ISO 4217 minor units), not by the column.

Upgrade only widens (lossless). Downgrade narrows back, so it first REFUSES (raises, nothing changed) when any
row holds a value with a non-zero third decimal, because narrowing would round it away; settle or back up
those rows first.

Revision ID: d0f2b4c6e8a1
Revises: b8d0f2a4c6e1
Create Date: 2026-12-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d0f2b4c6e8a1"
down_revision: Union[str, Sequence[str], None] = "b8d0f2a4c6e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, column, nullable)
COLUMNS = [
    ("products", "default_price", True),
    ("products", "cost_price", True),
    ("products", "original_price", True),
    ("pricing_plans", "flat_fee", True),
    ("pricing_plans", "setup_fee", True),
    ("plan_tiers", "flat_fee", True),
    ("pricing_rule_tiers", "discount_amount", True),
    ("pricing_rule_tiers", "flat_fee", True),
    ("discounts", "min_order_amount", True),
    ("discounts", "max_discount_amount", True),
    ("discount_usages", "order_amount", False),
    ("discount_usages", "discount_amount", False),
    ("currency_pricing", "cost_price", True),
    ("contracts", "value", True),
    ("contract_items", "discount_amount", True),
    ("contract_items", "tax_amount", True),
    ("contract_items", "total_amount", False),
    ("quotations", "subtotal", True),
    ("quotations", "discount_amount", True),
    ("quotations", "tax_amount", True),
    ("quotations", "total_amount", True),
    ("quotation_items", "discount_amount", True),
    ("quotation_items", "tax_amount", True),
    ("quotation_items", "total_amount", False),
    ("quotation_items", "original_amount", True),
    ("quotation_items", "converted_amount", True),
    ("subscription_plans", "setup_fee", True),
    ("subscriptions", "setup_fee", True),
    ("subscriptions", "discount_amount", True),
]


def refuse_if_third_decimal(bind) -> None:
    """Raise (before anything is changed) if narrowing to 2 decimals would round a stored value away."""
    for table, column, _nullable in COLUMNS:
        bad = bind.execute(sa.text(
            f'SELECT 1 FROM "{table}" WHERE "{column}" IS NOT NULL AND "{column}" <> round("{column}", 2) LIMIT 1'
        )).first()
        if bad:
            raise RuntimeError(
                f"Cannot downgrade: {table}.{column} holds a value with a third decimal (3-decimal currency). "
                "Narrowing would round it away; settle or back up those rows first."
            )


def upgrade() -> None:
    for table, column, nullable in COLUMNS:
        op.alter_column(table, column, existing_type=sa.Numeric(14, 2), type_=sa.Numeric(15, 3),
                        existing_nullable=nullable)


def downgrade() -> None:
    refuse_if_third_decimal(op.get_bind())
    for table, column, nullable in reversed(COLUMNS):
        op.alter_column(table, column, existing_type=sa.Numeric(15, 3), type_=sa.Numeric(14, 2),
                        existing_nullable=nullable)
