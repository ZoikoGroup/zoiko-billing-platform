"""Worked example of the pricing engine (services/pricing_engine.py; see
docs/PRICING_ENGINE.md): every precedence level, currency pricing, rules,
discount stacking vs best-wins, usage limits logged on issue only, quote ->
invoice carry-over, and issued invoices never re-priced."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import (
    BillingPeriod, CurrencyPricing, Discount, DiscountStatus, DiscountType, DiscountUsage, InvoiceStatus,
    PlanTier, PriceList, PriceListItem, PriceListStatus, PricingModel, PricingPlan, PricingRule,
    PricingRuleStatus, PricingRuleType, Product, QuoteStatus,
)
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.pricing_engine import PricingEngine
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_invoice, make_organization, make_quotation

TODAY = date.today()
LONG_AGO = TODAY - timedelta(days=30)


@pytest.fixture
def world(db_session):
    db = db_session
    org = make_organization(db, code="PRICE")
    acme = make_customer(db, org.id, code="ACME")            # has its own price list
    beta = make_customer(db, org.id, code="BETA", email="beta@example.com")  # no list -> org default
    product = Product(organization_id=org.id, name="Widget", code="W", default_price=Decimal("100"), currency="USD")
    db.add(product)
    db.flush()
    default_list = PriceList(organization_id=org.id, name="Standard", code="STD", status=PriceListStatus.ACTIVE,
                             currency="USD", is_default=True, effective_from=LONG_AGO)
    acme_list = PriceList(organization_id=org.id, name="Acme", code="ACME", status=PriceListStatus.ACTIVE,
                          currency="USD", effective_from=LONG_AGO)
    db.add_all([default_list, acme_list])
    db.flush()
    db.add_all([
        PriceListItem(organization_id=org.id, price_list_id=default_list.id, product_id=product.id,
                      unit_price=Decimal("90"), currency="USD"),
        PriceListItem(organization_id=org.id, price_list_id=acme_list.id, product_id=product.id,
                      unit_price=Decimal("80"), currency="USD"),
    ])
    acme.price_list_id = acme_list.id
    plan = PricingPlan(organization_id=org.id, product_id=product.id, name="Flat 70",
                       billing_period=BillingPeriod.MONTHLY, pricing_model=PricingModel.FLAT,
                       unit_price=Decimal("70"), effective_from=LONG_AGO)
    db.add(plan)
    db.commit()
    return {"db": db, "org": org, "acme": acme, "beta": beta, "product": product, "plan": plan,
            "default_list": default_list, "acme_list": acme_list, "engine": PricingEngine(db)}


def _price(w, customer=None, qty=1, currency="USD", **kw):
    return w["engine"].price_line(w["org"].id, w["product"].id, qty, currency,
                                  customer.id if customer else None, **kw)


def _source(priced):
    return priced.unit_price, priced.price_source


def test_precedence_plan_customer_list_default_list_catalog(world):
    w = world
    assert _source(_price(w, w["acme"], pricing_plan_id=w["plan"].id)) == (Decimal("70"), "pricing_plan")
    assert _source(_price(w, w["acme"])) == (Decimal("80"), "customer_price_list")
    assert _source(_price(w, w["beta"])) == (Decimal("90"), "default_price_list")
    w["default_list"].status = PriceListStatus.ARCHIVED  # no live default list
    w["db"].commit()
    priced = _price(w, w["beta"])
    assert _source(priced) == (Decimal("100"), "catalog")
    assert priced.details["catalog_price"] == 100.0


def test_currency_pricing_replaces_fx_for_the_catalog_price(world):
    w = world
    w["default_list"].status = PriceListStatus.ARCHIVED
    w["db"].add(CurrencyPricing(organization_id=w["org"].id, product_id=w["product"].id, currency="EUR",
                                price=Decimal("85")))
    w["db"].commit()
    priced = _price(w, w["beta"], currency="EUR")
    assert priced.unit_price == Decimal("85") and priced.currency == "EUR"
    assert "currency_pricing_id" in priced.details and "fx" not in priced.details


def _auto_discount(org_id, code, pct, **extra):
    data = dict(organization_id=org_id, name=code.title(), code=code, discount_type=DiscountType.AUTOMATIC,
                discount_value=Decimal(pct), value_type="percentage",
                valid_from=datetime.utcnow() - timedelta(days=1), status=DiscountStatus.ACTIVE,
                auto_apply=True, stackable=True)
    data.update(extra)
    return Discount(**data)


def test_rules_then_discounts_best_wins_or_stack(world):
    w = world
    db, org = w["db"], w["org"]
    db.add(PricingRule(organization_id=org.id, name="Bulk 10%", code="BULK",
                       rule_type=PricingRuleType.PERCENTAGE_DISCOUNT, value=Decimal("10"), value_type="percentage",
                       min_quantity=10, effective_from=LONG_AGO, status=PricingRuleStatus.ACTIVE))
    db.add_all([
        _auto_discount(org.id, "FIVE", "5"),
        _auto_discount(org.id, "EIGHT", "8"),
        _auto_discount(org.id, "HALF", "50", auto_apply=False),         # coupon: only with its code
        _auto_discount(org.id, "NOPE", "90", requires_approval=True),   # never approved: ignored
    ])
    db.commit()

    # qty 9: no rule; default list 90, best discount 8% -> 82.80
    assert _price(w, w["beta"], qty=9).unit_price == Decimal("82.8000")
    # qty 10: rule 90 -> 81, then best discount 8% -> 74.52
    priced = _price(w, w["beta"], qty=10)
    assert priced.unit_price == Decimal("74.5200")
    assert [r["code"] for r in priced.details["rules"]] == ["BULK"]
    assert [d["code"] for d in priced.details["discounts"]] == ["EIGHT"]
    # With its code the coupon is a candidate and, best-wins, the largest.
    coupon = _price(w, w["beta"], qty=10, discount_codes=["half"])
    assert [d["code"] for d in coupon.details["discounts"]] == ["HALF"]
    assert coupon.unit_price == Decimal("40.5000")

    # Pricing Setting "stack": 81 x 0.95 x 0.92 = 70.794
    config = BillingConfigurationService(db).get_configuration(org.id)
    config.pricing_extra_settings = {"discount_stacking": "stack"}
    db.commit()
    stacked = _price(w, w["beta"], qty=10)
    assert stacked.unit_price == Decimal("70.7940")
    assert sorted(d["code"] for d in stacked.details["discounts"]) == ["EIGHT", "FIVE"]


def test_invoice_lines_priced_usage_logged_on_issue_and_never_repriced(world):
    w = world
    db, org = w["db"], w["org"]
    db.add(_auto_discount(org.id, "ONCE", "10", usage_limit=1))
    config = BillingConfigurationService(db).get_configuration(org.id)
    config.auto_send_invoices = False
    db.commit()
    svc = InvoiceService(db)
    inv = make_invoice(db, org.id, w["beta"].id, status=InvoiceStatus.DRAFT, total_amount="0", invoice_number="PE-1")
    item = svc.add_item(inv.id, org.id, description="Widget", product_id=w["product"].id, quantity=Decimal("2"))
    assert Decimal(str(item.unit_price)) == Decimal("81.0000")  # list 90 - 10%
    assert item.price_source.value == "default_price_list"
    assert item.pricing_details["discounts"][0]["code"] == "ONCE"
    assert db.query(DiscountUsage).count() == 0  # drafts never use a discount

    svc.finalize_invoice(inv.id, org.id, None)
    usage = db.query(DiscountUsage).filter_by(invoice_id=inv.id).one()
    assert Decimal(str(usage.discount_amount)) == Decimal("18.00")  # 9 x 2
    once = db.query(Discount).filter_by(code="ONCE").one()
    assert once.usage_count == 1 and once.status == DiscountStatus.EXHAUSTED
    assert _price(w, w["beta"]).details["discounts"] == []  # limit reached

    # Pricing dashboard / reports: what was applied on issued invoices.
    summary = w["engine"].applied_summary(org.id)
    assert [b["price_source"] for b in summary["revenue_by_price_source"]] == ["default_price_list"]
    assert summary["engine_discount"] == 18.0
    assert summary["discounts"][0]["code"] == "ONCE"

    # Issued: a price change never touches it, and its lines cannot be re-set.
    db.query(PriceListItem).filter_by(price_list_id=w["default_list"].id).update({"unit_price": Decimal("10")})
    db.commit()
    db.refresh(item)
    assert Decimal(str(item.unit_price)) == Decimal("81.0000")
    with pytest.raises(BadRequestException):
        svc.bulk_set_items(inv.id, org.id, [{"description": "x", "product_id": w["product"].id, "quantity": 1}])


def test_quote_prices_carry_over_to_the_invoice(world):
    from app.modules.billing.services.quote_service import QuoteService

    w = world
    db, org = w["db"], w["org"]
    quote = make_quotation(db, org.id, w["acme"].id)
    quote.status = QuoteStatus.DRAFT
    quote.currency = "USD"
    db.commit()
    qsvc = QuoteService(db)
    qsvc.add_item(quote.id, org.id, description="Widget", product_id=w["product"].id, quantity=Decimal("3"))
    line = qsvc.list_items(quote.id, org.id)[0]
    assert Decimal(str(line.unit_price)) == Decimal("80.0000")
    assert line.price_source.value == "customer_price_list"

    quote.status = QuoteStatus.ACCEPTED
    db.query(PriceListItem).filter_by(price_list_id=w["acme_list"].id).update({"unit_price": Decimal("1")})
    db.commit()  # the price changes after acceptance
    inv = qsvc.convert_to_invoice(quote.id, org.id, 1, "PE-Q1", TODAY, TODAY + timedelta(days=30))
    inv_line = InvoiceService(db).item_repo.list_by_invoice(org.id, inv.id)[0]
    assert Decimal(str(inv_line.unit_price)) == Decimal("80.0000")  # the accepted quote's price
    assert inv_line.price_source.value == "customer_price_list"


def test_applicable_plans_include_tiered_cheapest_first(world):
    w = world
    db, org = w["db"], w["org"]
    tiered = PricingPlan(organization_id=org.id, product_id=w["product"].id, name="Volume",
                         billing_period=BillingPeriod.ANNUAL, pricing_model=PricingModel.VOLUME,
                         unit_price=Decimal("0"), effective_from=LONG_AGO)
    db.add(tiered)
    db.flush()
    db.add_all([
        PlanTier(organization_id=org.id, pricing_plan_id=tiered.id, from_quantity=1, to_quantity=9, unit_price=Decimal("95")),
        PlanTier(organization_id=org.id, pricing_plan_id=tiered.id, from_quantity=10, unit_price=Decimal("60")),
    ])
    db.commit()
    small = w["engine"].applicable_plans(org.id, w["product"].id, 2)
    assert [p["name"] for p in small] == ["Flat 70", "Volume"]
    big = w["engine"].applicable_plans(org.id, w["product"].id, 10)
    assert [p["name"] for p in big] == ["Volume", "Flat 70"] and big[0]["unit_price"] == 60.0
