"""add support_email to billing_configurations

Settings -> Organization Information has a Support Email field, but
BillingConfiguration had no column for it: Pydantic dropped the key from the
update payload, the PUT returned 200, and the value vanished on refresh
(BUG-04). Adds the column; the email branding now prefers it over
billing_email for the customer-facing support address.

Revision ID: a7d3e9b1c5f2
Revises: f8a0c2e4b6d9
Create Date: 2026-12-15

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7d3e9b1c5f2"
down_revision: Union[str, Sequence[str], None] = "f8a0c2e4b6d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("billing_configurations")}
    if "support_email" not in cols:
        op.add_column("billing_configurations", sa.Column("support_email", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("billing_configurations", "support_email")
