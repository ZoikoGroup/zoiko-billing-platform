"""Feature switches on for features that already exist

The Advanced feature switches now hide the feature's menu and refuse its
API when off. Usage billing, retainers and invoice schedules are available
to every organization today, but their switches defaulted to off (and did
nothing). Turn them on for every existing organization so nothing
disappears; new configurations default to on (model).

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a5b6c7d8e9f0'
down_revision: Union[str, Sequence[str], None] = 'f4a5b6c7d8e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("billing_configurations"):
        return
    op.execute(
        "UPDATE billing_configurations SET enable_usage_billing = true, "
        "enable_retainers = true, enable_schedule_invoicing = true"
    )


def downgrade() -> None:
    pass  # the previous values were never acted on
