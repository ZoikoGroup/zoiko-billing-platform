"""Price includes tax on import and in bulk (321, 322), what sets a product's tax (323), replacing a certificate (325), the advice on
the Finance Approver's card (326) and the legal name as HMRC shows it (327). Through the real endpoints."""
from datetime import date

import pytest

from app.modules.billing.models import BillingAuditLog, Product
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax import approval_advice, finance_approvals_inbox as inbox, number_check
from app.modules.tax.enums import EntityTaxRegime
from app.modules.tax.models import SellerLegalEntity, TaxEvidenceFile
from app.modules.tax.tenant_migration import TenantRegimeMigration
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.conftest import make_organization
from tests.privacy.test_less_manual_work_203_235 import WHY
from tests.test_uk_b5_digital_pack import _publish, w as uk_world  # noqa: F401

P = "/billing/products"
TAX = "/api/v1/tax"
ONE, TWO = b"%PDF-1.4 first certificate", b"%PDF-1.4 second certificate"


@pytest.fixture()
def w(uk_world, client_for):  # noqa: F811
    _publish(uk_world, "3")
    uk_world["client"] = client_for(uk_world["admin"])
    return uk_world


def includes_tax(w, on=True):
    BillingConfigurationService(w["db"]).update_configuration(w["org"].id, w["admin"].id, is_tax_inclusive_default=on)
    w["db"].expire_all()


def run_import(w, text, strategy="skip"):
    r = w["client"].post(f"{P}/import/preview", files={"file": ("p.csv", text.encode(), "text/csv")}, data={"duplicate_strategy": strategy})
    assert r.status_code == 200, r.text
    done = w["client"].post(f"{P}/import/confirm", json={"session_id": r.json()["session_id"], "duplicate_strategy": strategy})
    assert done.status_code == 200, done.text
    w["db"].expire_all()
    return r.json(), done.json()


def product(w, code):
    return w["db"].query(Product).filter(Product.organization_id == w["org"].id, Product.code == code).one()


# ── 321 ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_321_import_reads_yes_and_no_and_follows_the_setting_when_empty(w):
    includes_tax(w)
    preview, _ = run_import(w, "Name,SKU / Code,Unit Price,Price includes tax\nA,PA,10,no\nB,PB,10,YES\nC,PC,10,\nD,PD,10,maybe\n")
    assert [product(w, c).tax_inclusive for c in ("PA", "PB", "PC")] == [False, True, True]
    bad = next(r for r in preview["rows"] if r["mapped_data"]["code"] == "PD")
    assert bad["status"] == "invalid" and "type yes or no, not 'maybe'" in " ".join(bad["errors"])


@pytest.mark.parametrize("setting", [True, False])
def test_321_a_file_without_the_column_follows_the_setting(w, setting):
    includes_tax(w, setting)
    run_import(w, "Name,SKU / Code,Unit Price\nA,PA,10\n")
    assert product(w, "PA").tax_inclusive is setting


def test_321_overwriting_leaves_the_product_alone_when_the_cell_is_empty(w):
    run_import(w, "Name,SKU / Code,Unit Price,Price includes tax\nA,PA,10,yes\n")
    run_import(w, "Name,SKU / Code,Unit Price,Price includes tax\nA,PA,12,\n", "overwrite")
    assert (product(w, "PA").tax_inclusive, float(product(w, "PA").default_price)) == (True, 12.0)


def test_321_the_template_and_the_export_carry_the_column(w):
    assert "Price Includes Tax" in w["client"].get(f"{P}/import/template?format=csv").text
    run_import(w, "Name,SKU / Code,Unit Price,Price includes tax\nA,PA,10,yes\n")
    text = w["client"].post(f"{P}/export", json={"format": "csv", "ids": [product(w, "PA").id]}).text
    head, row = [line.split(",") for line in text.splitlines()[:2]]
    assert row[head.index("Price Includes Tax")] == "yes"


def test_321_bulk_sets_only_my_products_and_is_audited(w, client_for):
    run_import(w, "Name,SKU / Code,Unit Price\nA,PA,10\nB,PB,10\n")
    other = make_organization(w["db"], code="OTH321")
    theirs = Product(organization_id=other.id, name="Theirs", code="T1", tax_inclusive=False)
    w["db"].add(theirs)
    w["db"].commit()
    a, b = product(w, "PA").id, product(w, "PB").id
    body = {"ids": [a, b, theirs.id], "tax_inclusive": True}
    assert client_for(w["checker"]).post(f"{P}/bulk-tax-inclusive", json=body).status_code == 403
    r = client_for(w["admin"]).post(f"{P}/bulk-tax-inclusive", json=body)
    assert r.status_code == 200 and r.json()["updated"] == [a, b] and [f["id"] for f in r.json()["failed"]] == [theirs.id]
    w["db"].expire_all()
    assert product(w, "PA").tax_inclusive and product(w, "PB").tax_inclusive and w["db"].get(Product, theirs.id).tax_inclusive is False
    log = w["db"].query(BillingAuditLog).filter_by(entity_type="Product", entity_id=a).order_by(BillingAuditLog.id.desc()).first()
    assert log.new_values == {"tax_inclusive": True} and log.actor_id == w["admin"].id


# ── 322 and 323 ────────────────────────────────────────────────────────────────────────────────────────────────

def test_322_new_products_start_with_the_setting_and_the_page_knows_when_one_differs(w):
    includes_tax(w)
    assert w["client"].get(f"{P}/next-code").json()["price_includes_tax_default"] is True
    ids = [w["client"].post(P, json={"name": n, "default_price": "10", **more}).json()["id"]
           for n, more in (("Follows", {}), ("Own choice", {"tax_inclusive": False}))]
    info = [w["client"].get(f"{P}/{i}/tax-info").json() for i in ids]
    assert [(i["price_includes_tax_default"], i["price_includes_tax_differs"]) for i in info] == [(True, False), (True, True)]


def tax(w, key):
    return w["client"].get(f"{P}/{w[key].id}/tax-info").json()


def seller(w):
    return w["db"].query(SellerLegalEntity).filter_by(organization_id=w["org"].id, country_code="GB").order_by(SellerLegalEntity.id).first()


def test_323_automatic_tax_shows_the_code_and_the_published_rate(w):
    uk = seller(w)
    for e in w["db"].query(SellerLegalEntity).filter_by(organization_id=w["org"].id):
        e.is_default = False
        e.is_active = e.id == uk.id
    w["db"].flush()
    uk.is_default, uk.tax_regime = True, EntityTaxRegime.GOVERNED
    w["db"].commit()
    assert tax(w, "DIG")["automatic_tax"]["text"] == "Set by automatic tax: DIG → 20% United Kingdom"
    assert tax(w, "RED")["automatic_tax"]["text"].endswith("RED → 5% United Kingdom")
    assert tax(w, "EXM")["automatic_tax"]["text"].endswith("EXM → Exempt, 0% United Kingdom")
    assert "no published rate" in tax(w, "GDS")["automatic_tax"]["text"]                        # goods: never a guessed rate
    assert tax(w, "DIG")["manual_rate_used"] is False
    new = w["client"].post(P, json={"name": "No code", "default_price": "10"}).json()["id"]
    assert "no approved tax code yet" in w["client"].get(f"{P}/{new}/tax-info").json()["automatic_tax"]["text"]


def code_of(w, code):
    from app.modules.tax.policy_service import active_code_set

    return next(c for c in active_code_set(w["db"]).codes if c.code == code)


def test_323_a_country_with_several_time_zones_still_shows_its_rate(w, monkeypatch):
    from app.modules.tax import product_tax_info, registry_service

    monkeypatch.setattr(registry_service, "jurisdiction_local_today", lambda _where: None)       # as for Australia
    assert product_tax_info.published_rate(w["db"], "GB", code_of(w, "DIG"))["rate"] == "20%"


def test_323_a_company_that_asked_to_move_counts_and_a_manual_one_does_not(w):
    uk = seller(w)
    for e in w["db"].query(SellerLegalEntity).filter_by(organization_id=w["org"].id):
        e.tax_regime = EntityTaxRegime.LEGACY_MANUAL
    w["DIG"].sold_by_entity_id = uk.id
    w["db"].commit()
    assert tax(w, "DIG")["automatic_tax"] is None and tax(w, "DIG")["manual_rate_used"] is True
    row = TenantRegimeMigration(organization_id=w["org"].id, seller_entity_id=uk.id, status="REQUESTED", effective_date=date(2027, 1, 1),
                                reason=WHY, requested_by=w["admin"].id, requested_at=w["db"].get(SellerLegalEntity, uk.id).created_at)
    w["db"].add(row)
    w["db"].commit()
    info = tax(w, "DIG")
    assert info["automatic_tax"]["started"] is False and "DIG → 20%" in info["automatic_tax"]["text"] and info["manual_rate_used"] is False
    listed = {e["id"]: e["automatic_tax"] for e in w["client"].get(f"{TAX}/legal-entities").json()["items"]}
    assert listed[uk.id] is True
    row.status = "REJECTED"
    w["db"].commit()
    assert tax(w, "DIG")["automatic_tax"] is None


def test_323_another_organizations_product_is_not_found(w, client_for):
    from app.modules.auth.models import User, UserRole

    other = make_organization(w["db"], code="OTH323")
    u = User(email="o323@example.com", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=other.id, first_name="O", last_name="O",
             is_active=True, is_verified=True)
    w["db"].add(u)
    w["db"].commit()
    assert client_for(u).get(f"{P}/{w['DIG'].id}/tax-info").status_code == 404


# ── 325 ────────────────────────────────────────────────────────────────────────────────────────────────────────

def replace(client, reg, content=TWO, reason="The first scan was cut off"):
    return client.post(f"{TAX}/registrations/{reg.id}/certificate/replace", files={"file": ("two.pdf", content, "application/pdf")}, data={"reason": reason})


def test_325_replace_keeps_the_old_file_and_records_both(w, client_for):
    reg, client = w["uk_reg"], w["client"]
    assert replace(client, reg).status_code == 400                                               # nothing to replace yet
    assert client.post(f"{TAX}/registrations/{reg.id}/evidence", files={"file": ("one.pdf", ONE, "application/pdf")}).status_code == 200
    first = reg.evidence_file_id
    assert replace(client, reg, reason="oops").status_code == 400
    assert replace(client, reg, content=ONE).status_code == 400                                   # the same file
    r = replace(client, reg)
    assert r.status_code == 200, r.text
    w["db"].expire_all()
    assert [(c["version"], c["filename"], c["current"], c["reason"]) for c in r.json()["certificates"]] == [
        (1, "one.pdf", False, None), (2, "two.pdf", True, "The first scan was cut off")]
    assert reg.evidence_file_id == first and w["db"].query(TaxEvidenceFile).count() == 2          # write-once record untouched, nothing deleted
    assert client.get(f"{TAX}/registrations/{reg.id}/evidence").content == TWO
    assert client.get(f"{TAX}/registrations/{reg.id}/certificates/1").content == ONE
    assert client.get(f"{TAX}/registrations/{reg.id}/certificates/3").status_code == 404
    log = w["db"].query(BillingAuditLog).filter_by(entity_type="EntityTaxRegistration", entity_id=reg.id).order_by(BillingAuditLog.id.desc()).first()
    old, new = log.old_values["certificate_replaced"], log.new_values["certificate_replaced"]
    assert (old["filename"], new["filename"], new["reason"]) == ("one.pdf", "two.pdf", "The first scan was cut off") and old["sha256"] != new["sha256"]
    assert client_for(w["checker"]).get(f"{TAX}/registrations/{reg.id}/certificates/1").status_code == 200
    assert replace(client_for(w["checker"]), reg, content=b"%PDF-1.4 third").status_code == 403


def test_325_another_organization_cannot_see_or_replace_it(w, client_for):
    from app.modules.auth.models import User, UserRole

    reg = w["uk_reg"]
    w["client"].post(f"{TAX}/registrations/{reg.id}/evidence", files={"file": ("one.pdf", ONE, "application/pdf")})
    other = make_organization(w["db"], code="OTH325")
    u = User(email="o325@example.com", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=other.id, first_name="O", last_name="O",
             is_active=True, is_verified=True)
    w["db"].add(u)
    w["db"].commit()
    client = client_for(u)
    assert replace(client, reg).status_code == 404 and client.get(f"{TAX}/registrations/{reg.id}/certificates/1").status_code == 404


def test_325_a_certificate_swapped_during_review_must_be_looked_at_again(w, client_for):
    reg = w["uk_reg"]
    w["client"].post(f"{TAX}/registrations/{reg.id}/evidence", files={"file": ("one.pdf", ONE, "application/pdf")})
    TenantTaxService(w["db"]).update_registration(w["org"].id, w["admin"].id, reg.id, notes="Changed")
    seen = card(w, reg)
    assert replace(w["client"], reg).status_code == 200
    url = f"/api/v1/approvals/registration/{reg.id}/approve"
    checker = client_for(w["checker"])
    assert checker.post(url, json={"reason": WHY, "version": seen["version"]}).status_code == 409
    now = card(w, reg)
    assert now["diff"][-1] == {"field": "Certificate", "old": None, "new": "two.pdf (replaced, version 2)"}
    assert checker.post(url, json={"reason": WHY, "version": now["version"]}).status_code == 200


# ── 326 and 327 ────────────────────────────────────────────────────────────────────────────────────────────────

def card(w, reg):
    w["db"].expire_all()
    return next(i for i in approval_advice.advise(w["db"], w["org"].id, inbox.collect(w["db"], w["org"].id)) if i["key"] == f"registration:{reg.id}")


def number_flags(w, reg):
    return [f["text"] for f in card(w, reg)["advice"]["flags"] if f["key"] == "number_check"]


def company(w, **values):
    e = w["db"].get(SellerLegalEntity, w["uk_reg"].seller_entity_id)
    for k, v in {"legal_name": "Fixture UK Limited", "address_line1": "1 Fixture Street", "city": "London", "postal_code": "SW1A 1AA", **values}.items():
        setattr(e, k, v)
    w["db"].commit()
    return e


def check(w, client, name="FIXTURE UK LTD", address="1 FIXTURE ST, LONDON, SW1A1AA", day="2026-12-20"):
    r = client.post(f"{TAX}/registrations/{w['uk_reg'].id}/number-check", files={"file": ("c.pdf", ONE, "application/pdf")},
                    data={"checked_on": day, "result": "valid", "name": name, "address": address})
    assert r.status_code == 200, r.text


def test_326_the_card_flags_a_missing_check_and_never_blocks(w, client_for):
    company(w)
    TenantTaxService(w["db"]).update_registration(w["org"].id, w["admin"].id, w["uk_reg"].id, notes="Changed")
    assert number_flags(w, w["uk_reg"]) == ["No number check recorded yet"]
    assert client_for(w["checker"]).post(f"/api/v1/approvals/registration/{w['uk_reg'].id}/approve", json={"reason": WHY}).status_code == 200


@pytest.mark.parametrize("name,address,starts", [
    ("FIXTURE UK LTD", "1 FIXTURE ST, LONDON, SW1A1AA", []),
    ("Another Trader Ltd", "1 Fixture Street, London, SW1A 1AA", ["Differs: name."]),
    ("Fixture UK Ltd", "9 Other Road, Leeds, LS1 1AA", ["Differs: address."]),
    ("Another Trader Ltd", "9 Other Road, Leeds, LS1 1AA", ["Differs: name.", "Differs: address."])])
def test_326_the_recorded_check_is_compared_with_the_company(w, name, address, starts):
    company(w)
    check(w, w["client"], name, address)
    advice = number_flags(w, w["uk_reg"])
    assert [a[:len(s)] for a, s in zip(advice, starts)] == starts and len(advice) == len(starts)


def test_326_an_abn_check_compares_only_the_state_and_postcode():
    e = SellerLegalEntity(country_code="AU", subdivision_code="AU-NSW", address_line1="5 Test Street", city="Sydney", postal_code="2000")
    assert not number_check._address_differs("AU", "NSW 2000", e)
    assert number_check._address_differs("AU", "VIC 2000", e) and number_check._address_differs("AU", "NSW 3000", e)


def test_327_the_name_as_hmrc_shows_it_is_one_audited_click(w, client_for):
    e = company(w)
    url = f"{TAX}/legal-entities/{e.id}"
    check(w, w["client"])
    assert w["client"].get(url).json()["name_as_checked"] is None                                 # not before it is approved
    TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["checker"].id, w["uk_reg"].id, approve=True, reason=WHY)
    w["db"].expire_all()
    client = client_for(w["admin"])
    assert client.get(url).json()["name_as_checked"] == {"name": "FIXTURE UK LTD", "place": "HMRC", "checked_on": "2026-12-20"}
    assert client.post(f"{url}/use-checked-name", json={"name": "Something Else Ltd"}).status_code == 400
    assert client_for(w["checker"]).post(f"{url}/use-checked-name", json={"name": "FIXTURE UK LTD"}).status_code == 403
    r = client_for(w["admin"]).post(f"{url}/use-checked-name", json={"name": "FIXTURE UK LTD"})
    assert r.status_code == 200 and r.json()["legal_name"] == "FIXTURE UK LTD" and r.json()["name_as_checked"] is None
    log = w["db"].query(BillingAuditLog).filter_by(entity_type="SellerLegalEntity", entity_id=e.id).order_by(BillingAuditLog.id.desc()).first()
    assert log.old_values["legal_name"] == "Fixture UK Limited" and "HMRC" in log.new_values["note"] and "2026-12-20" in log.new_values["note"]


def test_327_a_different_company_name_is_not_offered(w):
    e = company(w)
    check(w, w["client"], name="Another Trader Ltd")
    TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["checker"].id, w["uk_reg"].id, approve=True, reason=WHY)
    w["db"].expire_all()
    assert number_check.name_as_checked(w["db"].get(SellerLegalEntity, e.id)) is None
