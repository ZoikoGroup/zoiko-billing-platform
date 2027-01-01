"""seller entity legal form (1 Jan 2027)

Adds seller_legal_entities.legal_form: company | llp | partnership | sole_trader | other, or empty. Nullable, no default, and no
existing row is written: every company starts "not set", which is what the running version assumes. The UK brand-only check (spec
v2.0 section 7) skips sole traders, partnerships and other forms, because they trade under a plain name with no "Ltd" ending.
Additive and reversible.

Revision ID: d4f8a2c6e1b9
Revises: c9e4a7b2d6f3
Create Date: 2027-01-01
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4f8a2c6e1b9"
down_revision: Union[str, Sequence[str], None] = "c9e4a7b2d6f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE, COLUMN = "seller_legal_entities", "legal_form"


def _has_column(bind) -> bool:
    return COLUMN in {c["name"] for c in sa.inspect(bind).get_columns(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    if _has_column(bind):
        return
    op.add_column(TABLE, sa.Column(COLUMN, sa.String(16), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind):
        return
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column(COLUMN)
