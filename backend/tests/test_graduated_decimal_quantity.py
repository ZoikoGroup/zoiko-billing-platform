"""T2 (22 Dec 2026): "N included, then X per unit" is sold with graduated pricing, so a fractional quantity (2.5 hours) must be priced
exactly: no int() truncation, Decimal maths, tier boundaries that work for fractions, each line total rounded half up to the
currency's minor units, more than 4 decimals refused. Whole-number results are unchanged."""
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.exceptions import BadRequestException
from app.modules.billing.models import BillingPeriod, PlanTier, PricingModel, Product
from app.modules.billing.schemas import PriceResolveRequest, PricingPlanCreate
from app.modules.billing.services.price_resolver import PriceResolver
from app.modules.billing.services.pricing_engine import PricingEngine
from app.modules.billing.services.pricing_service import PricingService
from tests.conftest import make_organization

D = Decimal


def _world(db, code, currency, model, tiers, flat_fee=None):
    org = make_organization(db, code=code)
    prod = Product(organization_id=org.id, name="Support", code=f"{code}-P", default_price=D("1"), currency=currency)
    db.add(prod)
    db.flush()
    plan = PricingService(db).create_plan(org.id, 1, **PricingPlanCreate(
        product_id=prod.id, name="plan", billing_period=BillingPeriod.MONTHLY, pricing_model=model, unit_price=None,
        trial_days=0, effective_from=date.today(), currency=currency).model_dump())
    for frm, to, price in tiers:
        db.add(PlanTier(organization_id=org.id, pricing_plan_id=plan.id, from_quantity=frm, to_quantity=to, unit_price=D(price)))
    db.flush()
    return org, prod, plan


def _total(res, qty):
    return res.resolved_price if res.resolved_price_type != "unit" else res.resolved_price * D(qty)


def _resolve(db, org, prod, plan, qty):
    return PriceResolver(db).resolve(org.id, prod.id, pricing_plan_id=plan.id, quantity=D(str(qty)))


# ── graduated ──────────────────────────────────────────────────────────────

@pytest.fixture()
def grad(db_session):
    # 1-2 units at 10, from the 3rd unit at 6
    return (db_session, *_world(db_session, "GDQ1", "USD", PricingModel.GRADUATED, [(1, 2, "10"), (3, None, "6")]))


@pytest.mark.parametrize("qty,expected", [
    ("2.5", "23.00"),          # 2 x 10 + 0.5 x 6: a fraction across the boundary
    ("2", "20.00"),            # exactly on the boundary
    ("3", "26.00"),            # whole numbers are what they were
    ("1", "10.00"),
    ("0.5", "5.00"),           # inside the first band
    ("12", "80.00"),
    ("4.25", "33.50"),         # 20 + 2.25 x 6
])
def test_graduated_prices_fractions_exactly(grad, qty, expected):
    db, org, prod, plan = grad
    res = _resolve(db, org, prod, plan, qty)
    assert res.resolved_price == D(expected) and res.resolved_price_type == "graduated_total"


def test_zero_quantity_is_the_advisory_preview_not_a_charge(grad):
    db, org, prod, plan = grad
    res = _resolve(db, org, prod, plan, 0)
    assert res.resolved_price_type == "unit" and res.tier_info["message"].startswith("Select a quantity")


def test_quantity_inside_a_free_included_tier_costs_nothing(db_session):
    db, org, prod, plan = (db_session, *_world(db_session, "GDQ2", "USD", PricingModel.GRADUATED, [(1, 10, "0"), (11, None, "5")]))
    assert _resolve(db, org, prod, plan, "0.5").resolved_price == D("0.00")      # below the included amount
    assert _resolve(db, org, prod, plan, "2.5").resolved_price == D("0.00")
    assert _resolve(db, org, prod, plan, "10").resolved_price == D("0.00")       # exactly the included amount
    assert _resolve(db, org, prod, plan, "10.5").resolved_price == D("2.50")     # half an hour over
    assert _resolve(db, org, prod, plan, "12.5").resolved_price == D("12.50")


def test_tier_info_keeps_whole_quantities_as_integers(grad):
    db, org, prod, plan = grad
    whole = _resolve(db, org, prod, plan, "5").tier_info["applied_tiers"]
    assert [t["quantity_in_tier"] for t in whole] == [2, 3] and all(isinstance(t["quantity_in_tier"], int) for t in whole)
    frac = _resolve(db, org, prod, plan, "2.5").tier_info["applied_tiers"]
    assert [t["quantity_in_tier"] for t in frac] == [2, 0.5]


# ── volume ─────────────────────────────────────────────────────────────────

def test_volume_puts_a_fraction_in_the_band_it_belongs_to(db_session):
    db, org, prod, plan = (db_session, *_world(db_session, "GDQ3", "USD", PricingModel.VOLUME, [(1, 10, "100"), (11, None, "80")]))
    assert _resolve(db, org, prod, plan, "10").resolved_price == D("100")
    assert _resolve(db, org, prod, plan, "10.5").resolved_price == D("80")       # was truncated to 10 and priced in the wrong band
    assert _resolve(db, org, prod, plan, "2.5").resolved_price == D("100")
    assert _resolve(db, org, prod, plan, "0.5").resolved_price == D("100")       # was truncated to 0 and fell to the last band
    assert _resolve(db, org, prod, plan, "15").resolved_price == D("80")
    assert _total(_resolve(db, org, prod, plan, "15"), "15") == D("1200")        # whole numbers unchanged


# ── currencies: minor units, half up ───────────────────────────────────────

@pytest.mark.parametrize("currency,tiers,qty,expected", [
    ("JPY", [(1, None, "33.3333")], "2.5", "83"),          # 83.33325 -> 83
    ("JPY", [(1, None, "0.5")], "3", "2"),                 # 1.5 -> 2 (half up, not banker's)
    ("JPY", [(1, None, "0.5")], "2.5", "1"),               # 1.25 -> 1
    ("KWD", [(1, None, "1.2345")], "2.5", "3.086"),        # 3.08625 -> 3.086
    ("KWD", [(1, None, "0.0125")], "1.5", "0.019"),        # 0.01875 -> 0.019
    ("USD", [(1, None, "0.333")], "2.5", "0.83"),          # 0.8325 -> 0.83
    ("USD", [(1, None, "0.335")], "2.5", "0.84"),          # 0.8375 -> 0.84
])
def test_graduated_total_is_rounded_to_the_currency_minor_units_half_up(db_session, currency, tiers, qty, expected):
    db, org, prod, plan = (db_session, *_world(db_session, f"GC{currency}{qty}{expected}"[:20], currency, PricingModel.GRADUATED, tiers))
    res = _resolve(db, org, prod, plan, qty)
    assert res.currency == currency and res.resolved_price == D(expected)


def test_the_pricing_engine_returns_the_rounded_line_total_for_a_decimal_quantity(db_session):
    db, org, prod, plan = (db_session, *_world(db_session, "GDQ4", "KWD", PricingModel.GRADUATED, [(1, None, "1.2345")]))
    line = PricingEngine(db).price_line(org.id, prod.id, D("2.5"), "KWD", None, pricing_plan_id=plan.id)
    assert line.resolved_price_type == "graduated_total" and line.unit_price == D("3.086")


# ── renewal re-prices the same way ─────────────────────────────────────────

def test_a_renewal_prices_the_line_exactly_as_the_first_invoice_did(grad):
    db, org, prod, plan = grad
    eng = PricingEngine(db)
    first = eng.price_line(org.id, prod.id, 3, None, None, pricing_plan_id=plan.id, for_subscription=True)
    renewal = eng.price_line(org.id, prod.id, 3, None, None, pricing_plan_id=plan.id, for_subscription=True)
    assert first.unit_price == renewal.unit_price == D("26")           # 2 x 10 + 1 x 6, a whole-number result unchanged


# ── input limits ───────────────────────────────────────────────────────────

def test_more_than_four_decimals_is_refused_everywhere(grad):
    db, org, prod, plan = grad
    assert _resolve(db, org, prod, plan, "2.5001").resolved_price == D("23.00")      # 4 decimals are fine: 20 + 0.5001 x 6 = 23.0006 -> 23.00
    with pytest.raises(BadRequestException):
        _resolve(db, org, prod, plan, "2.50001")
    with pytest.raises(ValidationError):
        PriceResolveRequest(product_id=1, quantity=D("1.00001"))           # the API answers 422
    assert PriceResolveRequest(product_id=1, quantity=D("1.0001")).quantity == D("1.0001")
    assert PriceResolveRequest(product_id=1, quantity=D("2.5")).quantity == D("2.5")


# ── APP-OVERAGE-RATE-DROPPED closed as "not offered": no API schema or table carries these fields ──────────────────────

def test_no_schema_or_table_carries_an_overage_rate_or_included_hours():
    from app.database import Base
    from app.modules.billing import schemas

    names = ("overage_rate", "included_hours")
    for cls_name in dir(schemas):
        cls = getattr(schemas, cls_name)
        fields = getattr(cls, "model_fields", None)
        if fields is not None:
            assert not any(n in fields for n in names), f"{cls_name} carries an overage field"
    for table in Base.metadata.tables.values():
        assert not any(n in table.columns for n in names), f"{table.name} carries an overage column"
