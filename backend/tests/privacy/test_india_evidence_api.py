"""India supply evidence API and the customer field "Buyer is an SEZ unit: Yes / No". Data and holds only: nothing here
decides a tax result. A buyer answered Yes is held with INDIA_SEZ_RULES_NOT_APPROVED."""
from datetime import date

import pytest

from app.modules.auth.models import UserRole
from app.modules.billing.models import BillingAuditLog
from app.modules.tax import india_evidence as ie
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.enums import AddressRole, TaxOutcome
from app.modules.tax.models import IndiaSupplyEvidence
from app.modules.tax.rule_packs import IndiaGstDomesticServices
from tests.conftest import make_customer, make_organization
from tests.privacy.test_tax_liability_report import _user
from tests.test_tax_india_gst import _request
from tests.test_tax_phase3a_governed import build_world, draft

EVID = "/api/v1/tax/india-evidence"


@pytest.fixture()
def w(db_session):
    return build_world(db_session, org_code="IEV")


def _indian_customer(w, code="INC", country="IN"):
    c = make_customer(w["db"], w["org"].id, code=code, email=f"{code}@buyer.example")
    BuyerEvidenceService(w["db"]).record_address(w["org"].id, w["maker"].id, c.id, role=AddressRole.BILLING,
                                                 country_code=country, subdivision_code="MH" if country == "IN" else None)
    w["db"].commit()
    return c


def _admin(db, org, n="a"):
    return _user(db, org.id, UserRole.ORG_ADMIN, f"{n}@iev.example")


def test_yes_holds_the_buyer_and_no_releases_it(w, db_session, client_for):
    c = _indian_customer(w)
    api = client_for(_admin(db_session, w["org"]))
    assert api.get(f"/api/v1/tax/customers/{c.id}/india-sez").json() == {"customer_id": c.id, "is_sez": None, "indian_address": True}
    assert api.put(f"/api/v1/tax/customers/{c.id}/india-sez", json={"is_sez": True}).status_code == 200
    assert api.get(f"/api/v1/tax/customers/{c.id}/india-sez").json()["is_sez"] is True
    facts = ie.buyer_facts(db_session, w["org"].id, c.id)
    assert facts == [{"id": facts[0]["id"], "kind": "SEZ_BUYER_FLAG", "buyer_status": "YES"}]
    req = _request("MH", "KA")                                                      # the engine, given exactly these facts
    req.facts["buyer"]["india_supply_evidence"] = facts
    r = IndiaGstDomesticServices().determine(req)
    assert r.outcome == TaxOutcome.NOT_DETERMINED and r.explanation_code == "INDIA_SEZ_RULES_NOT_APPROVED" and not r.components
    assert api.put(f"/api/v1/tax/customers/{c.id}/india-sez", json={"is_sez": False}).status_code == 200    # a later No clears it
    assert ie.buyer_facts(db_session, w["org"].id, c.id) == []
    assert IndiaGstDomesticServices().determine(_request("MH", "KA")).outcome == TaxOutcome.STANDARD


def test_the_context_builder_hands_the_flag_to_the_engine(w, db_session):
    from app.modules.tax.context_builder import build_tax_context

    c = _indian_customer(w, "INCTX")
    ie.record_for_tenant(db_session, w["org"].id, w["maker"].id, ie.SEZ_FLAG, customer_id=c.id, buyer_status="YES")
    db_session.commit()
    inv = draft(w, [(w["svc_product"], 100, 1, False)], customer=c)
    db_session.commit()
    ctx = build_tax_context(db_session, w["org"].id, "invoice", inv.id)
    assert ctx["facts"]["buyer"]["india_supply_evidence"][0]["kind"] == "SEZ_BUYER_FLAG"


def test_the_field_is_only_for_customers_with_an_indian_address(w, db_session, client_for):
    uk = _indian_customer(w, "UKC", country="GB")
    api = client_for(_admin(db_session, w["org"]))
    r = api.put(f"/api/v1/tax/customers/{uk.id}/india-sez", json={"is_sez": True})
    assert r.status_code == 400 and db_session.query(IndiaSupplyEvidence).count() == 0


def test_every_kind_can_be_recorded_listed_and_is_audited(w, db_session, client_for):
    c = _indian_customer(w, "INK")
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    db_session.commit()
    api = client_for(_admin(db_session, w["org"]))
    bodies = [
        {"kind": "LUT_BOND", "seller_entity_id": w["entity"].id, "reference": "LUT-FIX", "valid_from": "2026-04-01", "valid_to": "2027-03-31"},
        {"kind": "FOREIGN_CURRENCY_RECEIPT", "invoice_id": inv.id, "reference": "RCPT-FIX", "currency": "USD", "amount": "100.00"},
        {"kind": "SEZ_AUTHORISATION", "customer_id": c.id, "reference": "SEZ-FIX"},
        {"kind": "OIDAR_BUYER_STATUS", "customer_id": c.id, "buyer_status": "UNREGISTERED"},
    ]
    for b in bodies:
        r = api.post(EVID, json=b)
        assert r.status_code == 201, (b["kind"], r.text)
    listed = api.get(EVID).json()["items"]
    assert {i["kind"] for i in listed} == {b["kind"] for b in bodies}
    assert len(api.get(EVID, params={"customer_id": c.id}).json()["items"]) == 2
    assert db_session.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "IndiaSupplyEvidence").count() == 4


def test_bad_input_is_refused_and_nothing_is_stored(w, db_session, client_for):
    api = client_for(_admin(db_session, w["org"]))
    for b in ({"kind": "NOPE", "customer_id": 1}, {"kind": "LUT_BOND", "seller_entity_id": w["entity"].id, "reference": "x"},
              {"kind": "FOREIGN_CURRENCY_RECEIPT", "invoice_id": 1, "reference": "r", "currency": "INR", "amount": "5"}):
        assert api.post(EVID, json=b).status_code == 400, b
    assert api.post(EVID, json={"kind": "SEZ_AUTHORISATION", "customer_id": 1, "reference": "r", "extra": 1}).status_code == 422
    assert db_session.query(IndiaSupplyEvidence).count() == 0


@pytest.mark.parametrize("role,code", [(UserRole.ORG_ADMIN, 201), (UserRole.FINANCE_APPROVER, 201),
                                       (UserRole.BILLING_ADMIN, 403), (UserRole.AUDITOR, 403)])
def test_only_org_admin_and_finance_approver_may_record(w, db_session, client_for, role, code):
    c = _indian_customer(w, f"R{role.name[:3]}")
    api = client_for(_user(db_session, w["org"].id, role, f"{role.value}@iev.example"))
    assert api.post(EVID, json={"kind": "SEZ_AUTHORISATION", "customer_id": c.id, "reference": "S"}).status_code == code
    assert api.get(EVID).status_code == (200 if code == 201 else 403)
    assert api.put(f"/api/v1/tax/customers/{c.id}/india-sez", json={"is_sez": True}).status_code == (200 if code == 201 else 403)


def test_another_tenant_cannot_see_or_attach_to_this_tenants_records(w, db_session, client_for):
    c = _indian_customer(w, "INX")
    ie.record_for_tenant(db_session, w["org"].id, w["maker"].id, ie.SEZ_FLAG, customer_id=c.id, buyer_status="YES")
    db_session.commit()
    other = make_organization(db_session, code="IEO", name="Other")
    theirs = client_for(_user(db_session, other.id, UserRole.ORG_ADMIN, "o@iev.example"))
    assert theirs.get(EVID).json()["items"] == []
    assert theirs.get(f"/api/v1/tax/customers/{c.id}/india-sez").status_code == 404
    assert theirs.put(f"/api/v1/tax/customers/{c.id}/india-sez", json={"is_sez": False}).status_code == 404
    assert theirs.post(EVID, json={"kind": "SEZ_AUTHORISATION", "customer_id": c.id, "reference": "S"}).status_code == 404
    assert ie.buyer_facts(db_session, other.id, c.id) == []
