"""India B5 (30 Dec 2026): step 6 of docs/tax/IN_PRODUCTION_SETUP.md through the real endpoints, as test_au_full_journey.py
is for Australia. "Set up a country" does not offer India, so the company uses the separate Tax governance pages.
Sources, rates, rule pack version 2 and the markets are published in this test database only. There is no SGST rate: no
State notification is in the source register."""
from datetime import timedelta
from decimal import Decimal

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole
from app.modules.billing.models import CreditNote, Invoice, InvoiceStatus
from app.modules.billing.services.pdf_service import generate_credit_note_pdf, generate_debit_note_pdf, generate_invoice_pdf
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax.india_gst import gstin_check_char
from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity
from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition
from app.modules.tax.registry_seed import seed_registry
from tests import test_in_production_setup as setup
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_uk_d8_full_journey import (  # noqa: F401
    INV, SALE_TYPES, T, TODAY, _customer, _held, _no_entitlement_limit, _product, new_invoice, ok, save, switch_on,
)
from tests.test_tax_phase3b_packs import build_world
from tests.test_uk_vat_documents import _text

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")        # reporting-currency conversion only
D = Decimal
WHY = {"reason": "checked and agreed"}


ELECTRONIC = "This is a computer-generated document issued electronically"


def made_up_gstin(state, pan="AAAAA0000A"):
    """Made up for the test organization: a State code, an invented PAN, and the right check character."""
    first = f"{state}{pan}1Z"
    return first + gstin_check_char(first)


@pytest.fixture()
def j(db_session, monkeypatch):
    for gate in ("TAX_RETRO_PREVIEW_REQUIRED", "TAX_REGRESSION_REQUIRED"):
        monkeypatch.setattr(settings, gate, True)
    monkeypatch.setattr(settings, "TAX_RULE_PACK_RETENTION_REQUIRED", False)      # version 2 is not in retention.json yet
    monkeypatch.setattr(settings, "TENANT_REGIME_MIGRATION", True)
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)         # MFA step-up: covered elsewhere
    w = build_world(db_session, org_code="INJ")
    seed_registry(db_session)
    db_session.commit()
    src = setup.sources(db_session, w["reviewer"])
    for code, percent, ref in setup.RATES:
        setup.rate(db_session, w["reviewer"], w["publisher"], code, percent, src[ref])
    svc, row = setup.pack(db_session, w["reviewer"], w["publisher"])
    svc.publish(actor_id=w["publisher"].id, version_id=row.id, reason=setup.WHY)
    setup.markets(db_session, w["reviewer"], w["publisher"])
    w["tta"] = make_super_admin(db_session, "tta@in.example", PlatformRole.TENANT_TAX_APPROVER)
    db_session.commit()
    return w


def company(j, client_for, *, code="IN1", state="CH", number="04", city="Chandigarh", pin="160017", series=None):
    as_ = lambda who: client_for(j[who])           # noqa: E731
    db = j["db"]
    eid = ok(as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": code, "legal_name": f"Test India {code} Pvt Ltd", "country_code": "IN", "subdivision_code": state,
        "address_line1": "1 Sample Road", "city": city, "postal_code": pin,
        "primary_tax_id": made_up_gstin(number), "primary_tax_id_type": "GSTIN"}), 201)["id"]
    gst = db.query(TaxTypeDefinition).filter_by(code="GST").one().id
    reg = ok(as_("admin").post(f"{T}/registrations", json={
        "seller_entity_id": eid, "country_code": "IN", "tax_type_id": gst,
        "registration_number": made_up_gstin(number), "valid_from": "2026-04-01"}), 201)
    # Since #251: the GSTIN waits for the organization's Finance Approver, from this page too.
    db.expire_all()
    assert db.get(EntityTaxRegistration, reg["id"]).status.name != "ACTIVE", reg
    ok(as_("checker").post(f"{T}/registrations/{reg['id']}/check/approve", json=WHY))
    if series:
        ok(as_("admin").put(f"{T}/legal-entities/{eid}/numbering", json=series))
    india = db.query(TaxJurisdiction).filter_by(code="IN").one().id
    for sale in SALE_TYPES:
        a = ok(as_("admin").post(f"{T}/activations", json={
            "seller_entity_id": eid, "jurisdiction_id": india, "tax_type_id": gst, "transaction_class": sale,
            "mode": "NATIVE_RULEPACK_APPROVED", "effective_from": "2026-04-01", "registration_id": reg["id"]}), 201)
        ok(as_("tta").post(f"{T}/activations/{a['id']}/approve", json=WHY))       # straight to Zoiko (since #250)
    return eid


def product(j, client_for, code="SAASIN", sac="998314"):
    p = _product(j, code, "SaaS plan")
    p.default_price, p.gst_vat_group = 1000, sac                 # the product form's own HSN/SAC box is what the PDF prints
    j["db"].commit()
    dig = next(c for c in ok(client_for(j["maker"]).get(f"{T}/country-setup/tax-codes"))["items"] if c["code"] == "DIG")
    c = ok(client_for(j["maker"]).post(f"{T}/product-classifications", json={
        "product_id": p.id, "tax_code_id": dig["tax_code_id"], **({"hsn_sac_code": sac} if sac else {})}), 201)
    ok(client_for(j["checker"]).post(f"{T}/product-classifications/{c['id']}/approve", json=WHY))
    return p


def gstin(j, client_for, customer, state, checked=True):
    """The customer's GSTIN as tax evidence, and the result of a person's check on the GST portal."""
    row = ok(client_for(j["maker"]).post(f"{T}/customers/{customer.id}/tax-ids", json={
        "value": made_up_gstin(state), "id_type": "GSTIN", "country_code": "IN"}), 201)
    if checked:
        ok(client_for(j["maker"]).post(f"{T}/tax-ids/{row['id']}/verification", json={
            "status": "VERIFIED", "method": "Checked by a person on the official GST portal", "response": {"result": "VERIFIED"}}))
    return row["id"]


def buyer(j, client_for, name, state=None, pin=None, country="IN"):
    c = _customer(j, name, country="India" if country == "IN" else "Singapore")
    if state or country != "IN":
        ok(client_for(j["maker"]).post(f"{T}/customers/{c.id}/tax-addresses", json={
            "role": "BILLING", "country_code": country, "subdivision_code": state, "postal_code": pin, "line1": "5 Sample Road"}), 201)
    return c


@pytest.fixture()
def live(j, client_for):
    eid = company(j, client_for)
    saas = product(j, client_for)
    switch_on(j, client_for, eid)
    return {"eid": eid, "saas": saas}


def _cfg(j):
    """Settings > Tax, as the page says: the tax label is GST. The default label is VAT."""
    cfg = BillingConfigurationService(j["db"]).get_configuration(j["org"].id)
    cfg.tax_label, cfg.document_prefs_applied = "GST", True
    j["db"].commit()
    return cfg


def issue(j, client_for, live, customer):
    maker = client_for(j["maker"])
    inv_id = new_invoice(j, maker, live["eid"], customer, live["saas"], currency="INR", price="1000")
    assert save(maker, inv_id)["quote"]["status"] == "QUOTED"
    ok(maker.post(f"{INV}/{inv_id}/finalize"))
    j["db"].expire_all()
    return j["db"].get(Invoice, inv_id)


def documents(j, client_for, live, name, state, pin, registered=None):
    """One issued invoice and its full credit note, with the text of both PDFs."""
    db = j["db"]
    customer = buyer(j, client_for, name, state, pin)
    if registered:
        gstin(j, client_for, customer, registered)
    inv = issue(j, client_for, live, customer)
    text = lambda pdf: " ".join(_text(pdf).split())                               # noqa: E731
    invoice = text(generate_invoice_pdf(inv, customer, inv.items, _cfg(j), db))
    lines = [{"invoice_item_id": i.id, "fraction": "1"} for i in inv.items]
    ok(client_for(j["maker"]).post(f"{T}/invoices/{inv.id}/credit-notes", json={"lines": lines, "reason": "Order cancelled"}), 201)
    db.expire_all()
    cn = db.query(CreditNote).filter(CreditNote.invoice_id == inv.id).one()
    return inv, invoice, cn, text(generate_credit_note_pdf(cn, customer, _cfg(j), db=db))


SPLIT = {"KA": ["IGST 18% INR 180.00"], "CH": ["CGST 9% INR 90.00", "UTGST 9% INR 90.00"]}
PLACE = {"KA": "Karnataka (29)", "CH": "Chandigarh (04)"}


@pytest.mark.parametrize("name,state,pin", [("Bengaluru Buyer", "KA", "560001"), ("Chandigarh Buyer", "CH", "160022")])
def test_an_invoice_and_its_credit_note(j, client_for, live, name, state, pin):
    """Rules 46 and 53(1A), for a registered buyer in another State and in the seller's own Union territory."""
    number = {"KA": "29", "CH": "04"}[state]
    inv, invoice, cn, credit = documents(j, client_for, live, name, state, pin, registered=number)
    assert inv.status == InvoiceStatus.SENT and (inv.tax_amount, inv.total_amount) == (D("180.00"), D("1180.00"))
    assert inv.invoice_number.startswith("IV/") and len(inv.invoice_number) <= 16 and len(cn.credit_note_number) <= 16
    assert cn.tax_amount == D("180.00")
    for item in ("Tax Invoice", "Test India IN1 Pvt Ltd", f"GSTIN: {made_up_gstin('04')}", name, f"GSTIN: {made_up_gstin(number)}",
                 "998314", "INR 1,180.00", "Place of supply", PLACE[state], "Tax payable on reverse charge No", *SPLIT[state]):
        assert item in invoice, item
    for item in ("Credit Note", made_up_gstin("04"), f"GSTIN: {made_up_gstin(number)}", inv.invoice_number, PLACE[state], "18%",
                 "INR 1,000.00", *SPLIT[state]):
        assert item in credit, item
    assert ELECTRONIC in invoice and ELECTRONIC in credit and "Authorized Signatory" not in invoice
    assert "State:" not in invoice and "State:" not in credit                       # only an unregistered buyer's
    assert "VAT" not in invoice and "VAT" not in credit
    assert ("IGST" in invoice) == ("IGST" in credit) == (state == "KA")


def test_an_unregistered_buyer_gets_the_state_and_its_code(j, client_for, live):
    """Rule 46(e) and (f), rule 53(1A)(f)."""
    _, invoice, _, credit = documents(j, client_for, live, "Mysuru Buyer", "KA", "570001")
    for text in (invoice, credit):
        assert "State: Karnataka (29)" in text and "GSTIN: 29" not in text


def test_settings_cannot_hide_what_the_tax_invoice_must_show(j, client_for, live):
    customer = buyer(j, client_for, "Mysuru Buyer", "KA", "570001")
    inv, cfg = issue(j, client_for, live, customer), _cfg(j)
    cfg.tax_label, cfg.show_tax_breakdown = "VAT", False
    j["db"].commit()
    text = " ".join(_text(generate_invoice_pdf(inv, customer, inv.items, cfg, j["db"])).split())
    assert "IGST 18% INR 180.00" in text and "998314" in text and "VAT" not in text


def test_the_state_of_the_gstin_decides_and_the_invoice_page_flags_it(j, client_for, live):
    """Decision 1: GSTIN in Karnataka, address in Chandigarh, seller in Chandigarh."""
    maker, customer = client_for(j["maker"]), buyer(j, client_for, "Two Place Buyer", "CH", "160022")
    row = gstin(j, client_for, customer, "29", checked=False)
    inv_id = new_invoice(j, maker, live["eid"], customer, live["saas"], currency="INR", price="1000")
    assert "GSTIN is not verified" in _held(j, client_for, inv_id)
    ok(maker.post(f"{T}/tax-ids/{row}/verification", json={
        "status": "VERIFIED", "method": "Checked by a person on the official GST portal", "response": {"result": "VERIFIED"}}))
    inv = issue(j, client_for, live, customer)
    notes = [w["message"] for w in ok(maker.get(f"{T}/invoices/{inv.id}/tax-summary"))["warnings"] if w["code"] == "PLACE_OF_SUPPLY_REVIEW"]
    assert len(notes) == 1 and "registered in Karnataka" in notes[0] and "address is in Chandigarh" in notes[0]
    text = " ".join(_text(generate_invoice_pdf(inv, customer, inv.items, _cfg(j), j["db"])).split())
    assert "IGST 18% INR 180.00" in text and "Karnataka (29)" in text and "UTGST" not in text and "Check the place" not in text


def test_a_typed_gst_number_that_nobody_recorded_as_evidence_is_held(j, client_for, live):
    customer = buyer(j, client_for, "Typed Buyer", "KA", "560001")
    customer.gst_number = made_up_gstin("29")
    j["db"].commit()
    inv_id = new_invoice(j, client_for(j["maker"]), live["eid"], customer, live["saas"], currency="INR", price="1000")
    assert "GSTIN is not verified" in _held(j, client_for, inv_id)


@pytest.mark.parametrize("own,why", [
    (None, "Add a valid GSTIN"), (made_up_gstin("04", "BBBBB1111B"), "is not the one in its approved GST registration"),
    (made_up_gstin("29"), "GSTIN is registered in Karnataka (29), but the company's State is Chandigarh (04)")])
def test_no_invoice_is_issued_without_the_sellers_own_gstin(j, client_for, live, own, why):
    maker, customer = client_for(j["maker"]), buyer(j, client_for, "Mysuru Buyer", "KA", "570001")
    j["db"].get(SellerLegalEntity, live["eid"]).primary_tax_id = own
    j["db"].commit()
    inv_id = new_invoice(j, maker, live["eid"], customer, live["saas"], currency="INR", price="1000")
    assert save(maker, inv_id)["quote"]["status"] == "QUOTED"
    r = maker.post(f"{INV}/{inv_id}/finalize")
    assert r.status_code == 400 and why in r.text and (own is None or own not in r.text)
    j["db"].expire_all()
    assert j["db"].get(Invoice, inv_id).status == InvoiceStatus.DRAFT


def test_the_company_state_must_match_its_registered_gstin(j, client_for, live):
    """The GSTIN and its registration agree; only the company's own State was changed. Tax would have used that State."""
    maker, customer = client_for(j["maker"]), buyer(j, client_for, "Mysuru Buyer", "KA", "570001")
    j["db"].get(SellerLegalEntity, live["eid"]).subdivision_code = "MH"
    j["db"].commit()
    inv_id = new_invoice(j, maker, live["eid"], customer, live["saas"], currency="INR", price="1000")
    save(maker, inv_id)
    r = maker.post(f"{INV}/{inv_id}/finalize")
    assert r.status_code == 400 and "registered in Chandigarh (04), but the company's State is Maharashtra (27)" in r.text


def test_a_debit_note_prints_the_place_of_supply(j, client_for, live):
    from app.modules.billing.debit_note_models import DebitNote
    from app.modules.tax.governed_debit_service import GovernedDebitService

    customer = buyer(j, client_for, "Two Place Buyer", "CH", "160022")             # GSTIN's State decides, as on the invoice
    gstin(j, client_for, customer, "29")
    inv = issue(j, client_for, live, customer)
    note = GovernedDebitService(j["db"]).create(j["org"].id, j["maker"].id, inv.id, reason="Extra users added",
                                                lines=[{"invoice_item_id": inv.items[0].id, "net_amount": "100.00"}])
    j["db"].commit()
    text = " ".join(_text(generate_debit_note_pdf(j["db"].get(DebitNote, note.id), customer, _cfg(j), db=j["db"])).split())
    assert "Debit Note" in text and "Place of supply Karnataka (29)" in text and "IGST" in text and "118.00" in text
    assert text.count(ELECTRONIC) == 1 and "Authorized Signatory" not in text     # rule 53(1A)(i), as on the credit note


def test_the_held_cases(j, client_for, live):
    def held(customer, product=None, currency="INR"):                              # noqa: ANN001
        return _held(j, client_for, new_invoice(j, client_for(j["maker"]), live["eid"], customer, product or live["saas"],
                                                currency=currency, price="1000"))

    assert "SG is not in the tax reference registry" in held(buyer(j, client_for, "Export Buyer", pin="018956", country="SG"))
    assert "tax address is not confirmed" in held(buyer(j, client_for, "No Address Buyer"))
    ka = buyer(j, client_for, "Mysuru Buyer", "KA", "570001")
    assert "HSN_SAC_MISSING" in held(ka, product(j, client_for, "NOSAC", None))
    assert "service code 998431 can be an e-book" in held(ka, product(j, client_for, "ONLINE", "998431"))
    assert "Telecom services in India use special place-of-supply rules that aren't set up yet" in held(ka, product(j, client_for, "MOBILE", "998413"))
    assert "priced in USD, not INR" in held(ka, currency="USD")
    ok(client_for(j["checker"]).put(f"{T}/customers/{ka.id}/india-sez", json={"is_sez": True}))
    assert "SEZ unit" in held(ka)


def test_the_same_state_is_held_until_its_sgst_rate_is_published(j, client_for):
    eid = company(j, client_for, code="IN2", state="MH", number="27", city="Mumbai", pin="400001")
    saas = product(j, client_for)
    switch_on(j, client_for, eid)
    pune = buyer(j, client_for, "Pune Buyer", "MH", "411001")
    why = _held(j, client_for, new_invoice(j, client_for(j["maker"]), eid, pune, saas, currency="INR", price="1000"))
    assert "no single positive published IN-SGST standard rate" in why


def test_two_indian_companies_need_their_own_short_series(j, client_for, live):
    """At most two characters: INV/2026-27/00001 is already 17, and the limit is 16."""
    from app.modules.tax import tenant_migration as tm

    db = j["db"]
    eid = company(j, client_for, code="IN2", state="MH", number="27", city="Mumbai", pin="400001")
    clash = tm.numbering_clash(db, j["org"].id, db.get(SellerLegalEntity, eid))
    assert clash
    admin = client_for(j["admin"])
    r = admin.put(f"{T}/legal-entities/{eid}/numbering", json={"invoice_series_code": "IN2"})
    assert r.status_code == 400
    ok(admin.put(f"{T}/legal-entities/{eid}/numbering", json={"invoice_series_code": "I2", "credit_note_series_code": "C2"}))
    db.expire_all()
    assert not tm.numbering_clash(db, j["org"].id, db.get(SellerLegalEntity, eid))
