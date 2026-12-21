"""BUG-12: "Duplicate Invoice" failed with "Something went wrong on the server".

The page made an empty draft, then re-sent every line through the item
endpoint, which re-priced product lines. A line that could no longer be priced
failed the second call and left an empty draft behind. POST
/billing/invoices/{id}/duplicate now copies the invoice and its lines in one
server step, keeping the source prices."""
from datetime import date
from decimal import Decimal

import pytest

from app.modules.auth.models import User, UserRole
from app.modules.billing.models import Invoice, InvoiceItem, InvoiceStatus, Product
from tests.conftest import make_org_admin, make_organization
from tests.privacy.test_invoice_create_save_flow import _create, _line, _put, world  # noqa: F401


@pytest.fixture(autouse=True)
def _no_entitlement_limit(monkeypatch):
    from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService

    monkeypatch.setattr(EntitlementEnforcementService, "assert_within_limit", lambda *a, **k: None)


def _source(db, c, w):
    inv = _create(c, w, payment_terms="net_15", discount_percentage=5, shipping_amount=10, notes="Thanks", po_number="PO-9")
    r = _put(c, inv["id"], [
        _line(1, "mouse", "344.00", qty=2, tax=18, product_id=w["product"].id),
        _line(2, "Setup (manual)", "50.00", tax=0),
    ])
    assert r.status_code == 200, r.text
    src = db.get(Invoice, inv["id"])
    src.status = InvoiceStatus.PAID          # duplicating a paid invoice, as in the report
    db.commit()
    return c.get(f"/billing/invoices/{inv['id']}").json()


def _lines(c, invoice_id):
    return sorted(c.get(f"/billing/invoices/{invoice_id}/items").json(), key=lambda i: i["line_number"])


def test_duplicate_copies_header_and_lines_into_a_new_draft(db_session, client_for, world):
    c = client_for(world["admin"])
    src = _source(db_session, c, world)
    r = c.post(f"/billing/invoices/{src['id']}/duplicate")
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["id"] != src["id"] and new["invoice_number"] != src["invoice_number"]
    assert new["status"] == "draft"
    assert new["customer_id"] == src["customer_id"] and new["currency"] == src["currency"]
    assert new["notes"] == "Thanks" and new["po_number"] == "PO-9" and new["payment_terms"] == src["payment_terms"]
    assert Decimal(new["total_amount"]) == Decimal(src["total_amount"])
    issue, due = date.fromisoformat(new["issue_date"]), date.fromisoformat(new["due_date"])
    assert (due - issue) == (date.fromisoformat(src["due_date"]) - date.fromisoformat(src["issue_date"]))
    old, copied = _lines(c, src["id"]), _lines(c, new["id"])
    assert [(l["description"], l["quantity"], l["unit_price"], l["total"], l["product_id"]) for l in copied] == \
           [(l["description"], l["quantity"], l["unit_price"], l["total"], l["product_id"]) for l in old]
    # the source invoice is untouched
    assert c.get(f"/billing/invoices/{src['id']}").json()["status"] == "paid"


def test_duplicate_keeps_the_original_price_when_the_product_changed_or_was_archived(db_session, client_for, world):
    c = client_for(world["admin"])
    src = _source(db_session, c, world)
    p = db_session.get(Product, world["product"].id)
    p.default_price = Decimal("999.00")
    p.is_active = False
    db_session.commit()
    r = c.post(f"/billing/invoices/{src['id']}/duplicate")
    assert r.status_code == 201, r.text
    assert _lines(c, r.json()["id"])[0]["unit_price"] == _lines(c, src["id"])[0]["unit_price"]


def test_a_failed_copy_leaves_no_empty_draft(db_session, client_for, world, monkeypatch):
    from app.modules.billing.services.invoice_service import InvoiceService

    c = client_for(world["admin"])
    src = _source(db_session, c, world)
    before = db_session.query(Invoice).filter(Invoice.deleted_at.is_(None)).count()

    def boom(*a, **k):
        raise ValueError("pricing exploded")
    monkeypatch.setattr(InvoiceService, "_calculate_populate_item_financials_or_use", boom)
    try:
        r = c.post(f"/billing/invoices/{src['id']}/duplicate")
        assert r.status_code >= 400
    except ValueError:
        pass
    db_session.expire_all()
    assert db_session.query(Invoice).filter(Invoice.deleted_at.is_(None)).count() == before


def test_another_tenant_and_read_only_users_cannot_duplicate(db_session, client_for, world):
    c = client_for(world["admin"])
    src = _source(db_session, c, world)
    other = make_organization(db_session, code="DUP2", name="Other Org")
    intruder = make_org_admin(db_session, other.id)
    viewer = User(email="viewer@dup.example", hashed_password="x", role=UserRole.AUDITOR,
                  organization_id=world["org"].id, first_name="V", last_name="W", is_active=True, is_verified=True)
    db_session.add(viewer)
    db_session.commit()
    assert client_for(intruder).post(f"/billing/invoices/{src['id']}/duplicate").status_code in (403, 404)
    assert client_for(viewer).post(f"/billing/invoices/{src['id']}/duplicate").status_code == 403
