"""Customer, dunning, collections, promise-to-pay and revenue recognition money columns widened to 3 decimals (R2-15)

Continues P2-5 (e4a6b8c0d2f5) and R2-6 (d0f2b4c6e8a1). The NUMERIC(14,2) columns left behind by R2-6 become
NUMERIC(15,3): same integer digits, one more decimal, so every existing 2-decimal value is kept exactly and a
3-decimal currency (KWD, BHD, OMR, JOD, TND) is no longer cut to 2 decimals. Rounding is done in code per
currency (ISO 4217 minor units). NOT touched on purpose: commercial_* and platform_* tables (Zoiko's own billing
in one fixed currency).

Upgrade only widens (lossless). Downgrade narrows back, so it first REFUSES (raises, nothing changed) when any
row holds a value with a non-zero third decimal, because narrowing would round it away.

Revision ID: f1a3c5e7b9d2
Revises: b4e6a8c0d2f3
Create Date: 2026-12-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f1a3c5e7b9d2"
down_revision: Union[str, Sequence[str], None] = "b4e6a8c0d2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, column, nullable)
COLUMNS = [
    ("billing_settings", "late_payment_fee_flat", True),
    ("billing_configurations", "late_payment_fee_flat", True),
    ("billing_configurations", "credit_limit", True),
    ("billing_customers", "credit_limit", True),
    ("billing_customers", "outstanding_balance", True),
    ("billing_customers", "total_revenue", True),
    ("billing_customers", "lifetime_value", True),
    ("billing_customers", "credit_balance", True),
    ("dunning_levels", "fee_amount", True),
    ("dunning_cases", "total_overdue_amount", False),
    ("collections_cases", "total_outstanding", False),
    ("collections_cases", "amount_collected", True),
    ("promise_to_pay", "promise_amount", False),
    ("revenue_recognition_schedules", "total_amount", False),
    ("revenue_recognition_schedules", "recognized_amount", True),
    ("revenue_recognition_schedules", "deferred_amount", True),
    ("revenue_recognition_entries", "amount", False),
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
