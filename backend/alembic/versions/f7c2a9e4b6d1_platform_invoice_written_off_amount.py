"""platform_invoices.written_off_amount (21 Dec 2026, next batch B5)

Additive: one new column, NOT NULL with default 0. Until now a write-off only lowered balance_due, so it was visible only
as total - paid - balance_due. The column stores it, so reconciliation can check balance_due = total - paid - written_off
and tell a write-off from a real mismatch. Existing rows are backfilled from the implied amount where it is above 0.
Older code ignores the column (it has a default). Downgrade drops only the column (the balances stay as they are).

Revision ID: f7c2a9e4b6d1
Revises: e8a1c3d5f7b9
Create Date: 2026-12-21
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f7c2a9e4b6d1"
down_revision: Union[str, Sequence[str], None] = "e8a1c3d5f7b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "platform_invoices"
COLUMN = "written_off_amount"


def _columns() -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade() -> None:
    if COLUMN not in _columns():
        op.add_column(TABLE, sa.Column(COLUMN, sa.Numeric(14, 2), nullable=False, server_default="0"))
    # Backfill: only rows whose balance is below total - paid (an earlier write-off). Safe to repeat: it sets the same value.
    op.execute(
        f"UPDATE {TABLE} SET {COLUMN} = total_amount - paid_amount - balance_due "
        f"WHERE total_amount - paid_amount - balance_due > 0 AND {COLUMN} = 0"
    )


def downgrade() -> None:
    if COLUMN in _columns():
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_column(COLUMN)
