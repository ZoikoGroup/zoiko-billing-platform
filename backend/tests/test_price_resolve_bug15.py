"""BUG-15: adding a product on the quotation / invoice form showed
"Could not add 1 product: Mechanical Keyboard (Something went wrong on the
server...)" -- the live price preview (GET /pricing-plans/by-product/{id},
then POST /pricing-plans/resolve) answered 500.

Covered here, through FastAPI so response validation and the exception
handlers run exactly as in production:
  * the price preview no longer loads the whole BillingConfiguration row (a
    column the database does not have yet -- schema drift -- 500'd it);
  * a pricing plan row with NULL in a legacy-nullable column no longer fails
    the plan list's response validation (500);
  * an unexpected pricing failure is a structured 422 PRICE_UNAVAILABLE that
    tells the user to enter the price, never a bare 500;
  * a product priced in a currency the organization has never invoiced in
    (INR product on a USD quote) is converted with the cached rate instead of
    a silent 1.0, and a missing rate is flagged in pricing_details.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_current_user
from app.database import Base, get_db
from app.modules.billing.models import BillingConfiguration, BillingPeriod, PricingModel, PricingPlan, Product
from app.modules.billing.routers import pricing_router
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_organization

TODAY = date.today()


@pytest.fixture
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    Factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = Factory()
    org = make_organization(db, code="B15")
    customer = make_customer(db, org.id, code="USDCUST", currency="USD")
    config = BillingConfigurationService(db).get_configuration(org.id)
    config.base_currency = "USD"
    config.exchange_rates = {"USD": 1.0, "INR": 83.0, "EUR": 0.92}
    config.exchange_rate_last_refreshed = datetime.now(timezone.utc)
    keyboard = Product(organization_id=org.id, name="Mechanical Keyboard", code="MK-1",
                       default_price=Decimal("2490"), currency="INR", tax_percentage=Decimal("18"))
    mouse = Product(organization_id=org.id, name="Mouse", code="MS-1", default_price=Decimal("20"), currency="USD")
    db.add_all([keyboard, mouse])
    db.commit()

    from app.main import app as main_app

    class _User:
        organization_id = org.id
        id = None

    api = FastAPI()
    for exc_class, handler in main_app.exception_handlers.items():
        api.add_exception_handler(exc_class, handler)
    api.include_router(pricing_router.router, prefix="/api")
    api.dependency_overrides[get_db] = lambda: Factory()
    api.dependency_overrides[get_current_user] = lambda: _User()
    client = TestClient(api, raise_server_exceptions=False)
    yield {"db": db, "engine": engine, "org": org, "customer": customer, "keyboard": keyboard,
           "mouse": mouse, "client": client}
    db.close()
    engine.dispose()


def _resolve(env, product, **body):
    return env["client"].post("/api/pricing-plans/resolve", json={"product_id": product.id, "quantity": 1, **body})


def test_resolve_survives_a_billing_configuration_column_missing_from_the_database(env):
    """Schema drift: a column the model has but the database does not (a
    migration not applied yet). The preview only needs the pricing settings
    blob, so it must not load -- and 500 on -- the whole configuration row."""
    with env["engine"].begin() as conn:
        conn.execute(text("ALTER TABLE billing_configurations DROP COLUMN website"))
    resp = _resolve(env, env["mouse"], currency="USD", customer_id=env["customer"].id)
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()["resolved_price"]) == Decimal("20")


def test_plans_by_product_tolerates_legacy_null_columns(env):
    """pricing_plans.trial_days / flat_fee / setup_fee / min_quantity /
    billing_cycle_count are nullable in the database with no server default:
    a row written outside the ORM had NULLs and the plan list 500'd on
    response validation."""
    db = env["db"]
    plan = PricingPlan(organization_id=env["org"].id, product_id=env["keyboard"].id, name="Legacy",
                       billing_period=BillingPeriod.MONTHLY, pricing_model=PricingModel.FLAT,
                       unit_price=Decimal("2400"), effective_from=TODAY)
    db.add(plan)
    db.commit()
    db.execute(text("UPDATE pricing_plans SET trial_days = NULL, flat_fee = NULL, setup_fee = NULL, "
                    "min_quantity = NULL, billing_cycle_count = NULL, is_active = 1 WHERE id = :id"), {"id": plan.id})
    db.commit()
    resp = env["client"].get(f"/api/pricing-plans/by-product/{env['keyboard'].id}")
    assert resp.status_code == 200, resp.text
    row = resp.json()[0]
    assert (row["trial_days"], row["min_quantity"], row["billing_cycle_count"]) == (0, 1, 0)
    assert Decimal(row["flat_fee"]) == 0 and Decimal(row["setup_fee"]) == 0


def test_unexpected_pricing_failure_is_a_structured_422_not_a_500(env, monkeypatch):
    from app.modules.billing.services import pricing_engine

    def boom(*_a, **_k):
        raise TypeError("unsupported operand type(s) for *: 'NoneType' and 'decimal.Decimal'")

    monkeypatch.setattr(pricing_engine.PricingEngine, "_rules", boom)
    resp = _resolve(env, env["keyboard"], currency="USD")
    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert body["error"] == "PRICE_UNAVAILABLE"
    assert "enter the unit price" in body["message"].lower()
    assert "NoneType" not in resp.text  # raw exception text never reaches the user
    assert body["product_id"] == env["keyboard"].id


def test_product_in_a_currency_never_invoiced_is_converted_with_the_cached_rate(env):
    """INR 2490 on a USD quote: the old FX lookup only knew currencies that
    already appear on invoices / payments, so a new org priced it at USD 2490."""
    resp = _resolve(env, env["keyboard"], currency="USD", customer_id=env["customer"].id)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["currency"] == "USD"
    assert Decimal(data["resolved_price"]) == (Decimal("2490") / Decimal("83")).quantize(Decimal("0.01"))
    fx = data["pricing_details"]["fx"]
    assert (fx["from"], fx["to"]) == ("INR", "USD") and not fx.get("missing")


def test_missing_exchange_rate_is_flagged_not_silently_one(env):
    db = env["db"]
    config = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == env["org"].id).one()
    config.exchange_rates = {"USD": 1.0}
    db.commit()
    from app.core import cache_service
    cache_service.cache_flush()
    resp = _resolve(env, env["keyboard"], currency="USD")
    assert resp.status_code == 200, resp.text
    fx = resp.json()["pricing_details"]["fx"]
    assert fx["missing"] is True and (fx["from"], fx["to"]) == ("INR", "USD")


def test_pricing_queries_bind_real_dates_so_postgres_accepts_them(env):
    """The actual production failure: pricing_rules.effective_from (DATE) was
    compared with an ISO string, which Postgres rejects ("operator does not
    exist: date <= character varying") while SQLite allows it. Compile the
    queries for Postgres and check no date column is compared with VARCHAR."""
    import re

    from sqlalchemy import event
    from sqlalchemy.dialects.postgresql import psycopg

    from app.modules.billing.repositories.catalog import (
        PricingPlanRepository, PricingRuleRepository, TaxPricingRepository,
    )
    from app.modules.billing.services.pricing_engine import PricingEngine

    db, org_id, product = env["db"], env["org"].id, env["keyboard"]
    compiled = []
    event.listen(db, "do_orm_execute",
                 lambda state: compiled.append(str(state.statement.compile(dialect=psycopg.dialect()))))

    PricingEngine(db).price_line(org_id, product.id, 1, "USD", env["customer"].id)
    for value in (TODAY, TODAY.isoformat()):
        PricingRuleRepository(db).get_applicable_rules(org_id, product_id=product.id, date=value)
        PricingPlanRepository(db).get_active_at_date(org_id, product.id, value)
        TaxPricingRepository(db).get_applicable_taxes(org_id, date=value)
    PricingRuleRepository(db).get_applicable_rules(org_id)

    dated = [sql for sql in compiled if re.search(r"effective_from <=", sql)]
    assert len(dated) >= 7
    for sql in dated:
        assert not re.search(r"effective_(from|to) [<>]= %\(\w+\)s::VARCHAR", sql), sql
