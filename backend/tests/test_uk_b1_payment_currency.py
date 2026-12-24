"""UK Part B, B1: a Stripe payment in the wrong currency (or with an unusable amount) never marks an invoice paid.

It is held: no payment, no allocation, no invoice change; the inbox row is `quarantined` (never retried into a dead
letter) and a P1 Attention item asks a person to review or refund in Stripe. Nothing is converted or refunded.
All Stripe access is local: events are processed through the already-verified path, no network call is made."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from app.modules.billing.models import InvoiceStatus, Payment, PaymentAllocation, PaymentStatus, StripeEvent
from app.modules.billing.services.stripe_service import StripeService
from app.modules.super_admin.models import AttentionItem, AttentionSeverity
from tests.test_stripe_plane2_phase_gaps import _customer, _invoice, _org, _payment, db  # noqa: F401

D = Decimal


def _event(eid, etype, obj):
    return {"id": eid, "object": "event", "type": etype, "livemode": False, "data": {"object": obj}}


def _pi(pid="pi_1", cents=10000, currency="gbp", invoice_id=1, org_id=1, **extra):
    obj = {"id": pid, "object": "payment_intent", "amount_received": cents, "currency": currency,
           "metadata": {"invoice_id": str(invoice_id), "organization_id": str(org_id)}, "latest_charge": "ch_1"}
    obj.update(extra)
    return obj


def _session(sid="cs_1", cents=10000, currency="gbp", invoice_id=1, org_id=1, pi="pi_1", status="paid"):
    return {"id": sid, "object": "checkout.session", "payment_status": status, "payment_intent": pi,
            "amount_total": cents, "currency": currency,
            "metadata": {"invoice_id": str(invoice_id), "organization_id": str(org_id)}}


def _inv_paid(iid="in_1", cents=10000, currency="gbp", invoice_id=1, org_id=1, pi="pi_1"):
    return {"id": iid, "object": "invoice", "amount_paid": cents, "currency": currency, "payment_intent": pi,
            "metadata": {"invoice_id": str(invoice_id), "organization_id": str(org_id)}}


def _world(db, currency="GBP", total=100.0):
    _org(db, 1)
    _customer(db, 1, 1)
    return _invoice(db, 1, 1, 1, total=total, currency=currency)


def _run(db, event):
    return StripeService(db)._process_verified_event(event)


def _assert_held(db, out, inv, reason_part):
    row = db.query(StripeEvent).filter_by(event_id=out["event_id"]).one()
    assert row.status == "quarantined", (row.status, row.error)
    assert reason_part in (row.error or ""), row.error
    assert db.query(Payment).count() == 0 and db.query(PaymentAllocation).count() == 0
    db.refresh(inv)
    assert inv.status == InvoiceStatus.SENT and inv.paid_amount == D("0") and inv.balance_due == D("100.00")
    item = db.query(AttentionItem).filter(AttentionItem.source == "stripe_payment_held").one()
    assert item.organization_id == 1 and item.severity == AttentionSeverity.P1
    assert "may already have been taken" in item.description
    return row, item


# ── wrong currency on all three events ───────────────────────────────────────────────────────────────────────────

def test_payment_intent_in_another_currency_is_held(db):
    inv = _world(db)
    out = _run(db, _event("evt_pi_inr", "payment_intent.succeeded", _pi(cents=10000, currency="inr")))
    row, _ = _assert_held(db, out, inv, "Payment currency INR does not match invoice currency GBP")
    db.refresh(inv)
    assert inv.stripe_payment_intent_id is None, "no Stripe id is written before the check"


def test_checkout_session_in_another_currency_is_held(db):
    inv = _world(db)
    out = _run(db, _event("evt_cs_inr", "checkout.session.completed", _session(cents=100, currency="inr")))
    _assert_held(db, out, inv, "INR does not match invoice currency GBP")
    db.refresh(inv)
    assert inv.stripe_checkout_session_id is None and inv.stripe_payment_intent_id is None


def test_stripe_invoice_paid_in_another_currency_is_held(db):
    inv = _world(db)
    out = _run(db, _event("evt_ip_inr", "invoice.paid", _inv_paid(cents=10000, currency="inr")))
    _assert_held(db, out, inv, "INR does not match invoice currency GBP")
    db.refresh(inv)
    assert inv.stripe_invoice_id is None


def test_currency_compare_ignores_case(db):
    inv = _world(db)
    _run(db, _event("evt_case", "payment_intent.succeeded", _pi(currency="GbP")))
    db.refresh(inv)
    assert inv.status == InvoiceStatus.PAID


def test_missing_currency_is_held(db):
    inv = _world(db)
    obj = _pi()
    obj.pop("currency")
    _assert_held(db, _run(db, _event("evt_nocur", "payment_intent.succeeded", obj)), inv, "currency is missing")


def test_invoice_without_currency_uses_the_charge_currency_rule(db, monkeypatch):
    """An invoice with no currency is checked against the currency the charge would use (STRIPE_CURRENCY_DEFAULT,
    via _resolve_and_validate_currency). Booking it is a separate, existing rule (allocation refuses a NULL-currency
    invoice); this test covers the currency check only."""
    from app.modules.billing.services import stripe_service as ss

    monkeypatch.setattr(ss.settings, "STRIPE_CURRENCY_DEFAULT", "gbp", raising=False)
    svc = StripeService(db)
    assert svc._verified_payment_amount(None, 10000, "gbp") == D("100.00")
    with pytest.raises(ss.PaymentHold, match="INR does not match invoice currency GBP"):
        svc._verified_payment_amount(None, 10000, "inr")
    inv = _world(db)
    inv.currency = None
    db.commit()
    out = _run(db, _event("evt_default", "payment_intent.succeeded", _pi(currency="inr")))
    assert out["status"] == "quarantined"


# ── amounts ──────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cents,reason", [(None, "amount is missing"), (-500, "amount is negative"),
                                          (100.5, "not a whole number"), ("abc", "not a whole number")])
def test_unusable_amount_is_held(db, cents, reason):
    inv = _world(db)
    obj = _pi(cents=cents)
    if cents is None:
        obj.pop("amount_received")
    _assert_held(db, _run(db, _event(f"evt_amt_{cents}", "payment_intent.succeeded", obj)), inv, reason)


@pytest.mark.parametrize("etype,obj", [
    ("payment_intent.succeeded", _pi(cents=0)),
    ("checkout.session.completed", _session(cents=0, status="no_payment_required")),
    ("invoice.paid", _inv_paid(cents=0)),
])
def test_zero_amount_records_nothing_and_is_ignored_with_a_reason(db, etype, obj):
    inv = _world(db)
    out = _run(db, _event(f"evt_zero_{etype}", etype, obj))
    assert out["status"] == "processed"
    assert out["result"]["action"] == "ignored" and "zero" in out["result"]["reason"]
    assert db.query(Payment).count() == 0
    db.refresh(inv)
    assert inv.status == InvoiceStatus.SENT and inv.balance_due == D("100.00")
    assert db.query(AttentionItem).count() == 0


def test_lower_amount_is_recorded_as_a_partial_payment(db):
    inv = _world(db)
    _run(db, _event("evt_low", "payment_intent.succeeded", _pi(cents=4000)))
    db.refresh(inv)
    assert db.query(Payment).one().amount == D("40.00")
    assert inv.paid_amount == D("40.00") and inv.balance_due == D("60.00")
    assert inv.status == InvoiceStatus.PARTIALLY_PAID


def test_higher_amount_is_recorded_and_the_excess_stays_unapplied(db):
    inv = _world(db)
    _run(db, _event("evt_high", "checkout.session.completed", _session(cents=12500)))
    db.refresh(inv)
    pay = db.query(Payment).one()
    assert pay.amount == D("125.00") and inv.status == InvoiceStatus.PAID
    assert db.query(PaymentAllocation).one().amount == D("100.00")


# ── delivery order, duplicates, processing payment, replay ───────────────────────────────────────────────────────

def test_the_same_held_event_twice_is_one_hold_and_one_attention_item(db):
    inv = _world(db)
    ev = _event("evt_dup", "payment_intent.succeeded", _pi(currency="inr"))
    _run(db, ev)
    second = _run(db, ev)
    assert second.get("idempotent") is True and second["status"] == "quarantined"
    assert db.query(StripeEvent).count() == 1 and db.query(AttentionItem).count() == 1
    assert db.query(Payment).count() == 0
    db.refresh(inv)
    assert inv.status == InvoiceStatus.SENT


@pytest.mark.parametrize("order", ["checkout_first", "payment_intent_first"])
def test_checkout_and_payment_intent_for_one_payment_record_it_once(db, order):
    inv = _world(db)
    events = [_event("evt_cs", "checkout.session.completed", _session()),
              _event("evt_pi", "payment_intent.succeeded", _pi())]
    for ev in (events if order == "checkout_first" else events[::-1]):
        assert _run(db, ev)["status"] == "processed"
    db.refresh(inv)
    assert db.query(Payment).count() == 1 and inv.status == InvoiceStatus.PAID and inv.paid_amount == D("100.00")


def test_a_processing_payment_is_not_cleared_by_a_wrong_currency_event(db):
    inv = _world(db)
    pay = _payment(db, amount=100.0, currency="GBP", status=PaymentStatus.PROCESSING, intent_id="pi_1")
    out = _run(db, _event("evt_proc", "payment_intent.succeeded", _pi(currency="inr")))
    assert out["status"] == "quarantined"
    db.refresh(pay)
    db.refresh(inv)
    assert pay.status == PaymentStatus.PROCESSING and inv.status == InvoiceStatus.SENT


def test_a_processing_payment_is_cleared_by_the_matching_event(db):
    inv = _world(db)
    pay = _payment(db, amount=100.0, currency="GBP", status=PaymentStatus.PROCESSING, intent_id="pi_1")
    assert _run(db, _event("evt_proc_ok", "payment_intent.succeeded", _pi()))["status"] == "processed"
    db.refresh(pay)
    assert pay.status == PaymentStatus.CLEARED


def test_operator_replay_reaches_the_same_hold(db):
    inv = _world(db)
    out = _run(db, _event("evt_replay", "payment_intent.succeeded", _pi(currency="inr")))
    row = db.query(StripeEvent).filter_by(event_id=out["event_id"]).one()
    again = StripeService(db).replay_inbox_event(row.id, actor_id=9)
    assert again["status"] == "quarantined"
    db.refresh(row)
    assert row.status == "quarantined" and "INR" in row.error
    assert db.query(Payment).count() == 0
    item = db.query(AttentionItem).one()
    assert item.occurrence_count == 2


def test_the_hold_does_not_become_failed_or_retried(db):
    _world(db)
    _run(db, _event("evt_noretry", "payment_intent.succeeded", _pi(currency="inr")))
    assert StripeService(db).run_inbox_worker()["claimed"] == 0
    row = db.query(StripeEvent).one()
    assert row.status == "quarantined" and row.next_attempt_at is None


# ── zero- and three-decimal currencies ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("currency,total,cents,expected", [("JPY", 10000, 10000, D("10000")),
                                                            ("KWD", 100.0, 100000, D("100.000"))])
def test_zero_and_three_decimal_currencies(db, currency, total, cents, expected):
    inv = _world(db, currency=currency, total=total)
    _run(db, _event(f"evt_{currency}", "payment_intent.succeeded", _pi(cents=cents, currency=currency.lower())))
    db.refresh(inv)
    assert db.query(Payment).one().amount == expected and inv.status == InvoiceStatus.PAID


# ── other tenants ────────────────────────────────────────────────────────────────────────────────────────────────

def test_fallback_lookup_by_payment_intent_never_finds_another_tenants_invoice(db):
    _org(db, 1)
    _org(db, 2, "Tenant B")
    _customer(db, 1, 1)
    _customer(db, 2, 2)
    other = _invoice(db, 2, 2, 2, total=100.0, currency="GBP")
    other.stripe_payment_intent_id = "pi_foreign"
    db.commit()
    out = _run(db, _event("evt_foreign", "payment_intent.succeeded",
                          _pi(pid="pi_foreign", invoice_id=999, org_id=1)))
    assert out["result"]["action"] == "ignored"
    db.refresh(other)
    assert other.status == InvoiceStatus.SENT and db.query(Payment).count() == 0


def test_fallback_lookup_by_stripe_invoice_never_finds_another_tenants_invoice(db):
    _org(db, 1)
    _org(db, 2, "Tenant B")
    _customer(db, 1, 1)
    _customer(db, 2, 2)
    other = _invoice(db, 2, 2, 2, total=100.0, currency="GBP")
    other.stripe_invoice_id = "in_foreign"
    db.commit()
    out = _run(db, _event("evt_foreign_in", "invoice.paid", _inv_paid(iid="in_foreign", invoice_id=999, org_id=1)))
    assert out["result"]["action"] == "ignored"
    db.refresh(other)
    assert other.status == InvoiceStatus.SENT and db.query(Payment).count() == 0


def test_subscription_invoice_is_not_generated_for_a_wrong_currency_payment(db):
    _world(db)
    svc = StripeService(db)
    svc.subscription_service = MagicMock()
    svc.subscription_service.get_subscription.return_value = MagicMock(currency="GBP")
    obj = {"id": "in_sub", "amount_paid": 10000, "currency": "inr", "payment_intent": "pi_sub",
           "metadata": {"subscription_id": "5", "organization_id": "1"}}
    out = svc._process_verified_event(_event("evt_sub", "invoice.paid", obj))
    assert out["status"] == "quarantined"
    svc.subscription_service.generate_invoice.assert_not_called()


def test_no_payload_or_token_in_the_attention_text(db):
    _world(db)
    _run(db, _event("evt_text", "payment_intent.succeeded", _pi(currency="inr", client_secret="pi_1_secret_zzz")))
    item = db.query(AttentionItem).one()
    assert "secret" not in (item.description or "") and "pi_1_secret" not in (item.title or "")
