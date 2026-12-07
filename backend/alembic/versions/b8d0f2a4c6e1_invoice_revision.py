"""Invoice revision counter (R2-4)

invoices.revision: integer, NOT NULL, default 1. Bumped by the ORM whenever the invoice's content or one of its
lines changes; POST /invoices/{id}/finalize takes expected_revision and answers 409 on a mismatch (Doc 02 section 04).
Existing rows start at 1. Adding a column with a constant default is a metadata-only change on PostgreSQL 11+.

Downgrade drops the column (only the counter is lost).

Revision ID: b8d0f2a4c6e1
Revises: a7c9e1f3b5d8
Create Date: 2026-12-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b8d0f2a4c6e1"
down_revision: Union[str, Sequence[str], None] = "a7c9e1f3b5d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))


def downgrade() -> None:
    op.drop_column("invoices", "revision")
