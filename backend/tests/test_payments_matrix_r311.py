"""R3-11 Doc 03 Matrix A gaps: P08 out-of-order, P11 overpayment, P14 no double tax."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app.modules.billing.models import (
    InvoiceStatus, Payment, PaymentAllocation, PaymentStatus,
)
from app.modules.billing.services.payment_service import PaymentService
from app.modules.billing.services.stripe_service import StripeService
from tests.test_stripe_plane2_gap1 import (  # noqa: F401  (fixture + seed helpers)
    MODULE, _connect, _customer, _invoice, _mock_stripe, _org, db,
)


def _session(sid="cs_1", pi="pi_1", total_cents=None, currency="usd", status="paid"):
    s = {"id": sid, "payment_status": status, "payment_intent": pi,
         "metadata": {"organization_id": "1", "invoice_id": "1"}, "currency": currency}
    if total_cents is not None:
        s["amount_total"] = total_cents
    return s


def _seed(db, total=100.0):
    _org(db, 1)
    _customer(db, 1, 1)
    return _invoice(db, 1, 1, 1, total=total)


def _unapplied(db, payment):
    return Decimal(str(PaymentService(db).get_unallocated_amount(payment.id, 1)))


# -- P11 overpayment ---------------------------------------------------------

def test_p11_overpayment_keeps_excess_as_unapplied_payment(db):
    inv = _seed(db, 100.0)
    out = StripeService(db)._handle_checkout_session_completed(_session(total_cents=15000), 1)
    assert out["action"] == "payment_recorded"
    pay = db.query(Payment).one()
    assert pay.amount == Decimal("150") and pay.status == PaymentStatus.CLEARED
    assert db.query(PaymentAllocation).one().amount == Decimal("100")
    db.refresh(inv)
    assert inv.status == InvoiceStatus.PAID and inv.balance_due == 0  # AR never negative
    assert _unapplied(db, pay) == Decimal("50")  # recorded, not dropped, not refunded


def test_p11_partial_then_overpayment_exact_allocation(db):
    inv = _seed(db, 100.0)
    svc = StripeService(db)
    svc._handle_checkout_session_completed(_session("cs_a", "pi_a", 4000), 1)
    db.refresh(inv)
    assert inv.status == InvoiceStatus.PARTIALLY_PAID and inv.balance_due == Decimal("60")
    svc._handle_checkout_session_completed(_session("cs_b", "pi_b", 8000), 1)
    db.refresh(inv)
    assert inv.status == InvoiceStatus.PAID and inv.balance_due == 0
    pays = {p.stripe_payment_intent_id: p for p in db.query(Payment).all()}
    assert _unapplied(db, pays["pi_a"]) == 0
    assert _unapplied(db, pays["pi_b"]) == Decimal("20")


def test_p11_payment_after_invoice_already_settled_is_all_unapplied(db):
    inv = _seed(db, 100.0)
    svc = StripeService(db)
    svc._handle_checkout_session_completed(_session("cs_a", "pi_a", 10000), 1)
    out = svc._handle_checkout_session_completed(_session("cs_b", "pi_b", 2500), 1)
    assert out["action"] == "payment_recorded"  # not a failing event that retries forever
    p = db.query(Payment).filter_by(stripe_payment_intent_id="pi_b").one()
    assert db.query(PaymentAllocation).filter_by(payment_id=p.id).count() == 0
    assert _unapplied(db, p) == Decimal("25")
    db.refresh(inv)
    assert inv.balance_due == 0


def test_p11_session_without_total_is_held_not_booked_at_the_balance(db):
    # UK Part B, B1 (changed): a missing amount used to book the whole invoice balance; it is now held.
    from app.modules.billing.services.stripe_service import PaymentHold

    _seed(db, 100.0)
    with pytest.raises(PaymentHold, match="amount is missing"):
        StripeService(db)._handle_checkout_session_completed(_session("c1", "p1"), 1)
    assert db.query(Payment).count() == 0


def test_p11_session_in_other_currency_is_held_not_booked(db):
    # UK Part B, B1 (changed): another currency used to book the invoice balance in the invoice currency.
    from app.modules.billing.services.stripe_service import PaymentHold

    _seed(db, 100.0)
    with pytest.raises(PaymentHold, match="EUR does not match"):
        StripeService(db)._handle_checkout_session_completed(_session("c1", "p1", 99999, "eur"), 1)
    assert db.query(Payment).count() == 0


def test_p11_payment_intent_overpayment_also_leaves_unapplied(db):
    _seed(db, 100.0)
    StripeService(db)._handle_payment_intent_succeeded(
        {"id": "pi_x", "amount_received": 12000, "currency": "usd",
         "metadata": {"organization_id": "1", "invoice_id": "1"}}, 1)
    assert _unapplied(db, db.query(Payment).one()) == Decimal("20")


# -- P14 no double tax -------------------------------------------------------

def test_p14_checkout_session_disables_stripe_automatic_tax_and_charges_frozen_balance(db):
    _org(db, 1, "A")
    _connect(db, 1, "acct_A")
    _customer(db, 1, 1)
    _invoice(db, 1, 1, 1, total=118.0)  # total already includes the Zoiko-resolved tax
    ms = _mock_stripe()
    ms.checkout.Session.create.return_value = MagicMock(id="cs_t", url="https://pay")
    with patch(f"{MODULE}._stripe_module", return_value=ms):
        StripeService(db).create_checkout_session(1, 1, "https://s", "https://c")
    kw = ms.checkout.Session.create.call_args.kwargs
    assert kw["automatic_tax"] == {"enabled": False}
    assert kw["line_items"][0]["price_data"]["unit_amount"] == 11800
    assert len(kw["line_items"]) == 1
    assert "tax_rates" not in kw["line_items"][0] and "default_tax_rates" not in kw


def test_p14_psp_tax_in_session_total_never_changes_invoice_tax_or_total(db):
    inv = _seed(db, 100.0)
    # Stripe collected 100 + 20 of its own tax: the invoice stays at the frozen
    # quote; the 20 is an unapplied payment for review, never a second tax line.
    StripeService(db)._handle_checkout_session_completed(
        {**_session(total_cents=12000), "total_details": {"amount_tax": 2000},
         "automatic_tax": {"enabled": True, "status": "complete"}}, 1)
    db.refresh(inv)
    assert inv.total_amount == Decimal("100") and inv.balance_due == 0
    assert _unapplied(db, db.query(Payment).one()) == Decimal("20")


# -- P08 out-of-order events --------------------------------------------------

def test_p08_old_failure_after_newer_success_does_not_regress_cleared_payment(db):
    _seed(db, 100.0)
    svc = StripeService(db)
    svc._handle_checkout_session_completed(_session("cs_1", "pi_1", 10000), 1)
    out = svc._handle_payment_intent_payment_failed(
        {"id": "pi_1", "last_payment_error": {"message": "old decline", "code": "card_declined"}}, 1)
    assert out["action"] == "skipped"
    assert db.query(Payment).one().status == PaymentStatus.CLEARED


def test_p08_late_duplicate_success_events_add_no_duplicate_effect(db):
    inv = _seed(db, 100.0)
    svc = StripeService(db)
    pi_event = {"id": "pi_1", "amount_received": 10000, "currency": "usd",
                "metadata": {"organization_id": "1", "invoice_id": "1"}}
    svc._handle_payment_intent_succeeded(pi_event, 1)
    svc._handle_checkout_session_completed(_session("cs_1", "pi_1", 10000), 1)  # delivered late
    svc._handle_payment_intent_succeeded(pi_event, 1)
    assert db.query(Payment).count() == 1
    assert db.query(PaymentAllocation).count() == 1
    db.refresh(inv)
    assert inv.paid_amount == Decimal("100") and inv.balance_due == 0


def test_p08_processing_event_after_success_is_skipped(db):
    _seed(db, 100.0)
    svc = StripeService(db)
    svc._handle_checkout_session_completed(_session("cs_1", "pi_1", 10000), 1)
    assert svc._handle_payment_intent_processing({"id": "pi_1"}, 1, "acct_A")["action"] == "skipped"
    assert db.query(Payment).one().status == PaymentStatus.CLEARED


# -- P09 delayed method: completed checkout (unpaid) then async failure ------

def test_p09_unpaid_completed_checkout_is_not_paid_and_ar_stays_outstanding(db):
    inv = _seed(db, 100.0)
    out = StripeService(db)._handle_checkout_session_completed(
        _session("cs_d", "pi_d", 10000, status="unpaid"), 1)
    assert out["action"] == "ignored"
    assert db.query(Payment).count() == 0
    db.refresh(inv)
    assert inv.status == InvoiceStatus.SENT and inv.balance_due == Decimal("100")
