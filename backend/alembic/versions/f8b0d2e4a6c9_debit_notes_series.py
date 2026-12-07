"""Debit notes and per-seller document number series (P1-6)

New tables only (tenant data, organization_id NOT NULL): document_number_series, debit_notes,
debit_note_tax_lines. Nothing existing is touched. Downgrade drops them in dependency order; it loses
only debit notes and series counters created from this revision on. Do not downgrade where debit notes
have been issued: their numbers are legal identities.

Revision ID: f8b0d2e4a6c9
Revises: e7a9c1d3f5b8
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f8b0d2e4a6c9"
down_revision: Union[str, Sequence[str], None] = "e7a9c1d3f5b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _org():
    return sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "document_number_series",
        sa.Column("id", sa.Integer(), primary_key=True), _org(),
        sa.Column("seller_entity_id", sa.Integer(), sa.ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("document_type", sa.String(20), nullable=False),
        sa.Column("series_code", sa.String(8), nullable=False),
        sa.Column("period_key", sa.String(7), nullable=False),
        sa.Column("last_number", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "seller_entity_id", "document_type", "series_code", "period_key",
                            name="uq_document_number_series"),
    )
    op.create_index("ix_document_number_series_id", "document_number_series", ["id"])
    op.create_index("ix_document_number_series_organization_id", "document_number_series", ["organization_id"])

    op.create_table(
        "debit_notes",
        sa.Column("id", sa.Integer(), primary_key=True), _org(),
        sa.Column("seller_entity_id", sa.Integer(), sa.ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("tax_quote_id", sa.Integer(), sa.ForeignKey("tax_quotes.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("debit_note_number", sa.String(50), nullable=False),
        sa.Column("series_code", sa.String(8), nullable=False),
        sa.Column("period_key", sa.String(7), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="ISSUED"),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("subtotal", sa.Numeric(14, 2), nullable=False),
        sa.Column("tax_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("total_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "seller_entity_id", "debit_note_number", name="uq_debit_notes_seller_number"),
        sa.UniqueConstraint("organization_id", "seller_entity_id", "series_code", "period_key", "sequence_number",
                            name="uq_debit_notes_series_sequence"),
        sa.CheckConstraint("total_amount > 0", name="ck_debit_notes_total"),
    )
    op.create_index("ix_debit_notes_id", "debit_notes", ["id"])
    op.create_index("ix_debit_notes_organization_id", "debit_notes", ["organization_id"])
    op.create_index("ix_debit_notes_customer_id", "debit_notes", ["customer_id"])
    op.create_index("ix_debit_notes_invoice_id", "debit_notes", ["invoice_id"])
    op.create_index("ix_debit_notes_invoice", "debit_notes", ["organization_id", "invoice_id"])

    op.create_table(
        "debit_note_tax_lines",
        sa.Column("id", sa.Integer(), primary_key=True), _org(),
        sa.Column("debit_note_id", sa.Integer(), sa.ForeignKey("debit_notes.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("tax_quote_line_id", sa.Integer(), sa.ForeignKey("tax_quote_lines.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("tax_quote_component_id", sa.Integer(), sa.ForeignKey("tax_quote_components.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("component_code", sa.String(60), nullable=False),
        sa.Column("rate_percent", sa.Numeric(9, 6), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("taxable_base", sa.Numeric(14, 2), nullable=False),
        sa.Column("tax_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_debit_note_tax_lines_id", "debit_note_tax_lines", ["id"])
    op.create_index("ix_debit_note_tax_lines_organization_id", "debit_note_tax_lines", ["organization_id"])
    op.create_index("ix_debit_note_tax_lines_debit_note_id", "debit_note_tax_lines", ["debit_note_id"])


def downgrade() -> None:
    for ix in ("ix_debit_note_tax_lines_debit_note_id", "ix_debit_note_tax_lines_organization_id", "ix_debit_note_tax_lines_id"):
        op.drop_index(ix, table_name="debit_note_tax_lines")
    op.drop_table("debit_note_tax_lines")
    for ix in ("ix_debit_notes_invoice", "ix_debit_notes_invoice_id", "ix_debit_notes_customer_id",
               "ix_debit_notes_organization_id", "ix_debit_notes_id"):
        op.drop_index(ix, table_name="debit_notes")
    op.drop_table("debit_notes")
    for ix in ("ix_document_number_series_organization_id", "ix_document_number_series_id"):
        op.drop_index(ix, table_name="document_number_series")
    op.drop_table("document_number_series")
