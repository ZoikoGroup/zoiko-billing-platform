"""UK Part D, D1 and D2 through the real endpoints: the tax date on a draft, and POST /tax/invoices/{id}/ensure-quote."""
from datetime import date

import pytest

from app.modules.tax.quote_models import TaxQuote
from tests.test_tax_phase3b_packs import UkVatDomesticServices, build_world, draft, govern, publish_pack


@pytest.fixture()
def uk(db_session):
    w = build_world(db_session, org_code="D2EP")
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    return w


def _quotes(db, inv):
    return db.query(TaxQuote).filter(TaxQuote.document_type == "invoice", TaxQuote.document_id == inv.id).count()


def test_d1_the_api_accepts_a_tax_date_on_a_draft(uk, client_for):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)], tax_date=None)
    r = client_for(uk["maker"]).put(f"/billing/invoices/{inv.id}", json={"tax_date": "2026-06-01"})
    assert r.status_code == 200, r.text
    db.refresh(inv)
    assert inv.tax_date == date(2026, 6, 1)


def test_d2_endpoint_returns_the_result_and_does_not_repeat_it(uk, client_for):
    inv = draft(uk, [(uk["svc"], 100, 1)])
    client = client_for(uk["maker"])
    r = client.post(f"/api/v1/tax/invoices/{inv.id}/ensure-quote")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["action"] == "created" and body["quote"]["status"] == "QUOTED"
    assert client.post(f"/api/v1/tax/invoices/{inv.id}/ensure-quote").json()["action"] == "fresh"
    assert _quotes(uk["db"], inv) == 1


def test_d2_endpoint_is_scoped_to_the_organization(uk, db_session, client_for):
    inv = draft(uk, [(uk["svc"], 100, 1)])
    from app.modules.auth.models import UserRole
    from tests.conftest import make_organization
    from tests.test_tax_phase3b_packs import _user

    org = make_organization(db_session, code="D2OT", name="Other Org")
    stranger = _user(db_session, "stranger@d2ot.example", UserRole.BILLING_ADMIN, org.id)
    r = client_for(stranger).post(f"/api/v1/tax/invoices/{inv.id}/ensure-quote")
    assert r.status_code == 404, r.text
    assert _quotes(db_session, inv) == 0


def test_d2_finalize_reports_a_changed_total_with_both_figures(uk, client_for):
    from app.modules.billing.services.invoice_service import InvoiceService

    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    InvoiceService(db).recalculate_invoice(inv.id, uk["org"].id)              # typed 5%: 105.00 on the draft
    r = client_for(uk["maker"]).post(f"/billing/invoices/{inv.id}/finalize")
    assert r.status_code == 400, r.text
    body = r.json()
    assert (body.get("code") or body.get("error_code")) == "TAX_CHANGED_REVIEW"
    assert "105.00" in body["message"] and "120.00" in body["message"]
    again = client_for(uk["maker"]).post(f"/billing/invoices/{inv.id}/finalize")
    assert again.status_code == 200, again.text
