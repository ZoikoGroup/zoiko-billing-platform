"""The currency a flat late fee was set in (28 Dec 2026, item 101)

One nullable column on billing_configurations and one on dunning_levels. Additive only: no row is read, changed or filled in.
Empty means "the organization's base currency", which is what every amount saved before this was.

Revision ID: c4e8a1b6d9f2
Revises: b9d4f1a7c3e6
Create Date: 2026-12-28
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4e8a1b6d9f2"
down_revision: Union[str, Sequence[str], None] = "b9d4f1a7c3e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (("billing_configurations", "late_payment_fee_currency"), ("dunning_levels", "fee_currency"))


def _has(table: str, column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table, column in COLUMNS:
        if not _has(table, column):
            op.add_column(table, sa.Column(column, sa.String(3), nullable=True))


def downgrade() -> None:
    for table, column in reversed(COLUMNS):
        if _has(table, column):
            op.drop_column(table, column)
