"""Money columns widened to 3 decimals (P2-5)

ISO 4217 currencies have 0, 2 or 3 minor units (JPY/KRW 0; KWD, BHD, OMR, JOD, TND 3). Money columns were
NUMERIC(14,2) (NUMERIC(18,2) on the shadow table), which silently cut a 3-decimal amount to 2 decimals.
Every money column of the invoice, payment, credit note, debit note, tax quote, retro, shadow, remediation,
export and payout-reconciliation tables becomes NUMERIC(15,3) (NUMERIC(19,3) on shadow comparisons): the
integer digits stay the same and the scale grows, so existing 2-decimal values are kept exactly (1.50 reads
1.500) and 2-decimal tenants behave identically (rounding is done in code per currency, not by the column).

Upgrade only widens. Downgrade narrows back, so it first REFUSES (raises, nothing changed) when any row holds a
value with a non-zero third decimal, because narrowing would round it away; back such rows up or settle them
first. Immutability triggers fire on UPDATE/DELETE rows, not on ALTER TYPE, so write-once tables are widened
without touching their rows.

Revision ID: e4a6b8c0d2f5
Revises: d3f5a7b9c1e4
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e4a6b8c0d2f5"
down_revision: Union[str, Sequence[str], None] = "d3f5a7b9c1e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, column, nullable, wide) wide = the 18/19 digit shadow column
COLUMNS = [
    ("invoices", "subtotal", True, False),
    ("invoices", "discount_amount", True, False),
    ("invoices", "tax_amount", True, False),
    ("invoices", "shipping_amount", True, False),
    ("invoices", "round_off", True, False),
    ("invoices", "total_amount", True, False),
    ("invoices", "paid_amount", True, False),
    ("invoices", "balance_due", True, False),
    ("stripe_payout_recons", "payout_amount", False, False),
    ("stripe_payout_recons", "gross_amount", False, False),
    ("stripe_payout_recons", "fee_amount", False, False),
    ("stripe_payout_recons", "net_amount", False, False),
    ("accounting_export_records", "amount", False, False),
    ("credit_notes", "subtotal", True, False),
    ("credit_notes", "discount_amount", True, False),
    ("credit_notes", "tax_amount", True, False),
    ("credit_notes", "total_amount", False, False),
    ("credit_notes", "remaining_amount", False, False),
    ("tax_quotes", "subtotal", True, False),
    ("tax_quotes", "discount_amount", True, False),
    ("tax_quotes", "tax_amount", True, False),
    ("tax_quotes", "total_amount", True, False),
    ("tax_shadow_comparisons", "legacy_tax", True, True),
    ("tax_shadow_comparisons", "shadow_tax", True, True),
    ("tax_shadow_comparisons", "tax_difference", True, True),
    ("write_offs", "amount", False, False),
    ("credit_note_applications", "amount", False, False),
    ("debit_notes", "subtotal", False, False),
    ("debit_notes", "tax_amount", False, False),
    ("debit_notes", "total_amount", False, False),
    ("invoice_items", "discount_amount", True, False),
    ("invoice_items", "tax_amount", True, False),
    ("invoice_items", "total", False, False),
    ("invoice_items", "original_amount", True, False),
    ("invoice_items", "converted_amount", True, False),
    ("payments", "amount", False, False),
    ("payments", "gateway_fee", True, False),
    ("payments", "net_amount", True, False),
    ("tax_quote_lines", "taxable_base", False, False),
    ("tax_quote_lines", "tax_amount", False, False),
    ("tax_quote_lines", "line_total", False, False),
    ("tax_remediation_items", "amount", True, False),
    ("tax_retro_results", "original_tax", True, False),
    ("tax_retro_results", "comparison_tax", True, False),
    ("tax_retro_results", "difference", True, False),
    ("taxes", "taxable_amount", False, False),
    ("taxes", "tax_amount", False, False),
    ("disputes", "amount", False, False),
    ("payment_allocations", "amount", False, False),
    ("refunds", "amount", False, False),
    ("tax_quote_components", "tax_amount", False, False),
    ("credit_note_tax_lines", "credited_base", False, False),
    ("credit_note_tax_lines", "credited_tax", False, False),
    ("debit_note_tax_lines", "taxable_base", False, False),
    ("debit_note_tax_lines", "tax_amount", False, False),
]


def _old(wide: bool) -> sa.Numeric:
    return sa.Numeric(18 if wide else 14, 2)


def _new(wide: bool) -> sa.Numeric:
    return sa.Numeric(19 if wide else 15, 3)


def upgrade() -> None:
    for table, column, nullable, wide in COLUMNS:
        op.alter_column(table, column, existing_type=_old(wide), type_=_new(wide), existing_nullable=nullable)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table, column, _nullable, _wide in COLUMNS:
            bad = bind.execute(sa.text(
                f'SELECT 1 FROM "{table}" WHERE "{column}" IS NOT NULL AND "{column}" <> round("{column}", 2) LIMIT 1'
            )).first()
            if bad:
                raise RuntimeError(
                    f"Cannot downgrade: {table}.{column} holds a value with a third decimal (3-decimal currency). "
                    "Narrowing would round it away; settle or back up those rows first."
                )
    for table, column, nullable, wide in reversed(COLUMNS):
        op.alter_column(table, column, existing_type=_new(wide), type_=_old(wide), existing_nullable=nullable)
