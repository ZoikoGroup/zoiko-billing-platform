"""Pricing plans: currency saves on edit (and is blocked once billed), and
Tiered is the same as Volume so it is stored as Volume."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.exceptions import BadRequestException
from app.modules.billing.models import (
    BillingPeriod, InvoiceStatus, PlanTier, PricingModel, PricingPlan, Product,
)
from app.modules.billing.schemas import PricingPlanCreate, PricingPlanUpdate, SubscriptionPlanCreate
from app.modules.billing.services.pricing_service import PricingService
from app.modules.billing.services.price_resolver import PriceResolver
from tests.conftest import (
    make_customer, make_invoice, make_invoice_item, make_organization, make_subscription, make_subscription_plan,
)

TODAY = date.today()


def _product(db, org, currency="AED", code="P1"):
    p = Product(organization_id=org.id, name="Hosting", code=code, default_price=Decimal("100"), currency=currency)
    db.add(p)
    db.flush()
    return p


def _plan_payload(product, **kw):
    base = dict(product_id=product.id, name="abc", billing_period=BillingPeriod.MONTHLY, pricing_model=PricingModel.FLAT,
                unit_price=Decimal("1500"), trial_days=10, effective_from=TODAY)
    base.update(kw)
    return base


def test_new_plan_stores_its_own_currency_and_defaults_to_the_products(db_session):
    org = make_organization(db_session, code="PCUR1")
    prod = _product(db_session, org, "AED")
    svc = PricingService(db_session)
    inr = svc.create_plan(org.id, 1, **PricingPlanCreate(**_plan_payload(prod, currency="inr")).model_dump())
    assert inr.currency == "INR"                                         # the form's choice is kept, not the product's AED
    inherited = svc.create_plan(org.id, 1, **PricingPlanCreate(
        **_plan_payload(prod, name="b", billing_period=BillingPeriod.ANNUAL)).model_dump())
    assert inherited.currency == "AED"


def test_edit_saves_currency_and_validates_it(db_session):
    org = make_organization(db_session, code="PCUR2")
    prod = _product(db_session, org, "AED")
    svc = PricingService(db_session)
    plan = svc.create_plan(org.id, 1, **PricingPlanCreate(**_plan_payload(prod)).model_dump())
    data = PricingPlanUpdate(currency="INR").model_dump(exclude_unset=True)
    updated = svc.update_plan(plan.id, org.id, 1, **data)
    assert updated.currency == "INR"
    db_session.expire_all()
    assert svc.get_plan(plan.id, org.id).currency == "INR"               # survives a reload
    with pytest.raises(ValidationError):
        PricingPlanUpdate(currency="ZZZ")                                # unsupported code
    same = svc.update_plan(plan.id, org.id, 1, **PricingPlanUpdate(name="abc2").model_dump(exclude_unset=True))
    assert same.currency == "INR"                                        # not sending currency keeps it


def test_currency_change_is_blocked_by_active_subscription_or_issued_invoice(db_session):
    org = make_organization(db_session, code="PCUR3")
    prod = _product(db_session, org, "INR")
    svc = PricingService(db_session)
    plan = svc.create_plan(org.id, 1, **PricingPlanCreate(**_plan_payload(prod)).model_dump())
    cust = make_customer(db_session, org.id)
    splan = make_subscription_plan(db_session, org.id)
    sub = make_subscription(db_session, org.id, cust.id, splan.id, currency="INR")
    sub.pricing_plan_id = plan.id
    db_session.commit()

    with pytest.raises(BadRequestException, match="1 active subscription.*new pricing plan in AED"):
        svc.update_plan(plan.id, org.id, 1, currency="AED")
    sub.is_active = False
    db_session.commit()
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, invoice_number="PC-1")
    item = make_invoice_item(db_session, org.id, inv.id)
    item.pricing_plan_id = plan.id
    db_session.commit()
    with pytest.raises(BadRequestException, match="1 issued invoice"):
        svc.update_plan(plan.id, org.id, 1, currency="AED")
    svc.update_plan(plan.id, org.id, 1, currency="INR")                  # same currency is always fine
    assert svc.get_plan(plan.id, org.id).currency == "INR"


def test_resolver_prices_a_plan_in_the_plans_currency(db_session):
    org = make_organization(db_session, code="PCUR4")
    prod = _product(db_session, org, "AED")
    plan = PricingService(db_session).create_plan(
        org.id, 1, **PricingPlanCreate(**_plan_payload(prod, currency="INR")).model_dump())
    res = PriceResolver(db_session).resolve(org.id, prod.id, pricing_plan_id=plan.id)
    assert (res.resolved_price, res.currency) == (Decimal("1500"), "INR")


def test_tiered_is_stored_as_volume_everywhere():
    assert PricingPlanCreate(**_plan_payload(type("P", (), {"id": 1}), pricing_model="tiered")).pricing_model == PricingModel.VOLUME
    assert PricingPlanUpdate(pricing_model="TIERED").pricing_model == PricingModel.VOLUME
    sp = SubscriptionPlanCreate(plan_code="X", plan_name="X", category="subscription", billing_period="monthly", pricing_model="tiered")
    assert sp.pricing_model == PricingModel.VOLUME
    assert PricingPlanCreate(**_plan_payload(type("P", (), {"id": 1}), pricing_model="graduated")).pricing_model == PricingModel.GRADUATED


def test_volume_and_graduated_worked_examples_from_the_in_form_help(db_session):
    """Volume: 15 units at the 11-20 band's ₹80 = ₹1,200.  Graduated: 10 x ₹100 + 5 x ₹80 = ₹1,400."""
    org = make_organization(db_session, code="PCUR5")
    prod = _product(db_session, org, "INR")
    svc = PricingService(db_session)
    for model, name in ((PricingModel.VOLUME, "vol"), (PricingModel.GRADUATED, "grad")):
        plan = svc.create_plan(org.id, 1, **PricingPlanCreate(**_plan_payload(
            prod, name=name, pricing_model=model, unit_price=None,
            billing_period=BillingPeriod.MONTHLY if model == PricingModel.VOLUME else BillingPeriod.ANNUAL)).model_dump())
        db_session.add_all([PlanTier(organization_id=org.id, pricing_plan_id=plan.id, from_quantity=1, to_quantity=10, unit_price=Decimal("100")),
                            PlanTier(organization_id=org.id, pricing_plan_id=plan.id, from_quantity=11, to_quantity=None, unit_price=Decimal("80"))])
        db_session.flush()
        res = PriceResolver(db_session).resolve(org.id, prod.id, pricing_plan_id=plan.id, quantity=Decimal("15"))
        assert res.pricing_model == model.value
        # Volume resolves to the band's unit price (x quantity); graduated to a lump-sum total.
        line_total = res.resolved_price * 15 if res.resolved_price_type == "unit" else res.resolved_price
        assert line_total == (Decimal("1200") if model == PricingModel.VOLUME else Decimal("1400"))


def test_activating_a_draft_price_list_makes_the_engine_apply_it(db_session):
    from app.modules.billing.models import PriceList, PriceListItem, PriceListStatus
    from app.modules.billing.routers.price_list_router import activate_price_list
    from app.modules.billing.services.pricing_engine import PricingEngine
    from types import SimpleNamespace

    org = make_organization(db_session, code="PLACT")
    prod = _product(db_session, org, "INR")
    cust = make_customer(db_session, org.id, currency="INR")
    pl = PriceList(organization_id=org.id, name="Std", code="STD", currency="INR", is_default=True,
                   effective_from=TODAY - timedelta(days=1), status=PriceListStatus.DRAFT, is_active=True)
    db_session.add(pl)
    db_session.flush()
    db_session.add(PriceListItem(organization_id=org.id, price_list_id=pl.id, product_id=prod.id, unit_price=Decimal("80"), currency="INR"))
    db_session.commit()
    engine = PricingEngine(db_session)
    assert engine.price_line(org.id, prod.id, Decimal("1"), "INR", customer_id=cust.id).price_source == "catalog"
    activate_price_list(pl.id, db=db_session, current_user=SimpleNamespace(organization_id=org.id, id=1))
    priced = engine.price_line(org.id, prod.id, Decimal("1"), "INR", customer_id=cust.id)
    assert (priced.unit_price, priced.price_source) == (Decimal("80"), "default_price_list")
