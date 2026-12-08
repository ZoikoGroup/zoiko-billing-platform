"""
Plane 1 checkout, end to end without relying on the webhook:

  - the success page's /confirm verifies the session with Stripe and applies
    the payment (invoice paid, PENDING subscription activated);
  - /confirm is idempotent with the webhook and refuses a session that is
    unpaid or belongs to another invoice;
  - a stale stored Stripe Customer id is replaced instead of failing checkout;
  - success_url carries {CHECKOUT_SESSION_ID};
  - "Pay now" finalizes a DRAFT first-period invoice and reuses a DELIVERED one.
"""
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app.core.exceptions import BadRequestException
from app.modules.commercial.enums import (
    CommercialSubscriptionStatus,
    PlatformInvoiceStatus,
    PlatformPaymentStatus,
)
from app.modules.commercial.models import CommercialSubscription, PlatformInvoice
from app.modules.commercial.platform_stripe_service import PlatformStripeService
from tests.test_commercial_subscription_management import _org_with_plan
from tests.test_platform_stripe_service import (
    SETTINGS_PATH,
    STRIPE_MODULE_PATH,
    _checkout_completed_event,
    _invoice_and_pending_payment,
)


def _session(session_id, invoice_id, payment_status="paid", livemode=False):
    return {
        "id": session_id,
        "object": "checkout.session",
        "payment_intent": f"pi_{session_id}",
        "payment_status": payment_status,
        "livemode": livemode,
        "metadata": {"platform_invoice_id": str(invoice_id)},
    }


def _stripe_returning(session):
    ms = MagicMock()
    obj = MagicMock()
    obj.to_dict.return_value = session
    ms.checkout.Session.retrieve.return_value = obj
    return ms


def _confirm(db, invoice, session_id, session):
    with patch(SETTINGS_PATH) as s, patch(STRIPE_MODULE_PATH, return_value=_stripe_returning(session)):
        s.PLATFORM_STRIPE_SECRET_KEY = "sk_test_x"
        return PlatformStripeService(db).confirm_checkout_session(invoice, session_id)


def _pending_subscription(db, account, plan):
    sub = CommercialSubscription(
        commercial_account_id=account.id, commercial_plan_id=plan.id,
        status=CommercialSubscriptionStatus.PENDING,
    )
    db.add(sub)
    db.commit()
    return sub


def test_confirm_applies_payment_and_activates_without_webhook(db_session):
    org, plan, account = _org_with_plan(db_session, "PCONF1", "PCONF1PLAN")
    for s in db_session.query(CommercialSubscription).filter_by(commercial_account_id=account.id):
        db_session.delete(s)
    db_session.commit()
    sub = _pending_subscription(db_session, account, plan)
    invoice, payment = _invoice_and_pending_payment(db_session, account, session_id="cs_test_conf1")
    invoice.commercial_subscription_id = sub.id
    db_session.commit()

    result = _confirm(db_session, invoice, "cs_test_conf1", _session("cs_test_conf1", invoice.id))

    assert result["status"] == "paid"
    db_session.refresh(payment)
    db_session.refresh(invoice)
    db_session.refresh(sub)
    assert payment.status == PlatformPaymentStatus.CLEARED
    assert invoice.balance_due == 0
    assert sub.status == CommercialSubscriptionStatus.ACTIVE and sub.current_period_start is not None


def test_confirm_then_webhook_applies_money_once(db_session):
    org, plan, account = _org_with_plan(db_session, "PCONF2", "PCONF2PLAN")
    invoice, payment = _invoice_and_pending_payment(db_session, account, session_id="cs_test_conf2")

    _confirm(db_session, invoice, "cs_test_conf2", _session("cs_test_conf2", invoice.id))
    again = _confirm(db_session, invoice, "cs_test_conf2", _session("cs_test_conf2", invoice.id))
    assert again["action"] == "already_recorded"

    event = _checkout_completed_event("evt_conf2", "cs_test_conf2", invoice.id)
    with patch(SETTINGS_PATH) as s:
        s.PLATFORM_STRIPE_WEBHOOK_SECRET = "whsec_test"
        s.PLATFORM_STRIPE_SECRET_KEY = "sk_test_x"
        ms = MagicMock()
        me = MagicMock()
        me.to_dict.return_value = event
        ms.Webhook.construct_event.return_value = me
        with patch(STRIPE_MODULE_PATH, return_value=ms):
            out = PlatformStripeService(db_session).handle_webhook_event(b"{}", "t=1,v1=sig")
    assert out["action"] == "already_recorded"

    db_session.refresh(invoice)
    assert invoice.paid_amount == Decimal("100.00")


def test_confirm_does_nothing_for_an_unpaid_session(db_session):
    org, plan, account = _org_with_plan(db_session, "PCONF3", "PCONF3PLAN")
    invoice, payment = _invoice_and_pending_payment(db_session, account, session_id="cs_test_conf3")
    result = _confirm(db_session, invoice, "cs_test_conf3", _session("cs_test_conf3", invoice.id, payment_status="unpaid"))
    assert result["status"] == "pending"
    db_session.refresh(payment)
    assert payment.status != PlatformPaymentStatus.CLEARED


def test_confirm_refuses_a_session_for_another_invoice(db_session):
    org, plan, account = _org_with_plan(db_session, "PCONF4", "PCONF4PLAN")
    invoice, payment = _invoice_and_pending_payment(db_session, account, session_id="cs_test_conf4")
    with pytest.raises(BadRequestException, match="does not belong"):
        _confirm(db_session, invoice, "cs_test_conf4", _session("cs_test_conf4", invoice.id + 999))
    with pytest.raises(BadRequestException, match="Invalid checkout session"):
        _confirm(db_session, invoice, "not-a-session", _session("x", invoice.id))
    db_session.refresh(payment)
    assert payment.status != PlatformPaymentStatus.CLEARED


def test_checkout_recreates_a_missing_stripe_customer_and_sets_session_id_return(db_session):
    import stripe as real_stripe

    org, plan, account = _org_with_plan(db_session, "PCONF5", "PCONF5PLAN")
    account.stripe_customer_id = "cus_from_test_mode"
    invoice = PlatformInvoice(
        commercial_account_id=account.id, invoice_number="PINV-C5", currency="USD",
        total_amount=Decimal("49.00"), balance_due=Decimal("49.00"),
        status=PlatformInvoiceStatus.ISSUED, public_token="tok-c5",
    )
    db_session.add(invoice)
    db_session.commit()

    missing = real_stripe.InvalidRequestError("No such customer: 'cus_from_test_mode'", "customer", code="resource_missing")
    ms = MagicMock()
    ok = MagicMock(id="cs_test_c5", url="https://checkout.stripe.com/c/pay/cs_test_c5")
    ms.checkout.Session.create.side_effect = [missing, ok]
    ms.Customer.create.return_value = MagicMock(id="cus_new_live")
    # The return URL comes from app.core.cors.checkout_return_base.
    with patch(SETTINGS_PATH) as s, patch("app.core.cors.settings") as cs,             patch(STRIPE_MODULE_PATH, return_value=ms):
        s.PLATFORM_STRIPE_SECRET_KEY = "sk_test_x"
        cs.FRONTEND_URL = "https://app.example.test"
        out = PlatformStripeService(db_session).create_checkout_session_for_invoice(invoice)

    assert out["checkout_url"].endswith("cs_test_c5")
    db_session.refresh(account)
    assert account.stripe_customer_id == "cus_new_live"
    kwargs = ms.checkout.Session.create.call_args_list[-1].kwargs
    assert kwargs["customer"] == "cus_new_live"
    assert kwargs["success_url"] == "https://app.example.test/platform-invoice/tok-c5/success?session_id={CHECKOUT_SESSION_ID}"


def test_checkout_does_not_swallow_other_stripe_errors(db_session):
    import stripe as real_stripe

    org, plan, account = _org_with_plan(db_session, "PCONF6", "PCONF6PLAN")
    account.stripe_customer_id = "cus_ok"
    invoice = PlatformInvoice(
        commercial_account_id=account.id, invoice_number="PINV-C6", currency="USD",
        total_amount=Decimal("49.00"), balance_due=Decimal("49.00"),
        status=PlatformInvoiceStatus.ISSUED, public_token="tok-c6",
    )
    db_session.add(invoice)
    db_session.commit()
    ms = MagicMock()
    ms.checkout.Session.create.side_effect = real_stripe.InvalidRequestError("Invalid currency", "currency")
    with patch(SETTINGS_PATH) as s, patch(STRIPE_MODULE_PATH, return_value=ms):
        s.PLATFORM_STRIPE_SECRET_KEY = "sk_test_x"
        s.FRONTEND_URL = "https://app.example.test"
        with pytest.raises(real_stripe.InvalidRequestError):
            PlatformStripeService(db_session).create_checkout_session_for_invoice(invoice)
    assert ms.Customer.create.call_count == 0
