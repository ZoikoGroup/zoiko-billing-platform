"""Stock KPIs are not hidden by a period filter; subscription MRR is in base
currency and excludes one-time plans; the end day of a range is included."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from app.modules.billing.models import (
    BillingPeriod, BillingSubscriptionStatus, Contract, ContractStatus, PlanCategory, SubscriptionPlan,
)
from app.modules.billing.services.contract_service import ContractService
from app.modules.billing.services.subscription_service import SubscriptionService
from tests.conftest import make_customer, make_organization, make_subscription

TODAY = date.today()


def _contract(db, org, cust, number, created, value="1200", status=ContractStatus.ACTIVE):
    c = Contract(organization_id=org.id, customer_id=cust.id, contract_number=number, contract_name=number,
                 status=status, value=Decimal(value), currency="USD", billing_period="monthly",
                 start_date=TODAY - timedelta(days=200), end_date=TODAY + timedelta(days=300))
    c.created_at = created
    db.add(c)
    return c


def test_contract_active_mrr_arr_ignore_the_period_but_new_in_period_uses_it(db_session):
    org = make_organization(db_session, code="CSTK")
    cust = make_customer(db_session, org.id)
    _contract(db_session, org, cust, "OLD", datetime.utcnow() - timedelta(days=200))
    _contract(db_session, org, cust, "NEW", datetime.utcnow() - timedelta(days=2))
    db_session.commit()
    out = ContractService(db_session).get_contract_summary(
        org.id, date_from=(TODAY - timedelta(days=30)).isoformat(), date_to=TODAY.isoformat())
    assert out["active_count"] == 2                      # the old active contract still counts
    assert out["mrr"] == 2400.0 and out["arr"] == 28800.0
    assert out["new_in_period"] == 1                     # only the one created in the period


def test_subscription_mrr_is_converted_skips_one_time_and_includes_the_end_day(db_session):
    org = make_organization(db_session, code="SMRR")
    cust = make_customer(db_session, org.id)

    def plan(code, period):
        p = SubscriptionPlan(organization_id=org.id, plan_code=code, plan_name=code, category=list(PlanCategory)[0],
                             billing_period=period, unit_price=Decimal("100"))
        db_session.add(p)
        db_session.flush()
        return p

    monthly, one_time = plan("M", BillingPeriod.MONTHLY), plan("O", BillingPeriod.ONE_TIME)
    a = make_subscription(db_session, org.id, cust.id, monthly.id, unit_price="100", subscription_number="S1")
    b = make_subscription(db_session, org.id, cust.id, one_time.id, unit_price="500", subscription_number="S2")
    a.created_at = b.created_at = datetime.combine(TODAY, datetime.min.time()).replace(hour=15)   # 3pm on the end day
    db_session.commit()
    out = SubscriptionService(db_session).get_subscription_summary(org.id, date_to=TODAY.isoformat())
    assert out["total"] == 2                              # a 3pm row on the end day is included
    assert out["mrr"] == 100.0                            # the one-time 500 is not recurring revenue
