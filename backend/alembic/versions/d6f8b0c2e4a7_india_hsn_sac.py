"""India GST: product_tax_classifications.hsn_sac_code (P1-4)

Adds one nullable column. No data is touched. Verification statuses are stored as
VARCHAR names, so the four new VerificationStatus values need no schema change.
Downgrade drops the column (HSN/SAC codes entered since are lost; back up first).

Revision ID: d6f8b0c2e4a7
Revises: c5e7a9b1d3f6
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d6f8b0c2e4a7"
down_revision: Union[str, Sequence[str], None] = "c5e7a9b1d3f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("product_tax_classifications", sa.Column("hsn_sac_code", sa.String(8), nullable=True))


def downgrade() -> None:
    op.drop_column("product_tax_classifications", "hsn_sac_code")
