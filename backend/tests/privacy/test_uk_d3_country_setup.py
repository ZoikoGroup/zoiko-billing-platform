"""UK Part D, D3 (Set up a country) and D4 (products and customers in bulk), through the real endpoints.

Selecting a country starts the setup and switches nothing on: every step calls the existing services, so a waiting
request still needs the people those services already require."""
from datetime import date

import pytest

from app.core.exceptions import BadRequestException
from app.modules.auth.models import UserRole
from app.modules.billing.models import Product
from app.modules.tax.enums import TenantApprovalStatus, TransactionClass
from app.modules.tax.models import CustomerTaxAddress, EntityTaxActivation, EntityTaxRegistration, ProductTaxClassification
from app.modules.tax.policy_service import MarketAvailabilityService
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.market_gates import draft_market
from tests.conftest import make_customer, make_organization
from tests.test_tax_phase3b_packs import GATES, NATIVE, UkVatDomesticServices, _user, build_world, publish_pack

BASE = "/api/v1/tax/country-setup"
DIGITAL = (TransactionClass.B2B_DIGITAL, TransactionClass.B2C_DIGITAL)


def open_market(w, classes):
    svc = MarketAvailabilityService(w["db"])
    for cls in classes:
        row = draft_market(svc, actor_id=w["reviewer"].id, jurisdiction_id=w["gb"]["jurisdiction"].id,
                        tax_type_id=w["gb"]["tax_type"].id, transaction_class=cls, mode=NATIVE, gates=GATES)
        svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
        svc.submit(actor_id=w["reviewer"].id, version_id=row.id, reason="fixture")
        svc.approve(actor_id=w["publisher"].id, version_id=row.id)
        svc.publish(actor_id=w["publisher"].id, version_id=row.id)
    w["db"].commit()


@pytest.fixture()
def cs(db_session):
    return build_world(db_session, org_code="D3CS")


def _company(w, client, code="UK2", country="GB", **over):
    body = {"entity_code": code, "legal_name": f"Albion {code} Ltd", "country_code": country,
            "address_line1": "1 High Street", "city": "London", "postal_code": "N1 1AA", **over}
    r = client.post("/api/v1/tax/legal-entities", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _rows(step):
    """This company's rows and the rest of the organization's (item 58: they are listed apart)."""
    return step["items"] + step["others"]["items"]


def _status(client, country="GB"):
    return next(c for c in client.get(f"{BASE}/countries").json()["items"] if c["country"] == country)


# ── D3: country status, worked out from real records ─────────────────────────────────────────────────────────────

def test_country_status_comes_from_the_records_and_a_listed_country_is_not_offered(cs, client_for):
    client = client_for(cs["admin"])
    gb = _status(client)
    assert gb["status"] == "preparing"
    assert any("rules" in m for m in gb["missing"])                     # pack not switched on
    assert any("Digital" in m for m in gb["missing"])                   # digital not opened
    publish_pack(cs, UkVatDomesticServices.code)
    open_market(cs, DIGITAL)
    gb = _status(client)
    assert gb["status"] == "ready" and gb["missing"] == []
    assert _status(client, "AU")["status"] == "preparing"                 # offered since 28 Dec 2026, pack not switched on
    assert _status(client, "IN")["status"] == "preparing"                 # offered since 30 Dec 2026
    assert _status(client, "US")["status"] == "not_available"
    assert client.get(f"{BASE}/US").json()["steps"] is None
    r = client.post(f"{BASE}/US/activations", json={"seller_entity_id": cs["au"].id, "sale_types": ["B2B_SERVICES"],
                                                    "effective_from": "2026-01-01"})
    assert r.status_code == 400 and "can't be set up here yet" in r.json()["message"]


def test_company_step_lists_companies_with_their_country_and_flags_missing_details(cs, client_for):
    client = client_for(cs["admin"])
    eid = _company(cs, client, postal_code="")
    body = client.get(f"{BASE}/GB", params={"seller_entity_id": eid}).json()
    assert {"id": eid, "country_code": "GB"}.items() <= next(c for c in body["companies"] if c["id"] == eid).items()
    assert body["company"]["missing_fields"] == ["postcode"]
    assert body["steps"]["company"]["done"] is False


def test_a_company_country_cannot_change_after_it_has_issued_invoices(cs, client_for):
    from app.modules.billing.services.invoice_service import InvoiceService
    from tests.test_tax_phase3b_packs import draft

    inv = draft(cs, [(cs["svc"], 100, 1)])                               # the UK company is still on manual tax
    InvoiceService(cs["db"]).finalize_invoice(inv.id, cs["org"].id, cs["maker"].id)
    r = client_for(cs["admin"]).patch(f"/api/v1/tax/legal-entities/{cs['uk'].id}", json={"country_code": "IE"})
    assert r.status_code == 400 and "issued invoices" in r.json()["message"]


# ── D3: VAT number ───────────────────────────────────────────────────────────────────────────────────────────────

def test_vat_number_is_format_checked_recorded_once_never_verified_and_shown_masked(cs, client_for):
    db, client = cs["db"], client_for(cs["admin"])
    eid = _company(cs, client)
    bad = client.post(f"{BASE}/GB/registration", json={"seller_entity_id": eid, "registration_number": "12345",
                                                       "valid_from": "2026-01-01"})
    assert bad.status_code == 400 and "9 digits" in bad.json()["message"]
    body = {"seller_entity_id": eid, "registration_number": "gb 123 4567 89", "valid_from": "2026-01-01"}
    first = client.post(f"{BASE}/GB/registration", json=body)
    assert first.status_code == 200 and first.json()["result"] == "created", first.text
    assert client.post(f"{BASE}/GB/registration", json=body).json() == {"result": "exists",
                                                                         "registration_id": first.json()["registration_id"],
                                                                         "waiting": True}
    rows = db.query(EntityTaxRegistration).filter(EntityTaxRegistration.seller_entity_id == eid).all()
    assert len(rows) == 1 and rows[0].registration_number == "GB123456789"
    step = client.get(f"{BASE}/GB", params={"seller_entity_id": eid}).json()["steps"]["registration"]
    assert step["record"]["number"].endswith("6789") and "12345" not in step["record"]["number"]
    assert step["checked_with"] is None and step["checker_on"] is False   # "Not checked with HMRC"
    company = next(e for e in client.get("/api/v1/tax/legal-entities").json()["items"] if e["id"] == eid)
    assert not company["primary_tax_id"] and company["tax_id_from_registration"] is False      # not while it waits (item 319)


def test_a_different_number_is_refused_and_an_existing_one_fills_the_printed_number(cs, client_for):
    """D-UKD-13, found in the manual run on a company that already had a registration: the page must not keep the old
    number silently, and the company record (which the invoice prints) gets the registered number when it has none."""
    from app.modules.tax.models import SellerLegalEntity

    db, client = cs["db"], client_for(cs["admin"])
    eid = _company(cs, client)
    body = {"seller_entity_id": eid, "registration_number": "GB123456789", "valid_from": "2026-01-01"}
    assert client.post(f"{BASE}/GB/registration", json=body).json()["result"] == "created"
    company = db.get(SellerLegalEntity, eid)
    company.primary_tax_id = None                                   # as for a company set up before Part D
    db.commit()
    other = client.post(f"{BASE}/GB/registration", json={**body, "registration_number": "GB987654321"})
    assert other.status_code == 400 and "already has a VAT registration number recorded" in other.json()["message"]
    assert "987654321" not in other.json()["message"] and "123456789" not in other.json()["message"]   # masked
    row = db.query(EntityTaxRegistration).filter(EntityTaxRegistration.seller_entity_id == eid).one()
    assert client.post(f"{BASE}/GB/registration", json=body).json()["result"] == "exists"
    db.expire_all()
    assert db.get(SellerLegalEntity, eid).primary_tax_id is None                     # still waiting for the Finance Approver
    TenantTaxService(db).decide_registration_check(cs["org"].id, cs["checker"].id, row.id, approve=True,
                                                    reason="Checked against the certificate")
    db.get(SellerLegalEntity, eid).primary_tax_id = None                             # a company set up before this
    db.commit()
    assert client.post(f"{BASE}/GB/registration", json=body).json()["result"] == "exists"
    db.expire_all()
    assert db.get(SellerLegalEntity, eid).primary_tax_id == "GB123456789"


def test_vat_number_needs_a_uk_company(cs, client_for):
    r = client_for(cs["admin"]).post(f"{BASE}/GB/registration", json={
        "seller_entity_id": cs["au"].id, "registration_number": "123456789", "valid_from": "2026-01-01"})
    assert r.status_code == 400 and "not based in the United Kingdom" in r.json()["message"]


# ── D3: what you sell ────────────────────────────────────────────────────────────────────────────────────────────

def _registered_company(cs, client):
    eid = _company(cs, client)
    client.post(f"{BASE}/GB/registration", json={"seller_entity_id": eid, "registration_number": "123456789",
                                                 "valid_from": "2026-01-01"})
    return eid


def test_sale_types_are_requested_once_each_goods_refused_and_nothing_is_approved(cs, client_for):
    db, client = cs["db"], client_for(cs["admin"])
    eid = _registered_company(cs, client)
    body = {"seller_entity_id": eid, "sale_types": ["B2B_SERVICES", "B2C_DIGITAL", "B2C_GOODS"],
            "effective_from": "2026-01-01"}
    first = {i["sale_type"]: i for i in client.post(f"{BASE}/GB/activations", json=body).json()["items"]}
    assert first["B2B_SERVICES"]["result"] == "created" and first["B2C_DIGITAL"]["result"] == "created"
    assert first["B2C_GOODS"]["result"] == "refused" and "Goods" in first["B2C_GOODS"]["message"]
    again = {i["sale_type"]: i["result"] for i in client.post(f"{BASE}/GB/activations", json=body).json()["items"]}
    assert again == {"B2B_SERVICES": "exists", "B2C_DIGITAL": "exists", "B2C_GOODS": "refused"}
    rows = db.query(EntityTaxActivation).filter(EntityTaxActivation.seller_entity_id == eid).all()
    assert len(rows) == 2 and all(r.status == TenantApprovalStatus.PROPOSED for r in rows)
    view = client.get(f"{BASE}/GB", params={"seller_entity_id": eid}).json()["steps"]["sale_types"]
    assert view["done"] is False
    assert {i["key"]: i["state"] for i in view["items"]} == {
        "B2B_SERVICES": "waiting", "B2C_SERVICES": "not_requested", "B2B_DIGITAL": "not_requested",
        "B2C_DIGITAL": "waiting"}


def test_the_person_who_asked_cannot_approve_their_own_request(cs, client_for):
    client = client_for(cs["admin"])
    eid = _registered_company(cs, client)
    item = client.post(f"{BASE}/GB/activations", json={"seller_entity_id": eid, "sale_types": ["B2B_SERVICES"],
                                                       "effective_from": "2026-01-01"}).json()["items"][0]
    with pytest.raises(Exception) as err:
        TenantTaxService(cs["db"]).decide_activation(cs["org"].id, cs["admin"].id, item["activation_id"], approve=True)
    assert "same" in str(err.value).lower() or "own" in str(err.value).lower() or "different" in str(err.value).lower()


def test_a_rejected_request_shows_the_reason_and_can_be_asked_again(cs, client_for):
    db, client = cs["db"], client_for(cs["admin"])
    eid = _registered_company(cs, client)
    body = {"seller_entity_id": eid, "sale_types": ["B2B_SERVICES"], "effective_from": "2026-01-01"}
    act_id = client.post(f"{BASE}/GB/activations", json=body).json()["items"][0]["activation_id"]
    TenantTaxService(db).decide_activation(cs["org"].id, cs["checker"].id, act_id, approve=False,
                                           reason="Wrong start date")
    item = client.get(f"{BASE}/GB", params={"seller_entity_id": eid}).json()["steps"]["sale_types"]["items"][0]
    assert item["state"] == "rejected" and "Wrong start date" in (item["reason"] or "")
    assert client.post(f"{BASE}/GB/activations", json=body).json()["items"][0]["result"] == "created"


def test_setup_is_scoped_to_the_organization(cs, db_session, client_for):
    org = make_organization(db_session, code="D3OT", name="Other Org")
    stranger = _user(db_session, "admin@d3ot.example", UserRole.ORG_ADMIN, org.id)
    client = client_for(stranger)
    assert client.get(f"{BASE}/GB", params={"seller_entity_id": cs["uk"].id}).status_code == 404
    r = client.post(f"{BASE}/GB/registration", json={"seller_entity_id": cs["uk"].id,
                                                     "registration_number": "123456789", "valid_from": "2026-01-01"})
    assert r.status_code == 404
    assert client.post(f"{BASE}/customers", json={"items": [{"customer_id": cs["gb_consumer"].id,
                                                            "country_code": "GB"}]}).json()["items"][0]["result"] == "error"


def test_a_role_that_cannot_propose_cannot_send_a_request(cs, client_for):
    client = client_for(cs["admin"])
    eid = _registered_company(cs, client)
    r = client_for(cs["checker"]).post(f"{BASE}/GB/activations", json={
        "seller_entity_id": eid, "sale_types": ["B2B_SERVICES"], "effective_from": "2026-01-01"})
    assert r.status_code == 403


# ── D4: products and customers ───────────────────────────────────────────────────────────────────────────────────

def test_products_without_an_approved_code_are_listed_and_proposed_in_bulk_never_guessed(cs, client_for):
    db, client = cs["db"], client_for(cs["maker"])
    p = Product(organization_id=cs["org"].id, name="New SaaS plan", code="NEWSAAS", default_price=100)
    db.add(p)
    db.commit()
    step = client.get(f"{BASE}/GB", params={"seller_entity_id": cs["uk"].id}).json()["steps"]["products"]
    assert [i["product_id"] for i in _rows(step)] == [p.id] and _rows(step)[0]["state"] == "missing"
    assert db.query(ProductTaxClassification).filter(ProductTaxClassification.product_id == p.id).count() == 0
    codes = client.get(f"{BASE}/tax-codes").json()["items"]
    dig = next(c for c in codes if c["code"] == "DIG")
    res = client.post(f"{BASE}/products", json={"items": [{"product_id": p.id, "tax_code_id": dig["tax_code_id"]},
                                                         {"product_id": cs["svc"].id, "tax_code_id": dig["tax_code_id"]},
                                                         {"product_id": p.id}]}).json()["items"]
    assert [r["result"] for r in res] == ["created", "exists", "error"]
    row = db.query(ProductTaxClassification).filter(ProductTaxClassification.product_id == p.id).one()
    assert row.status == TenantApprovalStatus.PROPOSED                    # the Finance Approver still decides
    step = client.get(f"{BASE}/GB", params={"seller_entity_id": cs["uk"].id}).json()["steps"]["products"]
    assert _rows(step)[0]["state"] == "waiting"


def test_bulk_requests_are_limited_to_200_rows(cs, client_for):
    client = client_for(cs["maker"])
    many = [{"product_id": 1, "tax_code_id": 1}] * 201
    assert client.post(f"{BASE}/products", json={"items": many}).status_code == 400
    assert client.post(f"{BASE}/customers", json={"items": [{"customer_id": 1, "country_code": "GB"}] * 201}).status_code == 400


def test_customers_without_a_confirmed_address_are_confirmed_by_a_person_and_a_missing_region_is_a_warning(cs, client_for):
    db, client = cs["db"], client_for(cs["maker"])
    c = make_customer(db, cs["org"].id, code="NOADDR", email="noaddr@buyer.example")
    c.billing_country = "United Kingdom"
    db.commit()
    step = client.get(f"{BASE}/GB", params={"seller_entity_id": cs["uk"].id}).json()["steps"]["customers"]
    item = next(i for i in _rows(step) if i["customer_id"] == c.id)
    assert item["suggested"]["country_code"] == "GB" and step["warning_only"] is True
    assert db.query(CustomerTaxAddress).filter(CustomerTaxAddress.customer_id == c.id).count() == 0   # not automatic
    res = client.post(f"{BASE}/customers", json={"items": [
        {"customer_id": c.id, "country_code": "GB", "postal_code": "N1 1AA", "city": "London"},
        {"customer_id": c.id}]}).json()["items"]
    assert res[0]["result"] == "created" and "region" in res[0]["warnings"][0]
    assert res[1]["result"] == "error"
    addr = db.query(CustomerTaxAddress).filter(CustomerTaxAddress.customer_id == c.id).one()
    assert (addr.country_code, addr.role.name) == ("GB", "BILLING")
    step = client.get(f"{BASE}/GB", params={"seller_entity_id": cs["uk"].id}).json()["steps"]["customers"]
    assert c.id not in [i["customer_id"] for i in _rows(step)]
