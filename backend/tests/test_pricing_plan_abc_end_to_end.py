"""End to end: a plan "abc" (flat ₹1,500 / month, 10-day trial) on a product.

Customer subscription: trial first, then ₹1,500 + tax on the first invoice,
then the next month renews. The same plan on a one-off invoice fills in
₹1,500 once it is chosen on the line (without it the line uses the catalog
price)."""

from datetime import date, timedelta
from decimal import Decimal

from app.modules.billing.models import (
    BillingPeriod, BillingSubscriptionStatus, Invoice, InvoiceStatus, PlanCategory, PricingModel, Product,
    SubscriptionPlan,
)
from app.modules.billing.schemas import PricingPlanCreate
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.pricing_service import PricingService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.services.subscription_service import SubscriptionService
from tests.conftest import make_customer, make_invoice, make_organization

TODAY = date.today()


def _world(db):
    org = make_organization(db, code="ABC")
    org.currency, org.country = "INR", "India"
    db.commit()
    BillingConfigurationService(db).get_configuration(org.id)
    cust = make_customer(db, org.id, currency="INR")
    product = Product(organization_id=org.id, name="Hosting", code="HOST", default_price=Decimal("999"), currency="INR")
    db.add(product)
    db.flush()
    plan = PricingService(db).create_plan(org.id, 1, **PricingPlanCreate(
        product_id=product.id, name="abc", billing_period=BillingPeriod.MONTHLY, pricing_model=PricingModel.FLAT,
        unit_price=Decimal("1500"), trial_days=10, effective_from=TODAY, currency="INR").model_dump())
    splan = SubscriptionPlan(organization_id=org.id, plan_code="ABC", plan_name="abc", category=list(PlanCategory)[0],
                             billing_period=BillingPeriod.MONTHLY, unit_price=Decimal("1500"), trial_days=10)
    db.add(splan)
    db.commit()
    return org, cust, product, plan, splan


def test_trial_then_first_invoice_with_tax_then_monthly_renewal(db_session):
    db = db_session
    org, cust, product, plan, splan = _world(db)
    assert plan.currency == "INR" and plan.trial_days == 10

    svc = SubscriptionService(db)
    sub = svc.create_subscription(org.id, 1, cust.id, splan.id, start_date=TODAY, product_id=product.id,
                                  pricing_plan_id=plan.id, tax_percentage=Decimal("18"))
    # Trial: nothing is billed until it ends.
    assert sub.status == BillingSubscriptionStatus.ACTIVE
    assert sub.trial_end_date == TODAY + timedelta(days=10)
    assert sub.next_billing_at == sub.trial_end_date
    assert Decimal(str(sub.unit_price)) == Decimal("1500") and sub.price_source.value == "pricing_plan"
    assert db.query(Invoice).filter_by(organization_id=org.id).count() == 0

    # Trial ends: the first invoice is the plan price plus tax.
    first = svc.generate_invoice(sub.id, org.id, 1)
    inv = db.get(Invoice, first["invoice_id"])
    assert inv.currency == "INR"
    assert Decimal(str(inv.total_amount)) == Decimal("1770.00")             # 1,500 + 18%
    assert Decimal(str(inv.tax_amount)) == Decimal("270.00")
    line = InvoiceService(db).item_repo.list_by_invoice(org.id, inv.id)[0]
    assert line.pricing_plan_id == plan.id and Decimal(str(line.unit_price)) == Decimal("1500")

    # The next month renews: the term moved on and the next bill is a month later.
    db.refresh(sub)
    assert sub.next_billing_at is not None and sub.next_billing_at > sub.trial_end_date
    assert (sub.next_billing_at - sub.trial_end_date).days in range(28, 32)
    second = svc.generate_invoice(sub.id, org.id, 1)
    assert second["invoice_id"] != first["invoice_id"]
    assert Decimal(str(db.get(Invoice, second["invoice_id"]).total_amount)) == Decimal("1770.00")


def test_same_product_on_a_one_off_invoice_takes_the_plan_price_once_the_plan_is_chosen(db_session):
    db = db_session
    org, cust, product, plan, _ = _world(db)
    svc = InvoiceService(db)
    inv = make_invoice(db, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="0", currency="INR", invoice_number="ABC-1")

    plain = svc.add_item(inv.id, org.id, description="Hosting", product_id=product.id, quantity=Decimal("1"))
    assert (Decimal(str(plain.unit_price)), plain.price_source.value) == (Decimal("999.0000"), "catalog")

    planned = svc.add_item(inv.id, org.id, description="Hosting (abc)", product_id=product.id, quantity=Decimal("1"),
                           pricing_plan_id=plan.id)
    assert (Decimal(str(planned.unit_price)), planned.price_source.value) == (Decimal("1500.0000"), "pricing_plan")
    assert planned.pricing_plan_id == plan.id
