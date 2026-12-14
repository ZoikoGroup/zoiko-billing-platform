"""P13 (Task 11 / Part A): balance-transaction, fee, refund, dispute and payout reconciliation, and settlement timing.

SYNTHETIC: every Stripe object below is hand-built in the shape of a test-mode balance transaction. No Stripe call is
made. What is still missing is REAL test-mode data (real fee amounts, real payout timing); see STRIPE_SANDBOX_EVIDENCE.md.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.modules.billing.models import (
    Dispute, DisputeStatus, Payment, Refund, RefundStatus, RefundType,
)
from tests.conftest import make_customer, make_organization
from tests.test_stripe_account_links import connect, pay, txn, world  # noqa: F401


def _refund(w, number, amount, gateway_id, org=None, currency="GBP"):
    org = org or w["org"].id
    cust = make_customer(w["db"], org, code="RC" + number)
    r = Refund(organization_id=org, customer_id=cust.id, refund_number=number, refund_type=RefundType.PARTIAL,
               status=RefundStatus.COMPLETED, amount=Decimal(amount), currency=currency, gateway_refund_id=gateway_id)
    w["db"].add(r)
    w["db"].commit()
    return r


def _dispute(w, gateway_id, org=None):
    d = Dispute(organization_id=org or w["org"].id, gateway_dispute_id=gateway_id, amount=Decimal("120.00"),
                currency="GBP", status=DisputeStatus.WARNING_NEEDS_RESPONSE)
    w["db"].add(d)
    w["db"].commit()


def _run(w, payouts, txns, **kw):
    w["fake"].payouts = payouts
    w["fake"].txns.update(txns)
    return w["svc"].reconcile_payouts(w["org"].id, **kw)


def _codes(res, i=0):
    return sorted(m["code"] for m in res["payouts"][i]["mismatches"])


def test_a_payout_with_a_charge_a_refund_a_dispute_and_a_fee_reconciles_cleanly(world):
    connect(world)
    pay(world, "P1", "120.00", "3.00", "ch_1")
    _refund(world, "R1", "20.00", "re_1")
    _dispute(world, "dp_1")
    t = [txn(1, "ch_1", 12000, 300), txn(2, "re_1", -2000, 0, typ="refund"), txn(3, "dp_1", -12000, 0, typ="adjustment"),
         {"id": "txn_4", "type": "stripe_fee", "source": "fee_1", "amount": -100, "fee": 0, "net": -100, "currency": "gbp"}]
    # net = 117.00 - 20.00 - 120.00 - 1.00 = -24.00 would not be a payout; keep the payout equal to the net of a positive mix
    t[2] = txn(3, "dp_1", -1000, 0, typ="adjustment")
    net = 11700 - 2000 - 1000 - 100
    res = _run(world, [{"id": "po_1", "amount": net, "currency": "gbp", "status": "paid"}], {"po_1": t})
    assert res["payouts"][0]["state"] == "MATCHED", res["payouts"][0]["mismatches"]
    assert res["payouts"][0]["matched_payments"] == 1


def test_refund_transactions_are_matched_to_billing_refunds(world):
    connect(world)
    _refund(world, "R1", "20.00", "re_1")
    _refund(world, "R2", "5.00", "re_2")
    t = [txn(1, "re_1", -2000, 0, typ="refund"), txn(2, "re_2", -900, 0, typ="payment_refund"),
         txn(3, "re_missing", -100, 0, typ="refund"), txn(4, "re_1", -2000, 0, typ="refund")]
    res = _run(world, [{"id": "po_r", "amount": -5000, "currency": "gbp", "status": "paid"}], {"po_r": t})
    assert _codes(res) == ["DUPLICATE_SOURCE", "REFUND_AMOUNT_MISMATCH", "REFUND_NOT_FOUND"]


def test_a_refund_of_another_organization_never_matches(world):
    connect(world)
    other = make_organization(world["db"], code="ALK9", name="Other")
    _refund(world, "RX", "20.00", "re_x", org=other.id)
    res = _run(world, [{"id": "po_x", "amount": -2000, "currency": "gbp", "status": "paid"}],
               {"po_x": [txn(1, "re_x", -2000, 0, typ="refund")]})
    assert _codes(res) == ["REFUND_NOT_FOUND"]


def test_dispute_adjustments_must_be_known_disputes_of_this_organization(world):
    connect(world)
    other = make_organization(world["db"], code="ALK8", name="Other")
    _dispute(world, "dp_known")
    _dispute(world, "dp_other", org=other.id)
    t = [txn(1, "dp_known", -1000, 0, typ="adjustment"), txn(2, "dp_other", -1000, 0, typ="adjustment"),
         txn(3, "dp_unknown", -1000, 0, typ="adjustment")]
    res = _run(world, [{"id": "po_d", "amount": -3000, "currency": "gbp", "status": "paid"}], {"po_d": t})
    assert _codes(res) == ["DISPUTE_NOT_FOUND", "DISPUTE_NOT_FOUND"]


def test_other_balance_transaction_types_count_in_totals_and_are_not_flagged(world):
    connect(world)
    t = [{"id": "txn_f", "type": "stripe_fee", "source": "fee_1", "amount": -250, "fee": 0, "net": -250, "currency": "gbp"},
         {"id": "txn_a", "type": "application_fee", "source": "fee_2", "amount": -50, "fee": 0, "net": -50, "currency": "gbp"}]
    res = _run(world, [{"id": "po_o", "amount": -300, "currency": "gbp", "status": "paid"}], {"po_o": t})
    p = res["payouts"][0]
    assert p["state"] == "MATCHED" and p["net"] == "-3.00" and p["matched_payments"] == 0


def _age(w, payment_number, days):
    p = w["db"].query(Payment).filter_by(payment_number=payment_number).one()
    p.created_at = datetime.now(timezone.utc) - timedelta(days=days)
    w["db"].commit()


def _window():
    return int((datetime.now(timezone.utc) - timedelta(days=60)).timestamp())


def test_a_cleared_payment_missing_from_every_payout_past_the_grace_period_is_flagged(world):
    connect(world)
    for n, ch in (("P1", "ch_1"), ("P2", "ch_2"), ("P3", "ch_3")):
        pay(world, n, "10.00", "0", ch)
    _age(world, "P1", 30)            # old, settled in the payout
    _age(world, "P2", 30)            # old, in no payout: flagged
    _age(world, "P3", 1)             # recent: still inside the grace period
    res = _run(world, [{"id": "po_1", "amount": 1000, "currency": "gbp", "status": "paid"}],
               {"po_1": [txn(1, "ch_1", 1000, 0)]}, created_gte=_window())
    assert [u["payment_number"] for u in res["unsettled_payments"]] == ["P2"]
    assert res["unsettled_payments"][0]["code"] == "UNSETTLED_PAYMENT" and res["unsettled_payments"][0]["age_days"] >= 29


def test_settlement_timing_is_not_assessed_without_a_range_start_and_never_changes_anything(world):
    connect(world)
    pay(world, "P1", "10.00", "0", "ch_1")
    _age(world, "P1", 30)
    before = [(p.payment_number, p.status, p.amount) for p in world["db"].query(Payment).all()]
    res = _run(world, [], {})
    assert res["unsettled_payments"] is None
    _run(world, [], {}, created_gte=_window())
    assert before == [(p.payment_number, p.status, p.amount) for p in world["db"].query(Payment).all()]


def test_unsettled_check_ignores_other_organizations_and_not_cleared_payments(world):
    connect(world)
    other = make_organization(world["db"], code="ALK7", name="Other")
    from tests.conftest import make_payment
    p = make_payment(world["db"], other.id, make_customer(world["db"], other.id, code="OX").id, amount="10.00",
                     currency="GBP", payment_number="OTHER")
    p.gateway_charge_id = "ch_other"
    p.created_at = datetime.now(timezone.utc) - timedelta(days=30)
    pay(world, "P9", "10.00", "0", "ch_9")
    world["db"].query(Payment).filter_by(payment_number="P9").one().status = __import__(
        "app.modules.billing.models", fromlist=["PaymentStatus"]).PaymentStatus.PENDING
    world["db"].commit()
    _age(world, "P9", 30)
    res = _run(world, [], {}, created_gte=_window())
    assert res["unsettled_payments"] == []


def test_the_grace_period_is_a_setting(world, monkeypatch):
    from app.config import settings
    connect(world)
    pay(world, "P1", "10.00", "0", "ch_1")
    _age(world, "P1", 3)
    assert _run(world, [], {}, created_gte=_window())["unsettled_payments"] == []
    monkeypatch.setattr(settings, "STRIPE_SETTLEMENT_GRACE_DAYS", 2)
    assert len(_run(world, [], {}, created_gte=_window())["unsettled_payments"]) == 1
