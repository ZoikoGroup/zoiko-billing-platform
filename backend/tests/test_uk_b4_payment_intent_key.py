"""UK Part B, B4: one PaymentIntent per payable amount, and never two payable attempts for one invoice.

The existing attempt (invoice.stripe_payment_intent_id) is checked on the connected account first; a stale one is
cancelled before a new one is created; the idempotency key identifies the attempt (organization, invoice, currency,
amount in minor units, payment method, previous PaymentIntent). All Stripe calls are mocked."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import PaymentStatus
from app.modules.billing.services.stripe_service import StripeService
from tests.test_stripe_plane2_gap1 import MODULE, _connect, _customer, _invoice, _mock_stripe, _org, db  # noqa: F401
from tests.test_stripe_plane2_phase_gaps import _payment

D = Decimal


def _world(db, total=100.0):
    _org(db, 1)
    _connect(db, 1, "acct_A")
    _customer(db, 1, 1)
    return _invoice(db, 1, 1, 7, total=total)


def _existing(status, amount=10000, currency="usd", customer="cus_new", pid="pi_old"):
    return MagicMock(id=pid, status=status, amount=amount, currency=currency, customer=customer,
                     client_secret=f"{pid}_secret")


def _missing():
    err = Exception("No such payment_intent")
    err.code = "resource_missing"
    return err


def _call(db, ms, payment_method=None):
    with patch(f"{MODULE}._stripe_module", return_value=ms):
        return StripeService(db).create_payment_intent(1, 7, payment_method)


def _key(ms, n=-1):
    return ms.PaymentIntent.create.call_args_list[n].kwargs["idempotency_key"]


def _first_attempt(db):
    """First attempt: no stored PaymentIntent. Returns the mock after creating pi_old for USD 100.00."""
    ms = _mock_stripe()
    ms.PaymentIntent.create.return_value = MagicMock(id="pi_old", client_secret="pi_old_secret")
    _call(db, ms)
    return ms


# ── keys ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_same_request_gives_the_same_key_and_a_different_amount_a_different_key(db):
    inv = _world(db)
    svc = StripeService(db)
    k1 = svc._payment_intent_key(1, 7, "usd", 10000, None, None)
    assert k1 == svc._payment_intent_key(1, 7, "usd", 10000, None, None)
    assert k1 != svc._payment_intent_key(1, 7, "usd", 4000, None, None)
    assert k1 != svc._payment_intent_key(1, 7, "gbp", 10000, None, None)
    assert k1 != svc._payment_intent_key(1, 7, "usd", 10000, "pm_1", None)
    assert k1 != svc._payment_intent_key(1, 7, "usd", 10000, None, "pi_old")
    assert k1.startswith("pi-1-7-") and len(k1) <= 64 and "pm_1" not in svc._payment_intent_key(1, 7, "usd", 1, "pm_1", None)


def test_balance_change_sends_a_new_key_and_cancels_the_old_attempt_first(db):
    inv = _world(db)
    ms = _first_attempt(db)
    first_key = _key(ms)
    inv.balance_due = D("40.00")
    db.commit()
    ms.PaymentIntent.retrieve.return_value = _existing("requires_payment_method", amount=10000)
    ms.PaymentIntent.create.return_value = MagicMock(id="pi_new", client_secret="pi_new_secret")
    order = []
    ms.PaymentIntent.cancel.side_effect = lambda *a, **k: order.append("cancel")
    ms.PaymentIntent.create.side_effect = lambda **k: order.append("create") or MagicMock(id="pi_new",
                                                                                          client_secret="s")
    out = _call(db, ms)
    assert order == ["cancel", "create"], order
    assert ms.PaymentIntent.cancel.call_args.kwargs.get("stripe_account") == "acct_A"
    assert _key(ms) != first_key and ms.PaymentIntent.create.call_args.kwargs["amount"] == 4000
    assert out["payment_intent_id"] == "pi_new"
    db.refresh(inv)
    assert inv.stripe_payment_intent_id == "pi_new"


# ── each state of the existing attempt ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("status", ["requires_payment_method", "requires_confirmation", "requires_action"])
def test_an_unpaid_attempt_with_the_same_amount_is_returned(db, status):
    _world(db)
    ms = _first_attempt(db)
    ms.PaymentIntent.create.reset_mock()
    ms.PaymentIntent.retrieve.return_value = _existing(status)
    out = _call(db, ms)
    assert out["payment_intent_id"] == "pi_old" and out["client_secret"] == "pi_old_secret"
    ms.PaymentIntent.create.assert_not_called()
    ms.PaymentIntent.cancel.assert_not_called()


@pytest.mark.parametrize("changed", [{"currency": "eur"}, {"customer": "cus_other"}, {"amount": 9999}])
def test_an_unpaid_attempt_that_differs_is_cancelled_then_replaced(db, changed):
    _world(db)
    ms = _first_attempt(db)
    ms.PaymentIntent.create.reset_mock()
    ms.PaymentIntent.retrieve.return_value = _existing("requires_payment_method", **changed)
    ms.PaymentIntent.create.return_value = MagicMock(id="pi_new", client_secret="s")
    assert _call(db, ms)["payment_intent_id"] == "pi_new"
    ms.PaymentIntent.cancel.assert_called_once()


@pytest.mark.parametrize("status", ["processing", "requires_capture"])
def test_a_processing_attempt_refuses(db, status):
    _world(db)
    ms = _first_attempt(db)
    ms.PaymentIntent.create.reset_mock()
    ms.PaymentIntent.retrieve.return_value = _existing(status)
    with pytest.raises(BadRequestException, match="already processing"):
        _call(db, ms)
    ms.PaymentIntent.create.assert_not_called()
    ms.PaymentIntent.cancel.assert_not_called()


def test_a_succeeded_and_recorded_attempt_gets_a_new_attempt_for_the_balance(db):
    inv = _world(db)
    ms = _first_attempt(db)
    _payment(db, 1, 1, 1, amount=60.0, status=PaymentStatus.CLEARED, intent_id="pi_old")
    inv.balance_due = D("40.00")
    db.commit()
    ms.PaymentIntent.create.reset_mock()
    ms.PaymentIntent.retrieve.return_value = _existing("succeeded", amount=6000)
    ms.PaymentIntent.create.return_value = MagicMock(id="pi_new", client_secret="s")
    assert _call(db, ms)["payment_intent_id"] == "pi_new"
    ms.PaymentIntent.cancel.assert_not_called()
    assert ms.PaymentIntent.create.call_args.kwargs["amount"] == 4000


def test_a_succeeded_attempt_not_yet_recorded_refuses(db):
    _world(db)
    ms = _first_attempt(db)
    ms.PaymentIntent.create.reset_mock()
    ms.PaymentIntent.retrieve.return_value = _existing("succeeded")
    with pytest.raises(BadRequestException, match="Payment received"):
        _call(db, ms)
    ms.PaymentIntent.create.assert_not_called()


def test_a_payment_recorded_for_another_tenant_does_not_count(db):
    _world(db)
    _org(db, 2, "B")
    _customer(db, 2, 2)
    ms = _first_attempt(db)
    _payment(db, 2, 2, 9, amount=100.0, status=PaymentStatus.CLEARED, intent_id="pi_old")
    ms.PaymentIntent.create.reset_mock()
    ms.PaymentIntent.retrieve.return_value = _existing("succeeded")
    with pytest.raises(BadRequestException, match="Payment received"):
        _call(db, ms)


def test_a_cancelled_attempt_is_replaced(db):
    _world(db)
    ms = _first_attempt(db)
    ms.PaymentIntent.create.reset_mock()
    ms.PaymentIntent.retrieve.return_value = _existing("canceled")
    ms.PaymentIntent.create.return_value = MagicMock(id="pi_new", client_secret="s")
    assert _call(db, ms)["payment_intent_id"] == "pi_new"
    ms.PaymentIntent.cancel.assert_not_called()


def test_an_attempt_missing_in_stripe_is_replaced(db):
    _world(db)
    ms = _first_attempt(db)
    ms.PaymentIntent.create.reset_mock()
    ms.PaymentIntent.retrieve.side_effect = _missing()
    ms.PaymentIntent.create.return_value = MagicMock(id="pi_new", client_secret="s")
    assert _call(db, ms)["payment_intent_id"] == "pi_new"


def test_an_attempt_that_cannot_be_checked_refuses(db):
    _world(db)
    ms = _first_attempt(db)
    ms.PaymentIntent.create.reset_mock()
    ms.PaymentIntent.retrieve.side_effect = TimeoutError("stripe timed out")
    with pytest.raises(BadRequestException, match="couldn't verify"):
        _call(db, ms)
    ms.PaymentIntent.create.assert_not_called()


def test_an_attempt_that_cannot_be_cancelled_refuses(db):
    inv = _world(db)
    ms = _first_attempt(db)
    inv.balance_due = D("40.00")
    db.commit()
    ms.PaymentIntent.create.reset_mock()
    ms.PaymentIntent.retrieve.return_value = _existing("requires_payment_method")
    ms.PaymentIntent.cancel.side_effect = TimeoutError("stripe timed out")
    with pytest.raises(BadRequestException, match="couldn't safely replace"):
        _call(db, ms)
    ms.PaymentIntent.create.assert_not_called()
    db.refresh(inv)
    assert inv.stripe_payment_intent_id == "pi_old"


# ── amount check and repeated requests ───────────────────────────────────────────────────────────────────────────

def test_a_balance_below_one_minor_unit_refuses(db):
    inv = _world(db)
    inv.balance_due = D("0.004")
    db.commit()
    ms = _mock_stripe()
    with pytest.raises(BadRequestException, match="minimum payable amount"):
        _call(db, ms)
    ms.PaymentIntent.create.assert_not_called()


def test_the_same_request_twice_creates_one_attempt(db):
    _world(db)
    ms = _first_attempt(db)
    ms.PaymentIntent.retrieve.return_value = _existing("requires_payment_method")
    _call(db, ms)
    assert ms.PaymentIntent.create.call_count == 1


def test_two_requests_before_either_is_stored_send_the_same_key(db):
    """Two simultaneous first requests (both see no stored attempt) send the same key, so Stripe returns the same
    PaymentIntent for both. A real two-session race needs PostgreSQL (scripts/test_pg.sh)."""
    _world(db)
    ms = _mock_stripe()
    ms.PaymentIntent.create.return_value = MagicMock(id="pi_old", client_secret="s")
    svc = StripeService(db)
    with patch(f"{MODULE}._stripe_module", return_value=ms):
        svc.create_payment_intent(1, 7)
        db.query(type(svc.invoice_service.get_invoice(7, 1))).filter_by(id=7).update(
            {"stripe_payment_intent_id": None})
        db.commit()
        svc.create_payment_intent(1, 7)
    assert _key(ms, 0) == _key(ms, 1)
