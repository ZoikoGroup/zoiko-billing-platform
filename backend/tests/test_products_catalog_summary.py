"""Products dashboard counts.

- Adding 1 meter showed "2 active meters": the dashboard concatenated the
  usage-billable list with the same list fetched with is_active=false (which
  means "include inactive too"), so every active meter was counted twice.
- Pricing plans: "Active Plans 1 vs Total Plans 4" -- the cards only looked
  at is_active, never at effective dates, and gave no way to see why.
"""

from datetime import date, datetime, timedelta

from sqlalchemy import text

from app.modules.billing.models import PricingPlan, Product, ProductType
from app.modules.billing.services.pricing_service import PricingService
from app.modules.billing.services.product_service import ProductService
from app.modules.billing.utils.plan_lifecycle import plan_lifecycle
from tests.conftest import make_organization

TODAY = date.today()


def _product(db, org_id, code, **kw):
    p = Product(organization_id=org_id, name=code, code=code, default_price="10", **kw)
    db.add(p)
    db.flush()
    return p


def _plan(db, org_id, product_id, name, **kw):
    kw.setdefault("effective_from", TODAY - timedelta(days=10))
    kw.setdefault("billing_period", "monthly")
    p = PricingPlan(organization_id=org_id, product_id=product_id, name=name, unit_price="1500", **kw)
    db.add(p)
    db.flush()
    return p


def test_catalog_summary_counts_each_thing_once(db_session):
    org = make_organization(db_session, code="CAT1")
    _product(db_session, org.id, "A", product_type=ProductType.GOOD)
    _product(db_session, org.id, "B")
    _product(db_session, org.id, "OFF", is_active=False)
    _product(db_session, org.id, "GONE", deleted_at=datetime.utcnow())
    meter = _product(db_session, org.id, "API-CALLS", product_type=ProductType.USAGE, is_usage_billable=True)
    db_session.commit()

    s = ProductService(db_session).catalog_summary(org.id)
    assert s["products"] == {"active": 3, "inactive": 1, "archived": 1, "goods_active": 1, "total": 5}
    assert s["products"]["total"] == s["products"]["active"] + s["products"]["inactive"] + s["products"]["archived"]
    assert s["meters"] == {"active": 1, "inactive": 0, "total": 1}  # one meter, counted once
    assert meter.id


def test_plan_lifecycle_states_and_filter(db_session):
    org = make_organization(db_session, code="CAT2")
    prod = _product(db_session, org.id, "PLANPROD")
    _plan(db_session, org.id, prod.id, "abc", trial_days=10)  # live
    _plan(db_session, org.id, prod.id, "next", effective_from=TODAY + timedelta(days=5), billing_period="annual")
    _plan(db_session, org.id, prod.id, "old", effective_from=TODAY - timedelta(days=60),
          effective_to=TODAY - timedelta(days=1), billing_period="quarterly")
    _plan(db_session, org.id, prod.id, "off", is_active=False, billing_period="semi_annual")
    db_session.commit()

    plans = ProductService(db_session).catalog_summary(org.id)["plans"]
    assert plans == {"live": 1, "scheduled": 1, "expired": 1, "inactive": 1, "archived": 0, "total": 4}

    svc = PricingService(db_session)
    for state, name in (("live", "abc"), ("scheduled", "next"), ("expired", "old"), ("inactive", "off")):
        items = svc.list_plans(org.id, status=state, per_page=50)["items"]
        assert [p.name for p in items] == [name], state

    assert plan_lifecycle(True, None, TODAY, None) == "live"
    assert plan_lifecycle(True, None, TODAY + timedelta(days=1), None) == "scheduled"


def test_product_settings_apply_on_create(db_session):
    import pytest

    from app.core.exceptions import BadRequestException
    from app.modules.billing.models import ProductCategory
    from app.modules.billing.services.settings_service import BillingConfigurationService

    org = make_organization(db_session, code="PSET")
    cat = ProductCategory(organization_id=org.id, name="Hardware", code="HW")
    db_session.add(cat)
    db_session.flush()
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    config.product_numbering_prefix = "SKU-"
    config.product_numbering_format = "{PREFIX}{NUMBER}"
    config.default_category_id = cat.id
    config.default_tax_rate = "18"
    from app.modules.billing.models import CurrencyCode
    config.default_currency = CurrencyCode.INR
    config.usage_billing_unit = "api_call"
    config.require_sku = "no"
    db_session.commit()

    svc = ProductService(db_session)
    p = svc.create_product(org.id, 1, name="Router")
    assert p.code == "SKU-00001"
    assert p.category_id == cat.id
    assert float(p.tax_percentage) == 18.0
    assert p.currency == "INR"
    meter = svc.create_product(org.id, 1, name="API usage", is_usage_billable=True)
    assert meter.code == "SKU-00002" and meter.unit_label == "api_call"

    config.require_sku = "yes"
    db_session.commit()
    with pytest.raises(BadRequestException):
        svc.create_product(org.id, 1, name="No code")
    assert svc.create_product(org.id, 1, name="Coded", code="MY-1").code == "MY-1"


def test_billed_revenue_by_product_matches_billed_invoices(db_session):
    from app.modules.billing.models import InvoiceItem, InvoiceStatus
    from app.modules.billing.services.metrics import BillingMetrics
    from tests.conftest import make_customer, make_invoice

    org = make_organization(db_session, code="RBP")
    cust = make_customer(db_session, org.id, code="RBPC")
    a = _product(db_session, org.id, "PA")
    b = _product(db_session, org.id, "PB")
    sent = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="300", invoice_number="R-1")
    draft = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="999", invoice_number="R-2")
    for line, (inv, pid, total) in enumerate(((sent, a.id, "200"), (sent, b.id, "100"), (draft, a.id, "999")), 1):
        db_session.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=line, product_id=pid,
                                   description="x", quantity="1", unit_price=total, total=total))
    db_session.commit()

    rows = BillingMetrics(db_session, org.id).billed_by_product()
    assert [(r["product_id"], r["revenue"]) for r in rows] == [(a.id, 200.0), (b.id, 100.0)]  # draft excluded
    assert sum(r["revenue"] for r in rows) == BillingMetrics(db_session, org.id).billed_revenue()


def test_385_the_list_of_every_status_matches_the_catalog_card(db_session):
    """Item 385: with only inactive products the list was empty while the card said 25. The Product List now asks for
    not_archived; without a status the route still returns active products only, for the pickers on invoices."""
    from app.modules.billing.services.product_service import ProductService

    org = make_organization(db_session, code="CAT385")
    for i in range(3):
        _product(db_session, org.id, f"OFF{i}", is_active=False)
    _product(db_session, org.id, "ON")
    db_session.execute(text("UPDATE products SET is_active = NULL, tax_inclusive = NULL, is_subscribable = NULL WHERE code = 'OFF0'"))          # an old row without the flag
    db_session.expire_all()
    svc = ProductService(db_session)
    listed = svc.list_products(org.id, status="not_archived", active_only=True)
    counts = svc.catalog_summary(org.id)["products"]
    assert listed["total"] == len(listed["items"]) == counts["active"] + counts["inactive"] == 4
    assert svc.list_products(org.id, active_only=True)["total"] == 1
    assert svc.list_products(org.id, status="inactive")["total"] == counts["inactive"] == 3
    from app.modules.billing.schemas import ProductResponse

    assert all(ProductResponse.model_validate(i).is_active in (True, False) for i in listed["items"])        # and none breaks the answer
