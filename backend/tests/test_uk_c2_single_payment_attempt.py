"""UK Part C, C2: one payable attempt per invoice.

A Checkout Session and a PaymentIntent are two ways to pay the same balance. Before either is created or reused, one
shared step looks at BOTH stored attempts on the connected account:
- the Checkout Session first (Stripe: a session's own PaymentIntent cannot be cancelled while unpaid, "you must expire
  the Checkout Session"), then the PaymentIntent, read again after the session was expired;
- an open session is expired, an unpaid PaymentIntent cancelled; when that fails, nothing is created;
- a processing attempt, or one complete but not recorded here, refuses; anything that cannot be checked refuses;
- an open attempt of the requested type with the right amount and currency is reused, only after the other is retired.
All Stripe calls are mocked; nothing reaches the network."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import Invoice, InvoiceStatus, Payment, PaymentAllocation, PaymentStatus
from app.modules.billing.services.stripe_service import StripeService
from tests.test_stripe_plane2_gap1 import MODULE, _connect, _customer, _invoice, _mock_stripe, _org, db  # noqa: F401
from tests.test_stripe_plane2_phase_gaps import _payment

D = Decimal
ACCT = "acct_A"


def _world(db, total=100.0, session_id=None, intent_id=None, currency="GBP"):
    _org(db, 1)
    _connect(db, 1, ACCT)
    _customer(db, 1, 1)
    inv = _invoice(db, 1, 1, 7, total=total, currency=currency)
    inv.stripe_checkout_session_id = session_id
    inv.stripe_payment_intent_id = intent_id
    db.commit()
    return inv


def _session(status="open", amount=10000, currency="gbp", sid="cs_old", payment_intent=None, payment_status="unpaid"):
    return MagicMock(id=sid, status=status, amount_total=amount, currency=currency, url=f"https://pay/{sid}",
                     payment_intent=payment_intent, payment_status=payment_status)


def _intent(status="requires_payment_method", amount=10000, currency="gbp", pid="pi_old", customer="cus_new"):
    return MagicMock(id=pid, status=status, amount=amount, currency=currency, customer=customer,
                     client_secret=f"{pid}_secret")


def _err(code=None):
    e = Exception("stripe said no")
    e.code = code
    return e


def _stripe(session=None, intent=None, order=None):
    """A Stripe mock whose retrieve/expire/cancel/create calls are recorded in `order`."""
    order = order if order is not None else []
    ms = _mock_stripe()

    def rec(name, value):
        def f(*a, **k):
            order.append(name)
            if isinstance(value, Exception):
                raise value
            return value(*a, **k) if callable(value) and not isinstance(value, MagicMock) else value
        return f

    if session is not None:
        ms.checkout.Session.retrieve.side_effect = rec("session.retrieve", session)
    if intent is not None:
        ms.PaymentIntent.retrieve.side_effect = rec("intent.retrieve", intent)
    ms.checkout.Session.expire.side_effect = rec("session.expire", MagicMock(status="expired"))
    ms.PaymentIntent.cancel.side_effect = rec("intent.cancel", MagicMock(status="canceled"))
    ms.checkout.Session.create.side_effect = rec("session.create", _session(sid="cs_new"))
    ms.PaymentIntent.create.side_effect = rec("intent.create", _intent(pid="pi_new"))
    ms.order = order
    return ms


def _pay_intent(db, ms):
    with patch(f"{MODULE}._stripe_module", return_value=ms):
        return StripeService(db).create_payment_intent(1, 7, None)


def _pay_checkout(db, ms):
    with patch(f"{MODULE}._stripe_module", return_value=ms):
        return StripeService(db).create_checkout_session(1, 7, "https://ok", "https://cancel")


def _created(ms):
    return [x for x in ms.order if x.endswith(".create")]


# ── creating a PaymentIntent while a Checkout Session exists ────────────────────────────────────────────────────

def test_payment_intent_expires_an_open_session_first(db):
    inv = _world(db, session_id="cs_old")
    ms = _stripe(session=_session("open"))
    out = _pay_intent(db, ms)
    assert out["payment_intent_id"] == "pi_new"
    assert ms.order.index("session.expire") < ms.order.index("intent.create"), ms.order
    assert ms.checkout.Session.expire.call_args.kwargs.get("stripe_account") == ACCT
    db.refresh(inv)
    assert inv.stripe_payment_intent_id == "pi_new"


def test_payment_intent_refuses_when_the_session_cannot_be_expired(db):
    inv = _world(db, session_id="cs_old")
    ms = _stripe(session=_session("open"))
    ms.checkout.Session.expire.side_effect = _err()
    with pytest.raises(BadRequestException, match="couldn't safely replace the existing checkout session"):
        _pay_intent(db, ms)
    assert _created(ms) == []
    db.refresh(inv)
    assert inv.stripe_payment_intent_id is None and inv.stripe_checkout_session_id == "cs_old"


def test_payment_intent_refuses_when_the_session_cannot_be_checked(db):
    _world(db, session_id="cs_old")
    ms = _stripe(session=_err("rate_limit"))
    with pytest.raises(BadRequestException, match="couldn't verify"):
        _pay_intent(db, ms)
    assert _created(ms) == []


@pytest.mark.parametrize("payment_status", ["unpaid", "paid"])
def test_payment_intent_refuses_while_a_complete_session_is_not_recorded(db, payment_status):
    _world(db, session_id="cs_old")
    ms = _stripe(session=_session("complete", payment_intent="pi_cs", payment_status=payment_status))
    with pytest.raises(BadRequestException, match="processing"):
        _pay_intent(db, ms)
    assert _created(ms) == [] and "session.expire" not in ms.order


def test_payment_intent_continues_after_a_complete_session_that_is_recorded(db):
    inv = _world(db, total=100.0, session_id="cs_old", intent_id="pi_cs")
    _payment(db, 1, 1, 1, amount=60.0, currency="GBP", status=PaymentStatus.CLEARED, intent_id="pi_cs")
    inv.balance_due = D("40.00")
    db.commit()
    ms = _stripe(session=_session("complete", payment_intent="pi_cs", payment_status="paid"),
                 intent=_intent("succeeded", amount=6000, pid="pi_cs"))
    out = _pay_intent(db, ms)
    assert out["payment_intent_id"] == "pi_new"
    assert ms.PaymentIntent.create.call_args.kwargs["amount"] == 4000
    assert "intent.cancel" not in ms.order and "session.expire" not in ms.order


@pytest.mark.parametrize("gone", ["expired", "missing"])
def test_payment_intent_continues_when_the_session_is_expired_or_missing(db, gone):
    _world(db, session_id="cs_old")
    ms = _stripe(session=_session("expired") if gone == "expired" else _err("resource_missing"))
    assert _pay_intent(db, ms)["payment_intent_id"] == "pi_new"
    assert "session.expire" not in ms.order


def test_payment_intent_reuses_a_matching_attempt_only_after_the_session_is_expired(db):
    _world(db, session_id="cs_old", intent_id="pi_old")
    ms = _stripe(session=_session("open"), intent=_intent("requires_payment_method"))
    out = _pay_intent(db, ms)
    assert out["payment_intent_id"] == "pi_old" and out.get("reused") is True
    assert "session.expire" in ms.order and _created(ms) == []
    assert ms.order.index("session.expire") < ms.order.index("intent.retrieve")


def test_a_session_owned_payment_intent_is_never_cancelled_directly(db):
    """Stripe: "You can't confirm or cancel the PaymentIntent for a Checkout Session. To cancel, expire the Checkout
    Session instead." The session goes first; its PaymentIntent is read again afterwards and left alone."""
    _world(db, session_id="cs_old", intent_id="pi_cs")
    reads = iter([_intent("requires_payment_method", pid="pi_cs"), _intent("canceled", pid="pi_cs")])
    ms = _stripe(session=_session("open", payment_intent="pi_cs"), intent=lambda *a, **k: next(reads))
    assert _pay_intent(db, ms)["payment_intent_id"] == "pi_new"
    assert "intent.cancel" not in ms.order
    assert ms.order.index("session.expire") < ms.order.index("intent.retrieve")


def test_a_session_owned_payment_intent_that_started_processing_refuses(db):
    _world(db, session_id="cs_old", intent_id="pi_cs")
    ms = _stripe(session=_session("open", payment_intent="pi_cs"), intent=_intent("processing", pid="pi_cs"))
    with pytest.raises(BadRequestException, match="processing"):
        _pay_intent(db, ms)
    assert _created(ms) == [] and "intent.cancel" not in ms.order


# ── creating a Checkout Session while a PaymentIntent exists ────────────────────────────────────────────────────

def test_checkout_cancels_an_unpaid_payment_intent_first(db):
    inv = _world(db, intent_id="pi_old")
    ms = _stripe(intent=_intent("requires_payment_method"))
    out = _pay_checkout(db, ms)
    assert out["session_id"] == "cs_new"
    assert ms.order.index("intent.cancel") < ms.order.index("session.create"), ms.order
    assert ms.PaymentIntent.cancel.call_args.kwargs.get("stripe_account") == ACCT
    db.refresh(inv)
    assert inv.stripe_checkout_session_id == "cs_new"


@pytest.mark.parametrize("status", ["requires_payment_method", "requires_confirmation", "requires_action"])
def test_checkout_refuses_when_the_payment_intent_cannot_be_cancelled(db, status):
    inv = _world(db, intent_id="pi_old")
    ms = _stripe(intent=_intent(status))
    ms.PaymentIntent.cancel.side_effect = _err()
    with pytest.raises(BadRequestException, match="couldn't safely replace the existing payment attempt"):
        _pay_checkout(db, ms)
    assert _created(ms) == []
    db.refresh(inv)
    assert inv.stripe_checkout_session_id is None


@pytest.mark.parametrize("status", ["processing", "requires_capture"])
def test_checkout_refuses_while_the_payment_intent_is_processing(db, status):
    _world(db, intent_id="pi_old")
    ms = _stripe(intent=_intent(status))
    with pytest.raises(BadRequestException, match="processing"):
        _pay_checkout(db, ms)
    assert _created(ms) == [] and "intent.cancel" not in ms.order


def test_checkout_refuses_when_the_payment_intent_succeeded_but_is_not_recorded(db):
    _world(db, intent_id="pi_old")
    ms = _stripe(intent=_intent("succeeded"))
    with pytest.raises(BadRequestException, match="Payment received"):
        _pay_checkout(db, ms)
    assert _created(ms) == []


def test_checkout_continues_after_a_recorded_payment_intent(db):
    inv = _world(db, intent_id="pi_old")
    _payment(db, 1, 1, 1, amount=60.0, currency="GBP", status=PaymentStatus.CLEARED, intent_id="pi_old")
    inv.balance_due = D("40.00")
    db.commit()
    ms = _stripe(intent=_intent("succeeded", amount=6000))
    assert _pay_checkout(db, ms)["session_id"] == "cs_new"
    assert ms.checkout.Session.create.call_args.kwargs["line_items"][0]["price_data"]["unit_amount"] == 4000
    assert "intent.cancel" not in ms.order


@pytest.mark.parametrize("gone", ["canceled", "missing"])
def test_checkout_continues_when_the_payment_intent_is_cancelled_or_missing(db, gone):
    _world(db, intent_id="pi_old")
    ms = _stripe(intent=_intent("canceled") if gone == "canceled" else _err("resource_missing"))
    assert _pay_checkout(db, ms)["session_id"] == "cs_new"
    assert "intent.cancel" not in ms.order


def test_checkout_refuses_when_the_payment_intent_cannot_be_checked(db):
    _world(db, intent_id="pi_old")
    ms = _stripe(intent=_err("api_connection_error"))
    with pytest.raises(BadRequestException, match="couldn't verify"):
        _pay_checkout(db, ms)
    assert _created(ms) == []


def test_checkout_reuses_an_open_matching_session_only_after_the_payment_intent_is_cancelled(db):
    _world(db, session_id="cs_old", intent_id="pi_old")
    ms = _stripe(session=_session("open"), intent=_intent("requires_payment_method"))
    out = _pay_checkout(db, ms)
    assert out["session_id"] == "cs_old" and out.get("reused") is True
    assert ms.order.index("intent.cancel") >= 0 and _created(ms) == [] and "session.expire" not in ms.order


def test_checkout_reuse_leaves_the_sessions_own_payment_intent_alone(db):
    _world(db, session_id="cs_old", intent_id="pi_cs")
    ms = _stripe(session=_session("open", payment_intent="pi_cs"), intent=_intent("requires_payment_method", pid="pi_cs"))
    out = _pay_checkout(db, ms)
    assert out["session_id"] == "cs_old" and out.get("reused") is True
    assert "intent.cancel" not in ms.order and "session.expire" not in ms.order


def test_checkout_with_a_stale_session_and_an_unpaid_payment_intent_retires_both(db):
    inv = _world(db, total=40.0, session_id="cs_old", intent_id="pi_old")
    ms = _stripe(session=_session("open", amount=10000), intent=_intent("requires_payment_method", amount=10000))
    assert _pay_checkout(db, ms)["session_id"] == "cs_new"
    assert {"session.expire", "intent.cancel"} <= set(ms.order)
    assert ms.order.index("session.expire") < ms.order.index("intent.cancel") < ms.order.index("session.create")
    db.refresh(inv)
    assert inv.stripe_checkout_session_id == "cs_new"


def test_a_failure_halfway_leaves_every_attempt_tracked(db):
    """Session expired, then the PaymentIntent cancel fails: nothing new is created and the stored ids are kept."""
    inv = _world(db, session_id="cs_old", intent_id="pi_old")
    ms = _stripe(session=_session("open", amount=999), intent=_intent("requires_payment_method", amount=999))
    ms.PaymentIntent.cancel.side_effect = _err()
    with pytest.raises(BadRequestException):
        _pay_checkout(db, ms)
    assert _created(ms) == []
    db.refresh(inv)
    assert (inv.stripe_checkout_session_id, inv.stripe_payment_intent_id) == ("cs_old", "pi_old")


# ── existing rules still apply ──────────────────────────────────────────────────────────────────────────────────

def test_the_invoice_row_is_locked_after_the_customer_is_ensured(db):
    _world(db, session_id="cs_old")
    ms = _stripe(session=_session("expired"))
    events = []
    from sqlalchemy.orm import Query

    real_lock = Query.with_for_update
    real_ensure = StripeService.ensure_customer

    def lock(self, *a, **k):
        if any(getattr(d.get("entity"), "__name__", "") == "Invoice" for d in self.column_descriptions):
            events.append("lock")
        return real_lock(self, *a, **k)

    def ensure(self, *a, **k):
        events.append("ensure_customer")
        return real_ensure(self, *a, **k)

    with patch.object(Query, "with_for_update", lock), patch.object(StripeService, "ensure_customer", ensure):
        _pay_intent(db, ms)
    assert events[:2] == ["ensure_customer", "lock"], events


def test_the_lock_rereads_the_balance(db):
    """A balance changed by another request before the lock is the one charged."""
    inv = _world(db)
    ms = _stripe()
    real_ensure = StripeService.ensure_customer

    def ensure(self, *a, **k):
        out = real_ensure(self, *a, **k)
        db.execute(Invoice.__table__.update().where(Invoice.id == 7).values(balance_due=D("30.00")))
        db.commit()
        return out

    with patch.object(StripeService, "ensure_customer", ensure):
        _pay_intent(db, ms)
    assert ms.PaymentIntent.create.call_args.kwargs["amount"] == 3000


def test_another_tenants_invoice_is_not_found_and_nothing_reaches_stripe(db):
    _world(db, session_id="cs_old")
    from app.core.exceptions import NotFoundException

    ms = _stripe(session=_session("open"))
    with patch(f"{MODULE}._stripe_module", return_value=ms):
        _org(db, 2, "Tenant B")
        _connect(db, 2, "acct_B")
        with pytest.raises(NotFoundException):
            StripeService(db).create_payment_intent(2, 7, None)
    assert ms.order == []


# ── a late webhook from a retired attempt ───────────────────────────────────────────────────────────────────────

def test_a_late_payment_from_a_retired_session_is_recorded_with_its_real_amount(db):
    """The customer paid on the old session just before it was expired. The payment is recorded for what was paid,
    and anything above the balance stays unapplied, as today."""
    inv = _world(db, total=100.0, session_id="cs_old")
    _payment(db, 1, 1, 1, amount=100.0, currency="GBP", status=PaymentStatus.CLEARED, intent_id="pi_new")
    inv.balance_due, inv.paid_amount, inv.status = D("0"), D("100"), InvoiceStatus.PAID
    db.commit()
    db.add(PaymentAllocation(organization_id=1, payment_id=1, invoice_id=7, amount=D("100")))
    db.commit()
    event = {"id": "evt_late", "object": "event", "type": "checkout.session.completed", "livemode": False,
             "data": {"object": {"id": "cs_old", "object": "checkout.session", "payment_status": "paid",
                                 "payment_intent": "pi_cs", "amount_total": 10000, "currency": "gbp",
                                 "metadata": {"invoice_id": "7", "organization_id": "1"}}}}
    StripeService(db)._process_verified_event(event)
    late = db.query(Payment).filter(Payment.stripe_payment_intent_id == "pi_cs").one()
    assert late.amount == D("100.00")
    assert db.query(PaymentAllocation).filter(PaymentAllocation.payment_id == late.id).count() == 0
    db.refresh(inv)
    assert inv.balance_due == D("0") and inv.status == InvoiceStatus.PAID
