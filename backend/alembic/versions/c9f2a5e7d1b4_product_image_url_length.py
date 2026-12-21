"""products.image_url: 500 -> 2048 characters

Real image links (CDN, signed storage URLs) are often longer than 500; saving
one crashed product creation (BUG-46). Widening a varchar rewrites nothing.

Revision ID: c9f2a5e7d1b4
Revises: b4e8d1c6a9f3
Create Date: 2026-12-16

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c9f2a5e7d1b4"
down_revision: Union[str, Sequence[str], None] = "b4e8d1c6a9f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":      # SQLite does not enforce lengths
        op.alter_column("products", "image_url", existing_type=sa.String(length=500), type_=sa.String(length=2048))


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.alter_column("products", "image_url", existing_type=sa.String(length=2048), type_=sa.String(length=500),
                        postgresql_using="left(image_url, 500)")
