"""A platform (Zoiko-bills-the-org) checkout must not take money it can never
apply.

Regression: an organization classified qa_automation could open Stripe
Checkout and pay; activating the subscription then hit the COM-04 charging
guard, the whole confirm/webhook transaction rolled back (payment stayed
PENDING) and the success page spun on "Confirming Your Payment..." forever.
"""
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import BadRequestException
from app.database import Base
from app.modules.commercial.enums import (
    BillingClassification,
    CommercialAccountStatus,
    CommercialSubscriptionStatus,
    PlatformInvoicePaymentStatus,
    PlatformInvoiceStatus,
    PlatformPaymentStatus,
)
from app.modules.commercial.models import (
    CommercialAccount,
    CommercialPlan,
    CommercialSubscription,
    PlatformInvoice,
    PlatformPayment,
)
from app.modules.commercial.platform_stripe_service import PlatformStripeService
from app.modules.organizations.models import Organization


@pytest.fixture(autouse=True)
def _stripe_keys(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "PLATFORM_STRIPE_SECRET_KEY", "sk_test_sample_key")
    monkeypatch.setattr(settings, "PLATFORM_STRIPE_WEBHOOK_SECRET", "whsec_sample_key")


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    Base.metadata.drop_all(engine)


def _seed(db, classification=BillingClassification.COMMERCIAL_STANDALONE, with_pending_sub=False):
    org = Organization(id=7, organization_name="Org Seven", organization_code="org-seven",
                       billing_classification=classification)
    db.add(org)
    account = CommercialAccount(id=7, organization_id=org.id, status=CommercialAccountStatus.ACTIVE)
    db.add(account)
    sub = None
    if with_pending_sub:
        plan = CommercialPlan(id=7, plan_code="growth-7", plan_name="Growth", price_amount=Decimal("399.00"), currency="USD")
        db.add(plan)
        sub = CommercialSubscription(id=7, commercial_account_id=account.id, commercial_plan_id=plan.id,
                                     status=CommercialSubscriptionStatus.PENDING)
        db.add(sub)
    invoice = PlatformInvoice(
        id=70, commercial_account_id=account.id, invoice_number="PINV-0070",
        status=PlatformInvoiceStatus.ISSUED, payment_status=PlatformInvoicePaymentStatus.NONE,
        total_amount=Decimal("399.00"), balance_due=Decimal("399.00"), paid_amount=Decimal("0.00"),
        currency="USD", issue_date=date.today(), due_date=date.today(), public_token="tok_70",
    )
    db.add(invoice)
    db.commit()
    return account, invoice, sub


@patch("stripe.Customer.create")
@patch("stripe.checkout.Session.create")
def test_checkout_is_refused_before_stripe_for_an_org_that_cannot_be_charged(mock_session, mock_customer, db):
    account, invoice, _ = _seed(db, BillingClassification.COMMERCIAL_ZOIKO_ONE)
    svc = PlatformStripeService(db)

    with pytest.raises(BadRequestException) as exc:
        svc.create_checkout_session_for_invoice(invoice)

    assert "isn't available for this organization" in exc.value.message
    assert "qa_automation" not in exc.value.message  # internal detail stays in the log
    mock_session.assert_not_called()
    mock_customer.assert_not_called()
    assert db.query(PlatformPayment).count() == 0
    assert svc.account_can_pay_online(account) is False


def test_chargeable_org_can_pay_online(db):
    account, _, _ = _seed(db)
    assert PlatformStripeService(db).account_can_pay_online(account) is True


@patch("stripe.Customer.create")
@patch("stripe.checkout.Session.create")
def test_payment_is_kept_and_flagged_when_activation_is_refused_after_paying(mock_session, mock_customer, db):
    """The org was chargeable when it started checkout but not by the time the
    payment landed: the money must still be recorded against the invoice and
    a human alerted, rather than rolling everything back."""
    account, invoice, sub = _seed(db, with_pending_sub=True)
    mock_customer.return_value = MagicMock(id="cus_7")
    mock_session.return_value = MagicMock(id="cs_test_70", url="https://checkout.stripe.com/pay/cs_test_70")
    svc = PlatformStripeService(db)
    svc.create_checkout_session_for_invoice(invoice)

    org = db.get(Organization, 7)
    org.billing_classification = BillingClassification.COMMERCIAL_ZOIKO_ONE
    db.commit()

    with patch("app.modules.super_admin.attention_service.AttentionService.report_or_update") as alert:
        result = svc._handle_checkout_completed({
            "id": "cs_test_70", "payment_status": "paid", "payment_intent": "pi_70",
            "metadata": {"platform_invoice_id": str(invoice.id)},
        })
        db.commit()

    assert result["action"] == "payment_recorded"
    assert result["activation_pending_review"] is True
    alert.assert_called_once()
    assert alert.call_args.kwargs["source_key"].endswith("paid_not_activated")

    db.expire_all()
    payment = db.query(PlatformPayment).one()
    assert payment.status == PlatformPaymentStatus.CLEARED
    assert db.get(PlatformInvoice, 70).status == PlatformInvoiceStatus.PAID
    # Activation was undone, not half-applied.
    assert db.get(CommercialSubscription, 7).status == CommercialSubscriptionStatus.PENDING


@patch("stripe.Customer.create")
@patch("stripe.checkout.Session.create")
def test_chargeable_org_is_activated_on_payment(mock_session, mock_customer, db):
    account, invoice, sub = _seed(db, with_pending_sub=True)
    mock_customer.return_value = MagicMock(id="cus_7")
    mock_session.return_value = MagicMock(id="cs_test_71", url="https://checkout.stripe.com/pay/cs_test_71")
    svc = PlatformStripeService(db)
    svc.create_checkout_session_for_invoice(invoice)

    result = svc._handle_checkout_completed({
        "id": "cs_test_71", "payment_status": "paid", "payment_intent": "pi_71",
        "metadata": {"platform_invoice_id": str(invoice.id)},
    })
    db.commit()

    assert "activation_pending_review" not in result
    assert db.get(CommercialSubscription, 7).status == CommercialSubscriptionStatus.ACTIVE


@pytest.mark.parametrize("key,allowed", [("sk_test_sample_key", True), ("sk_live_sample_key", False)])
def test_qa_org_is_payable_only_in_stripe_test_mode(db, monkeypatch, key, allowed):
    from app.config import settings
    from app.modules.commercial.service import CommercialAccountService

    monkeypatch.setattr(settings, "PLATFORM_STRIPE_SECRET_KEY", key)
    account, _, _ = _seed(db, BillingClassification.QA_AUTOMATION)
    org = db.get(Organization, 7)

    assert PlatformStripeService(db).account_can_pay_online(account) is allowed
    assert CommercialAccountService(db).may_activate_charging(org) is allowed
    # The strict rule reported to dashboards / compliance evidence is unchanged.
    assert CommercialAccountService(db).can_charge(org) is False


@patch("stripe.Customer.create")
@patch("stripe.checkout.Session.create")
def test_qa_org_pays_and_activates_end_to_end_in_test_mode(mock_session, mock_customer, db):
    account, invoice, sub = _seed(db, BillingClassification.QA_AUTOMATION, with_pending_sub=True)
    mock_customer.return_value = MagicMock(id="cus_7")
    mock_session.return_value = MagicMock(id="cs_test_72", url="https://checkout.stripe.com/pay/cs_test_72")
    svc = PlatformStripeService(db)
    svc.create_checkout_session_for_invoice(invoice)

    result = svc._handle_checkout_completed({
        "id": "cs_test_72", "payment_status": "paid", "payment_intent": "pi_72",
        "metadata": {"platform_invoice_id": str(invoice.id)},
    })
    db.commit()

    assert "activation_pending_review" not in result
    assert db.get(PlatformInvoice, 70).status == PlatformInvoiceStatus.PAID
    assert db.get(CommercialSubscription, 7).status == CommercialSubscriptionStatus.ACTIVE


@patch("stripe.Customer.create")
@patch("stripe.checkout.Session.create")
def test_flagged_payment_is_activated_on_a_later_confirm_once_chargeable(mock_session, mock_customer, db):
    from app.modules.super_admin.models import AttentionItem, AttentionStatus

    account, invoice, sub = _seed(db, with_pending_sub=True)
    mock_customer.return_value = MagicMock(id="cus_7")
    mock_session.return_value = MagicMock(id="cs_test_73", url="https://checkout.stripe.com/pay/cs_test_73")
    svc = PlatformStripeService(db)
    svc.create_checkout_session_for_invoice(invoice)
    session = {"id": "cs_test_73", "payment_status": "paid", "payment_intent": "pi_73",
               "metadata": {"platform_invoice_id": str(invoice.id)}}

    org = db.get(Organization, 7)
    org.billing_classification = BillingClassification.COMMERCIAL_ZOIKO_ONE
    db.commit()
    assert svc._handle_checkout_completed(session)["activation_pending_review"] is True
    db.commit()
    assert db.get(CommercialSubscription, 7).status == CommercialSubscriptionStatus.PENDING

    # Not chargeable yet: still pending review, still flagged.
    assert svc._handle_checkout_completed(session)["activation_pending_review"] is True
    db.commit()

    org.billing_classification = BillingClassification.COMMERCIAL_STANDALONE
    db.commit()
    result = svc._handle_checkout_completed(session)
    db.commit()

    assert result.get("activation_retried") is True
    assert db.get(CommercialSubscription, 7).status == CommercialSubscriptionStatus.ACTIVE
    item = db.query(AttentionItem).filter(AttentionItem.source_key.like("platform_payment:%")).one()
    assert item.status == AttentionStatus.RESOLVED
    # A further replay is a plain no-op.
    assert svc._handle_checkout_completed(session) == {"action": "already_recorded", "payment_id": result["payment_id"]}


def test_buying_again_applies_an_already_paid_pending_upgrade_instead_of_failing(db):
    """The upgrade was paid but never applied. Clicking "Pay & activate" again
    used to try to cancel the paid change and fail with "can't be completed
    right now"; it now applies the paid change."""
    from types import SimpleNamespace
    from app.modules.commercial.enums import (
        PlatformInvoiceType, SubscriptionChangeDirection, SubscriptionChangeStatus,
    )
    from app.modules.commercial.models import SubscriptionChange
    from app.modules.commercial.org_self_service_router import _apply_if_already_paid

    account, invoice, sub = _seed(db, with_pending_sub=True)
    target = CommercialPlan(id=8, plan_code="business-8", plan_name="Business", price_amount=Decimal("399.00"), currency="USD")
    db.add(target)
    invoice.invoice_type = PlatformInvoiceType.PLAN_CHANGE
    invoice.status = PlatformInvoiceStatus.PAID
    invoice.paid_amount = Decimal("399.00")
    invoice.balance_due = Decimal("0.00")
    change = SubscriptionChange(
        commercial_subscription_id=sub.id, from_plan_id=7, to_plan_id=8,
        direction=SubscriptionChangeDirection.UPGRADE, status=SubscriptionChangeStatus.PENDING,
        correlation_id=f"inv:{invoice.id}",
    )
    db.add(change)
    db.commit()

    with patch("app.services.email_service.send_approval_email", return_value=True):
        res = _apply_if_already_paid(db, SimpleNamespace(id=1, organization_id=7), sub, change)

    assert res == {"status": "applied", "direction": "upgrade", "subscription_status": "active"}
    db.expire_all()
    assert db.get(CommercialSubscription, 7).commercial_plan_id == 8
    assert db.get(SubscriptionChange, change.id).status == SubscriptionChangeStatus.APPLIED


def test_unpaid_pending_upgrade_is_left_alone(db):
    from types import SimpleNamespace
    from app.modules.commercial.enums import SubscriptionChangeDirection, SubscriptionChangeStatus
    from app.modules.commercial.models import SubscriptionChange
    from app.modules.commercial.org_self_service_router import _apply_if_already_paid

    account, invoice, sub = _seed(db, with_pending_sub=True)
    change = SubscriptionChange(
        commercial_subscription_id=sub.id, from_plan_id=7, to_plan_id=7,
        direction=SubscriptionChangeDirection.UPGRADE, status=SubscriptionChangeStatus.PENDING,
        correlation_id=f"inv:{invoice.id}",
    )
    db.add(change)
    db.commit()
    assert _apply_if_already_paid(db, SimpleNamespace(id=1, organization_id=7), sub, change) is None
