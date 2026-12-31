"""Smart tax and go-live round, items 340 to 345: the "Ready to invoice" list, the check form's own facts and the suggested approval
reason, the address as HMRC shows it, the tax in words before an invoice is issued, an empty dry run, and the logo of a pilot company."""
import json
from datetime import date
from pathlib import Path

import pytest

from app.modules.billing.models import BillingAuditLog, BillingConfiguration
from app.modules.tax import finance_approvals_inbox as inbox, number_check, ready_to_invoice, tenant_migration as tm
from app.modules.tax.enums import EntityTaxRegime
from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.privacy.test_products_and_checks_321_327 import WHY, check, company, w  # noqa: F401
from tests.test_uk_b5_digital_pack import w as uk_world  # noqa: F401

TAX = "/api/v1/tax"
ADDRESS = "5 SAMPLE ROAD, LEEDS, LS1 4AP"


def row(client, e, key):
    r = client.get(f"{TAX}/ready-to-invoice", params={"entity_id": e.id})
    assert r.status_code == 200, r.text
    item = r.json()["items"][0]
    return next(x for x in item["rows"] if x["key"] == key), item


def approve(w, yes=True):  # noqa: F811
    TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["checker"].id, w["uk_reg"].id, approve=yes, reason=WHY)
    w["db"].expire_all()


# ── 340 ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_340_the_number_counts_only_once_its_check_is_approved(w, client_for):  # noqa: F811
    e = company(w)
    first, item = row(w["client"], e, "registration")
    assert (first["done"], first["required"], item["ready"]) == (False, True, False) and "HMRC" in first["detail"]
    check(w, w["client"])
    assert "waits for your Finance Approver" in row(w["client"], e, "registration")[0]["detail"]
    approve(w)
    done, _ = row(client_for(w["admin"]), e, "registration")
    assert done["done"] and done["detail"] == "HMRC check on 20 Dec 2026: valid."


def test_340_every_open_row_says_what_to_do_and_links_there(w):  # noqa: F811
    e = company(w)
    _, item = row(w["client"], e, "details")
    assert [r["key"] for r in item["rows"]] == ["details", "registration", "tax_codes", "tax", "customer", "emails", "certificate", "date", "logo", "cards"]
    assert [r["key"] for r in item["rows"] if r["required"]] == ["details", "registration", "tax_codes", "tax", "customer", "emails"]
    for r in item["rows"]:
        assert r["done"] or (r["detail"] and r["button"] and r["link"].startswith("/")), r
    assert item["blockers"] == sum(1 for r in item["rows"] if r["required"] and not r["done"])


def test_340_missing_details_are_named_and_a_placeholder_is_not_a_name(w):  # noqa: F811
    e = company(w)
    e.legal_name, e.city = "NA", None
    w["db"].commit()
    details, _ = row(w["client"], e, "details")
    assert not details["done"] and details["detail"] == 'Company name looks like a placeholder ("NA"). Missing: town or city.'


def test_340_manual_tax_needs_a_rate_and_no_tax_codes(w):  # noqa: F811
    from app.modules.billing.models import TaxRate, TaxType

    e = company(w)
    w["db"].query(SellerLegalEntity).filter_by(id=e.id).update({"tax_regime": EntityTaxRegime.LEGACY_MANUAL})
    w["db"].commit()
    assert row(w["client"], e, "tax")[0]["done"] is False and row(w["client"], e, "tax_codes")[0]["done"] is True
    w["db"].add(TaxRate(organization_id=w["org"].id, name="VAT", code="V20", jurisdiction="UK", rate=20, tax_type=list(TaxType)[0], effective_from=date(2020, 1, 1)))
    w["db"].commit()
    assert row(w["client"], e, "tax")[0]["done"] is True


def test_340_reading_it_changes_nothing_and_another_organization_sees_only_its_own(w, client_for):  # noqa: F811
    from tests.conftest import make_organization
    from tests.privacy.test_idor_r314 import _user

    e = company(w)
    before = w["db"].query(BillingAuditLog).count()
    row(w["client"], e, "tax")
    assert w["db"].query(BillingAuditLog).count() == before
    other = make_organization(w["db"], code="OTHER", name="Other")
    from app.modules.auth.models import UserRole

    theirs = client_for(_user(w["db"], other, UserRole.ORG_ADMIN, "o")).get(f"{TAX}/ready-to-invoice", params={"entity_id": e.id})
    assert theirs.status_code == 200 and theirs.json()["items"] == []


def test_340_the_date_is_confirmed_by_a_person_and_only_for_this_certificate(w, client_for):  # noqa: F811
    e, url = company(w), f"{TAX}/registrations/{w['uk_reg'].id}"
    assert w["client"].post(f"{url}/date-confirmed").status_code == 400                                # nothing to compare it with
    r = w["client"].post(f"{url}/evidence", files={"file": ("c.pdf", b"%PDF-1.4 certificate", "application/pdf")})
    assert r.status_code < 300, r.text
    assert row(w["client"], e, "certificate")[0]["done"] and not row(w["client"], e, "date")[0]["done"]
    assert client_for(w["checker"]).post(f"{url}/date-confirmed").status_code == 403
    client = client_for(w["admin"])
    assert client.post(f"{url}/date-confirmed").json()["date_confirmed_at"]
    client.post(f"{url}/date-confirmed")
    assert w["db"].query(BillingAuditLog).filter_by(entity_type="RegistrationDateCheck").count() == 1   # a second click adds nothing
    assert row(client, e, "date")[0]["done"]
    w["db"].query(EntityTaxRegistration).filter_by(id=w["uk_reg"].id).update({"valid_from": date(2025, 6, 1)})
    w["db"].commit()
    assert not row(client, e, "date")[0]["done"]                                                        # another date: not confirmed


# ── 341 ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_341_the_form_gets_what_the_app_knows_and_only_for_who_records_it(w, client_for):  # noqa: F811
    from tests.privacy.test_idor_r314 import _user
    from app.modules.auth.models import UserRole

    company(w)
    url = f"{TAX}/registrations/{w['uk_reg'].id}/number-check/expected"
    r = w["client"].get(url)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    said = r.json()
    assert said["checker_url"] == "https://www.gov.uk/check-uk-vat-number" and said["address"].endswith("SW1A 1AA")
    assert said["number"] == w["uk_reg"].registration_number and said["name"] == "Fixture UK Limited"
    assert client_for(w["checker"]).get(url).status_code == 200
    assert client_for(_user(w["db"], w["org"], UserRole.BILLING_ADMIN, "z")).get(url).status_code == 403


CASES = json.loads((Path(__file__).parents[3] / "frontend/src/modules/tax-governance/numberMatch.cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["shown"][:30])
def test_341_the_form_and_the_server_agree_on_what_matches(case):
    """The same cases run against the form's own comparison (numberMatch.test.js)."""
    k = case["known"]
    if case["field"] == "name":
        got = number_check._words(case["shown"]) == number_check._words(k["name"])
    else:
        line, city = (k["needed"] + ["", ""])[:2]
        got = not number_check._address_differs(k["country"], case["shown"], SellerLegalEntity(
            country_code=k["country"], subdivision_code=k["state"], postal_code=k["postcode"], address_line1=line, city=city))
    assert got is case["same"]


@pytest.mark.parametrize("name,address,ends", [
    ("FIXTURE UK LTD", "1 FIXTURE ST, LONDON, SW1A1AA", "valid; name and address match the company record."),
    ("FIXTURE UK LTD", ADDRESS, "valid; name matches the company record, but the address differs."),
    ("Another Trader Ltd", ADDRESS, "valid; the name and address differ from the company record.")])
def test_341_the_approver_is_offered_a_reason_from_the_check(w, client_for, name, address, ends):  # noqa: F811
    company(w)
    check(w, w["client"], name, address)
    r = client_for(w["checker"]).get("/api/v1/reason-help", params={"action": "approve", "type": "registration", "id": w["uk_reg"].id})
    assert r.status_code == 200, r.text
    assert r.json()["suggestion"] == f"HMRC check on 20 Dec 2026: {ends}"


# ── 342 ────────────────────────────────────────────────────────────────────────────────────────────────────────

BODY = {"shown": ADDRESS, "address_line1": "5 Sample Road", "city": "Leeds", "postal_code": "LS1 4AP", "reason": "We moved to Leeds in May"}


def test_342_the_address_is_offered_after_approval_and_saved_with_a_reason(w, client_for):  # noqa: F811
    e, url = company(w), f"{TAX}/legal-entities/{company(w).id}"
    check(w, w["client"], address=ADDRESS)
    assert w["client"].get(url).json()["address_as_checked"] is None                                    # the check still waits
    approve(w)
    admin = client_for(w["admin"])
    offer = admin.get(url).json()
    assert offer["address_as_checked"]["address"] == ADDRESS and "20 Dec 2026" in offer["address_as_checked"]["reason"]
    body = {**BODY, "expected_version": offer["version"]}
    post = lambda c, **over: c.post(f"{url}/use-checked-address", json={**body, **over})  # noqa: E731
    assert post(client_for(w["checker"])).status_code == 403
    admin = client_for(w["admin"])
    assert post(admin, reason="moved").status_code == 400
    assert post(admin, shown="1 Other Street").status_code == 400
    assert post(admin, address_line1="99 Another Road").status_code == 400                              # not what HMRC shows
    assert post(admin, expected_version=offer["version"] + 5).status_code == 400
    r = post(admin)
    assert r.status_code == 200, r.text
    assert (r.json()["city"], r.json()["address_as_checked"]) == ("Leeds", None)
    log = w["db"].query(BillingAuditLog).filter_by(entity_type="SellerLegalEntity", entity_id=e.id).order_by(BillingAuditLog.id.desc()).first()
    assert log.actor_id == w["admin"].id and log.old_values["city"] == "London" and log.new_values["note"].startswith("We moved to Leeds in May (")


def test_342_the_same_address_in_another_spelling_is_not_offered(w):  # noqa: F811
    e = company(w)
    check(w, w["client"], address="1 FIXTURE ST, LONDON, SW1A1AA")
    approve(w)
    assert number_check.address_as_checked(w["db"].get(SellerLegalEntity, e.id)) is None


# ── 344 ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_344_an_empty_dry_run_says_why_and_a_full_one_keeps_its_figures():
    assert tm.dry_run_words({"checked": 0, "differ": 0, "not_determined": 0}) == "No invoices yet, so there's nothing to compare. Moving now is safe."
    assert tm.dry_run_words({"checked": 3, "differ": 1, "not_determined": 0}).startswith("3 checked, 1 with a different tax")


# ── 345 ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_345_pilot_readiness_names_the_logo_of_each_pilot_company(w, monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    from app.modules.tax import pilot_service as ps

    db, org = w["db"], w["org"].id
    monkeypatch.setattr(ps, "_pilot_scopes", lambda _db, _c: [SimpleNamespace(id=1)])
    monkeypatch.setattr(ps, "list_pilot_tenants", lambda _db, _s, named: [{"organization_id": org, "organization_name": "Pilot"}])
    c = db.query(BillingConfiguration).filter_by(organization_id=org).first()
    if c is None:
        from app.modules.billing.services import BillingConfigurationService

        c = BillingConfigurationService(db).get_configuration(org)
    kind = lambda url: (setattr(c, "logo_url", url), db.commit(), db.expire_all(), ps.pilot_logos(db, "UK")[0])[3]  # noqa: E731
    assert kind(None)["kind"] == "none"
    typed = kind("https://example.com/logo.png")
    assert (typed["kind"], typed["url"]) == ("link", None)                                              # staff never load another site's picture
    ours = kind("/api/v1/public/logos/" + "a" * 43)
    assert ours["kind"] == "uploaded" and ours["url"].endswith("a" * 43) and ours["url"].startswith("http")
    assert ready_to_invoice._logos(db, org, c)[0]["uploaded"] is True
