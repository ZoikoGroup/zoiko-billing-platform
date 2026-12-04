"""R2-5: payout.paid / payout.failed through the webhook inbox: reconciliation update, idempotency,
tenant scope via the connected account, livemode check, failed payout flagged for review."""
from decimal import Decimal
from unittest.mock import patch

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import IntegrationConnectionStatus, StripeEvent
from app.modules.billing.services.stripe_service import StripeService
from app.modules.billing.stripe_reconciliation_models import StripePayoutRecon
from tests.fixtures.stripe_fake_client import FakeStripeAccountClient
from tests.test_stripe_webhook_inbox import MODULE, _connect, _org, _payment, _receive, db, evt  # noqa: F401  (db fixture)

PO = {"id": "po_1", "amount": 4700, "currency": "usd", "status": "paid", "arrival_date": 1700000000}


def _txn(i, src, amount, fee, cur="usd"):
    return {"id": f"txn_{i}", "type": "charge", "source": src, "amount": amount, "fee": fee, "net": amount - fee, "currency": cur}


@pytest.fixture()
def fake():
    f = FakeStripeAccountClient()
    f.txns["po_1"] = [_txn(1, "pi_1", 5000, 300)]
    return f


def _service(db, fake):
    svc = StripeService(db)
    svc._payout_account_client = lambda: fake
    return svc


def _drain(svc):
    # the worker builds its own StripeService per row only via this instance
    return svc.run_inbox_worker()


def test_payout_paid_updates_the_reconciliation_of_the_connected_accounts_tenant(db, fake):
    _org(db, 1)
    _connect(db, 1, "acct_A")
    p = _payment(db, 1, "pi_1")
    p.gateway_fee = Decimal("3.00")
    db.commit()
    svc = _service(db, fake)
    _receive(svc, evt("evt_po1", "payout.paid", account="acct_A", obj=PO))
    assert _drain(svc)["processed"] == 1
    row = db.query(StripePayoutRecon).one()
    assert row.organization_id == 1 and row.payout_id == "po_1" and row.state == "MATCHED" and row.matched_payments == 1


def test_a_difference_in_the_paid_payout_is_flagged_not_fixed(db, fake):
    _org(db, 1)
    _connect(db, 1, "acct_A")
    _payment(db, 1, "pi_1")                                   # Billing says 50.00, Stripe charged 51.00
    fake.txns["po_1"] = [_txn(1, "pi_1", 5100, 0)]
    svc = _service(db, fake)
    _receive(svc, evt("evt_po1", "payout.paid", account="acct_A", obj={**PO, "amount": 5100}))
    _drain(svc)
    row = db.query(StripePayoutRecon).one()
    assert row.state == "MISMATCH" and [m["code"] for m in row.mismatches] == ["AMOUNT_MISMATCH"]
    assert row.mismatches[0]["payment_id"] is not None


def test_the_same_event_twice_has_one_effect(db, fake):
    _org(db, 1)
    _connect(db, 1, "acct_A")
    _payment(db, 1, "pi_1")
    svc = _service(db, fake)
    e = evt("evt_po1", "payout.failed", account="acct_A", obj={**PO, "status": "failed", "failure_code": "account_closed"})
    first = _receive(svc, e)
    second = _receive(svc, e)
    assert first["duplicate"] is False and second["duplicate"] is True
    _drain(svc)
    _drain(svc)
    assert db.query(StripeEvent).count() == 1 and db.query(StripePayoutRecon).count() == 1
    assert [m["code"] for m in db.query(StripePayoutRecon).one().mismatches] == ["PAYOUT_FAILED"]


def test_the_handler_itself_is_idempotent_when_the_inbox_is_bypassed(db, fake):
    """Handler-level guard: applying the same failed payout twice must not stack flags."""
    _org(db, 1)
    _connect(db, 1, "acct_A")
    svc = _service(db, fake)
    obj = {**PO, "status": "failed", "failure_code": "could_not_process"}
    assert svc._handle_payout_failed(obj, 1, "acct_A")["action"] == "payout_flagged_for_review"
    assert svc._handle_payout_failed(obj, 1, "acct_A")["action"] == "already_recorded"
    row = db.query(StripePayoutRecon).one()
    assert [m["code"] for m in row.mismatches] == ["PAYOUT_FAILED"] and row.state == "MISMATCH"
    assert svc._handle_payout_paid({**PO, "status": "paid"}, 1, "acct_A")["action"] == "payout_reconciled"
    assert db.query(StripePayoutRecon).count() == 1       # paid after failed re-reconciles in place


def test_a_failed_payout_is_flagged_for_review_and_keeps_earlier_amounts(db, fake):
    _org(db, 1)
    _connect(db, 1, "acct_A")
    _payment(db, 1, "pi_1")
    svc = _service(db, fake)
    svc._handle_payout_paid(PO, 1, "acct_A")
    svc._handle_payout_failed({**PO, "status": "failed"}, 1, "acct_A")
    row = db.query(StripePayoutRecon).one()
    assert row.state == "MISMATCH" and row.payout_status == "failed" and row.txn_count == 1
    assert "PAYOUT_FAILED" in [m["code"] for m in row.mismatches]


def test_tenant_comes_from_the_connected_account_not_the_event_body(db, fake):
    _org(db, 1, "Tenant A")
    _org(db, 2, "Tenant B")
    _connect(db, 1, "acct_A")
    _connect(db, 2, "acct_B")
    svc = _service(db, fake)
    # the body claims organization 2 in its metadata; the Connect envelope says acct_A
    _receive(svc, evt("evt_po1", "payout.failed", account="acct_A",
                      obj={**PO, "status": "failed", "metadata": {"organization_id": "2"}}))
    _drain(svc)
    assert db.query(StripePayoutRecon).one().organization_id == 1


def test_a_payout_of_an_untracked_account_or_without_account_is_ignored(db, fake):
    svc = _service(db, fake)
    assert svc._handle_payout_failed(PO, None, "acct_unknown")["action"] == "ignored"
    assert svc._handle_payout_paid(PO, None, None)["action"] == "ignored"
    assert db.query(StripePayoutRecon).count() == 0


def test_a_disconnected_environment_row_is_not_used(db, fake):
    _org(db, 1)
    _connect(db, 1, "acct_A", status=IntegrationConnectionStatus.ACTIVE)
    svc = _service(db, fake)
    from app.modules.billing.models import IntegrationEnvironment
    with patch("app.modules.billing.services.stripe_account_link_service._resolve_environment",
               return_value=IntegrationEnvironment.LIVE):
        assert svc._handle_payout_failed(PO, 1, "acct_A")["action"] == "ignored"


def test_livemode_mismatch_is_rejected_before_anything_is_stored(db):
    svc = StripeService(db)
    with pytest.raises(BadRequestException, match="livemode"):
        _receive(svc, evt("evt_live", "payout.paid", account="acct_A", livemode=True, obj=PO))
    assert db.query(StripeEvent).count() == 0


def test_a_stripe_outage_during_paid_handling_retries_through_the_inbox(db, fake):
    _org(db, 1)
    _connect(db, 1, "acct_A")

    def boom(*a, **k):
        raise RuntimeError("stripe unavailable")

    fake.list_balance_transactions = boom
    svc = _service(db, fake)
    _receive(svc, evt("evt_po1", "payout.paid", account="acct_A", obj=PO))
    assert _drain(svc)["failed"] == 1
    assert db.query(StripeEvent).one().status == "failed" and db.query(StripePayoutRecon).count() == 0
