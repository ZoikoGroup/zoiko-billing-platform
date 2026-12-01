"""gst_enabled = true for organizations whose tax label is GST

New configurations of GST countries (tax_label "GST", e.g. India) are now
seeded with gst_enabled = true; this backfills existing ones so the Tax tab
does not show GST off for a GST organization. Display flag only: nothing
calculates tax from it (tax comes from Tax Rates).

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f4a5b6c7d8e9'
down_revision: Union[str, Sequence[str], None] = 'e3f4a5b6c7d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("billing_configurations"):
        return
    op.execute(
        "UPDATE billing_configurations SET gst_enabled = true "
        "WHERE UPPER(TRIM(tax_label)) = 'GST' AND (gst_enabled IS NULL OR gst_enabled = false)"
    )


def downgrade() -> None:
    pass  # previous values were never read by any calculation
