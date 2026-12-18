"""Country and state of a tax registration (15 Dec 2026, UX decision 6)

Additive: three nullable columns on entity_tax_registrations. jurisdiction_id is kept and stays authoritative.
Backfill derives country / ISO 3166-2 state from the registration's jurisdiction; a registration whose jurisdiction has
no country is not guessed: geo_review = 'needs_review' lists it for a person. Downgrade drops only the new columns.

Revision ID: c4e6a8b0d2f4
Revises: b2d4f6a8c0e2
Create Date: 2026-12-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4e6a8b0d2f4"
down_revision: Union[str, Sequence[str], None] = "b2d4f6a8c0e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "entity_tax_registrations"
NEW = ("country_code", "subdivision_code", "geo_review")


def _cols() -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade() -> None:
    have = _cols()
    if "country_code" not in have:
        op.add_column(TABLE, sa.Column("country_code", sa.String(2), nullable=True))
    if "subdivision_code" not in have:
        op.add_column(TABLE, sa.Column("subdivision_code", sa.String(10), nullable=True))
    if "geo_review" not in have:
        op.add_column(TABLE, sa.Column("geo_review", sa.String(16), nullable=True))
    from app.modules.tax.registration_geo import backfill

    backfill(op.get_bind())


def downgrade() -> None:
    for name in NEW:
        if name in _cols():
            with op.batch_alter_table(TABLE) as batch:
                batch.drop_column(name)
