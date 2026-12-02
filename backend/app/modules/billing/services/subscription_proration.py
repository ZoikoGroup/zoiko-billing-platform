"""Proration for subscription plan changes and cancellations (Subscription Settings: "Prorate on Plan
Change" / "Prorate on Cancel"; Payment Settings: "Auto-refund on Cancel").

All three are off by default, so an organization that never turned them on is billed exactly as before.
The unused part of the term already billed is  (days left in the term / days in the term)  of the latest
invoice issued for the current term. Nothing here moves money by itself: the outcome is a credit note,
a draft adjustment invoice, or a DRAFT refund that still goes through the normal refund approval.
"""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.modules.billing.models import (
    BillingAuditAction, Invoice, InvoiceItem, InvoiceStatus, InvoiceStatusHistory, Subscription,
)
from app.modules.billing.services import org_settings
from app.modules.billing.utils.currency_utils import round_money

logger = logging.getLogger("zoiko_billing")

BILLED = (InvoiceStatus.SENT, InvoiceStatus.PAID, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE)


def unused_fraction(sub: Subscription, today: Optional[date] = None) -> Decimal:
    """Share of the current term still ahead (0 when there is no usable term)."""
    today = today or date.today()
    start, end = sub.current_term_start, sub.current_term_end
    if not start or not end or end <= start:
        return Decimal("0")
    total = (end - start).days
    remaining = (end - max(today, start)).days
    return max(Decimal("0"), min(Decimal("1"), Decimal(remaining) / Decimal(total)))


def term_invoice(db: Session, sub: Subscription, today: Optional[date] = None) -> Optional[Invoice]:
    """The latest billed (not draft/cancelled) invoice issued for the subscription's current term."""
    today = today or date.today()
    query = db.query(Invoice).filter(
        Invoice.organization_id == sub.organization_id, Invoice.subscription_id == sub.id,
        Invoice.status.in_(BILLED), Invoice.issue_date <= today,
    )
    if sub.current_term_start:
        query = query.filter(Invoice.issue_date >= sub.current_term_start)
    return query.order_by(Invoice.issue_date.desc(), Invoice.id.desc()).first()


class SubscriptionProration:
    def __init__(self, db: Session, config_service, audit):
        self.db = db
        self.config_service = config_service
        self.audit = audit

    # ── cancellation ──────────────────────────────────────────────────────────────────────────
    def on_cancel(self, sub: Subscription, organization_id: int, actor_id: Optional[int]) -> Optional[Dict[str, Any]]:
        """Immediate cancellation: refund (Auto-refund on Cancel) or credit (Prorate on Cancel) the unused
        part of the term that was already billed. Returns what was done, or None."""
        config = self.config_service.get_configuration(organization_id)
        want_refund = org_settings.auto_refund_on_cancel(config)
        want_credit = org_settings.prorate_on_cancel(config)
        if not (want_refund or want_credit):
            return None
        fraction = unused_fraction(sub)
        invoice = term_invoice(self.db, sub)
        if fraction <= 0 or invoice is None:
            return None
        currency = invoice.currency
        unused = round_money(Decimal(str(invoice.total_amount or 0)) * fraction, currency)
        if unused <= 0:
            return None

        paid = Decimal(str(invoice.paid_amount or 0))
        if want_refund and paid > 0:
            from app.modules.billing.models import RefundType
            from app.modules.billing.services.refund_service import RefundService

            amount = min(unused, paid)
            refund = RefundService(self.db).create_refund(
                organization_id, actor_id, sub.customer_id, "auto", RefundType.PARTIAL.value, amount,
                invoice_id=invoice.id, currency=currency,
                reason=f"Unused part of the term on cancelling subscription {sub.subscription_number}",
            )
            outcome = {"type": "refund_draft", "refund_id": refund.id, "amount": str(amount), "invoice_id": invoice.id}
        elif want_credit:
            outcome = self._credit_note(sub, invoice, unused, organization_id, actor_id,
                                        "cancellation", f"Unused part of the term on cancelling subscription {sub.subscription_number}")
        else:
            return None
        self.audit.log(organization_id, actor_id, BillingAuditAction.UPDATE, "Subscription", sub.id,
                       new_values={"cancellation_proration": outcome})
        return outcome

    # ── plan change ───────────────────────────────────────────────────────────────────────────
    def on_plan_change(self, sub: Subscription, old_unit_price, organization_id: int,
                       actor_id: Optional[int]) -> Optional[Dict[str, Any]]:
        """Plan change mid-term with Prorate on Plan Change on: the unused old plan is credited, the new
        plan is charged for the rest of the term; the difference becomes an adjustment invoice (draft)
        when the customer owes more, or a credit note when they owe less."""
        config = self.config_service.get_configuration(organization_id)
        if not org_settings.prorate_on_change(config):
            return None
        fraction = unused_fraction(sub)
        invoice = term_invoice(self.db, sub)
        if fraction <= 0 or invoice is None:
            return None
        currency = invoice.currency
        credit = round_money(Decimal(str(invoice.total_amount or 0)) * fraction, currency)
        from app.modules.billing.services.calculation_service import CalculationService

        calc = CalculationService.calculate_line_item(
            quantity=Decimal(str(sub.quantity or 1)),
            unit_price=Decimal(str(sub.unit_price or 0)) * fraction,
            discount_percentage=Decimal(str(sub.discount_percentage or 0)),
            tax_percentage=Decimal(str(sub.tax_percentage or 0)),
            exchange_rate=Decimal("1"),
            is_tax_inclusive=bool(getattr(sub, "is_tax_inclusive", False)),
        )
        charge = round_money(calc["converted_line_total"], currency)
        net = charge - credit
        if net == 0:
            return None
        if net > 0:
            outcome = self._adjustment_invoice(sub, calc, net, charge, credit, currency, organization_id, actor_id)
        else:
            outcome = self._credit_note(sub, invoice, -net, organization_id, actor_id, "adjustment",
                                        f"Plan change on subscription {sub.subscription_number}: new plan costs less for the rest of the term")
        outcome.update({"unused_old_plan": str(credit), "new_plan_remaining": str(charge)})
        self.audit.log(organization_id, actor_id, BillingAuditAction.UPDATE, "Subscription", sub.id,
                       new_values={"plan_change_proration": outcome})
        return outcome

    # ── builders ──────────────────────────────────────────────────────────────────────────────
    def _credit_note(self, sub, invoice, amount: Decimal, organization_id, actor_id, cn_type: str, reason: str):
        from app.modules.billing.services.credit_note_service import CreditNoteService

        svc = CreditNoteService(self.db)
        share = amount / Decimal(str(invoice.total_amount)) if invoice.total_amount else Decimal("0")
        tax = round_money(Decimal(str(invoice.tax_amount or 0)) * share, invoice.currency)
        cn = svc.create_credit_note(
            organization_id, actor_id, sub.customer_id, "auto", cn_type, amount, date.today(),
            invoice_id=invoice.id, subtotal=amount - tax, tax_amount=tax, currency=invoice.currency, reason=reason,
        )
        # Left as a DRAFT: credit notes go through the organization's normal approval before they are issued.
        return {"type": "credit_note", "credit_note_id": cn.id, "amount": str(amount), "invoice_id": invoice.id}

    def _adjustment_invoice(self, sub, calc, net: Decimal, charge: Decimal, credit: Decimal, currency: str,
                            organization_id: int, actor_id: Optional[int]):
        from app.modules.tax.legal_entity_service import LegalEntityService

        today = date.today()
        number = f"SUB-{sub.subscription_number}-ADJ-{today.strftime('%Y%m%d')}"
        n = 1
        while self.db.query(Invoice.id).filter(Invoice.organization_id == organization_id,
                                               Invoice.invoice_number == number).first():
            n += 1
            number = f"SUB-{sub.subscription_number}-ADJ-{today.strftime('%Y%m%d')}-{n}"
        note = (f"Plan change proration for subscription {sub.subscription_number}: new plan "
                f"{charge} less unused old plan {credit}")
        invoice = Invoice(
            organization_id=organization_id,
            seller_entity_id=LegalEntityService(self.db).resolve_issuing_entity(organization_id).id,
            customer_id=sub.customer_id, subscription_id=sub.id, contract_id=getattr(sub, "contract_id", None),
            invoice_number=number, status=InvoiceStatus.DRAFT, issue_date=today, due_date=today, currency=currency,
            exchange_rate=Decimal("1"), notes=note, subtotal=net, discount_amount=Decimal("0"), tax_amount=Decimal("0"),
            total_amount=net, paid_amount=Decimal("0"), balance_due=net, is_recurring=False, created_by=actor_id,
        )
        self.db.add(invoice)
        self.db.flush()
        self.db.add(InvoiceItem(
            organization_id=organization_id, invoice_id=invoice.id, line_number=1,
            description=note, quantity=Decimal("1"), unit_price=net, discount_percentage=Decimal("0"),
            tax_percentage=Decimal("0"), total=net, discount_amount=Decimal("0"), tax_amount=Decimal("0"),
            is_tax_inclusive=False, invoice_currency=currency, converted_amount=net,
        ))
        self.db.add(InvoiceStatusHistory(organization_id=organization_id, invoice_id=invoice.id, from_status=None,
                                         to_status=InvoiceStatus.DRAFT, changed_by=actor_id, reason=note))
        self.db.commit()
        return {"type": "adjustment_invoice", "invoice_id": invoice.id, "amount": str(net)}
