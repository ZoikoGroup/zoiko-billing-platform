"""Pricing engine: customer price list and line pricing provenance

- billing_customers.price_list_id: the customer's price list (pricing
  engine precedence step 2).
- invoice_items.pricing_details / quotation_items.pricing_details: JSON
  provenance of each line's price (list / plan, currency pricing, FX,
  rules and discounts applied).
price_source is a VARCHAR enum; the new values customer_price_list /
default_price_list need no DDL.

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e3f4a5b6c7d8'
down_revision: Union[str, Sequence[str], None] = 'd2e3f4a5b6c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return insp.has_table(table) and column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has_column("billing_customers", "price_list_id"):
        with op.batch_alter_table("billing_customers") as batch:
            batch.add_column(sa.Column("price_list_id", sa.Integer(), nullable=True))
            batch.create_foreign_key("fk_billing_customers_price_list_id", "price_lists",
                                     ["price_list_id"], ["id"], ondelete="SET NULL")
            batch.create_index("ix_billing_customers_price_list_id", ["price_list_id"])
    for table in ("invoice_items", "quotation_items"):
        if not _has_column(table, "pricing_details"):
            op.add_column(table, sa.Column("pricing_details", sa.JSON(), nullable=True))


def downgrade() -> None:
    for table in ("invoice_items", "quotation_items"):
        if _has_column(table, "pricing_details"):
            op.drop_column(table, "pricing_details")
    if _has_column("billing_customers", "price_list_id"):
        with op.batch_alter_table("billing_customers") as batch:
            batch.drop_index("ix_billing_customers_price_list_id")
            batch.drop_constraint("fk_billing_customers_price_list_id", type_="foreignkey")
            batch.drop_column("price_list_id")
