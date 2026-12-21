"""Indexes for foreign keys that detail pages look up by

Invoice, subscription, contract, quotation and product detail pages fetch
related rows by these columns (credit notes of an invoice, invoices of a
subscription or contract, lines that use a product, ...). Without an index
each lookup scans the whole table, which gets slower as an organization grows.

Revision ID: d1a7e3f5b9c2
Revises: c9f2a5e7d1b4
Create Date: 2026-12-17

"""
from typing import Sequence, Union

from alembic import op


revision: str = "d1a7e3f5b9c2"
down_revision: Union[str, Sequence[str], None] = "c9f2a5e7d1b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEXES = (
    ("credit_notes", "invoice_id"),
    ("invoices", "subscription_id"),
    ("invoices", "quotation_id"),
    ("invoices", "contract_id"),
    ("invoice_items", "product_id"),
    ("quotation_items", "product_id"),
    ("contract_items", "product_id"),
    ("subscriptions", "contract_id"),
    ("payments", "payment_method_id"),
)


def upgrade() -> None:
    for table, column in INDEXES:
        op.create_index(f"ix_{table}_{column}", table, [column], if_not_exists=True)


def downgrade() -> None:
    for table, column in reversed(INDEXES):
        op.drop_index(f"ix_{table}_{column}", table_name=table, if_exists=True)
