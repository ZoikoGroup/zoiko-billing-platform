"""Subscription Settings that were saved but never applied, now wired:
numbering, trials, first billing date, default terms, payment-method
requirement, cancellation policy and auto-renewal."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import BillingPeriod, BillingSubscriptionStatus, PlanCategory, SubscriptionPlan
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.services.subscription_service import SubscriptionService
from tests.conftest import make_customer, make_organization

TODAY = date.today()


def _settings(db, org_id, legacy=False, **values):
    """legacy=True: saved before the rules were enforced (no review marker)."""
    config = BillingConfigurationService(db).get_configuration(org_id)
    config.subscription_extra_settings = dict(values) if legacy else {**values, "_settings_version": 2}
    db.commit()


def _plan(db, org_id, trial_days=0):
    plan = SubscriptionPlan(organization_id=org_id, plan_code=f"P{trial_days}", plan_name="Pro",
                            category=list(PlanCategory)[0], billing_period=BillingPeriod.MONTHLY,
                            unit_price=Decimal("100"), trial_days=trial_days)
    db.add(plan)
    db.commit()
    return plan


def test_number_trial_first_bill_and_terms_from_settings(db_session):
    org = make_organization(db_session, code="SUBSET")
    cust = make_customer(db_session, org.id)
    _settings(db_session, org.id, default_subscription_prefix="MEM-", subscription_number_format="{PREFIX}{NUMBER}",
              enable_trials=True, default_trial_days="14", default_terms_and_conditions="Cancel any time.")
    plan = _plan(db_session, org.id)

    sub = SubscriptionService(db_session).create_subscription(org.id, 1, cust.id, plan.id, start_date=TODAY)
    assert sub.subscription_number == "MEM-00001"
    assert sub.trial_end_date == TODAY + timedelta(days=14)
    assert sub.next_billing_at == sub.trial_end_date  # first bill when the trial ends
    assert sub.notes == "Cancel any time."


def test_plan_trial_wins_and_trials_can_be_turned_off(db_session):
    org = make_organization(db_session, code="SUBTRL")
    cust = make_customer(db_session, org.id)
    _settings(db_session, org.id, enable_trials=True, default_trial_days="14")
    svc = SubscriptionService(db_session)
    sub = svc.create_subscription(org.id, 1, cust.id, _plan(db_session, org.id, trial_days=7).id, start_date=TODAY)
    assert sub.trial_end_date == TODAY + timedelta(days=7)

    _settings(db_session, org.id, enable_trials=False, default_trial_days="14")
    sub = svc.create_subscription(org.id, 1, cust.id, _plan(db_session, org.id, trial_days=30).id, start_date=TODAY)
    assert sub.trial_end_date is None
    assert sub.next_billing_at == TODAY  # billed in advance from the start


def test_manual_numbering_and_payment_method_requirement(db_session):
    org = make_organization(db_session, code="SUBREQ")
    cust = make_customer(db_session, org.id)
    plan = _plan(db_session, org.id)
    svc = SubscriptionService(db_session)

    _settings(db_session, org.id, auto_generate_subscription_number=False)
    with pytest.raises(BadRequestException):
        svc.create_subscription(org.id, 1, cust.id, plan.id)
    assert svc.create_subscription(org.id, 1, cust.id, plan.id, subscription_number="MY-1").id

    # Saved before the rule was enforced: not applied until the page is saved again.
    _settings(db_session, org.id, legacy=True, require_payment_method=True)
    other = make_customer(db_session, org.id, code="OTHER", email="other@example.com")  # one subscription per customer and plan
    assert svc.create_subscription(org.id, 1, other.id, plan.id).id

    _settings(db_session, org.id, require_payment_method=True)
    third = make_customer(db_session, org.id, code="THIRD", email="third@example.com")
    with pytest.raises(BadRequestException, match="payment method"):
        svc.create_subscription(org.id, 1, third.id, plan.id)


def test_end_of_period_cancellation_keeps_the_paid_term(db_session):
    org = make_organization(db_session, code="SUBCAN")
    cust = make_customer(db_session, org.id)
    _settings(db_session, org.id, default_cancellation_policy="end_of_period")
    svc = SubscriptionService(db_session)
    sub = svc.create_subscription(org.id, 1, cust.id, _plan(db_session, org.id).id, start_date=TODAY)

    sub = svc.cancel_subscription(sub.id, org.id, reason="Too pricey", updated_by=1)
    assert sub.status == BillingSubscriptionStatus.ACTIVE and sub.cancel_at_period_end is True

    result = svc.generate_invoice(sub.id, org.id, None)  # the term boundary
    assert result["skipped"] is True
    db_session.refresh(sub)
    assert sub.status == BillingSubscriptionStatus.CANCELLED and sub.next_billing_at is None

    # An explicit immediate cancel overrides the policy.
    other = svc.create_subscription(org.id, 1, cust.id, _plan(db_session, org.id, trial_days=1).id, start_date=TODAY)
    assert svc.cancel_subscription(other.id, org.id, at_period_end=False).status == BillingSubscriptionStatus.CANCELLED


def test_no_auto_renewal_expires_after_the_billed_term(db_session):
    org = make_organization(db_session, code="SUBREN")
    cust = make_customer(db_session, org.id)
    _settings(db_session, org.id, enable_auto_renewal=False)
    svc = SubscriptionService(db_session)
    sub = svc.create_subscription(org.id, 1, cust.id, _plan(db_session, org.id).id, start_date=TODAY)
    sub.last_billed_at = datetime.utcnow() - timedelta(days=30)  # first term already invoiced
    db_session.commit()

    result = svc.generate_invoice(sub.id, org.id, None)
    assert result["skipped"] is True
    db_session.refresh(sub)
    assert sub.status == BillingSubscriptionStatus.EXPIRED
