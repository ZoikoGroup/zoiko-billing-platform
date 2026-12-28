"""Optional contact email and phone on a seller entity (28 Dec 2026, item 87)

Two nullable columns on seller_legal_entities, printed on that company's PDFs, emails and preview. Additive only: no row is
read, changed or filled in. Empty means "print none"; the organization's own phone and email are never used instead.

Revision ID: b9d4f1a7c3e6
Revises: a6e3c9d2f5b8
Create Date: 2026-12-28
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b9d4f1a7c3e6"
down_revision: Union[str, Sequence[str], None] = "a6e3c9d2f5b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "seller_legal_entities"
COLUMNS = (("contact_email", 255), ("contact_phone", 50))


def _has(column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade() -> None:
    for column, length in COLUMNS:
        if not _has(column):
            op.add_column(TABLE, sa.Column(column, sa.String(length), nullable=True))


def downgrade() -> None:
    for column, _ in reversed(COLUMNS):
        if _has(column):
            op.drop_column(TABLE, column)
