"""Billing Configuration -> Payments "Grace Period (Days)" and Dunning
"Dunning Level Count" / "Auto-suspend on overdue" now take effect."""

from datetime import date, timedelta
from decimal import Decimal

from app.modules.billing.models import (
    BillingSubscriptionStatus, DunningActionType, DunningLevel, InvoiceStatus, Subscription,
)
from app.modules.billing.services.dunning_service import DunningService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.tasks.overdue_invoices import _find_all_invoices_due_for_overdue
from tests.conftest import (
    make_customer, make_invoice, make_organization, make_subscription, make_subscription_plan,
)

TODAY = date.today()


def _config(db, org_id, **values):
    config = BillingConfigurationService(db).get_configuration(org_id)
    for k, v in values.items():
        setattr(config, k, v)
    db.commit()


def test_grace_period_delays_overdue(db_session):
    org = make_organization(db_session, code="GRACE")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, grace_period_days=5)
    inside = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, invoice_number="G-IN")
    inside.due_date = TODAY - timedelta(days=3)
    past = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, invoice_number="G-OUT")
    past.due_date = TODAY - timedelta(days=6)
    db_session.commit()

    due = _find_all_invoices_due_for_overdue(db_session).get(org.id, [])
    assert [i.invoice_number for i in due] == ["G-OUT"]
    result = InvoiceService(db_session).process_overdue_invoices(org.id, None)
    assert result["found"] == 1
    db_session.refresh(inside)
    assert inside.status == InvoiceStatus.SENT


def test_dunning_level_count_and_auto_suspend(db_session):
    org = make_organization(db_session, code="DUNSUS")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, dunning_level_count=2, auto_suspend_enabled=True, dunning_wait_days=1,
            late_payment_fee_flat=Decimal("0"), late_payment_fee_percentage=Decimal("0"))
    action = next(a for a in DunningActionType if "email" not in a.value.lower())
    for n, low, high in ((1, 1, 9), (2, 10, 29), (3, 30, None)):
        db_session.add(DunningLevel(organization_id=org.id, level_number=n, name=f"L{n}", min_days_overdue=low,
                                    max_days_overdue=high, action_type=action))
    plan = make_subscription_plan(db_session, org.id)
    sub = make_subscription(db_session, org.id, cust.id, plan.id)
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.OVERDUE, total_amount="500.00",
                       invoice_number="DS-1")
    inv.due_date = TODAY - timedelta(days=20)  # level 2: the last level within the count
    db_session.commit()

    results = DunningService(db_session).process_dunning(org.id)
    row = next(r for r in results if r["invoice_number"] == "DS-1")
    assert row["current_level"] == 2
    assert row["final_notice"] is True  # level 2 is final: level 3 is beyond the count
    assert row["subscriptions_suspended"] == 1
    assert db_session.get(Subscription, sub.id).status == BillingSubscriptionStatus.PAST_DUE
