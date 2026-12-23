"""seller entity aggregate-turnover band (India SAC digits, 23 Dec 2026)

Adds seller_legal_entities.aggregate_turnover_band ('upto_5cr' | 'above_5cr' | 'unknown'), default 'unknown'. It changes nothing by
itself: the 4-digit SAC allowance (78/2020-CT, source IN-11) is behind the rollout flag india_sac_digits_by_turnover, default OFF.
Additive and reversible; every existing entity becomes 'unknown' (today's rule).

Revision ID: a1c5e7b9d3f2
Revises: e7b3d9f1a4c8
Create Date: 2026-12-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1c5e7b9d3f2"
down_revision: Union[str, Sequence[str], None] = "e7b3d9f1a4c8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE, COLUMN = "seller_legal_entities", "aggregate_turnover_band"


def _has_column(bind) -> bool:
    return COLUMN in {c["name"] for c in sa.inspect(bind).get_columns(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    if _has_column(bind):
        return
    op.add_column(TABLE, sa.Column(COLUMN, sa.String(12), nullable=False, server_default="unknown"))


def downgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind):
        return
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column(COLUMN)
