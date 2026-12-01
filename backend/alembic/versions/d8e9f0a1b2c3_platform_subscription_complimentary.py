"""Platform subscription: complimentary / manual marker

A Super Admin can mark an ACTIVE platform subscription "complimentary /
manual" (no platform invoice) with a recorded reason, instead of invoicing
it. The renewal job still advances the period but raises no invoice.

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd8e9f0a1b2c3'
down_revision: Union[str, Sequence[str], None] = 'c7d8e9f0a1b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return insp.has_table(table) and column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has_column("commercial_subscriptions", "is_complimentary"):
        op.add_column("commercial_subscriptions",
                      sa.Column("is_complimentary", sa.Boolean(), nullable=False, server_default=sa.false()))
    for name, kind in (("complimentary_reason", sa.Text()), ("complimentary_set_by", sa.Integer()),
                       ("complimentary_set_at", sa.DateTime())):
        if not _has_column("commercial_subscriptions", name):
            op.add_column("commercial_subscriptions", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    for name in ("complimentary_set_at", "complimentary_set_by", "complimentary_reason", "is_complimentary"):
        if _has_column("commercial_subscriptions", name):
            op.drop_column("commercial_subscriptions", name)
