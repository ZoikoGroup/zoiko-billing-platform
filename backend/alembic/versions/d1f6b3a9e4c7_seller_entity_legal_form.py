"""The legal form of a seller entity (1 Jan 2027, PR #288)

One nullable column on seller_legal_entities: company, llp, partnership, sole_trader or other. The app checks the value; there is no
database rule. Nothing is filled in: empty means "not said yet", also for every existing company. The running version does not know the
column and keeps working. If the table is busy for more than 5 seconds the migration stops, with nothing changed.

Revision ID: d1f6b3a9e4c7
Revises: c9e4a7b2d6f3
Create Date: 2027-01-01
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d1f6b3a9e4c7"
down_revision: Union[str, Sequence[str], None] = "c9e4a7b2d6f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE, COLUMN = "seller_legal_entities", "legal_form"


def _there() -> bool:
    return COLUMN in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade() -> None:
    postgres = op.get_bind().dialect.name == "postgresql"
    if postgres:
        op.execute("SET LOCAL lock_timeout = '5s'")
    if not _there():
        op.add_column("seller_legal_entities", sa.Column("legal_form", sa.String(20), nullable=True))
    if postgres:
        op.execute("SET LOCAL lock_timeout TO DEFAULT")


def downgrade() -> None:
    if _there():
        op.drop_column(TABLE, COLUMN)
