"""The tax number is typed once, in the registration (319); a company code changes only before the first invoice (318); the final check
of a country never calls an empty list "Ready" (315). Through the real endpoints."""
import pytest

from app.modules.billing.models import BillingAuditLog, Product
from app.modules.organizations.models import Organization
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity
from app.modules.tax.tenant_migration import readiness
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.test_tax_phase3b_packs import build_world
from tests.privacy.test_uk_d3_country_setup import BASE, _company

ME = "/api/organizations/me"
ENTITIES = "/api/v1/tax/legal-entities"
NUMBER = "GB123456789"


@pytest.fixture()
def w(db_session, client_for):
    w = build_world(db_session, org_code="NUM319")
    w["client"] = client_for(w["admin"])
    w["eid"] = _company(w, w["client"])
    LegalEntityService(db_session).set_default(w["eid"], w["org"].id, w["admin"].id)
    db_session.get(Organization, w["org"].id).tax_no = None
    db_session.commit()
    return w


def register(w, number=NUMBER, approve=True):
    r = w["client"].post(f"{BASE}/GB/registration", json={"seller_entity_id": w["eid"], "registration_number": number, "valid_from": "2026-01-01"})
    assert r.status_code == 200, r.text
    if approve is not None:
        TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["checker"].id, r.json()["registration_id"], approve=approve,
                                                            reason="Checked against the certificate")
    w["db"].expire_all()
    return w["db"].get(EntityTaxRegistration, r.json()["registration_id"])


def records(w):
    w["db"].expire_all()
    e = w["db"].get(SellerLegalEntity, w["eid"])
    return e.primary_tax_id, w["db"].get(Organization, w["org"].id).tax_no


def test_319_the_approved_number_fills_the_company_and_the_organization_and_is_read_only_there(w):
    register(w, approve=None)
    assert records(w) == (None, None)                                             # nothing while it waits
    me = w["client"].get(f"{ME}/detail").json()
    assert me["tax_registration_waiting"] is True and me["tax_no_from_registration"] is False
    TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["checker"].id, w["db"].query(EntityTaxRegistration).filter_by(
        seller_entity_id=w["eid"]).one().id, approve=True, reason="Checked against the certificate")
    assert records(w) == (NUMBER, NUMBER)
    me = w["client"].get(f"{ME}/detail").json()
    assert me["tax_registration_waiting"] is False and me["tax_no_from_registration"] is True and NUMBER not in str(me)
    row = next(e for e in w["client"].get(ENTITIES).json()["items"] if e["id"] == w["eid"])
    assert row["tax_id_from_registration"] is True
    for r in (w["client"].patch(f"{ENTITIES}/{w['eid']}", json={"primary_tax_id": "GB987654321"}),
              w["client"].patch(f"{ENTITIES}/{w['eid']}", json={"primary_tax_id": None}), w["client"].put(ME, json={"tax_no": "GB987654321"})):
        assert r.status_code == 400 and "comes from the company's registration" in r.text, r.text
    assert w["client"].patch(f"{ENTITIES}/{w['eid']}", json={"trading_name": "Albion"}).status_code == 200
    assert w["client"].put(ME, json={"website": "https://albion.example", "tax_no": me["tax_no"]}).status_code == 200       # the mask sent back
    assert records(w) == (NUMBER, NUMBER)
    logs = [a for a in w["db"].query(BillingAuditLog).filter_by(organization_id=w["org"].id) if (a.new_values or {}).get("source") == "registration"]
    assert {a.entity_type for a in logs} == {"SellerLegalEntity", "Organization"} and NUMBER not in str([a.new_values for a in logs])
    assert {a.actor_id for a in logs} == {w["checker"].id}


def test_319_a_refused_number_fills_nothing_and_the_corrected_one_does(w):
    register(w, "GB111111111", approve=False)
    assert records(w) == (None, None)
    w["db"].get(SellerLegalEntity, w["eid"]).primary_tax_id = "GB111111111"          # filled while waiting, before this change
    w["db"].commit()
    register(w)
    assert records(w) == (NUMBER, NUMBER)


def test_319_a_different_number_typed_by_hand_is_kept_and_stays_editable(w):
    w["db"].get(SellerLegalEntity, w["eid"]).primary_tax_id = "GB555555555"
    w["db"].get(Organization, w["org"].id).tax_no = "GB444444444"
    w["db"].commit()
    register(w)
    assert records(w) == ("GB555555555", "GB444444444")
    assert w["client"].patch(f"{ENTITIES}/{w['eid']}", json={"primary_tax_id": NUMBER}).status_code == 200
    assert w["client"].put(ME, json={"tax_no": NUMBER}).status_code == 200


def test_319_only_the_default_company_fills_the_organization(w):
    LegalEntityService(w["db"]).set_default(w["au"].id, w["org"].id, w["admin"].id)
    register(w)
    assert records(w) == (NUMBER, None)


def test_318_a_code_changes_only_before_the_first_invoice(w):
    from app.modules.billing.services.invoice_service import InvoiceService
    from tests.test_tax_phase3b_packs import draft

    assert w["client"].patch(f"{ENTITIES}/{w['eid']}", json={"entity_code": "UK7"}).json()["entity_code"] == "UK7"
    listed = {c["id"]: c for c in w["client"].get(f"{BASE}/GB").json()["companies"]}                  # what the one-click suggestion reads
    assert (listed[w["eid"]]["entity_code"], listed[w["eid"]]["has_issued_invoices"]) == ("UK7", False)
    inv = draft(w, [(w["svc"], 100, 1)])
    InvoiceService(w["db"]).finalize_invoice(inv.id, w["org"].id, w["maker"].id)
    r = w["client"].patch(f"{ENTITIES}/{w['uk'].id}", json={"entity_code": "UK8"})
    assert r.status_code == 400 and "issued invoices, so its code" in r.text


def test_315_an_empty_list_is_amber_with_its_own_words_and_never_a_blocker(w):
    got = {i["key"]: i for i in readiness(w["db"], w["org"].id, w["eid"])["items"]}
    assert (got["customers_tax_location"]["status"], got["customers_tax_location"]["mark"]) == ("warning", "No customers yet")
    assert (got["products_tax_class"]["status"], got["products_tax_class"]["mark"]) == ("warning", "No products yet")
    w["db"].query(Product).filter_by(organization_id=w["org"].id).update({"is_active": False})
    w["db"].commit()
    assert {i["key"]: i for i in readiness(w["db"], w["org"].id, w["eid"])["items"]}["products_tax_class"]["status"] == "warning"
