"""
app/modules/billing/debit_note_models.py
----------------------------------------
Debit notes and per-seller document number series (P1-6; Doc 02 "Unique invoice number by approved
seller/series/period" and "ISSUED -> correction: issue credit/debit note linked to the original").

  document_number_series  one counter per organization + seller entity + document type + series + period.
                          Allocated inside the caller's transaction with a row lock, so a rollback gives
                          the number back (gap-free) and concurrent issuers are serialized (race-safe).
  debit_notes             an additional charge linked to an ISSUED governed invoice. Created ISSUED with
                          its number (no draft numbering, so deleting a draft can never leave a gap);
                          VOIDED keeps its number, which is never reused.
  debit_note_tax_lines    the tax of each debit line, per component, from the ORIGINAL invoice's committed
                          tax snapshot (same components and rates, same rounding), never today's rates.
All tenant data: organization_id on every row.
"""
import enum

from app.core.money_type import Money
from sqlalchemy import (
    CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint,
)

from app.core.db_types import CaseInsensitiveEnum
from app.database import Base


class DebitNoteStatus(str, enum.Enum):
    ISSUED = "issued"
    VOIDED = "voided"


class DocumentNumberSeries(Base):
    __tablename__ = "document_number_series"

    id               = Column(Integer, primary_key=True, index=True)
    organization_id  = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    seller_entity_id = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=False)
    document_type    = Column(String(20), nullable=False)          # invoice | credit_note | debit_note
    series_code      = Column(String(8), nullable=False)           # e.g. DN
    period_key       = Column(String(7), nullable=False)           # 2026-27 (India FY) or 2026
    last_number      = Column(Integer, nullable=False, default=0)
    updated_at       = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "seller_entity_id", "document_type", "series_code", "period_key",
                         name="uq_document_number_series"),
    )


class DebitNote(Base):
    __tablename__ = "debit_notes"

    id                 = Column(Integer, primary_key=True, index=True)
    organization_id    = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    seller_entity_id   = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=False)
    customer_id        = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id         = Column(Integer, ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False, index=True)
    tax_quote_id       = Column(Integer, ForeignKey("tax_quotes.id", ondelete="RESTRICT"), nullable=False)
    debit_note_number  = Column(String(50), nullable=False)
    series_code        = Column(String(8), nullable=False)
    period_key         = Column(String(7), nullable=False)
    sequence_number    = Column(Integer, nullable=False)
    status             = Column(CaseInsensitiveEnum(DebitNoteStatus), nullable=False, default=DebitNoteStatus.ISSUED)
    reason             = Column(Text, nullable=False)
    currency           = Column(String(3), nullable=False)
    subtotal           = Column(Money(15, 3), nullable=False)
    tax_amount         = Column(Money(15, 3), nullable=False)
    total_amount       = Column(Money(15, 3), nullable=False)
    issue_date         = Column(Date, nullable=False)
    voided_at          = Column(DateTime(timezone=True), nullable=True)
    voided_reason      = Column(Text, nullable=True)
    created_by         = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at         = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        # Unique per seller entity (not per organization): two sellers of one tenant may use the same series.
        UniqueConstraint("organization_id", "seller_entity_id", "debit_note_number", name="uq_debit_notes_seller_number"),
        UniqueConstraint("organization_id", "seller_entity_id", "series_code", "period_key", "sequence_number",
                         name="uq_debit_notes_series_sequence"),
        CheckConstraint("total_amount > 0", name="ck_debit_notes_total"),
        Index("ix_debit_notes_invoice", "organization_id", "invoice_id"),
    )


class DebitNoteTaxLine(Base):
    __tablename__ = "debit_note_tax_lines"

    id                     = Column(Integer, primary_key=True, index=True)
    organization_id        = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    debit_note_id          = Column(Integer, ForeignKey("debit_notes.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id             = Column(Integer, ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False)
    tax_quote_line_id      = Column(Integer, ForeignKey("tax_quote_lines.id", ondelete="RESTRICT"), nullable=False)
    tax_quote_component_id = Column(Integer, ForeignKey("tax_quote_components.id", ondelete="RESTRICT"), nullable=False)
    component_code         = Column(String(60), nullable=False)
    rate_percent           = Column(Numeric(9, 6), nullable=False)
    description            = Column(String(500), nullable=True)
    taxable_base           = Column(Money(15, 3), nullable=False)
    tax_amount             = Column(Money(15, 3), nullable=False)
    created_at             = Column(DateTime(timezone=True), nullable=False)


# R2-15: new debit notes only in fully covered currencies.
from app.modules.billing.utils.currency_guard import register_currency_guard  # noqa: E402

register_currency_guard((DebitNote, "debit notes"))
