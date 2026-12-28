"""Optional "Sold by" on products and "Billed by" on customers (28 Dec 2026, item 82)

Two nullable columns that point at the organization's own company (seller_legal_entities). Additive only: no row is read,
changed or filled in. Empty means "not chosen", which keeps today's behaviour.

Revision ID: a6e3c9d2f5b8
Revises: d8b2f6a4c1e7
Create Date: 2026-12-28
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a6e3c9d2f5b8"
down_revision: Union[str, Sequence[str], None] = "d8b2f6a4c1e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (("products", "sold_by_entity_id"), ("billing_customers", "billed_by_entity_id"))


def _has(table: str, column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table, column in COLUMNS:
        if _has(table, column):
            continue
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column(column, sa.Integer(), nullable=True))
            batch.create_foreign_key(f"fk_{table}_{column}", "seller_legal_entities", [column], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    for table, column in reversed(COLUMNS):
        if not _has(table, column):
            continue
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(f"fk_{table}_{column}", type_="foreignkey")
            batch.drop_column(column)
