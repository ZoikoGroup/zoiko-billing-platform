"""UK Part D, D6: an invoice that is no longer due has its Stripe payment links closed.

After a cancel, void, write-off, a payment recorded another way (manual / bank transfer / credit note / credit balance)
or a revoked link, the open Checkout Session is expired and an unpaid PaymentIntent cancelled. This runs after the main
commit: a Stripe failure never undoes the cancellation or the payment, and raises one Attention item (no duplicates).
It is never called for the Stripe payment that paid the invoice, and makes no Stripe call when nothing is stored.
All Stripe calls are mocked; nothing reaches the network."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

import pytest

from app.modules.billing.models import InvoiceStatus
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.stripe_service import LINK_CLOSE_ATTENTION_SOURCE, close_payment_links
from app.modules.super_admin.models import AttentionItem
from tests.test_stripe_plane2_gap1 import MODULE, db  # noqa: F401
from tests.test_uk_c2_single_payment_attempt import _err, _intent, _session, _stripe, _world

D = Decimal


def _attention(db):
    return db.query(AttentionItem).filter(AttentionItem.source == LINK_CLOSE_ATTENTION_SOURCE).all()


def _run(ms, fn):
    with patch(f"{MODULE}._stripe_module", return_value=ms):
        return fn()


def test_cancel_expires_the_open_checkout_session(db):
    inv = _world(db, session_id="cs_old")
    ms = _stripe(session=_session("open"))
    out = _run(ms, lambda: InvoiceService(db).cancel_invoice(7, 1, "customer asked", 1))
    assert out.status == InvoiceStatus.CANCELLED
    assert ms.order == ["session.retrieve", "session.expire"]
    assert ms.checkout.Session.expire.call_args.kwargs.get("stripe_account") == "acct_A"
    assert _attention(db) == []


def test_void_cancels_an_unpaid_payment_intent(db):
    _world(db, intent_id="pi_old")
    ms = _stripe(intent=_intent("requires_payment_method"))
    _run(ms, lambda: InvoiceService(db).void_invoice(7, 1, "duplicate", 1))
    assert ms.order == ["intent.retrieve", "intent.cancel"]


def test_a_manual_payment_or_credit_note_settlement_closes_the_link(db):
    _world(db, session_id="cs_old")
    ms = _stripe(session=_session("open"))
    out = _run(ms, lambda: InvoiceService(db).record_payment(7, 1, D("100"), 1))
    assert out.status == InvoiceStatus.PAID and "session.expire" in ms.order


def test_a_partial_manual_payment_also_closes_the_link_for_the_old_amount(db):
    _world(db, session_id="cs_old")
    ms = _stripe(session=_session("open"))
    out = _run(ms, lambda: InvoiceService(db).record_payment(7, 1, D("40"), 1))
    assert out.status == InvoiceStatus.PARTIALLY_PAID and "session.expire" in ms.order


def test_a_write_off_closes_the_link(db):
    _world(db, intent_id="pi_old")
    ms = _stripe(intent=_intent("requires_action"))
    _run(ms, lambda: InvoiceService(db).record_write_off(7, 1, D("100"), 1))
    assert "intent.cancel" in ms.order


def test_revoking_the_link_closes_the_payment_attempts(db):
    _world(db, session_id="cs_old", intent_id="pi_other")
    ms = _stripe(session=_session("open", payment_intent="pi_sess"), intent=_intent("requires_payment_method", pid="pi_other"))
    _run(ms, lambda: InvoiceService(db).revoke_public_link(7, 1, 1))
    assert ms.order == ["session.retrieve", "session.expire", "intent.retrieve", "intent.cancel"]


def test_a_stripe_failure_never_undoes_the_cancel_and_raises_one_attention_item(db):
    _world(db, session_id="cs_old")
    ms = _stripe(session=_session("open"))
    ms.checkout.Session.expire.side_effect = _err()
    out = _run(ms, lambda: InvoiceService(db).cancel_invoice(7, 1, "customer asked", 1))
    assert out.status == InvoiceStatus.CANCELLED                       # the cancellation stands
    items = _attention(db)
    assert len(items) == 1 and "INV-0007" in items[0].title
    assert "cs_old" not in items[0].title + items[0].description       # no Stripe ids in the item
    _run(ms, lambda: close_payment_links(db, 1, 7, "cancelled"))       # tried again: the same item, not a second one
    assert len(_attention(db)) == 1


def test_a_payment_already_processing_is_left_alone_and_reported(db):
    _world(db, intent_id="pi_old")
    ms = _stripe(intent=_intent("processing"))
    out = _run(ms, lambda: InvoiceService(db).cancel_invoice(7, 1, "customer asked", 1))
    assert out.status == InvoiceStatus.CANCELLED
    assert "intent.cancel" not in ms.order
    assert len(_attention(db)) == 1 and "processing" in _attention(db)[0].description


def test_nothing_stored_means_no_stripe_call_at_all(db):
    _world(db)
    ms = _stripe(session=_session("open"), intent=_intent())
    _run(ms, lambda: InvoiceService(db).cancel_invoice(7, 1, "customer asked", 1))
    assert ms.order == [] and _attention(db) == []


def test_an_expired_session_and_a_cancelled_intent_need_nothing(db):
    _world(db, session_id="cs_old", intent_id="pi_old")
    ms = _stripe(session=_session("expired"), intent=_intent("canceled"))
    assert _run(ms, lambda: close_payment_links(db, 1, 7, "cancelled"))["result"] == "nothing"
    assert "session.expire" not in ms.order and "intent.cancel" not in ms.order


def test_a_stripe_payment_does_not_close_its_own_attempt(db):
    """allocate_payment is also the Stripe webhook's path: a Stripe payment never triggers the close step."""
    from app.modules.billing.services.payment_service import PaymentService
    from tests.test_stripe_plane2_phase_gaps import _payment

    _world(db, intent_id="pi_paid")
    pay = _payment(db, 1, 1, 1, amount=100.0, currency="GBP", intent_id="pi_paid")
    ms = _stripe(intent=_intent("succeeded", pid="pi_paid"))
    with patch("app.modules.billing.services.stripe_service.close_payment_links") as close:
        _run(ms, lambda: PaymentService(db).allocate_payment(pay.id, 1, 7, D("100"), 1))
    close.assert_not_called()
    assert ms.order == []


def test_a_bank_transfer_allocation_closes_the_link(db):
    from app.modules.billing.services.payment_service import PaymentService
    from tests.test_stripe_plane2_phase_gaps import _payment

    _world(db, session_id="cs_old")
    pay = _payment(db, 1, 1, 1, amount=100.0, currency="GBP")
    ms = _stripe(session=_session("open"))
    _run(ms, lambda: PaymentService(db).allocate_payment(pay.id, 1, 7, D("100"), 1))
    assert "session.expire" in ms.order
