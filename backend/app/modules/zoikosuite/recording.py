"""Records ZoikoSuite effects from the code that issues documents (ZS-INT-06). Billing side only: nothing is sent.

Each ``record_*`` runs inside the CALLER's transaction (flush only; the caller's commit or rollback decides the effect
and its outbox row together). It does nothing unless ``zoikosuite.outbox_recording`` is on for the tenant (Rollout
controls; the environment setting is the fallback), so with the flag off nothing is written and nothing changes.
A recording defect is contained in a savepoint and logged: it never stops an invoice, note or payment.
"""
from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from app.config import settings

logger = logging.getLogger(__name__)
FLAG = "zoikosuite.outbox_recording"


def enabled(organization_id: int) -> bool:
    from app.core import rollout

    return rollout.is_on(FLAG, organization_id, settings.ZOIKOSUITE_OUTBOX_RECORDING)


def _m(v) -> str:
    from app.modules.billing.services.accounting_export_service import _money
    return _money(v)


def _d(v):
    return v.isoformat() if v is not None else None


def invoice_candidate(i, customer_code=None) -> dict:
    return dict(type="invoice", id=i.id, currency=i.currency or "", amount=_m(i.total_amount), data={
        "number": i.invoice_number, "customer_code": customer_code, "seller_entity_id": i.seller_entity_id,
        "status": i.status.value, "issue_date": _d(i.issue_date), "due_date": _d(i.due_date), "tax_date": _d(i.tax_date),
        "subtotal": _m(i.subtotal), "discount_amount": _m(i.discount_amount), "tax_amount": _m(i.tax_amount),
        "shipping_amount": _m(i.shipping_amount), "round_off": _m(i.round_off), "total_amount": _m(i.total_amount),
        "exchange_rate": str(i.exchange_rate or 1), "tax_quote_id": i.tax_quote_id})


def credit_note_candidate(n, customer_code=None) -> dict:
    return dict(type="credit_note", id=n.id, currency=n.currency or "", amount=_m(n.total_amount), data={
        "number": n.credit_note_number, "customer_code": customer_code, "invoice_id": n.invoice_id,
        "status": n.status.value, "issue_date": _d(n.issue_date), "subtotal": _m(n.subtotal),
        "tax_amount": _m(n.tax_amount), "total_amount": _m(n.total_amount)})


def debit_note_candidate(n, customer_code=None) -> dict:
    return dict(type="debit_note", id=n.id, currency=n.currency, amount=_m(n.total_amount), data={
        "number": n.debit_note_number, "customer_code": customer_code, "invoice_id": n.invoice_id,
        "seller_entity_id": n.seller_entity_id, "status": n.status.value, "issue_date": _d(n.issue_date),
        "subtotal": _m(n.subtotal), "tax_amount": _m(n.tax_amount), "total_amount": _m(n.total_amount)})


def payment_candidate(p, customer_code=None) -> dict:
    return dict(type="payment", id=p.id, currency=p.currency or "", amount=_m(p.amount), data={
        "number": p.payment_number, "customer_code": customer_code, "status": p.status.value,
        "payment_type": p.payment_type.value, "payment_date": _d(p.payment_date), "amount": _m(p.amount),
        "gateway_fee": _m(p.gateway_fee), "net_amount": _m(p.net_amount), "exchange_rate": str(p.exchange_rate or 1)})


def _code(db: Session, organization_id: int, customer_id) -> Optional[str]:
    from app.modules.billing.models import BillingCustomer

    row = (db.query(BillingCustomer.customer_code).filter(BillingCustomer.organization_id == organization_id,
                                                          BillingCustomer.id == customer_id).first())
    return row[0] if row else None


def _components(db: Session, organization_id: int, quote_id) -> list:
    if not quote_id:
        return []
    from app.modules.tax.quote_models import TaxQuoteComponent

    return [{"component_code": c.component_code, "rate": str(c.rate_percent), "amount": _m(c.tax_amount)}
            for c in db.query(TaxQuoteComponent).filter(TaxQuoteComponent.organization_id == organization_id,
                                                        TaxQuoteComponent.tax_quote_id == quote_id).all()]


def _record(db: Session, organization_id: int, build) -> None:
    if not enabled(organization_id):
        return
    from app.modules.zoikosuite.outbox import enqueue_effect

    try:
        with db.begin_nested():
            candidate, components = build()
            enqueue_effect(db, organization_id, candidate, components)
    except Exception:                                   # noqa: BLE001 - a recording defect never stops billing
        logger.exception("ZoikoSuite effect recording failed for organization %s; billing continues", organization_id)


def record_invoice_issued(db: Session, inv) -> None:
    """Only for a document that is no longer a draft (the callers run it as the invoice becomes SENT)."""
    _record(db, inv.organization_id, lambda: (invoice_candidate(inv, _code(db, inv.organization_id, inv.customer_id)),
                                              _components(db, inv.organization_id, inv.tax_quote_id)))


def credit_note_components(db: Session, note) -> list:
    from app.modules.tax.quote_models import CreditNoteTaxLine, TaxQuoteComponent
    comps = []
    for t in db.query(CreditNoteTaxLine).filter(CreditNoteTaxLine.organization_id == note.organization_id,
                                                CreditNoteTaxLine.credit_note_id == note.id).all():
        comp = (db.query(TaxQuoteComponent).filter(TaxQuoteComponent.organization_id == note.organization_id,
                                                   TaxQuoteComponent.id == t.tax_quote_component_id).first())
        if comp:
            comps.append({"component_code": comp.component_code, "rate": str(comp.rate_percent), "amount": _m(t.credited_tax)})
    return comps


def debit_note_components(db: Session, note) -> list:
    from app.modules.billing.debit_note_models import DebitNoteTaxLine
    return [{"component_code": t.component_code, "rate": str(t.rate_percent), "amount": _m(t.tax_amount)}
            for t in db.query(DebitNoteTaxLine).filter(DebitNoteTaxLine.organization_id == note.organization_id,
                                                       DebitNoteTaxLine.debit_note_id == note.id).all()]


def record_credit_note_issued(db: Session, note) -> None:
    _record(db, note.organization_id, lambda: (credit_note_candidate(note, _code(db, note.organization_id, note.customer_id)),
                                               credit_note_components(db, note)))


def record_debit_note_issued(db: Session, note) -> None:
    _record(db, note.organization_id, lambda: (debit_note_candidate(note, _code(db, note.organization_id, note.customer_id)),
                                               debit_note_components(db, note)))


ALLOCATION_FLAG = "zoikosuite.allocation_effects"


def allocation_enabled(organization_id: int) -> bool:
    """DRAFT (proj/2, INT-002 B08, not agreed with the Suite team): needs recording AND its own flag, both off by default."""
    from app.core import rollout

    return enabled(organization_id) and rollout.is_on(ALLOCATION_FLAG, organization_id, False)


def allocation_candidate(db: Session, allocation, *, reversed_: bool, on) -> dict:
    from app.modules.billing.models import Invoice, Payment

    payment = db.get(Payment, allocation.payment_id)
    invoice = db.get(Invoice, allocation.invoice_id)
    return dict(type="payment_allocation", id=allocation.id, currency=(payment.currency if payment else "") or "",
                amount=_m(allocation.amount), data={
                    "payment_id": allocation.payment_id, "invoice_id": allocation.invoice_id, "amount": _m(allocation.amount),
                    "allocation_date": _d(on), "seller_entity_id": invoice.seller_entity_id if invoice else None,
                    "reversed": reversed_, "customer_code": None})


def _record_allocation(db: Session, allocation, reversed_: bool) -> None:
    organization_id = allocation.organization_id
    if not allocation_enabled(organization_id):
        return
    from datetime import datetime, timezone

    created = allocation.created_at
    on = (datetime.now(timezone.utc) if reversed_ or created is None else created).date()
    _record(db, organization_id, lambda: (allocation_candidate(db, allocation, reversed_=reversed_, on=on), None))


def record_allocation(db: Session, allocation) -> None:
    _record_allocation(db, allocation, False)


def record_unallocation(db: Session, allocation) -> None:
    """A whole allocation row removed (deallocate, or a refund that consumes it). A partial reduction records nothing yet."""
    _record_allocation(db, allocation, True)


def record_payment(db: Session, payment) -> None:
    """A cleared payment, or a refunded one (a different effect). Pending, processing, failed and cancelled: nothing."""
    from app.modules.billing.models import PaymentStatus

    if payment.status not in (PaymentStatus.CLEARED, PaymentStatus.REFUNDED):
        return
    _record(db, payment.organization_id, lambda: (payment_candidate(payment, _code(db, payment.organization_id, payment.customer_id)), None))
