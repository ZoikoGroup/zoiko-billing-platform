"""Show shipping on by default

"Show shipping" now controls the shipping row on the invoice PDF, email and
public page. It defaulted to off and did nothing, while the public page
always showed a charged shipping amount; turn it on everywhere so no
charged shipping disappears from a customer-facing document.

Revision ID: c7d8e9f0a1b2
Revises: b6c7d8e9f0a1
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c7d8e9f0a1b2'
down_revision: Union[str, Sequence[str], None] = 'b6c7d8e9f0a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("billing_configurations"):
        return
    op.execute("UPDATE billing_configurations SET show_shipping = true")


def downgrade() -> None:
    pass
