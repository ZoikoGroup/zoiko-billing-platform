"""Every screen that shows revenue, outstanding or aging must show the same
number (services/metrics.py is the one definition).

Production bug this pins: org "NA" saw Total Revenue 5.8k on the overview but
1,630 on Revenue Trend (the trend summed PAID invoices only), and Outstanding
Aging showed 0 while two sent, not-yet-due invoices were unpaid (aging had no
Current bucket).
"""

from datetime import date, timedelta

import pytest

from app.modules.billing.models import (
    BillingCustomer,
    CustomerStatus,
    Invoice,
    InvoiceStatus,
    Payment,
    PaymentStatus,
    PaymentType,
)
from app.modules.billing.services.collection_service import CollectionService
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.dashboard_service import BillingDashboardService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.metrics import BillingMetrics
from tests.conftest import make_organization

TODAY = date.today()


def _customer(db, org_id, code, name, status=CustomerStatus.ACTIVE):
    c = BillingCustomer(
        organization_id=org_id, customer_code=code, company_name=name, display_name=name,
        currency="USD", email=f"{code.lower()}@example.com", status=status,
        is_active=status == CustomerStatus.ACTIVE,
    )
    db.add(c)
    db.flush()
    return c


def _invoice(db, org_id, cust_id, number, status, total, paid=0, issue=TODAY, due=None):
    inv = Invoice(
        organization_id=org_id, customer_id=cust_id, invoice_number=number, status=status,
        issue_date=issue, due_date=due or issue + timedelta(days=30),
        subtotal=str(total), total_amount=str(total), paid_amount=str(paid),
        balance_due=str(total - paid), currency="USD",
    )
    db.add(inv)
    db.flush()
    return inv


def _payment(db, org_id, cust_id, number, amount, pay_date=TODAY):
    p = Payment(
        organization_id=org_id, customer_id=cust_id, payment_number=number,
        payment_type=PaymentType.MANUAL, status=PaymentStatus.CLEARED,
        amount=str(amount), currency="USD", payment_date=pay_date,
    )
    db.add(p)
    db.flush()
    return p


@pytest.fixture()
def world(db_session):
    """3 issued invoices (1 paid), plus a draft and a cancelled one that must
    never count. One customer is inactive now but was billed while active."""
    db = db_session
    org = make_organization(db, code="METRICS", name="Metrics Org")
    tcs = _customer(db, org.id, "TCS", "TCS")
    old = _customer(db, org.id, "OLD", "Old Co", status=CustomerStatus.INACTIVE)

    # paid: 1,630 issued 10 days ago, paid 5 days ago
    _invoice(db, org.id, tcs.id, "INV-PAID", InvoiceStatus.PAID, 1630, paid=1630,
             issue=TODAY - timedelta(days=10))
    _payment(db, org.id, tcs.id, "PAY-1", 1630, pay_date=TODAY - timedelta(days=5))
    # sent, not yet due: 2,400 (the INV-2026-00016 case) -- Current bucket
    _invoice(db, org.id, tcs.id, "INV-SENT", InvoiceStatus.SENT, 2400,
             issue=TODAY - timedelta(days=3), due=TODAY + timedelta(days=12))
    # inactive customer's historical invoice, 45 days past due: 1,770
    _invoice(db, org.id, old.id, "INV-OLD", InvoiceStatus.SENT, 1770,
             issue=TODAY - timedelta(days=75), due=TODAY - timedelta(days=45))
    # never revenue
    _invoice(db, org.id, tcs.id, "INV-DRAFT", InvoiceStatus.DRAFT, 999)
    _invoice(db, org.id, tcs.id, "INV-VOID", InvoiceStatus.CANCELLED, 777)
    db.commit()
    return {"db": db, "org": org, "tcs": tcs, "old": old}


BILLED = 1630 + 2400 + 1770
OUTSTANDING = 2400 + 1770


def test_all_revenue_surfaces_agree(world):
    db, org = world["db"], world["org"]

    kpis = BillingDashboardService(db).get_kpis(org.id, use_cache=False)
    assert kpis["total_revenue"] == pytest.approx(BILLED)
    assert kpis["collected_revenue"] == pytest.approx(1630)
    assert kpis["outstanding_amount"] == pytest.approx(OUTSTANDING)

    # Overview Revenue Trend sums to the Total Revenue card.
    trend = BillingDashboardService(db).get_monthly_revenue(org.id)["monthly_revenue"]
    assert sum(p["revenue"] for p in trend) == pytest.approx(kpis["total_revenue"])
    assert sum(p["collected"] for p in trend) == pytest.approx(kpis["collected_revenue"])

    # Same with a period filter: card and chart use the same window.
    year_kpis = BillingDashboardService(db).get_kpis(org.id, period="year", use_cache=False)
    year_trend = BillingDashboardService(db).get_monthly_revenue(org.id, period="year")["monthly_revenue"]
    assert sum(p["revenue"] for p in year_trend) == pytest.approx(year_kpis["total_revenue"])

    # Payment Trend is collected revenue.
    payments = BillingDashboardService(db).get_payment_trend(org.id)["payment_trend"]
    assert sum(p["amount"] for p in payments) == pytest.approx(kpis["collected_revenue"])

    # Invoice dashboard (trend, cards, top customers).
    inv = InvoiceService(db)
    assert sum(p["revenue"] for p in inv.get_revenue_trend(org.id, 12)) == pytest.approx(BILLED)
    stats = inv.get_enterprise_dashboard_stats(org.id)
    assert stats["total_amount"] == pytest.approx(BILLED)
    assert stats["collected_amount"] == pytest.approx(1630)
    assert stats["outstanding_amount"] == pytest.approx(OUTSTANDING)
    top = inv.get_top_customers(org.id, limit=10)
    assert sum(r["total_amount"] for r in top) == pytest.approx(BILLED)

    # Customer reports.
    cust_kpis = CustomerService(db).get_kpi_data(org.id)
    assert cust_kpis["total_revenue"] == pytest.approx(BILLED)
    assert cust_kpis["outstanding_balance"] == pytest.approx(OUTSTANDING)
    assert sum(r["revenue"] for r in cust_kpis["revenue_by_customer"]) == pytest.approx(BILLED)
    per_customer = sum(
        CustomerService(db).get_customer_analytics(org.id, c.id)["total_revenue"]
        for c in (world["tcs"], world["old"])
    )
    assert per_customer == pytest.approx(BILLED)


def test_chatbot_total_revenue_matches_dashboard(world):
    from app.modules.chatbot.conversation.engine import ConversationEngine
    from app.modules.chatbot.models import AIConversation, ConversationStatus
    from app.modules.chatbot.context.ai_context import AIContext

    db, org = world["db"], world["org"]
    conv = AIConversation(
        conversation_uid="metrics-consistency", tenant_context_id=1, organization_id=org.id,
        user_id=1, title="t", conversation_status=ConversationStatus.OPEN,
    )
    db.add(conv)
    db.flush()
    ctx = AIContext(organization_id=org.id, user_id=1, tenant_context_id=1, role="admin",
                    permissions=[], request_id="t", tenant_name="Metrics Org")
    engine = ConversationEngine(db, model_gateway=None)
    intent = engine._classify_intent(conv, "total revenue", ctx)
    answer = engine._get_handler(intent["domain"])(conv, "total revenue", intent, ctx)
    revenue_evidence = [e for e in answer["evidence"] if e["type"] == "metric_total_revenue"]
    assert revenue_evidence, answer["answer"][:200]
    assert float(revenue_evidence[0]["value"]) == pytest.approx(BILLED)


def test_aging_buckets_sum_to_outstanding(world):
    db, org = world["db"], world["org"]
    aging = CollectionService(db).get_aging_buckets(org.id)
    outstanding = BillingDashboardService(db).get_kpis(org.id, use_cache=False)["outstanding_amount"]

    assert [b["key"] for b in aging["buckets"]] == ["current", "1_30", "31_60", "61_90", "91_plus"]
    assert sum(b["amount"] for b in aging["buckets"]) == pytest.approx(outstanding)
    assert aging["total_outstanding"] == pytest.approx(outstanding)
    # The sent, not-yet-due invoice is Current, not missing.
    assert aging["current"]["total"] == pytest.approx(2400)
    assert aging["31_60"]["total"] == pytest.approx(1770)
    assert aging["overdue_total"] == pytest.approx(1770)

    stats = CollectionService(db).get_dashboard_stats(org.id)
    assert stats["real_total_outstanding"] == pytest.approx(outstanding)
    assert stats["real_overdue_amount"] == pytest.approx(1770)


def test_inactive_customer_revenue_stays_in_history(world):
    """A customer billed while active and later deactivated keeps their
    revenue in every historical KPI and graph."""
    db, org, old = world["db"], world["org"], world["old"]
    metrics = BillingMetrics(db, org.id)

    assert metrics.billed_revenue(customer_id=old.id) == pytest.approx(1770)
    names = {r["customer_name"]: r for r in metrics.billed_by_customer()}
    assert names["Old Co"]["revenue"] == pytest.approx(1770)
    assert names["Old Co"]["customer_status"] == "inactive"

    # Deactivating the customer now must not change any total.
    before = BillingDashboardService(db).get_kpis(org.id, use_cache=False)["total_revenue"]
    old.status = CustomerStatus.INACTIVE
    old.is_active = False
    db.commit()
    after = BillingDashboardService(db).get_kpis(org.id, use_cache=False)["total_revenue"]
    assert after == pytest.approx(before) == pytest.approx(BILLED)
