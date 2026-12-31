"""Item 346: the company's address and the ones in My Organization and Billing Settings: the warning, the one-click copy, and what an
invoice really prints."""
import pytest

from app.modules.billing.models import BillingAuditLog, BillingConfiguration, Invoice
from app.modules.organizations.models import Organization
from app.modules.tax.models import SellerLegalEntity
from tests.privacy.test_uk_d8_full_journey import _no_entitlement_limit, b5_world, j, new_invoice, ok, save, set_up_uk, switch_on  # noqa: F401

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")
URL = "/api/v1/tax/address-copies"
OLD = dict(city="Bristol", state="Avon", postal_code="BS1 1AA", country="United Kingdom")


@pytest.fixture()
def s(j, client_for):  # noqa: F811
    """A UK company at 10 Fleet Street, London, EC4Y 1AA on automatic VAT; both other places still say Bristol."""
    made = set_up_uk(j, client_for)
    switch_on(j, client_for, made["eid"])
    db = j["db"]
    for e in db.query(SellerLegalEntity).filter_by(organization_id=j["org"].id):
        e.is_default = False
    db.flush()
    db.get(SellerLegalEntity, made["eid"]).is_default = True
    db.query(Organization).filter_by(id=j["org"].id).update({"address": "7 Old Wharf", **OLD})
    from app.modules.billing.services.settings_service import BillingConfigurationService

    BillingConfigurationService(db).get_configuration(j["org"].id)
    db.query(BillingConfiguration).filter_by(organization_id=j["org"].id).update({"address_line1": "8 Older Quay", "address_line2": "Floor 2", **OLD})
    db.commit()
    return made


def look(client):
    r = ok(client.get(URL))
    return r, {p["place"]: p for p in r["places"]}


def body(r, place):
    return {"place": place, "shown": r["address"], "current": next(p["address"] for p in r["places"] if p["place"] == place)}


def test_each_place_is_named_and_copied_by_its_own_click_with_its_own_audit_row(s, j, client_for):  # noqa: F811
    admin, db = client_for(j["admin"]), j["db"]
    r, places = look(admin)
    assert r["entity_id"] == s["eid"] and "10 Fleet Street, London" in r["address"] and set(places) == {"organization", "billing_settings"}
    assert "customers' invoices do not print it" in places["organization"]["used"]
    first = ok(admin.post(URL, json=body(r, "organization")))
    assert [p["place"] for p in first["places"]] == ["billing_settings"]                    # the other place waits for its own click
    db.expire_all()
    org = db.get(Organization, j["org"].id)
    assert (org.address, org.city, org.state, org.postal_code) == ("10 Fleet Street", "London", None, "EC4Y 1AA")
    log = db.query(BillingAuditLog).filter_by(entity_type="Organization", entity_id=org.id).order_by(BillingAuditLog.id.desc()).first()
    assert log.actor_id == j["admin"].id and log.old_values["city"] == "Bristol" and "copied from its company record" in log.new_values["note"]
    assert ok(admin.post(URL, json=body(first, "billing_settings")))["places"] == []
    db.expire_all()
    cfg = db.query(BillingConfiguration).filter_by(organization_id=j["org"].id).one()
    assert (cfg.address_line1, cfg.address_line2, cfg.city) == ("10 Fleet Street", None, "London")
    log = db.query(BillingAuditLog).filter_by(entity_type="BillingConfiguration", entity_id=cfg.id).order_by(BillingAuditLog.id.desc()).first()
    assert log.old_values["address_line1"] == "8 Older Quay" and log.actor_id == j["admin"].id


def test_only_an_org_admin_and_only_what_the_page_showed(s, j, client_for):  # noqa: F811
    r, _ = look(client_for(j["checker"]))                                                  # reading is allowed
    assert client_for(j["checker"]).post(URL, json=body(r, "organization")).status_code == 403
    admin = client_for(j["admin"])
    assert admin.post(URL, json={**body(r, "organization"), "shown": "1 Other Street"}).status_code == 400
    assert admin.post(URL, json={**body(r, "organization"), "current": "1 Other Street"}).status_code == 400
    assert admin.post(URL, json={**body(r, "organization"), "place": "customer"}).status_code == 422
    j["db"].expire_all()
    assert j["db"].get(Organization, j["org"].id).city == "Bristol"


def test_the_same_address_in_another_spelling_is_no_difference_and_another_country_is_never_copied(s, j, client_for):  # noqa: F811
    db, admin = j["db"], client_for(j["admin"])
    q = db.query(Organization).filter_by(id=j["org"].id)
    q.update({"address": "10 FLEET ST,\nLondon", "city": "london", "state": None, "postal_code": "ec4y1aa", "country": "United Kingdom"})
    db.commit()
    assert "organization" not in look(admin)[1]
    q.update({"country": "Australia"})
    db.commit()
    r, places = look(admin)
    assert places["organization"]["can_copy"] is False and admin.post(URL, json=body(r, "organization")).status_code == 400
    q.update({"address": None, "city": None, "postal_code": None, "country": "United Kingdom"})
    db.commit()
    assert look(admin)[1]["organization"]["address"] is None


def test_a_uk_invoice_prints_the_company_address_whatever_the_other_places_say(s, j, client_for):  # noqa: F811
    from app.modules.billing.services.pdf_service import generate_invoice_pdf
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from tests.test_uk_vat_documents import _text

    db, maker = j["db"], client_for(j["maker"])
    inv_id = new_invoice(j, maker, s["eid"], s["buyer"], s["saas"])
    save(maker, inv_id)
    db.expire_all()
    inv = db.get(Invoice, inv_id)
    pdf = lambda: _text(generate_invoice_pdf(inv, s["buyer"], inv.items, BillingConfigurationService(db).get_configuration(j["org"].id), db))  # noqa: E731
    text = pdf()
    assert "10 Fleet Street" in text and "Old Wharf" not in text and "Older Quay" not in text
    db.query(SellerLegalEntity).filter_by(id=s["eid"]).update({"address_line1": None})       # no street address of its own
    db.commit()
    text = pdf()
    assert "Older Quay" in text and "Old Wharf" not in text                                 # Billing Settings, still not My Organization
