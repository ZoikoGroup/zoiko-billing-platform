"""
app/modules/tax/document_statutory.py
-------------------------------------
Statutory facts a printed document carries (R2-12): the India GST split (CGST / SGST or UTGST / IGST) taken from
the governed snapshot's components, and the IRP e-invoice facts (IRN, acknowledgement, signed QR) taken from the
document's e-invoice record. Read only and scoped by organization_id; nothing here computes tax: the amounts are
the committed snapshot's (invoices) or the debit note's own tax lines.
"""
import logging
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictException

logger = logging.getLogger(__name__)

GST_LABELS = {"IN-CGST": "CGST", "IN-SGST": "SGST", "IN-UTGST": "UTGST", "IN-IGST": "IGST"}
_ORDER = {code: i for i, code in enumerate(GST_LABELS)}


def split_components(rows: Iterable) -> list:
    """Group component rows (anything with component_code, rate_percent, tax_amount) into one entry per India GST
    component and rate, in the order CGST, SGST, UTGST, IGST. Empty when no India GST component is present
    (other regimes keep their single tax line)."""
    grouped: dict = {}
    for r in rows:
        code = r.component_code
        if code not in GST_LABELS:
            continue
        key = (code, Decimal(str(r.rate_percent)).normalize())
        entry = grouped.setdefault(key, {"component_code": code, "label": GST_LABELS[code],
                                         "rate_percent": Decimal(str(r.rate_percent)), "tax_amount": Decimal("0")})
        entry["tax_amount"] += Decimal(str(r.tax_amount))
    return sorted(grouped.values(), key=lambda e: (_ORDER[e["component_code"]], e["rate_percent"]))


def invoice_tax_split(db: Session, organization_id: int, tax_quote_id: Optional[int]) -> list:
    """The GST split of an invoice's governed snapshot ([] for a legacy invoice or a non-India one)."""
    if not tax_quote_id:
        return []
    from app.modules.tax.quote_models import TaxQuote, TaxQuoteComponent

    quote = db.get(TaxQuote, tax_quote_id)
    if quote is None or quote.organization_id != organization_id:
        return []
    rows = db.query(TaxQuoteComponent).filter(TaxQuoteComponent.tax_quote_id == quote.id).all()
    return split_components(rows)


def india_place_of_supply(quote) -> Optional[str]:
    """The GST State code the tax was worked out for: the one the rule pack recorded, else the supply address (version 1)."""
    from app.modules.tax.india_gst import state_code

    recorded = ((getattr(quote, "decision_facts", None) or {}).get("india") or {}).get("place_of_supply")
    return recorded or state_code((quote.supply_address or {}).get("subdivision_code"))


def debit_note_tax_split(db: Session, organization_id: int, debit_note_id: int) -> list:
    from app.modules.billing.debit_note_models import DebitNoteTaxLine

    rows = db.query(DebitNoteTaxLine).filter(DebitNoteTaxLine.organization_id == organization_id,
                                             DebitNoteTaxLine.debit_note_id == debit_note_id).all()
    return split_components(rows)


class EInvoiceQrUnreadable(ConflictException):
    """A registered document whose signed QR cannot be read: its PDF is held, never printed without the QR."""

    def __init__(self):
        super().__init__("The e-invoice QR code couldn't be read; contact support", "EINVOICE_QR_UNREADABLE")


def is_einvoice_draft(db: Session, organization_id: int, invoice, einvoice: Optional[dict], status=None) -> bool:
    """A draft that has, or will need, an Indian e-invoice. `status` is what the document will be when it is read."""
    from app.modules.tax.einvoice_service import EInvoiceService

    status = status or getattr(invoice, "status", None)
    if str(getattr(status, "value", status) or "").lower() != "draft":
        return False
    if einvoice is not None:
        return True
    return bool(invoice.issue_date) and EInvoiceService(db).needs_irn(organization_id, invoice)


def einvoice_facts(db: Session, organization_id: int, document_type: str, document_id: int) -> Optional[dict]:
    """The IRP record to print on the document (seller GSTIN last 4 only), or None. Raises EInvoiceQrUnreadable when the
    document is registered but its signed QR is empty or cannot be decrypted."""
    from app.modules.tax.einvoice_models import EInvoiceState
    from app.modules.tax.einvoice_service import EInvoiceService, view_record

    row = EInvoiceService(db).record_for(organization_id, document_type, document_id)
    if row is None:
        return None
    if row.state == EInvoiceState.REGISTERED and not row.signed_qr:
        logger.error("PDF held: the signed QR of e-invoice record %s (%s %s) cannot be read", row.id, document_type, document_id)
        raise EInvoiceQrUnreadable()
    return view_record(row)
