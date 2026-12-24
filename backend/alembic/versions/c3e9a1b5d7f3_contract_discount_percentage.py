"""contract discount percentage (UK Part C, C3, 23 Dec 2026)

Adds contracts.discount_percentage: Numeric(5, 2), not null, server default 0, with a check that it is between 0 and
100. A contract's document-level discount was shown on the create screen but never stored, so it never reached the
invoice. Every existing contract becomes 0, which is exactly what its invoices have used so far: no existing row
changes meaning. Additive. The downgrade refuses while any contract has a discount above 0, so no discount is lost.

Revision ID: c3e9a1b5d7f3
Revises: b2d6f8a0c4e1
Create Date: 2026-12-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3e9a1b5d7f3"
down_revision: Union[str, Sequence[str], None] = "b2d6f8a0c4e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE, COLUMN = "contracts", "discount_percentage"
CHECK = "ck_contracts_discount_percentage_range"


def _has_column(bind) -> bool:
    return COLUMN in {c["name"] for c in sa.inspect(bind).get_columns(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    if _has_column(bind):
        return
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(sa.Column(COLUMN, sa.Numeric(5, 2), nullable=False, server_default="0"))
        batch.create_check_constraint(CHECK, f"{COLUMN} >= 0 AND {COLUMN} <= 100")


def downgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind):
        return
    in_use = bind.execute(sa.text(f"SELECT COUNT(*) FROM {TABLE} WHERE {COLUMN} > 0")).scalar() or 0
    if in_use:
        raise RuntimeError(
            f"Refusing to downgrade: {in_use} contract(s) have a discount above 0, and dropping "
            f"{TABLE}.{COLUMN} would lose it. Set those discounts to 0 first if that is really intended."
        )
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.drop_column(COLUMN)
