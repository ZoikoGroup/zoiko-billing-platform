"""Recurring billing never backdates more than one ended period on its own,
and the dry-run script lists what the next run would do without writing."""

from datetime import date, timedelta
from decimal import Decimal

from app.modules.billing.models import (
    BillingPeriod, BillingSubscriptionStatus, Invoice, PlanCategory, Subscription, SubscriptionPlan,
)
from app.modules.billing.services.subscription_service import SubscriptionService
from tests.conftest import make_customer, make_organization

TODAY = date.today()


def _setup(db):
    org = make_organization(db, code="DRYRUN")
    cust = make_customer(db, org.id)
    plan = SubscriptionPlan(organization_id=org.id, plan_code="M", plan_name="Monthly", category=list(PlanCategory)[0],
                            billing_period=BillingPeriod.MONTHLY, unit_price=Decimal("100"))
    db.add(plan)
    db.flush()

    def sub(number, next_billing, **extra):
        s = Subscription(organization_id=org.id, customer_id=cust.id, plan_id=plan.id, subscription_number=number,
                         status=BillingSubscriptionStatus.ACTIVE, unit_price=Decimal("100"), quantity=1,
                         tax_percentage=Decimal("18"), start_date=next_billing, current_term_start=next_billing,
                         current_term_end=next_billing + timedelta(days=30), next_billing_at=next_billing,
                         currency="USD", **extra)
        db.add(s)
        return s

    sub("CUR", TODAY)
    sub("ONE", TODAY - timedelta(days=40))   # one ended period behind: allowed
    old = sub("OLD", TODAY - timedelta(days=100))  # three behind: needs approval
    sub("CAN", TODAY, cancel_at_period_end=True)
    sub("NONE", TODAY)
    db.commit()
    db.query(Subscription).filter_by(subscription_number="NONE").update({"next_billing_at": None})
    db.commit()
    return org, old


def test_dry_run_lists_actions_and_writes_nothing(db_session):
    from scripts.subscription_billing_dry_run import build_rows, not_scheduled_count

    org, _ = _setup(db_session)
    invoices_before = db_session.query(Invoice).count()
    rows = {r["subscription_number"]: r for r in build_rows(db_session, org.id)}
    assert db_session.query(Invoice).count() == invoices_before

    assert set(rows) == {"CUR", "ONE", "OLD", "CAN"}  # no next billing date -> never picked up
    assert rows["CUR"]["action"] == "invoice" and rows["CUR"]["backdated_periods"] == 0
    assert rows["CUR"]["total"] == Decimal("118.00")  # 100 + 18% tax
    assert rows["ONE"]["action"] == "invoice" and rows["ONE"]["backdated_periods"] == 1
    assert rows["OLD"]["action"] == "needs_approval" and rows["OLD"]["backdated_periods"] >= 2
    assert rows["CAN"]["action"] == "cancel_at_period_end"
    assert rows["CUR"]["invoice_number"] == f"SUB-CUR-{TODAY.strftime('%Y%m%d')}"
    assert not_scheduled_count(db_session, org.id) == 1


def test_scheduler_skips_more_than_one_backdated_period_until_approved(db_session):
    org, old = _setup(db_session)
    svc = SubscriptionService(db_session)
    result = svc.generate_invoice(old.id, org.id, None, max_backdated_periods=1)  # as the scheduler calls it
    assert result["skipped"] and result["needs_approval"]
    assert db_session.query(Invoice).filter(Invoice.invoice_number.like("SUB-OLD-%")).count() == 0

    # An admin's manual generate (no limit) is the approval.
    assert svc.generate_invoice(old.id, org.id, 1).get("invoice_id")
