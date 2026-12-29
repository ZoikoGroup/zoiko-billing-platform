"""Note to customer on a credit note (29 Dec 2026, item 135)

credit_notes.customer_note: the optional text a customer reads on the PDF and in the email. The reason stays internal.
Additive only: optional, no existing row is read or filled in (an empty note prints nothing).

Revision ID: e3b7d1a9f4c6
Revises: d7f2b9c4a1e8
Create Date: 2026-12-29
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e3b7d1a9f4c6"
down_revision: Union[str, Sequence[str], None] = "d7f2b9c4a1e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has() -> bool:
    return "customer_note" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("credit_notes")}


def upgrade() -> None:
    if not _has():
        op.add_column("credit_notes", sa.Column("customer_note", sa.Text(), nullable=True))


def downgrade() -> None:
    if _has():
        op.drop_column("credit_notes", "customer_note")
