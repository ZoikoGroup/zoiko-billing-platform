"""
app/modules/tax/uk_tax_point.py
-------------------------------
A suggested VAT tax point for a UK monthly subscription invoice (1 Jan 2027).

Rules: spec v2.0 §5, Zoiko policy, pending Tax approval. They are not a statement of what the law says: no official source for
them is in this repository yet, so SOURCE_REFS names the specification only.

  T05  nothing paid before the invoice: one slice, dated the invoice date. The due date never moves it.
  T06  money received before the invoice date and given to a line: that part takes the date it was received, the rest the invoice
       date. The slices of a line add up to the line, to the penny.
  T07  a quotation, a pro forma, a failed card payment or an authorisation has no tax point.
  T08  anything else is HELD with the reason: not monthly, not the subscription's own charge, a gap of over 12 months, a payment
       nobody linked to a line.
  T21  each slice takes the rate of its own date. When that can't be worked out, or the rates differ, it is HELD.

This module only reads. It never sets a tax date (D-UKC-7 and D-UKD-3: a person enters it); uk_tax_point_confirm.py records what
the person confirmed. Every rate, registration and line amount comes from the real tax calculation run for that date.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

SOURCE_REFS = ("SPEC-UK-TEL-2.0",)
POLICY = "spec v2.0 §5, Zoiko policy, pending Tax approval"
LONDON = ZoneInfo("Europe/London")
PENNY, ZERO, HUNDRED = Decimal("0.01"), Decimal("0"), Decimal("100")

PAYMENT, INVOICE = "PAYMENT", "INVOICE"
SUGGESTED, HELD, NO_TAX_POINT = "suggested", "held", "no_tax_point"


class Hold(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Line:
    line_id: int
    line_number: int
    inclusive: bool


@dataclass(frozen=True)
class Figure:
    """What the tax calculation says about a whole line on one date."""
    rate: Decimal
    net: Decimal
    vat: Decimal


@dataclass(frozen=True)
class Receipt:
    """Money received before the invoice and given to one line. The amount includes VAT."""
    payment_id: int
    line_id: int
    amount: Decimal
    received: date
    label: str = "a payment"


@dataclass(frozen=True)
class Slice:
    line_id: int
    line_number: int
    kind: str                          # PAYMENT | INVOICE
    payment_id: Optional[int]
    tax_point: date
    rate: Decimal
    gross: Decimal
    net: Decimal
    vat: Decimal
    reason: str


# ── the calculation ─────────────────────────────────────────────────────

def london_date(moment: datetime) -> date:
    """The UK calendar date of a stored moment. Stored times without a zone are UTC."""
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(LONDON).date()


def day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def year_later(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:                 # 29 February
        return d.replace(year=d.year + 1, day=28)


def _half_up(value: Decimal) -> Decimal:
    return value.quantize(PENNY, rounding=ROUND_HALF_UP)


def share(exact: list, target: Decimal) -> list:
    """`target` in pennies, split in proportion to `exact`: every part rounded down, then the missing pennies to the largest remainders."""
    parts = [e.quantize(PENNY, rounding=ROUND_DOWN) for e in exact]
    missing = int((target - sum(parts, ZERO)) / PENNY)
    step = PENNY if missing > 0 else -PENNY
    order = sorted(range(len(exact)), key=lambda i: exact[i] - parts[i], reverse=missing > 0)
    for k in range(abs(missing)):
        parts[order[k % len(order)]] += step
    return parts


def line_slices(line: Line, receipts: list, issue_date: date, figure_on: Callable) -> list:
    """The slices of one line. `figure_on(line, date)` gives the line's Figure on that date or raises Hold."""
    whole = figure_on(line, issue_date)
    paid = sorted((r for r in receipts if r.line_id == line.line_id and r.received < issue_date and r.amount > 0),
                  key=lambda r: (r.received, r.payment_id))
    rates = [figure_on(line, r.received).rate for r in paid]
    total = whole.net + whole.vat
    too_much = Hold("PAYMENT_MORE_THAN_LINE", f"More was paid before the invoice than line {line.line_number} comes to. Check the amounts.")
    amounts = [r.amount for r in paid]
    if all(rate == whole.rate for rate in rates):
        rest = total - sum(amounts, ZERO)
        if rest < 0:
            raise too_much
        if rest > 0 or not paid:
            amounts.append(rest)
            rates.append(whole.rate)
        vats = share([a * whole.rate / (HUNDRED + whole.rate) for a in amounts], whole.vat)
    else:                              # the rate changed between the dates: each part at the rate of its own date
        vats = [_half_up(a * r / (HUNDRED + r)) for a, r in zip(amounts, rates)]
        if line.inclusive:
            rest = total - sum(amounts, ZERO)
            rest_vat = _half_up(rest * whole.rate / (HUNDRED + whole.rate))
        else:                          # the price without VAT is fixed, so the price with VAT follows the rate
            rest_net = whole.net - sum((a - v for a, v in zip(amounts, vats)), ZERO)
            rest_vat = _half_up(rest_net * whole.rate / HUNDRED)
            rest = rest_net + rest_vat
        if rest < 0:
            raise too_much
        if rest > 0:
            amounts.append(rest)
            rates.append(whole.rate)
            vats.append(rest_vat)
    out = []
    for i, (amount, rate, vat) in enumerate(zip(amounts, rates, vats)):
        r = paid[i] if i < len(paid) else None
        why = (f"£{amount:.2f} of {r.label} was received on {day(r.received)}, before the invoice date, so this part takes the date "
               "it was received." if r else
               ("The part not paid before the invoice takes the invoice date." if paid else
                "Nothing was paid before the invoice, so it takes the invoice date.") + " The due date doesn't change it.")
        out.append(Slice(line.line_id, line.line_number, PAYMENT if r else INVOICE, r.payment_id if r else None,
                         r.received if r else issue_date, rate, amount, amount - vat, vat, why))
    return out


def rates_differ(slices: list) -> bool:
    by_line: dict = {}
    for s in slices:
        by_line.setdefault(s.line_id, set()).add(s.rate)
    return any(len(rates) > 1 for rates in by_line.values())


# ── the facts of a stored invoice ───────────────────────────────────────

def enabled() -> bool:
    from app.config import settings

    return settings.UK_CONTINUOUS_TAX_POINT == "suggest"


def applies(db: Session, invoice) -> bool:
    """A UK company on automatic tax, with the setting on."""
    from app.modules.tax.enums import EntityTaxRegime
    from app.modules.tax.models import SellerLegalEntity

    if not enabled() or not invoice.seller_entity_id:
        return False
    seller = db.get(SellerLegalEntity, invoice.seller_entity_id)
    return seller is not None and seller.country_code == "GB" and seller.tax_regime == EntityTaxRegime.GOVERNED


def received_on(payment) -> Optional[date]:
    """T07: the UK date the money was received, or None for anything that is not cleared money (pending, failed, authorised only).
    A Stripe payment uses the moment it cleared. A payment recorded by hand uses the date the person typed."""
    from app.modules.billing.models import PaymentStatus

    if payment.status != PaymentStatus.CLEARED or payment.is_active is False:
        return None
    if (payment.stripe_payment_intent_id or payment.stripe_checkout_session_id) and payment.cleared_at is not None:
        return london_date(payment.cleared_at)
    return payment.payment_date


def _shared_out(db: Session, payment, invoice) -> Decimal:
    """What of a payment is no longer free for this invoice: refunded, given to other invoices, or confirmed on their tax point."""
    from app.modules.billing.models import Invoice, InvoiceStatus, PaymentAllocation, Refund, RefundStatus
    from app.modules.tax.uk_tax_point_models import UkTaxPointConfirmation as Row

    used = sum((Decimal(str(r.amount)) for r in db.query(Refund).filter(
        Refund.organization_id == invoice.organization_id, Refund.payment_id == payment.id,
        Refund.status.in_((RefundStatus.PROCESSING, RefundStatus.COMPLETED)))), ZERO)
    given: dict = {}
    for a in db.query(PaymentAllocation).filter(PaymentAllocation.organization_id == invoice.organization_id,
                                                PaymentAllocation.payment_id == payment.id,
                                                PaymentAllocation.invoice_id != invoice.id):
        given[a.invoice_id] = given.get(a.invoice_id, ZERO) + Decimal(str(a.amount))
    latest: dict = {}
    for row, tax_date in (db.query(Row, Invoice.tax_date).join(Invoice, Invoice.id == Row.invoice_id)
                          .filter(Row.organization_id == invoice.organization_id, Invoice.customer_id == invoice.customer_id,
                                  Invoice.id != invoice.id, Invoice.status != InvoiceStatus.CANCELLED).order_by(Row.id)):
        latest[row.invoice_id] = (row, tax_date)
    for invoice_id, (row, tax_date) in latest.items():
        if row.tax_date == tax_date:
            confirmed = sum((Decimal(a["amount"]) for a in row.payments if a["payment_id"] == payment.id), ZERO)
            given[invoice_id] = max(given.get(invoice_id, ZERO), confirmed)
    return used + sum(given.values(), ZERO)


def earlier_payments(db: Session, invoice) -> list:
    """The customer's cleared payments received before the invoice date that still have money free for this invoice."""
    from app.modules.billing.models import Payment, PaymentAllocation, PaymentStatus

    out = []
    for p in db.query(Payment).filter(Payment.organization_id == invoice.organization_id, Payment.customer_id == invoice.customer_id,
                                      Payment.status == PaymentStatus.CLEARED).order_by(Payment.id):
        received = received_on(p)
        if received is None or received >= invoice.issue_date:
            continue
        free = Decimal(str(p.amount)) - _shared_out(db, p, invoice)
        if free <= 0:
            continue
        here = sum((Decimal(str(a.amount)) for a in db.query(PaymentAllocation).filter(
            PaymentAllocation.organization_id == invoice.organization_id, PaymentAllocation.payment_id == p.id,
            PaymentAllocation.invoice_id == invoice.id)), ZERO)
        out.append(SimpleNamespace(id=p.id, number=p.payment_number, received=received, free=free, here=here,
                                   currency=(p.currency or "").upper()))
    return out


def _not_a_monthly_charge(db: Session, invoice, items: list) -> list:
    """T08: everything that makes this something other than one normal month of a subscription."""
    from app.modules.billing.models import BillingPeriod, Invoice, InvoiceItemType, InvoiceStatus, Subscription

    sub = db.query(Subscription).filter(Subscription.id == invoice.subscription_id,
                                        Subscription.organization_id == invoice.organization_id).first() if invoice.subscription_id else None
    if sub is None:
        return [Hold("NOT_A_SUBSCRIPTION", "This invoice doesn't come from a subscription, so no tax date is suggested.")]
    out = []
    period = sub.plan.billing_period if sub.plan is not None else None
    if period == BillingPeriod.ANNUAL:
        out.append(Hold("ANNUAL_SCHEDULE", "The plan is billed a year in advance. Zoiko has no approved rule for that yet."))
    elif period != BillingPeriod.MONTHLY:
        out.append(Hold("NOT_MONTHLY", "The plan isn't billed monthly. Only monthly plans have a rule so far."))
    other = [i.line_number for i in items if i.item_type != InvoiceItemType.PRODUCT or sub.product_id is None or i.product_id != sub.product_id]
    if other:
        what = f"Line {other[0]} isn't" if len(other) == 1 else f"Lines {', '.join(map(str, other))} aren't"
        out.append(Hold("ONE_OFF_CHARGE", f"{what} the subscription's own monthly charge (it may be an activation or a device)."))
    last = max((d for (d,) in db.query(Invoice.issue_date).filter(
        Invoice.organization_id == invoice.organization_id, Invoice.subscription_id == sub.id, Invoice.id != invoice.id,
        Invoice.status.notin_((InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED)), Invoice.issue_date <= invoice.issue_date) if d), default=None)
    since = last or sub.start_date
    if since is not None and invoice.issue_date > year_later(since):
        out.append(Hold("BILLING_GAP", f"More than 12 months passed between {day(since)} and this invoice."))
    return out


def _figures(db: Session, invoice, items: list) -> Callable:
    """figure_on(line, date) from the real calculation, run in memory for that tax date. Nothing is stored."""
    from app.modules.tax.determination_service import _Refusal
    from app.modules.tax.estimate import _Estimator, _UnsavedContext
    from app.modules.tax.issuance_gate import plain_next_steps

    done: dict = {}

    def on(line: Line, when: date) -> Figure:
        if when not in done:
            doc = SimpleNamespace(**{k: getattr(invoice, k) for k in (
                "id", "organization_id", "customer_id", "seller_entity_id", "currency", "status", "invoice_number", "discount_percentage",
                "shipping_amount", "round_off")}, tax_date=when)
            service = _Estimator(db)
            context = _UnsavedContext(db, doc, items).build(invoice.organization_id, "invoice", invoice.id, now=service.now())
            try:
                service._determine(SimpleNamespace(), invoice.organization_id, doc, items, context)
                done[when] = {x.input.line_id: Figure(Decimal(x.rate), base, tax) for x, tax, base in service.figures[1]}
            except _Refusal as refusal:
                done[when] = Hold("RATE_UNKNOWN", f"VAT can't be worked out for {day(when)}. {plain_next_steps(refusal) or refusal.reason}")
        if isinstance(done[when], Hold):
            raise done[when]
        return done[when][line.line_id]

    return on


def _receipts(payments: list, items: list, answers: list, currency: str) -> tuple:
    """(receipts, holds). Every earlier payment needs an answer: the line and amount, or 0 for "not for this invoice"."""
    holds, receipts, by_payment = [], [], {}
    lines = {i.id: i for i in items}
    for a in answers:
        by_payment.setdefault(int(a["payment_id"]), []).append(a)
    for p in payments:
        given = by_payment.pop(p.id, None)
        if given is None and p.here > 0 and len(items) == 1:
            given = [{"line_id": items[0].id, "amount": p.here}]            # already linked to this invoice, and it has one line
        if given is None:
            holds.append(Hold("PAYMENT_NOT_LINKED", f"Payment {p.number} (received {day(p.received)}) isn't linked to a line yet. "
                                                    "Say if it belongs to this invoice."))
            continue
        total = ZERO
        for a in given:
            amount = Decimal(str(a["amount"]))
            if amount == 0:
                continue
            if amount < 0 or amount != amount.quantize(PENNY) or a.get("line_id") not in lines:
                raise Hold("PAYMENT_ANSWER_WRONG", f"Choose a line and an amount in pounds and pence for payment {p.number}.")
            if p.currency != currency:
                raise Hold("PAYMENT_CURRENCY", f"Payment {p.number} is in {p.currency or 'an unknown currency'}, the invoice in {currency}.")
            total += amount
            receipts.append(Receipt(p.id, a["line_id"], amount, p.received, f"payment {p.number}"))
        if total > p.free:
            raise Hold("PAYMENT_MORE_THAN_FREE", f"Only £{p.free:.2f} of payment {p.number} is free for this invoice.")
    if any(Decimal(str(a["amount"])) != 0 for left in by_payment.values() for a in left):
        raise Hold("PAYMENT_GONE", "A payment used for this tax point has changed since. Check the payments again.")
    return receipts, holds


def suggest(db: Session, invoice, answers: Optional[list] = None) -> dict:
    """{"state", "tax_date", "slices", "reasons", "can_confirm", "payments", "basis"}. Reads only."""
    from app.modules.billing.models import InvoiceItem
    from app.modules.tax.auto_quote import uses_provider

    out = {"state": HELD, "tax_date": None, "slices": [], "reasons": [], "can_confirm": False, "payments": [], "basis": None}

    def held(*holds) -> dict:
        return {**out, "reasons": [{"code": h.code, "message": h.message} for h in holds]}

    items = (db.query(InvoiceItem).filter(InvoiceItem.invoice_id == invoice.id, InvoiceItem.organization_id == invoice.organization_id)
             .order_by(InvoiceItem.line_number, InvoiceItem.id).all())
    if invoice.issue_date is None or not items:
        return held(Hold("INVOICE_INCOMPLETE", "The invoice needs an invoice date and at least one line."))
    if (invoice.currency or "").upper() != "GBP":
        return held(Hold("NOT_IN_POUNDS", "Only invoices in pounds have a rule so far."))
    if uses_provider(db, invoice.organization_id, invoice.seller_entity_id):
        return held(Hold("PROVIDER_TAX", "This company's VAT comes from a tax provider."))
    problems = _not_a_monthly_charge(db, invoice, items)
    if problems:
        return held(*problems)
    payments = earlier_payments(db, invoice)
    out["payments"] = [{"payment_id": p.id, "number": p.number, "received": p.received, "free": p.free, "currency": p.currency}
                       for p in payments]
    try:
        receipts, unanswered = _receipts(payments, items, answers or [], "GBP")
        if unanswered:
            return held(*unanswered)
        late = next((r for r in receipts if invoice.issue_date > year_later(r.received)), None)
        if late is not None:
            return held(Hold("BILLING_GAP", f"More than 12 months passed between {late.label} ({day(late.received)}) and this invoice."))
        figure_on = _figures(db, invoice, items)
        slices = [s for i in items for s in line_slices(Line(i.id, i.line_number, bool(i.is_tax_inclusive)), receipts, invoice.issue_date,
                                                        figure_on)]
    except Hold as hold:
        return held(hold)
    out.update(slices=slices, tax_date=max(s.tax_point for s in slices), basis=basis(invoice, slices))
    if rates_differ(slices):
        return held(Hold("RATES_DIFFER", "The VAT rate changed between these dates. One invoice can't be issued with two rates for the "
                                         "same line yet. Ask your accountant, and bill the two parts on separate invoices."))
    return {**out, "state": SUGGESTED, "can_confirm": True}


def basis(invoice, slices: list) -> str:
    """Changes when anything the person saw changes: the invoice date, or a slice's date, rate, amount or payment."""
    from app.modules.tax.determination_service import _sha

    return _sha({"issue_date": invoice.issue_date.isoformat(), "slices": [
        {k: str(v) for k, v in asdict(s).items() if k not in ("reason",)} for s in slices]})


def for_quotation(_quotation) -> dict:
    """T07: a quotation or a pro forma is only an offer, so it has no tax point."""
    return {"state": NO_TAX_POINT, "tax_date": None, "slices": [], "can_confirm": False, "payments": [], "basis": None,
            "reasons": [{"code": "NOT_AN_INVOICE", "message": "A quotation or pro forma has no tax point."}]}
