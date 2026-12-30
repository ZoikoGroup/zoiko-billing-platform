"""Which way a credit note is made (28 Dec 2026, item 91). The app decides from the invoice; nobody picks a "tax type".

  governed      the invoice was issued with an approved tax result: its tax is reversed from that result, amounts are read-only
  manual        a manual-tax invoice, or a standalone credit of a manual-tax company: today's form
  needs_invoice a standalone credit of a company whose tax is worked out automatically: the tax must come from an invoice
"""
from decimal import Decimal
from types import SimpleNamespace
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.billing.services.issuing_company import TAX_NAMES


def tax_name_of(db: Session, organization_id: int, entity_id: Optional[int]) -> str:
    from app.modules.tax.models import SellerLegalEntity

    country = db.query(SellerLegalEntity.country_code).filter(
        SellerLegalEntity.id == entity_id, SellerLegalEntity.organization_id == organization_id).scalar() if entity_id else None
    return TAX_NAMES.get(str(country or "").upper(), "Tax")


def _percent(value) -> str:
    text = f"{Decimal(str(value)):f}"
    return (text.rstrip("0").rstrip(".") if "." in text else text) + "%"


def seller_country(db: Session, organization_id: int, entity_id: Optional[int]) -> Optional[str]:
    """The country of the issuing company: the screen offers reasons that fit it (item 250)."""
    from app.modules.tax.models import SellerLegalEntity

    return db.query(SellerLegalEntity.country_code).filter(
        SellerLegalEntity.id == entity_id, SellerLegalEntity.organization_id == organization_id).scalar() if entity_id else None


def needs_invoice_message(db: Session, organization_id: int, customer) -> Optional[str]:
    """Why a credit without an invoice is not possible for this customer's company, or None when it is."""
    from app.modules.tax.enums import EntityTaxRegime
    from app.modules.tax.legal_entity_service import LegalEntityService

    entity = LegalEntityService(db).default_issuing_entity(organization_id, customer)
    if entity.tax_regime != EntityTaxRegime.GOVERNED:
        return None
    word = tax_name_of(db, organization_id, entity.id)
    word = "tax" if word == "Tax" else word
    return (f"Choose the invoice this credit is for. {entity.legal_name} has its {word} worked out automatically, so the {word} "
            "on a credit note is always taken back from the original invoice.")


def _prints_reason(db: Session, organization_id: int, document) -> bool:
    from app.modules.billing.services.au_gst_document import prints_reason

    return prints_reason(db, organization_id, document)


def flow_for(db: Session, organization_id: int, *, invoice_id: Optional[int] = None, customer_id: Optional[int] = None) -> dict:
    if invoice_id is not None:
        from app.modules.billing.services.invoice_service import InvoiceService

        inv = InvoiceService(db).get_invoice(invoice_id, organization_id)
        out = {"flow": "manual", "invoice_id": inv.id, "invoice_number": inv.invoice_number, "tax_line": None, "debit_tax_line": None,
               "message": None, "reason_is_printed": _prints_reason(db, organization_id, inv),
               "seller_country": seller_country(db, organization_id, inv.seller_entity_id)}
        if inv.tax_quote_id is None:
            return out
        from app.modules.tax.quote_models import TaxQuoteComponent, TaxQuoteLine

        rates = sorted({Decimal(str(r)) for (r,) in db.query(TaxQuoteComponent.rate_percent).join(
            TaxQuoteLine, TaxQuoteLine.id == TaxQuoteComponent.tax_quote_line_id).filter(
            TaxQuoteLine.tax_quote_id == inv.tax_quote_id, TaxQuoteLine.organization_id == organization_id)})
        word = tax_name_of(db, organization_id, inv.seller_entity_id)
        at = (f"at the original {_percent(rates[0])}" if len(rates) == 1 else
              f"at the original rates ({', '.join(_percent(r) for r in rates)})" if rates else "exactly as it was charged")
        return {**out, "flow": "governed", "tax_line": f"{word} is reversed from {inv.invoice_number} {at}.",
                "debit_tax_line": f"An additional charge on {inv.invoice_number}. {word} is added {at}."}
    customer = None
    if customer_id is not None:
        from app.modules.billing.services.customer_service import CustomerService

        customer = CustomerService(db).get_customer(customer_id, organization_id)
    message = needs_invoice_message(db, organization_id, customer)
    return {"flow": "needs_invoice" if message else "manual", "invoice_id": None, "invoice_number": None, "tax_line": None,
            "debit_tax_line": None, "message": message,
            "reason_is_printed": _prints_reason(db, organization_id, SimpleNamespace(customer_id=customer_id))}
