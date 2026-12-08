"""
Plane 1 Stripe hardening:

  - delayed payment methods: an unpaid checkout.session.completed parks the
    payment as PROCESSING; async_payment_succeeded clears it and
    async_payment_failed fails it;
  - Pay clicked twice reuses the open Checkout Session; an open session for a
    stale amount is expired before a new one is made;
  - Checkout saves the card and a cleared payment makes it the Customer's
    default, so renewals can be charged;
  - zero-decimal currencies are sent in whole units;
  - the renewal auto-charge charges open renewal invoices once, records
    declines, never double-charges after an unrecorded attempt and does not
    move the billing period (recurring_invoice already did).
"""
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from app.modules.commercial.enums import (
    CommercialSubscriptionStatus,
    PlatformInvoiceStatus,
    PlatformInvoiceType,
    PlatformPaymentStatus,
)
from app.modules.commercial.models import CommercialSubscription, PlatformInvoice, PlatformPayment
from app.modules.commercial.platform_payment_service import PlatformPaymentService
from app.modules.commercial.platform_stripe_service import PlatformStripeService, to_minor_units
from app.modules.commercial.tasks import renewal_reminder
from tests.test_commercial_subscription_management import _org_with_plan
from tests.test_platform_stripe_service import (
    SETTINGS_PATH,
    STRIPE_MODULE_PATH,
    _invoice_and_pending_payment,
)


def _webhook(db, event):
    with patch(SETTINGS_PATH) as s:
        s.PLATFORM_STRIPE_WEBHOOK_SECRET = "whsec_test"
        s.PLATFORM_STRIPE_SECRET_KEY = "sk_test_x"
        ms = MagicMock()
        me = MagicMock()
        me.to_dict.return_value = event
        ms.Webhook.construct_event.return_value = me
        with patch(STRIPE_MODULE_PATH, return_value=ms):
            return PlatformStripeService(db).handle_webhook_event(b"{}", "t=1,v1=sig"), ms


def _event(event_id, event_type, session_id, invoice_id, payment_status, customer=None):
    obj = {
        "id": session_id,
        "object": "checkout.session",
        "payment_intent": f"pi_{session_id}",
        "payment_status": payment_status,
        "metadata": {"platform_invoice_id": str(invoice_id)},
    }
    if customer:
        obj["customer"] = customer
    return {"id": event_id, "type": event_type, "livemode": False, "data": {"object": obj}}


# ── Delayed payment methods ─────────────────────────────────────────────────

def test_async_payment_succeeded_clears_a_processing_payment(db_session):
    org, plan, account = _org_with_plan(db_session, "PHARD1", "PHARD1PLAN")
    invoice, payment = _invoice_and_pending_payment(db_session, account, session_id="cs_async_1")

    _webhook(db_session, _event("evt_a1", "checkout.session.completed", "cs_async_1", invoice.id, "unpaid"))
    db_session.refresh(payment)
    assert payment.status == PlatformPaymentStatus.PROCESSING
    assert payment.gateway_payment_intent_id == "pi_cs_async_1"
    db_session.refresh(invoice)
    assert invoice.balance_due == Decimal("100.00")

    result, _ = _webhook(
        db_session,
        _event("evt_a2", "checkout.session.async_payment_succeeded", "cs_async_1", invoice.id, "paid"),
    )
    assert result["action"] == "payment_recorded"
    db_session.refresh(payment)
    db_session.refresh(invoice)
    assert payment.status == PlatformPaymentStatus.CLEARED
    assert invoice.balance_due == Decimal("0.00")


def test_async_payment_failed_fails_a_processing_payment(db_session):
    org, plan, account = _org_with_plan(db_session, "PHARD2", "PHARD2PLAN")
    invoice, payment = _invoice_and_pending_payment(db_session, account, session_id="cs_async_2")
    _webhook(db_session, _event("evt_b1", "checkout.session.completed", "cs_async_2", invoice.id, "unpaid"))

    result, _ = _webhook(
        db_session,
        _event("evt_b2", "checkout.session.async_payment_failed", "cs_async_2", invoice.id, "unpaid"),
    )
    assert result["action"] == "payment_failed"
    db_session.refresh(payment)
    assert payment.status == PlatformPaymentStatus.FAILED


# ── Session reuse / card saving ─────────────────────────────────────────────

def _payable_invoice(db, account, number, amount="49.00", token=None):
    invoice = PlatformInvoice(
        commercial_account_id=account.id, invoice_number=number, currency="USD",
        total_amount=Decimal(amount), balance_due=Decimal(amount),
        status=PlatformInvoiceStatus.ISSUED, public_token=token or f"tok-{number}",
    )
    db.add(invoice)
    db.commit()
    return invoice


def _open_session_payment(db, account, session_id):
    payment = PlatformPaymentService(db).record(
        account_id=account.id, actor_id=None, amount=Decimal("49.00"),
        currency="USD", payment_method="card", notes="earlier checkout",
    )
    payment.gateway_checkout_session_id = session_id
    db.commit()
    return payment


def _retrieved(session):
    obj = MagicMock()
    obj.to_dict.return_value = session
    return obj


def _checkout(db, invoice, ms):
    with patch(SETTINGS_PATH) as s, patch(STRIPE_MODULE_PATH, return_value=ms):
        s.PLATFORM_STRIPE_SECRET_KEY = "sk_test_x"
        return PlatformStripeService(db).create_checkout_session_for_invoice(invoice)


def test_second_pay_click_reuses_the_open_session(db_session):
    org, plan, account = _org_with_plan(db_session, "PHARD3", "PHARD3PLAN")
    account.stripe_customer_id = "cus_reuse"
    invoice = _payable_invoice(db_session, account, "PINV-H3")
    _open_session_payment(db_session, account, "cs_open_h3")
    ms = MagicMock()
    ms.checkout.Session.retrieve.return_value = _retrieved({
        "id": "cs_open_h3", "status": "open", "amount_total": 4900, "currency": "usd",
        "url": "https://checkout.stripe.com/c/pay/cs_open_h3",
        "metadata": {"platform_invoice_id": str(invoice.id)},
    })

    out = _checkout(db_session, invoice, ms)

    assert out["session_id"] == "cs_open_h3"
    assert out["checkout_url"].endswith("cs_open_h3")
    ms.checkout.Session.create.assert_not_called()
    assert db_session.query(PlatformPayment).filter_by(commercial_account_id=account.id).count() == 1


def test_open_session_for_a_stale_amount_is_expired_and_replaced(db_session):
    org, plan, account = _org_with_plan(db_session, "PHARD4", "PHARD4PLAN")
    account.stripe_customer_id = "cus_stale"
    invoice = _payable_invoice(db_session, account, "PINV-H4")
    _open_session_payment(db_session, account, "cs_stale_h4")
    ms = MagicMock()
    ms.checkout.Session.retrieve.return_value = _retrieved({
        "id": "cs_stale_h4", "status": "open", "amount_total": 9900, "currency": "usd",
        "url": "https://checkout.stripe.com/c/pay/cs_stale_h4",
        "metadata": {"platform_invoice_id": str(invoice.id)},
    })
    ms.checkout.Session.create.return_value = MagicMock(id="cs_new_h4", url="https://checkout.stripe.com/c/pay/cs_new_h4")

    out = _checkout(db_session, invoice, ms)

    ms.checkout.Session.expire.assert_called_once_with("cs_stale_h4")
    assert out["session_id"] == "cs_new_h4"
    kwargs = ms.checkout.Session.create.call_args.kwargs
    assert kwargs["line_items"][0]["price_data"]["unit_amount"] == 4900
    assert kwargs["payment_intent_data"]["setup_future_usage"] == "off_session"


def test_session_of_another_invoice_is_not_reused(db_session):
    org, plan, account = _org_with_plan(db_session, "PHARD5", "PHARD5PLAN")
    account.stripe_customer_id = "cus_other"
    invoice = _payable_invoice(db_session, account, "PINV-H5")
    _open_session_payment(db_session, account, "cs_other_h5")
    ms = MagicMock()
    ms.checkout.Session.retrieve.return_value = _retrieved({
        "id": "cs_other_h5", "status": "open", "amount_total": 4900, "currency": "usd",
        "url": "https://checkout.stripe.com/c/pay/cs_other_h5",
        "metadata": {"platform_invoice_id": "999999"},
    })
    ms.checkout.Session.create.return_value = MagicMock(id="cs_new_h5", url="https://checkout.stripe.com/c/pay/cs_new_h5")

    out = _checkout(db_session, invoice, ms)

    assert out["session_id"] == "cs_new_h5"
    ms.checkout.Session.expire.assert_not_called()


def test_cleared_checkout_makes_the_card_the_customer_default(db_session):
    org, plan, account = _org_with_plan(db_session, "PHARD6", "PHARD6PLAN")
    invoice, payment = _invoice_and_pending_payment(db_session, account, session_id="cs_card_6")
    event = _event("evt_c1", "checkout.session.completed", "cs_card_6", invoice.id, "paid", customer="cus_card_6")
    with patch(SETTINGS_PATH) as s:
        s.PLATFORM_STRIPE_WEBHOOK_SECRET = "whsec_test"
        s.PLATFORM_STRIPE_SECRET_KEY = "sk_test_x"
        ms = MagicMock()
        me = MagicMock()
        me.to_dict.return_value = event
        ms.Webhook.construct_event.return_value = me
        ms.PaymentIntent.retrieve.return_value = _retrieved({"id": "pi_cs_card_6", "payment_method": "pm_card_6"})
        with patch(STRIPE_MODULE_PATH, return_value=ms):
            PlatformStripeService(db_session).handle_webhook_event(b"{}", "t=1,v1=sig")

    ms.Customer.modify.assert_called_once_with(
        "cus_card_6", invoice_settings={"default_payment_method": "pm_card_6"},
    )


def test_zero_decimal_currency_is_sent_in_whole_units():
    assert to_minor_units(Decimal("1500"), "JPY") == 1500
    assert to_minor_units(Decimal("15.00"), "usd") == 1500


# ── Renewal auto-charge ─────────────────────────────────────────────────────

def _active_sub_with_renewal_invoice(db, code, amount="29.00"):
    org, plan, account = _org_with_plan(db, code, f"{code}PLAN")
    account.stripe_customer_id = f"cus_{code}"
    period_end = datetime.utcnow() + timedelta(days=30)
    sub = CommercialSubscription(
        commercial_account_id=account.id, commercial_plan_id=plan.id,
        status=CommercialSubscriptionStatus.ACTIVE,
        current_period_start=datetime.utcnow(), current_period_end=period_end,
    )
    db.add(sub)
    db.flush()
    invoice = PlatformInvoice(
        commercial_account_id=account.id, commercial_subscription_id=sub.id,
        invoice_number=f"PINV-{code}", currency="USD",
        invoice_type=PlatformInvoiceType.SUBSCRIPTION_RENEWAL,
        total_amount=Decimal(amount), balance_due=Decimal(amount),
        status=PlatformInvoiceStatus.DELIVERED, public_token=f"tok-{code}",
    )
    db.add(invoice)
    db.commit()
    return account, sub, invoice, period_end


def _summary():
    return {"charges_attempted": 0, "charges_succeeded": 0, "charges_failed": 0, "errors": []}


def test_renewal_invoice_is_charged_once_without_moving_the_period(db_session):
    account, sub, invoice, period_end = _active_sub_with_renewal_invoice(db_session, "RNW1")
    charge = MagicMock(return_value={"id": "pi_rnw1", "status": "succeeded"})
    with patch.object(renewal_reminder, "_get_stripe_customer_default_pm", return_value=("pm_1", "4242")), \
            patch.object(renewal_reminder, "_charge_stripe_off_session", charge), \
            patch.object(renewal_reminder, "_dispatch_renewal_confirmed_email"):
        summary = _summary()
        renewal_reminder._auto_charge_open_renewal_invoices(db_session, summary)
        renewal_reminder._auto_charge_open_renewal_invoices(db_session, _summary())

    assert summary["charges_succeeded"] == 1
    assert charge.call_count == 1  # second run finds nothing left to charge
    kwargs = charge.call_args.kwargs
    assert kwargs["amount_cents"] == 2900
    assert kwargs["idempotency_key"].startswith("renewal-charge-")
    db_session.refresh(invoice)
    db_session.refresh(sub)
    assert invoice.balance_due == Decimal("0.00")
    assert sub.current_period_end == period_end


def test_declined_renewal_charge_is_recorded_as_failed(db_session):
    account, sub, invoice, _ = _active_sub_with_renewal_invoice(db_session, "RNW2")
    with patch.object(renewal_reminder, "_get_stripe_customer_default_pm", return_value=("pm_2", "0002")), \
            patch.object(renewal_reminder, "_charge_stripe_off_session", side_effect=Exception("Your card was declined.")):
        summary = _summary()
        renewal_reminder._auto_charge_open_renewal_invoices(db_session, summary)

    assert summary["charges_failed"] == 1
    payment = db_session.query(PlatformPayment).filter_by(commercial_account_id=account.id).one()
    assert payment.status == PlatformPaymentStatus.FAILED
    assert "declined" in payment.failure_reason
    db_session.refresh(invoice)
    assert invoice.balance_due == Decimal("29.00")


def test_unrecorded_earlier_attempt_blocks_a_second_charge(db_session):
    account, sub, invoice, _ = _active_sub_with_renewal_invoice(db_session, "RNW3")
    PlatformPaymentService(db_session).record(
        account_id=account.id, actor_id=None, amount=Decimal("29.00"), currency="USD",
        payment_method="card", notes=renewal_reminder._auto_charge_note(invoice),
    )
    db_session.commit()
    charge = MagicMock()
    with patch.object(renewal_reminder, "_get_stripe_customer_default_pm", return_value=("pm_3", "0003")), \
            patch.object(renewal_reminder, "_charge_stripe_off_session", charge):
        summary = _summary()
        renewal_reminder._auto_charge_open_renewal_invoices(db_session, summary)

    charge.assert_not_called()
    assert any("unresolved auto-charge" in e for e in summary["errors"])


def test_default_payment_method_lookup_works_with_stripe_objects():
    import stripe

    customer = stripe.Customer.construct_from({
        "id": "cus_x",
        "invoice_settings": {"default_payment_method": {"id": "pm_x", "card": {"last4": "4242"}}},
    }, "k")
    with patch("app.config.settings") as s, patch("stripe.Customer.retrieve", return_value=customer):
        s.PLATFORM_STRIPE_SECRET_KEY = "sk_test_x"
        assert renewal_reminder._get_stripe_customer_default_pm("cus_x") == ("pm_x", "4242")
