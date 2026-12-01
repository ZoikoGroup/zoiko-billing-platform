"""Subscription dashboard / reports figures computed on the server over
every subscription: status counts, plan mix, churn, renewals, MRR trend at
month ends, ARPU and LTV (they came from a 100-200 row sample)."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from app.modules.billing.models import BillingPeriod, BillingSubscriptionStatus, PlanCategory, SubscriptionPlan
from app.modules.billing.services.subscription_service import SubscriptionService
from tests.conftest import make_customer, make_organization

TODAY = date.today()


def _plan(db, org_id, trial_days=0):
    plan = SubscriptionPlan(organization_id=org_id, plan_code=f"P{trial_days}", plan_name="Pro",
                            category=list(PlanCategory)[0], billing_period=BillingPeriod.MONTHLY,
                            unit_price=Decimal("100"), trial_days=trial_days)
    db.add(plan)
    db.commit()
    return plan


def test_subscription_analytics_cover_every_subscription(db_session):
    from app.modules.billing.models import Subscription

    org = make_organization(db_session, code="SUBANL")
    cust = make_customer(db_session, org.id)
    monthly = _plan(db_session, org.id)
    annual = SubscriptionPlan(organization_id=org.id, plan_code="ANN", plan_name="Annual",
                              category=list(PlanCategory)[0], billing_period=BillingPeriod.ANNUAL,
                              unit_price=Decimal("1200"))
    db_session.add(annual)
    db_session.commit()
    long_ago = TODAY - timedelta(days=200)

    def sub(n, plan, status, price, start=long_ago, cancelled=None, term_end=None):
        db_session.add(Subscription(organization_id=org.id, customer_id=cust.id, plan_id=plan.id,
                                    subscription_number=n, status=status, unit_price=Decimal(price), quantity=1,
                                    start_date=start, current_term_start=start,
                                    current_term_end=term_end or TODAY + timedelta(days=60), currency="USD",
                                    cancelled_at=cancelled))

    sub("A1", monthly, BillingSubscriptionStatus.ACTIVE, "100", term_end=TODAY + timedelta(days=10))
    sub("A2", annual, BillingSubscriptionStatus.ACTIVE, "1200")
    sub("C1", monthly, BillingSubscriptionStatus.CANCELLED, "100", cancelled=datetime.combine(TODAY, datetime.min.time()).replace(hour=12))  # today: live at last month end, churned within 30 days
    db_session.commit()

    a = SubscriptionService(db_session).get_subscription_analytics(org.id)
    assert a["status_counts"]["active"] == 2 and a["status_counts"]["total"] == 3
    assert a["churn_rate"] == round(1 / 3 * 100, 2)
    assert a["renewals_due_30d"] == 1
    # MRR now: 100 + 1200/12; a month ago C1 was still live too.
    assert a["mrr_trend"][-1]["mrr"] == 200.0
    assert a["mrr_trend"][-2]["mrr"] == 300.0
    assert a["monthly_churn_rate"] == round(1 / 3 * 100, 2)  # 1 of 3 live 30 days ago cancelled since
    assert a["arpu"] == 100.0
    assert a["estimated_ltv"] == 300.0  # ARPU 100 / monthly churn 1/3
    assert {r["plan_name"]: r["count"] for r in a["plan_distribution"]} == {"Pro": 2, "Annual": 1}


def test_ltv_is_none_when_nothing_has_churned(db_session):
    org = make_organization(db_session, code="SUBLTV0")
    cust = make_customer(db_session, org.id)
    SubscriptionService(db_session).create_subscription(org.id, 1, cust.id, _plan(db_session, org.id).id,
                                                       start_date=TODAY - timedelta(days=90))
    a = SubscriptionService(db_session).get_subscription_analytics(org.id)
    assert a["monthly_churn_rate"] == 0
    assert a["estimated_ltv"] is None  # undefined, never a division by zero or "infinite"
    assert a["arpu"] == 100.0

    empty = make_organization(db_session, code="SUBLTVE")
    b = SubscriptionService(db_session).get_subscription_analytics(empty.id)
    assert b["estimated_ltv"] is None and b["arpu"] == 0.0 and b["churn_rate"] == 0.0
