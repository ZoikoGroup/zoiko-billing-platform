"""Billing configuration: document_prefs_applied gate

The document and calculation preferences (tax label, registration number,
show tax, inclusive/exclusive, rounding, draft behaviour, watermark, templates,
auto tax) were stored but never applied. Applying them to EXISTING
organizations would silently change their invoices, so they apply only when
this flag is true: new organizations get it true; an existing organization's
flag turns true the first time an admin actually changes one of those settings.
Existing rows are backfilled false (their invoices keep today's behaviour).

Revision ID: f0a1b2c3d4e5
Revises: e9f0a1b2c3d4
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f0a1b2c3d4e5'
down_revision: Union[str, Sequence[str], None] = 'e9f0a1b2c3d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return insp.has_table(table) and column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has_column("billing_configurations", "document_prefs_applied"):
        op.add_column("billing_configurations",
                      sa.Column("document_prefs_applied", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    if _has_column("billing_configurations", "document_prefs_applied"):
        op.drop_column("billing_configurations", "document_prefs_applied")
