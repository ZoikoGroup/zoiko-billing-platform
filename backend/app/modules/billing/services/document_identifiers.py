"""Tax numbers on legal documents (R3 follow-up 2).

Masking belongs to admin screens and lists. A legal document (invoice, credit note, debit note) must carry the
seller's full registration / VAT / GST number and, for a business buyer, the buyer's full tax ID. The model
columns decrypt transparently (EncryptedIdentifier), so the values here are plaintext; they go only into the
document that is being rendered for that one tenant, never into a list or a log.

Every lookup is scoped by organization_id.
"""
from typing import List, Optional

from sqlalchemy.orm import Session


def _clean(value) -> str:
    return str(value).strip() if value is not None else ""


def _invoice_seller_entity_id(db: Session, organization_id: int, document) -> Optional[int]:
    """The issuing seller entity of a document: its own seller_entity_id, else the invoice it belongs to."""
    entity_id = getattr(document, "seller_entity_id", None)
    if entity_id:
        return entity_id
    invoice_id = getattr(document, "invoice_id", None)
    if not invoice_id:
        return _money_entity_id(db, organization_id, document)
    from app.modules.billing.models import Invoice

    return (db.query(Invoice.seller_entity_id)
            .filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id).scalar())


def _money_entity_id(db: Session, organization_id: int, document) -> Optional[int]:
    """The company behind a refund or a write-off that names no invoice (item 102): the one of its credit note, else of the
    invoices its payment was put against, else of this customer's issued invoices in the same currency (a completed refund
    removes the payment's allocations). Two companies there: the customer's "Billed by", else None (Billing Settings); a
    company is never guessed between two. No invoice at all: "Billed by", else the organization's default company."""
    from app.modules.billing.models import (BillingCustomer, CreditNote, Invoice, InvoiceStatus, PaymentAllocation, Refund,
                                            WriteOff)
    from app.modules.tax.models import SellerLegalEntity

    if not isinstance(document, (Refund, WriteOff)):
        return None
    default_id = db.query(SellerLegalEntity.id).filter(SellerLegalEntity.organization_id == organization_id,
                                                       SellerLegalEntity.is_default.is_(True)).scalar()
    if getattr(document, "credit_note_id", None):
        note = db.query(CreditNote).filter(CreditNote.id == document.credit_note_id,
                                           CreditNote.organization_id == organization_id).first()
        found = _invoice_seller_entity_id(db, organization_id, note) if note is not None else None
        if found or (note is not None and note.invoice_id):
            return found or default_id
    sellers = set()
    if getattr(document, "payment_id", None):
        sellers = {s or default_id for (s,) in db.query(Invoice.seller_entity_id).join(
            PaymentAllocation, PaymentAllocation.invoice_id == Invoice.id).filter(
            Invoice.organization_id == organization_id, PaymentAllocation.payment_id == document.payment_id).distinct()}
    if not sellers:
        sellers = {s or default_id for (s,) in db.query(Invoice.seller_entity_id).filter(
            Invoice.organization_id == organization_id, Invoice.customer_id == document.customer_id,
            Invoice.currency == document.currency, Invoice.deleted_at.is_(None),
            Invoice.status.notin_([InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED])).distinct()}
    if len(sellers) == 1:
        return sellers.pop()
    billed_by = db.query(BillingCustomer.billed_by_entity_id).filter(
        BillingCustomer.id == document.customer_id, BillingCustomer.organization_id == organization_id).scalar()
    return billed_by or (None if sellers else default_id)


def seller_tax_lines(db: Optional[Session], organization_id: Optional[int], document, already_printed=()) -> List[str]:
    """Full tax number lines for the seller: the issuing seller entity's primary tax ID, else the organization's
    tax number. A value already printed from the billing configuration is not printed twice."""
    if db is None or not organization_id:
        return []
    printed = {_clean(v).upper() for v in already_printed if _clean(v)}
    lines: List[str] = []
    from app.modules.organizations.models import Organization
    from app.modules.tax.models import SellerLegalEntity

    entity_id = _invoice_seller_entity_id(db, organization_id, document)
    if entity_id:
        entity = (db.query(SellerLegalEntity)
                  .filter(SellerLegalEntity.id == entity_id, SellerLegalEntity.organization_id == organization_id)
                  .first())
        value = _clean(getattr(entity, "primary_tax_id", None))
        if value and value.upper() not in printed:
            lines.append(f"Tax ID: {value}")
            printed.add(value.upper())
    if not lines:
        org = db.query(Organization).filter(Organization.id == organization_id).first()
        value = _clean(getattr(org, "tax_no", None))
        if value and value.upper() not in printed:
            lines.append(f"Tax no.: {value}")
    return lines


def buyer_tax_lines(db: Optional[Session], organization_id: Optional[int], customer, already_printed=()) -> List[str]:
    """Full tax ID line for a business buyer: the customer's own GST / VAT / tax ID, else the current governed
    registry value (customer_tax_ids). Nothing for a consumer (no tax ID on file)."""
    printed = {_clean(v).upper() for v in already_printed if _clean(v)}
    for field in ("tax_id", "gst_number", "vat_number"):
        value = _clean(getattr(customer, field, None))
        if value and value.upper() not in printed:
            return [f"Tax ID: {value}"]
        if value:
            return []                                   # already on the document
    if db is None or not organization_id or getattr(customer, "id", None) is None:
        return []
    from app.modules.tax.models import CustomerTaxId

    row = (db.query(CustomerTaxId)
           .filter(CustomerTaxId.organization_id == organization_id, CustomerTaxId.customer_id == customer.id,
                   CustomerTaxId.superseded_at.is_(None))
           .order_by(CustomerTaxId.id.desc()).first())
    value = _clean(getattr(row, "value_raw", None))
    return [f"Tax ID: {value}"] if value and value.upper() not in printed else []
