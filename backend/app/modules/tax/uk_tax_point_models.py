"""
app/modules/tax/uk_tax_point_models.py
--------------------------------------
What a person confirmed about the tax point of a UK subscription invoice (spec v2.0 §5, Zoiko policy, pending Tax approval).

  uk_tax_point_confirmations  one row each time a person confirms the suggestion: the date, and which earlier payments they gave to
                              which line (0 = "not for this invoice").
  uk_tax_point_slices         the slices, kept with the tax quote they belong to. A new quote for the same facts gets its own copy.

Same guard as the tax quotes: no column ever changes, and rows go only with a tenant erasure. As in tax_quotes, invoice_id is not a
foreign key, because a draft can be deleted while this record stays.
"""
from sqlalchemy import JSON, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text

from app.core.money_type import Money
from app.database import Base
from app.modules.tax.models import register_tenant_record_guard


class UkTaxPointConfirmation(Base):
    __tablename__ = "uk_tax_point_confirmations"

    id              = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id      = Column(Integer, nullable=False, index=True)
    tax_date        = Column(Date, nullable=False)
    payments        = Column(JSON, nullable=False)               # [{payment_id, line_id, amount}]
    basis_hash      = Column(String(64), nullable=False)
    source_refs     = Column(JSON, nullable=False)
    confirmed_by    = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    confirmed_at    = Column(DateTime(timezone=True), nullable=False)


class UkTaxPointSlice(Base):
    __tablename__ = "uk_tax_point_slices"

    id                = Column(Integer, primary_key=True)
    organization_id   = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    confirmation_id   = Column(Integer, ForeignKey("uk_tax_point_confirmations.id", ondelete="RESTRICT"), nullable=False, index=True)
    tax_quote_id      = Column(Integer, ForeignKey("tax_quotes.id", ondelete="RESTRICT"), nullable=False, index=True)
    tax_quote_line_id = Column(Integer, ForeignKey("tax_quote_lines.id", ondelete="RESTRICT"), nullable=False)
    line_number       = Column(Integer, nullable=False)
    kind              = Column(String(10), nullable=False)       # PAYMENT | INVOICE
    payment_id        = Column(Integer, nullable=True)
    tax_point         = Column(Date, nullable=False)
    rate_percent      = Column(Numeric(9, 6), nullable=False)
    gross_amount      = Column(Money(15, 3), nullable=False)
    net_amount        = Column(Money(15, 3), nullable=False)
    vat_amount        = Column(Money(15, 3), nullable=False)
    reason            = Column(Text, nullable=False)


for _model in (UkTaxPointConfirmation, UkTaxPointSlice):
    # confirmed_by is set to null when a user is deleted, as on the other tax records
    register_tenant_record_guard(_model.__table__, tuple(c.name for c in _model.__table__.columns if c.name not in ("id", "confirmed_by")))
