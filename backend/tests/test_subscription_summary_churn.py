"""GET /subscriptions/summary feeds Products -> Reports: counts, churn,
retention and the monthly series cover the FULL dataset, and an empty period
returns None (shown as "—"), never a fake 0.0%."""

from datetime import datetime

from app.modules.billing.models import BillingSubscriptionStatus as S
from app.modules.billing.services.subscription_service import SubscriptionService
from tests.conftest import make_customer, make_organization, make_subscription, make_subscription_plan


def test_empty_period_has_no_churn_rate(db_session):
    org = make_organization(db_session, code="SUMEMPTY")
    out = SubscriptionService(db_session).get_subscription_summary(org.id)
    assert out["total"] == 0 and out["churn_rate"] is None and out["retention_rate"] is None
    assert out["monthly"] == []


def test_churn_retention_and_monthly_cover_every_subscription(db_session):
    org = make_organization(db_session, code="SUMCHURN")
    plan = make_subscription_plan(db_session, org.id)
    statuses = [S.ACTIVE] * 5 + [S.CANCELLED] * 2 + [S.EXPIRED] + [S.PAUSED] * 2          # 10 > 0, and past any page size
    for i, st in enumerate(statuses):
        cust = make_customer(db_session, org.id, code=f"C{i}", email=f"c{i}@x.com")
        sub = make_subscription(db_session, org.id, cust.id, plan.id, status=st, subscription_number=f"S-{i}")
        sub.created_at = datetime(2026, 10, 5)
        if st == S.CANCELLED:
            sub.cancelled_at = datetime(2026, 11, 20)
    db_session.commit()

    out = SubscriptionService(db_session).get_subscription_summary(org.id)
    assert (out["total"], out["active_count"], out["paused_count"], out["cancelled_count"], out["expired_count"]) == (10, 5, 2, 2, 1)
    assert out["churned_count"] == 3 and out["churn_rate"] == 30.0 and out["retention_rate"] == 70.0
    months = {m["month"]: m for m in out["monthly"]}
    assert months["2026-10"]["added"] == 10                    # all added in October
    assert months["2026-11"]["churned"] == 2                   # cancelled_at wins over the term end
