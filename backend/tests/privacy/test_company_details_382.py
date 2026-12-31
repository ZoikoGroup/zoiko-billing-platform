"""Item 382: company details are typed once; My Organization, Billing Settings and the company record are saved together. Made-up data."""
import pytest

from app.modules.auth.models import UserRole
from app.modules.billing.models import BillingAuditLog, BillingConfiguration
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.organizations import company_details as cd
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.models import SellerLegalEntity
from tests.conftest import make_organization
from tests.test_tax_phase3b_packs import _user

ME, CONFIG, DETAILS = "/api/organizations/me", "/billing/settings/config", "/api/organizations/me/company-details"
SAME = {"organization_name": "Albion Ltd", "legal_name": "Albion Trading Ltd", "registration_number": "09446231", "tax_no": "GB123456789",
        "phone": "+442079460000", "website": "https://albion.example.com", "address": "1 High Street", "city": "Leeds", "postal_code": "LS1 1AA",
        "country": "United Kingdom", "email": "office@example.com"}


@pytest.fixture()
def co(db_session):
    """One UK organization whose three records agree, an Org Admin and a Billing Admin."""
    db = db_session
    org = make_organization(db, code="ALB382", name="Albion Ltd")
    for k, v in SAME.items():
        setattr(org, k, v)
    out = {"db": db, "org": org, "admin": _user(db, "a@alb382.example", UserRole.ORG_ADMIN, org.id), "billing": _user(db, "b@alb382.example", UserRole.BILLING_ADMIN, org.id)}
    db.flush()
    out["entity"] = LegalEntityService(db).ensure_default_entity(org.id)
    db.query(BillingConfiguration).filter_by(organization_id=org.id).delete()
    db.commit()
    out["cfg"] = BillingConfigurationService(db).get_configuration(org.id)
    e = out["entity"]
    e.display_name, e.address_line1, e.city, e.postal_code, e.contact_phone = "Albion Ltd", "1 High Street", "Leeds", "LS1 1AA", "+442079460000"
    e.registration_number, e.primary_tax_id, e.country_code = "09446231", "GB123456789", "GB"
    db.commit()
    return out


def _ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def _rows(co, since=0):
    co["db"].expire_all()
    return co["db"].query(BillingAuditLog).filter(BillingAuditLog.organization_id == co["org"].id, BillingAuditLog.id > since).order_by(BillingAuditLog.id).all()


def _last(co):
    return max([a.id for a in _rows(co)], default=0)


def test_nothing_differs_when_the_three_agree(co, client_for):
    assert _ok(client_for(co["admin"]).get(DETAILS))["fields"] == []


def test_a_save_in_my_organization_reaches_the_other_two_with_one_audit_row(co, client_for):
    since = _last(co)
    _ok(client_for(co["admin"]).put(ME, json={"organization_name": "Albion Group Ltd", "phone": "+442079460999", "website": "https://group.example.com",
                                              "address": "9 New Street", "city": "York", "postal_code": "YO1 7HH", "registration_number": "12345678", "email": SAME["email"]}))
    rows = _rows(co, since)
    e, c = co["entity"], co["cfg"]
    assert (e.display_name, e.contact_phone, e.address_line1, e.city, e.postal_code, e.registration_number) == (
        "Albion Group Ltd", "+442079460999", "9 New Street", "York", "YO1 7HH", "12345678")
    assert (c.company_name, c.billing_phone, c.website, c.address_line1, c.city, c.postal_code, c.business_registration_number) == (
        "Albion Group Ltd", "+442079460999", "https://group.example.com", "9 New Street", "York", "YO1 7HH", "12345678")
    assert len(rows) == 1 and rows[0].entity_type == "Organization"
    assert set(rows[0].new_values["also_updated"]) == {"Billing Settings", "Company record"}
    assert e.legal_name == "Albion Trading Ltd"                                        # not part of this save


def test_a_save_in_billing_settings_reaches_the_other_two(co, client_for):
    since = _last(co)
    _ok(client_for(co["admin"]).put(CONFIG, json={"company_name": "Albion UK", "vat_number": "GB987654321", "city": "Hull", "invoice_footer": "Thank you"}))
    rows = _rows(co, since)
    assert (co["org"].organization_name, co["org"].tax_no, co["org"].city, co["org"].address) == ("Albion UK", "GB987654321", "Hull", "1 High Street")
    assert (co["entity"].display_name, co["entity"].primary_tax_id, co["entity"].city) == ("Albion UK", "GB987654321", "Hull")
    assert co["cfg"].tax_number == "GB987654321"                                       # both boxes of the same number
    assert [r.entity_type for r in rows] == ["BillingConfiguration"] and "GB987654321" not in str(rows[0].new_values)


def test_a_save_of_the_company_record_reaches_the_other_two(co, client_for):
    since = _last(co)
    _ok(client_for(co["admin"]).patch(f"/api/v1/tax/legal-entities/{co['entity'].id}", json={"legal_name": "Albion Holdings Ltd", "address_line1": "2 Low Road", "address_line2": "Floor 3"}))
    rows = _rows(co, since)
    assert (co["org"].legal_name, co["org"].address) == ("Albion Holdings Ltd", "2 Low Road, Floor 3")
    assert (co["cfg"].address_line1, co["cfg"].address_line2) == ("2 Low Road", "Floor 3")
    assert [r.entity_type for r in rows] == ["SellerLegalEntity"]


def test_a_value_that_already_differs_is_never_overwritten_silently(co, client_for):
    co["cfg"].company_name, co["cfg"].address_line1 = "Albion Shop", "77 Side Street"
    co["db"].commit()
    admin = client_for(co["admin"])
    _ok(admin.put(ME, json={"organization_name": "Albion Group Ltd", "city": "York", "email": SAME["email"]}))
    _rows(co)
    assert (co["cfg"].company_name, co["cfg"].address_line1, co["cfg"].city) == ("Albion Shop", "77 Side Street", "Leeds")
    assert (co["entity"].display_name, co["entity"].city) == ("Albion Group Ltd", "York")
    shown = _ok(admin.get(DETAILS))
    assert [f["key"] for f in shown["fields"]] == ["name", "address"]
    assert [o["places"] for o in shown["fields"][0]["options"]] == [["My Organization", "Company record"], ["Billing Settings"]]
    since = _last(co)
    after = _ok(admin.post(DETAILS, json={"version": shown["version"], "choices": {"name": 1, "address": 0}}))
    assert after["fields"] == []
    rows = _rows(co, since)
    assert (co["org"].organization_name, co["entity"].display_name, co["cfg"].address_line1, co["cfg"].city) == ("Albion Shop", "Albion Shop", "1 High Street", "York")
    assert len(rows) == 1 and rows[0].old_values["Billing Settings: address line1"] == "77 Side Street"
    assert admin.post(DETAILS, json={"version": shown["version"], "choices": {"name": 0}}).status_code == 409


def test_an_empty_place_is_filled_and_the_registered_legal_name_is_never_cleared(co, client_for):
    co["cfg"].website = None
    co["db"].commit()
    _ok(client_for(co["admin"]).put(ME, json={"website": "https://new.example.com", "legal_name": "", "email": SAME["email"]}))
    _rows(co)
    assert co["cfg"].website == "https://new.example.com" and co["entity"].legal_name == "Albion Trading Ltd"


def test_a_company_in_another_country_keeps_its_own_details(co, client_for):
    other = LegalEntityService(co["db"]).create_entity(co["org"].id, co["admin"].id, entity_code="AU1", legal_name="Albion Pty Ltd", country_code="AU",
                                                       address_line1="1 George Street", city="Sydney", postal_code="2000")
    admin = client_for(co["admin"])
    _ok(admin.put(ME, json={"organization_name": "Albion Group Ltd", "city": "York", "email": SAME["email"]}))
    _ok(admin.patch(f"/api/v1/tax/legal-entities/{other.id}", json={"city": "Melbourne", "contact_phone": "+61290000000"}))
    _rows(co)
    assert (other.legal_name, other.city) == ("Albion Pty Ltd", "Melbourne") and (co["org"].city, co["org"].phone) == ("York", SAME["phone"])
    assert _ok(admin.get(DETAILS))["fields"] == []


def test_a_billing_admin_reads_the_details_and_changes_only_the_other_settings(co, client_for):
    billing = client_for(co["billing"])
    form = {"company_name": "Albion Ltd", "city": "Leeds", "website": SAME["website"], "billing_phone": SAME["phone"], "invoice_footer": "Thanks"}
    _ok(billing.put(CONFIG, json=form))                                                # the form sends every box back
    _rows(co)
    assert co["cfg"].invoice_footer == "Thanks"
    r = billing.put(CONFIG, json={**form, "company_name": "Mine", "invoice_footer": "Changed"})
    assert r.status_code == 403 and "company name" in r.text
    _rows(co)
    assert (co["cfg"].company_name, co["org"].organization_name, co["cfg"].invoice_footer) == ("Albion Ltd", "Albion Ltd", "Thanks")
    assert billing.get(DETAILS).status_code == 200
    assert billing.post(DETAILS, json={"version": "x", "choices": {"name": 0}}).status_code == 403
    assert billing.post(CONFIG + "/reset").status_code == 200                          # a reset keeps the company's details
    co["db"].expire_all()
    cfg = co["db"].query(BillingConfiguration).filter_by(organization_id=co["org"].id).one()
    assert (cfg.company_name, cfg.city, cfg.vat_number or cfg.tax_number, cfg.invoice_footer) == ("Albion Ltd", "Leeds", "GB123456789", None)


def test_the_lock_of_a_registered_number_holds_in_billing_settings_too(co, client_for, monkeypatch):
    monkeypatch.setattr("app.modules.tax.number_fill.from_registration", lambda entity: True)
    r = client_for(co["admin"]).put(CONFIG, json={"vat_number": "GB987654321", "invoice_footer": "No"})
    assert r.status_code == 400 and "comes from the company's registration" in r.text
    _rows(co)
    assert (co["org"].tax_no, co["cfg"].invoice_footer) == ("GB123456789", None)


def test_all_or_nothing(co, client_for):
    """A phone that is too long for one place is refused, and no place changes."""
    r = client_for(co["admin"]).put(ME, json={"legal_name": "New Legal Ltd", "organization_name": "Albion Group Ltd", "address": "x" * 300, "email": SAME["email"]})
    assert r.status_code == 400 and "too long" in r.text
    co["db"].rollback()
    _rows(co)
    assert (co["org"].organization_name, co["entity"].legal_name, co["cfg"].company_name) == ("Albion Ltd", "Albion Trading Ltd", "Albion Ltd")


def test_another_organization_is_never_read_or_written(co, client_for, db_session):
    other = make_organization(db_session, code="OTH382", name="Other Ltd")
    theirs = _user(db_session, "a@oth382.example", UserRole.ORG_ADMIN, other.id)
    db_session.commit()
    shown = _ok(client_for(theirs).get(DETAILS))
    assert "Albion" not in str(shown)
    _ok(client_for(theirs).put(ME, json={"organization_name": "Other Group", "email": "o@example.com"}))
    _rows(co)
    assert co["org"].organization_name == "Albion Ltd" and co["entity"].display_name == "Albion Ltd"


def test_tax_numbers_are_masked_and_only_the_registered_one_can_be_chosen(co, client_for, monkeypatch):
    co["cfg"].vat_number = "GB987654321"
    co["db"].commit()
    admin = client_for(co["admin"])
    assert "987654321" not in admin.get(DETAILS).text and "123456789" not in admin.get(DETAILS).text
    monkeypatch.setattr("app.modules.tax.number_fill.from_registration", lambda entity: True)
    shown = _ok(admin.get(DETAILS))
    assert [o["can_choose"] for o in shown["fields"][0]["options"]] == [True, False]
    assert admin.post(DETAILS, json={"version": shown["version"], "choices": {"tax_number": 1}}).status_code == 400
    _ok(admin.post(DETAILS, json={"version": shown["version"], "choices": {"tax_number": 0}}))
    _rows(co)
    assert co["cfg"].vat_number == "GB123456789"
    assert co["db"].query(SellerLegalEntity).filter_by(organization_id=co["org"].id).count() == 1 and cd.PLACES


def test_a_place_without_an_address_is_offered_the_one_that_exists(co, client_for):
    for k in ("address", "city", "state", "postal_code"):
        setattr(co["org"], k, None)
    co["db"].commit()
    admin = client_for(co["admin"])
    shown = _ok(admin.get(DETAILS))
    assert [(f["key"], len(f["options"]), f["empty"]) for f in shown["fields"]] == [("address", 1, ["My Organization"])]
    assert _ok(admin.post(DETAILS, json={"version": shown["version"], "choices": {"address": 0}}))["fields"] == []
    _rows(co)
    assert (co["org"].address, co["org"].city) == ("1 High Street", "Leeds")


def test_a_tax_number_never_fills_an_empty_box_so_no_document_prints_it_twice(co, client_for):
    co["org"].tax_no, co["entity"].primary_tax_id, co["cfg"].vat_number, co["cfg"].tax_number = None, None, None, "GB123456789"
    co["db"].commit()
    _ok(client_for(co["admin"]).put(CONFIG, json={"tax_number": "GB987654321"}))
    _rows(co)
    assert (co["cfg"].tax_number, co["cfg"].vat_number, co["org"].tax_no, co["entity"].primary_tax_id) == ("GB987654321", None, None, None)
