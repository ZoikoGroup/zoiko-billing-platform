"""Phase 8 cross-module KPI sweep: screens that disagreed with the canonical
metrics (services/metrics.py) or with each other."""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from app.modules.billing.models import (
    BillingPeriod, BillingSubscriptionStatus, InvoiceStatus, PlanCategory, Subscription, SubscriptionPlan,
    TaxRate, TaxType,
)
from app.modules.billing.services.admin_service import BillingAdminService
from app.modules.billing.services.collection_service import CollectionService
from app.modules.billing.services.dashboard_service import BillingDashboardService
from app.modules.billing.services.subscription_service import SubscriptionService
from app.modules.organizations.router import get_my_organization_dashboard_stats
from tests.conftest import make_customer, make_invoice, make_organization

TODAY = date.today()


def test_org_admin_revenue_this_month_is_this_month(db_session):
    """Org Admin "Revenue This Month" showed all-time billed revenue."""
    org = make_organization(db_session, code="OAREV")
    cust = make_customer(db_session, org.id)
    make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="100.00", invoice_number="NOW")
    old = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="900.00", invoice_number="OLD")
    old.issue_date = TODAY.replace(day=1) - timedelta(days=40)
    old.due_date = old.issue_date
    db_session.commit()

    stats = get_my_organization_dashboard_stats(current_user=SimpleNamespace(organization_id=org.id), db=db_session)
    kpis = BillingDashboardService(db_session).get_kpis(org.id, use_cache=False)
    assert float(stats.revenue_this_month) == 100.0 == kpis["monthly_revenue"]
    assert float(stats.outstanding_amount) == kpis["outstanding_amount"] == 1000.0
    assert stats.open_invoices == 2  # sent + (past-due) sent: every invoice with money owed
    assert stats.overdue_invoices == 1


def test_top_customers_by_overdue_excludes_not_yet_due(db_session):
    org = make_organization(db_session, code="TOPOD")
    late = make_customer(db_session, org.id, code="LATE")
    fine = make_customer(db_session, org.id, code="FINE", email="fine@example.com")
    past = make_invoice(db_session, org.id, late.id, status=InvoiceStatus.SENT, total_amount="500.00", invoice_number="P")
    past.due_date = TODAY - timedelta(days=10)
    future = make_invoice(db_session, org.id, fine.id, status=InvoiceStatus.SENT, total_amount="800.00", invoice_number="F")
    future.due_date = TODAY + timedelta(days=10)
    db_session.commit()

    rows = CollectionService(db_session).get_overdue_by_customer(org.id)
    assert [(r["customer_id"], r["total_overdue"]) for r in rows] == [(late.id, 500.0)]


def test_inactive_or_expired_tax_rates_do_not_degrade_health(db_session):
    from app.modules.billing.services.settings_service import BillingConfigurationService

    org = make_organization(db_session, code="HLTH")
    BillingConfigurationService(db_session).get_configuration(org.id)  # health check needs a config row
    kind = list(TaxType)[0]
    db_session.add_all([
        TaxRate(organization_id=org.id, name="GST 18", code="G18", jurisdiction="IN", rate="18", tax_type=kind,
                effective_from=TODAY - timedelta(days=30), is_active=True),
        TaxRate(organization_id=org.id, name="Old GST", code="G12", jurisdiction="IN", rate="12", tax_type=kind,
                effective_from=TODAY - timedelta(days=400), effective_to=TODAY - timedelta(days=31), is_active=False),
    ])
    db_session.commit()
    result = BillingAdminService(db_session)._run_billing_health_check_uncached(org.id)
    tax = next(c for c in result.components if c.name == "tax_configuration")
    assert tax.status == "healthy"
    assert "inactive" in tax.message  # still reported, for information


def test_subscription_mrr_excludes_one_time_plans(db_session):
    org = make_organization(db_session, code="MRR1")
    cust = make_customer(db_session, org.id)
    for code, period, price in (("M", BillingPeriod.MONTHLY, "1500"), ("ONE", BillingPeriod.ONE_TIME, "9999")):
        plan = SubscriptionPlan(organization_id=org.id, plan_code=code, plan_name=code, category=list(PlanCategory)[0],
                                billing_period=period, unit_price=Decimal(price))
        db_session.add(plan)
        db_session.flush()
        db_session.add(Subscription(organization_id=org.id, customer_id=cust.id, plan_id=plan.id,
                                    subscription_number=f"S-{code}", status=BillingSubscriptionStatus.ACTIVE,
                                    unit_price=Decimal(price), quantity=1, start_date=TODAY,
                                    current_term_start=TODAY, current_term_end=TODAY + timedelta(days=30),
                                    currency="USD"))
    db_session.commit()
    report = SubscriptionService(db_session).get_subscription_reporting(org.id)
    assert Decimal(str(report["mrr"])) == Decimal("1500")
