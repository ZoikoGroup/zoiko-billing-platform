"""Query budgets for pages admins open often.

Production talks to a remote database, so every query is a network round trip:
these tests pin the number of queries so a list page can't slide back into one
query per row (N+1)."""
import random
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event

from app.modules.billing.models import (
    CollectionsCase, InvoiceStatus, Product, ProductCategory, TaxRateMapping,
)
from tests.conftest import (
    make_contract, make_customer, make_invoice, make_organization, make_subscription,
    make_subscription_plan, make_tax_rate,
)


@contextmanager
def count_queries(db, match=None):
    seen = []

    def _on(conn, cursor, statement, *a, **k):
        if match is None or match in statement:
            seen.append(statement)
    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", _on)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", _on)


def _customers(db, org, n):
    return [make_customer(db, org.id, code=f"QB{org.id}-{i}", email=f"qb{org.id}-{i}@example.com") for i in range(n)]


@pytest.mark.parametrize("rows", [3, 25])
def test_active_contracts_and_subscriptions_do_not_query_per_row(db_session, rows):
    from app.modules.billing.services.contract_service import ContractService
    from app.modules.billing.services.subscription_service import SubscriptionService

    db = db_session
    org = make_organization(db, code=f"QBC{rows}", name="Budget")
    plan = make_subscription_plan(db, org.id, code=f"QBP{rows}")
    for i, c in enumerate(_customers(db, org, rows)):
        make_contract(db, org.id, c.id, contract_number=f"CT-{rows}-{i}")
        make_subscription(db, org.id, c.id, plan.id, subscription_number=f"SB-{rows}-{i}")
    db.commit()
    db.expire_all()
    with count_queries(db) as q:
        contracts = ContractService(db).list_active_contracts(org.id)
        names = [x.customer_name for x in contracts]
    assert len(contracts) == rows and all(names)
    assert len(q) <= 4, f"{len(q)} queries for {rows} contracts"
    db.expire_all()
    with count_queries(db) as q:
        subs = SubscriptionService(db).list_active(org.id)
        names = [(s.customer_name, s.plan_name) for s in subs]
    assert len(subs) == rows and all(n for n, _ in names)
    assert len(q) <= 5, f"{len(q)} queries for {rows} subscriptions"


def test_collections_queue_query_count_does_not_grow_with_overdue_invoices(db_session):
    from app.modules.billing.services.collection_service import CollectionService

    db = db_session
    org = make_organization(db, code="QBQ", name="Queue")
    custs = _customers(db, org, 12)
    invoices = []
    for i, c in enumerate(custs):
        inv = make_invoice(db, org.id, c.id, status=InvoiceStatus.OVERDUE, invoice_number=f"QINV-{i}")
        inv.due_date = date.today() - timedelta(days=10 + i)
        invoices.append(inv)
    db.add(CollectionsCase(organization_id=org.id, customer_id=custs[0].id, invoice_id=invoices[0].id,
                           case_number="CC-1", total_outstanding=Decimal("100.00"), days_overdue=10))
    db.commit()
    db.expire_all()
    with count_queries(db) as q:
        queue = CollectionService(db).get_collections_queue(org.id)
    assert len(queue) == 12
    with_case = [r for r in queue if r["invoice_id"] == invoices[0].id][0]
    assert with_case["has_open_case"] is True and with_case["case_id"]
    assert sum(r["has_open_case"] for r in queue) == 1
    assert len(q) <= 6, f"{len(q)} queries for 12 overdue invoices"


def test_effective_tax_rates_match_the_per_product_rules_in_a_fixed_number_of_queries(db_session):
    from app.modules.billing.services import tax_mapping_service as svc
    from app.modules.billing.services.line_tax import default_line_tax

    db = db_session
    org = make_organization(db, code="QBT", name="Tax")
    default = make_tax_rate(db, org.id, "DEF", rate="10.00", is_default=True)
    eur = make_tax_rate(db, org.id, "EUR", rate="21.00", is_default=True, currency_code="EUR")
    mapped = make_tax_rate(db, org.id, "MAP", rate="5.00")
    inactive = make_tax_rate(db, org.id, "OFF", rate="99.00", is_active=False)
    cat_rate = make_tax_rate(db, org.id, "CAT", rate="7.00")
    cats = []
    for i in range(3):
        cat = ProductCategory(organization_id=org.id, name=f"Cat {i}", code=f"CAT{i}")
        db.add(cat)
        db.flush()
        cats.append(cat)
    db.add(TaxRateMapping(organization_id=org.id, category_id=cats[0].id, tax_rate_id=cat_rate.id))
    db.add(TaxRateMapping(organization_id=org.id, category_id=cats[1].id, tax_rate_id=inactive.id))
    rnd = random.Random(7)
    for i in range(40):
        p = Product(organization_id=org.id, name=f"Prod {i:02d}", code=f"QBT{i}", product_type="service",
                    default_price=Decimal("10"), currency=rnd.choice(["USD", "EUR", "INR"]),
                    tax_percentage=Decimal(rnd.choice(["0", "0", "0", "12.5"])),
                    category_id=rnd.choice([None, cats[0].id, cats[1].id, cats[2].id]), is_active=True)
        db.add(p)
        db.flush()
        roll = rnd.random()
        if roll < 0.25:
            db.add(TaxRateMapping(organization_id=org.id, product_id=p.id, tax_rate_id=mapped.id))
        elif roll < 0.4:   # mapped to an inactive rate: falls through to the category / default
            db.add(TaxRateMapping(organization_id=org.id, product_id=p.id, tax_rate_id=inactive.id))
    db.commit()

    with count_queries(db) as q:
        page = svc.effective_rates(db, org.id, per_page=50)
    assert page["total"] == 40
    assert len(q) <= 12, f"{len(q)} queries for 40 products"
    sources = set()
    for item in page["items"]:
        p = db.get(Product, item["product_id"])
        expected = default_line_tax(db, org.id, p.id, p.currency)
        assert item["tax_rate_id"] == expected["tax_rate_id"], item
        assert Decimal(str(item["tax_percentage"])) == Decimal(str(expected["tax_percentage"])), item
        assert item["source"] == expected["source"], item
        sources.add(item["source"])
    assert {"product", "product_mapping", "category_mapping", "org_default"} <= sources
    assert eur and default


def test_entitlement_definitions_load_once_per_request(db_session):
    from app.modules.commercial.entitlement_catalog_spec import ENTITLEMENT_CATALOG_SPEC
    from app.modules.commercial.entitlement_resolver import resolve_entitlement
    from app.modules.commercial.models import EntitlementDefinition

    db = db_session
    org = make_organization(db, code="QBE", name="Ent")
    specs = ENTITLEMENT_CATALOG_SPEC[:6]
    for spec in specs:
        db.add(EntitlementDefinition(key=spec["key"], value_type=spec["value_type"],
                                     risk_classification=spec["risk_classification"],
                                     enforcement_type=spec["enforcement_type"], description=spec["description"]))
    db.commit()
    with count_queries(db, "FROM entitlement_definitions") as q:
        for spec in specs:
            assert resolve_entitlement(db, org.id, spec["key"]).key == spec["key"]
    assert len(q) == 1, f"{len(q)} definition queries for {len(specs)} keys"
    # a definition deleted in the session is not served from the map
    victim = db.query(EntitlementDefinition).filter_by(key=specs[0]["key"]).one()
    db.delete(victim)
    db.commit()
    from app.modules.commercial.entitlement_resolver import EntitlementKeyNotFoundError
    from app.core import cache_service
    cache_service.cache_delete(f"ent:resolved:{org.id}:{specs[0]['key']}") if hasattr(cache_service, "cache_delete") else None
    with pytest.raises(EntitlementKeyNotFoundError):
        resolve_entitlement(db, org.id, specs[0]["key"])
