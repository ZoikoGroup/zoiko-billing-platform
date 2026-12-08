"""Create Invoice wizard save path: header (POST /billing/invoices) then
line items (PUT /billing/invoices/{id}/items), exercised through the real
router so response validation and role gates are included.

Covers: manual (free-text) lines, catalogue lines, both together, tax/discount
totals, atomic replace-all on failure, Idempotency-Key replay, tenant
isolation and the role gate.
"""
from decimal import Decimal

import pytest

from app.modules.auth.models import User, UserRole
from app.modules.billing.models import Invoice, InvoiceItem
from tests.conftest import make_customer, make_org_admin, make_organization
from tests.test_invoice_bulk_set_items_product_scope import _make_product

HEADER = {
    "invoice_number": None, "issue_date": "2026-12-01", "due_date": "2026-12-31", "currency": "USD",
    "payment_terms": "net_30", "discount_percentage": 0, "shipping_amount": 0, "round_off": 0,
}


@pytest.fixture(autouse=True)
def _no_entitlement_limit(monkeypatch):
    # The in-memory DB has no entitlement definitions; the monthly-limit check
    # is not what this file tests.
    from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService

    monkeypatch.setattr(EntitlementEnforcementService, "assert_within_limit", lambda *a, **k: None)


def _line(n, desc, price, qty=1, tax=0, disc=0, product_id=None, negotiated=False):
    body = {
        "line_number": n, "description": desc, "quantity": qty, "unit_price": price,
        "discount_percentage": disc, "tax_percentage": tax, "product_id": product_id,
        "original_currency": "USD", "original_amount": price, "invoice_currency": "USD",
        "exchange_rate": 1, "converted_amount": price, "is_tax_inclusive": False,
    }
    if negotiated:
        body["price_source"] = "negotiated"
    return body


@pytest.fixture()
def world(db_session):
    org = make_organization(db_session, code="SAVE1", name="Save Flow Org")
    customer = make_customer(db_session, org.id, code="SVC1", currency="USD")
    admin = make_org_admin(db_session, org.id)
    product = _make_product(db_session, org.id, "MOUSE", price="344.00")
    db_session.commit()
    return {"org": org, "customer": customer, "admin": admin, "product": product}


def _create(client, w, **extra):
    r = client.post("/billing/invoices", json={**HEADER, "customer_id": w["customer"].id, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _put(client, invoice_id, items):
    return client.put(f"/billing/invoices/{invoice_id}/items", json={"items": items})


def test_manual_line_persists_without_a_product_id_and_totals_match(db_session, client_for, world):
    client = client_for(world["admin"])
    inv = _create(client, world)
    r = _put(client, inv["id"], [_line(1, "mouse", "344.00", qty=2, tax=18, disc=5)])
    assert r.status_code == 200, r.text
    row = r.json()[0]
    assert row["product_id"] is None and row["description"] == "mouse"
    # 2 x 344 = 688.00; 5% off = 34.40 -> 653.60; 18% tax = 117.65 (117.648 rounded) -> 771.25
    assert Decimal(row["discount_amount"]) == Decimal("34.40")
    assert Decimal(row["tax_amount"]) == Decimal("117.65")
    assert Decimal(row["total"]) == Decimal("771.25")
    saved = db_session.get(Invoice, inv["id"])
    db_session.refresh(saved)
    # Established backend rule: invoice.subtotal is net of line discounts (688.00 - 34.40).
    assert saved.subtotal == Decimal("653.60")
    assert saved.discount_amount == Decimal("34.40")
    assert saved.tax_amount == Decimal("117.65")
    assert saved.total_amount == Decimal("771.25")


def test_manual_and_catalogue_lines_coexist_and_catalogue_reference_is_kept(db_session, client_for, world):
    client = client_for(world["admin"])
    inv = _create(client, world)
    pid = world["product"].id
    r = _put(client, inv["id"], [
        _line(1, "Custom setup", "100.00", qty=1, tax=0),
        _line(2, "Mouse", "344.00", qty=3, tax=18, disc=5, product_id=pid, negotiated=True),
    ])
    assert r.status_code == 200, r.text
    rows = r.json()
    assert [x["product_id"] for x in rows] == [None, pid]
    assert [x["line_number"] for x in rows] == [1, 2]
    # line 2: 3 x 344 = 1032, -5% = 51.60 -> 980.40, +18% = 176.47 -> 1156.87 ; line 1: 100.00
    assert Decimal(rows[1]["total"]) == Decimal("1156.87")
    saved = db_session.get(Invoice, inv["id"])
    db_session.refresh(saved)
    assert saved.total_amount == Decimal("1256.87")


def test_failed_replace_is_atomic_old_lines_survive(db_session, client_for, world):
    """A bad line (another tenant's product) used to leave the invoice with its
    old lines already deleted and the earlier new lines saved."""
    other = make_organization(db_session, code="SAVE2", name="Other Org")
    foreign = _make_product(db_session, other.id, "FOREIGN")
    db_session.commit()
    client = client_for(world["admin"])
    inv = _create(client, world)
    assert _put(client, inv["id"], [_line(1, "Original", "50.00")]).status_code == 200

    r = _put(client, inv["id"], [_line(1, "New first", "10.00"), _line(2, "Bad", "5.00", product_id=foreign.id)])
    assert r.status_code == 400, r.text
    db_session.expire_all()
    rows = db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv["id"]).all()
    assert [x.description for x in rows] == ["Original"]
    assert db_session.get(Invoice, inv["id"]).total_amount == Decimal("50.00")


def test_resending_the_same_items_replaces_instead_of_duplicating(db_session, client_for, world):
    client = client_for(world["admin"])
    inv = _create(client, world)
    for _ in range(2):
        assert _put(client, inv["id"], [_line(1, "Service", "20.00", qty=2)]).status_code == 200
    assert db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv["id"]).count() == 1


def test_same_idempotency_key_returns_the_same_invoice(db_session, client_for, world):
    client = client_for(world["admin"])
    body = {**HEADER, "customer_id": world["customer"].id}
    first = client.post("/billing/invoices", json=body, headers={"Idempotency-Key": "wizard-attempt-1"})
    second = client.post("/billing/invoices", json=body, headers={"Idempotency-Key": "wizard-attempt-1"})
    assert first.status_code == 201 and second.status_code in (200, 201), second.text
    assert first.json()["id"] == second.json()["id"]
    assert db_session.query(Invoice).filter(Invoice.organization_id == world["org"].id).count() == 1


def test_another_tenant_cannot_replace_lines(db_session, client_for, world):
    other = make_organization(db_session, code="SAVE3", name="Intruder Org")
    intruder = make_org_admin(db_session, other.id)
    db_session.commit()
    inv = _create(client_for(world["admin"]), world)
    r = _put(client_for(intruder), inv["id"], [_line(1, "Hijack", "1.00")])
    assert r.status_code in (403, 404), r.text
    assert db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv["id"]).count() == 0


def test_read_only_auditor_cannot_create_invoices(db_session, client_for, world):
    viewer = User(
        email="viewer@save.example", hashed_password="x", role=UserRole.AUDITOR,
        organization_id=world["org"].id, first_name="V", last_name="W", is_active=True, is_verified=True,
    )
    db_session.add(viewer)
    db_session.commit()
    r = client_for(viewer).post("/billing/invoices", json={**HEADER, "customer_id": world["customer"].id})
    assert r.status_code == 403, r.text


@pytest.mark.parametrize("model,expected_total", [("volume", "1200.00"), ("graduated", "1400.00")])
def test_tiered_and_graduated_lines_are_priced_by_the_server_at_the_saved_quantity(db_session, client_for, world, model, expected_total):
    """The wizard previews a merged line from the quantity-1 unit price; the
    server re-prices product lines at the quantity actually saved, so a merged
    or edited quantity that crosses a tier is billed correctly."""
    from datetime import date

    from app.modules.billing.models import BillingPeriod, PlanTier, PricingModel
    from app.modules.billing.schemas import PricingPlanCreate
    from app.modules.billing.services.pricing_service import PricingService

    org, product = world["org"], world["product"]
    product.currency = "USD"
    plan = PricingService(db_session).create_plan(org.id, world["admin"].id, **PricingPlanCreate(
        product_id=product.id, name=f"{model} plan", pricing_model=PricingModel(model), unit_price=None,
        billing_period=BillingPeriod.MONTHLY if model == "volume" else BillingPeriod.ANNUAL,
        effective_from=date.today(), currency="USD").model_dump())
    db_session.add_all([
        PlanTier(organization_id=org.id, pricing_plan_id=plan.id, from_quantity=1, to_quantity=10, unit_price=Decimal("100")),
        PlanTier(organization_id=org.id, pricing_plan_id=plan.id, from_quantity=11, to_quantity=None, unit_price=Decimal("80")),
    ])
    db_session.commit()

    client = client_for(world["admin"])
    inv = _create(client, world)
    stale = _line(1, "Hosting", "100.00", qty=15, product_id=product.id)  # unit price as previewed at quantity 1
    stale["pricing_plan_id"] = plan.id
    r = _put(client, inv["id"], [stale])
    assert r.status_code == 200, r.text
    assert Decimal(r.json()[0]["total"]) == Decimal(expected_total)
