"""Auto-apply credits off for every organization

Auto-apply credits was saved but never applied before it was wired, and its
default was ON, so nearly every organization has it stored as ON without
having chosen it. Turn it off everywhere; organizations that want it switch
it on in Invoicing Settings. New configurations default to OFF (model).

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd2e3f4a5b6c7'
down_revision: Union[str, Sequence[str], None] = 'c1d2e3f4a5b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("billing_configurations"):
        return
    op.execute("UPDATE billing_configurations SET enable_auto_apply_credits = false")


def downgrade() -> None:
    # The previous stored values were never acted on; nothing to restore.
    pass
