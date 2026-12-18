"""ARCH-09-API (decided 9 Dec, pending CTO confirmation): commit, void and adjust as their own tax-API endpoints,
sharing the code of the billing routes, which keep working. expected_revision stays optional on finalize; a call
without it is counted and logged so it can be made mandatory later (RELEASE notes)."""
import logging

import pytest

from app.core import revision_metrics
from app.modules.billing.models import CreditNote, Invoice, InvoiceItem, InvoiceStatus
from tests.conftest import make_organization
from tests.test_tax_phase4b_canada import build_canada, quote_for

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")

T = "/api/v1/tax/invoices"
BILLING_FINALIZE = "/billing/invoices/{}/finalize"


@pytest.fixture()
def ca(db_session):
    revision_metrics.reset()
    return build_canada(db_session, code="CVACA")


def _rev(db, inv):
    return db.query(Invoice.revision).filter(Invoice.id == inv.id).scalar()


def test_commit_without_a_revision_works_and_is_counted_and_logged(db_session, client_for, ca, caplog):
    inv, _ = quote_for(ca, "ON")
    with caplog.at_level(logging.WARNING, logger="zoiko_billing.invoice.finalize_revision"):
        r = client_for(ca["maker"]).post(f"{T}/{inv.id}/commit")
    assert r.status_code == 200, r.text
    assert any("without expected_revision" in r.getMessage() for r in caplog.records
               if r.name == "zoiko_billing.invoice.finalize_revision")
    snap = revision_metrics.snapshot()
    assert snap["without_revision"] == 1 and snap["with_revision"] == 0 and snap["without_revision_share"] == 1.0
    db_session.expire_all()
    assert db_session.get(Invoice, inv.id).status == InvoiceStatus.SENT


def test_commit_with_the_current_revision_is_counted_as_such(db_session, client_for, ca, caplog):
    inv, _ = quote_for(ca, "ON")
    with caplog.at_level(logging.WARNING, logger="zoiko_billing.invoice.finalize_revision"):
        r = client_for(ca["maker"]).post(f"{T}/{inv.id}/commit", json={"expected_revision": _rev(db_session, inv)})
    assert r.status_code == 200, r.text
    assert not [r for r in caplog.records if r.name == "zoiko_billing.invoice.finalize_revision"]
    assert revision_metrics.snapshot()["with_revision"] == 1


def test_commit_with_a_stale_revision_is_a_409_and_nothing_is_issued(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    seen = _rev(db_session, inv)
    item = db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).first()
    item.description = "Edited by someone else"
    db_session.commit()
    r = client_for(ca["maker"]).post(f"{T}/{inv.id}/commit", json={"expected_revision": seen})
    assert r.status_code == 409 and r.json()["error"] == "REVISION_CONFLICT"
    db_session.expire_all()
    assert db_session.get(Invoice, inv.id).status == InvoiceStatus.DRAFT


def test_the_existing_billing_finalize_route_still_works_and_is_counted_too(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    r = client_for(ca["maker"]).post(BILLING_FINALIZE.format(inv.id))
    assert r.status_code == 200, r.text
    assert revision_metrics.snapshot()["without_revision"] == 1


def test_void_is_its_own_endpoint_and_needs_a_reason(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    client = client_for(ca["maker"])
    assert client.post(f"{T}/{inv.id}/commit").status_code == 200
    assert client.post(f"{T}/{inv.id}/void", json={}).status_code == 422
    r = client.post(f"{T}/{inv.id}/void", json={"reason": "issued to the wrong customer"})
    assert r.status_code == 200, r.text
    db_session.expire_all()
    assert db_session.get(Invoice, inv.id).status == InvoiceStatus.CANCELLED


def test_adjust_credit_and_debit_create_governed_notes_from_the_snapshot(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    client = client_for(ca["maker"])
    assert client.post(f"{T}/{inv.id}/commit").status_code == 200
    item = db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).first()
    credit = client.post(f"{T}/{inv.id}/adjust", json={
        "kind": "CREDIT", "lines": [{"invoice_item_id": item.id, "fraction": "0.5"}], "reason": "returned half"})
    assert credit.status_code == 201, credit.text
    assert credit.json()["credit_note_id"] and db_session.query(CreditNote).count() == 1
    debit = client.post(f"{T}/{inv.id}/adjust", json={
        "kind": "DEBIT", "lines": [{"invoice_item_id": item.id, "net_amount": "10.000"}], "reason": "extra hours"})
    assert debit.status_code == 201, debit.text
    assert client.post(f"{T}/{inv.id}/adjust", json={"kind": "DEBIT", "lines": [{"invoice_item_id": item.id,
                                                                                  "net_amount": "1"}]}).status_code == 400
    assert client.post(f"{T}/{inv.id}/adjust", json={"kind": "BOGUS", "lines": [{}]}).status_code == 422


def test_another_tenant_gets_404_on_commit_void_and_adjust(db_session, client_for, ca):
    from app.modules.auth.models import UserRole
    from tests.test_tax_phase3a_governed import _user

    inv, _ = quote_for(ca, "ON")
    other_org = make_organization(db_session, code="CVAOT", name="Other")
    theirs = client_for(_user(db_session, "m@cvaot.example", UserRole.BILLING_ADMIN, other_org.id))
    assert theirs.post(f"{T}/{inv.id}/commit").status_code == 404
    assert theirs.post(f"{T}/{inv.id}/void", json={"reason": "not yours"}).status_code == 404
    assert theirs.post(f"{T}/{inv.id}/adjust", json={"kind": "CREDIT", "lines": [{"invoice_item_id": 1}],
                                                     "reason": "x"}).status_code == 404
    db_session.expire_all()
    assert db_session.get(Invoice, inv.id).status == InvoiceStatus.DRAFT
