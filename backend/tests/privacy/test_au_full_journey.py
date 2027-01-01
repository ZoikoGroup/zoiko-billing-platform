"""Australia pilot (28 Dec 2026): the whole journey through the real endpoints, as test_uk_d8_full_journey.py for the UK.

An org admin chooses Australia, adds a company with its state, records its ABN, asks for services and digital services;
the approvers approve; the company moves to governed tax. Then quotations and invoices get GST with nobody typing a rate.
Rule pack version 3, the sources and the market are approved and published in this test database only."""
from decimal import Decimal

import pytest

from app.modules.auth.models import UserRole
from app.modules.billing.models import Invoice, InvoiceStatus, Quotation
from app.modules.billing.services.pdf_service import generate_invoice_pdf, generate_quote_pdf
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity
from tests.privacy.test_uk_d8_full_journey import (  # noqa: F401
    CS, INV, QUO, SALE_TYPES, T, _customer, _held, _no_entitlement_limit, _product, new_invoice, new_quotation, ok, save,
    switch_on,
)
from tests.test_au_b5_digital_pack import ABN, publish_au, w as au_world  # noqa: F401
from tests.test_tax_phase3b_packs import _user
from tests.test_uk_vat_documents import _text

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")        # reporting-currency conversion only
D = Decimal
PRINTED = "ABN 51 824 753 556"


@pytest.fixture()
def j(au_world, db_session, monkeypatch):  # noqa: F811
    from app.config import settings
    from app.modules.auth.models import PlatformRole
    from tests.privacy.conftest import make_super_admin

    monkeypatch.setattr(settings, "TENANT_REGIME_MIGRATION", True)
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"tax_activation.checker": "enforce"})
    au_world["tta"] = make_super_admin(db_session, "tta@au.example", PlatformRole.TENANT_TAX_APPROVER)
    au_world["governed"] = True                    # the fixture's own AU company stays manual: one governed company
    return au_world


def country(client, code="AU"):
    return next(c for c in ok(client.get(f"{CS}/countries"))["items"] if c["country"] == code)


@pytest.fixture()
def live(j, client_for):
    as_ = lambda who: client_for(j[who])           # noqa: E731
    assert country(as_("admin"))["status"] == "preparing"                       # selectable before Zoiko finishes
    publish_au(j)
    assert country(as_("admin"))["status"] == "ready"
    eid = ok(as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": "AUJ", "legal_name": "Wattle Journey Pty Ltd", "country_code": "AU", "subdivision_code": "NSW",
        "address_line1": "1 George Street", "city": "Sydney", "postal_code": "2000"}), 201)["id"]
    detail = ok(as_("admin").get(f"{CS}/AU", params={"seller_entity_id": eid}))
    assert detail["config"]["in_name"] == "Australia" and detail["config"]["tax_label"] == "GST"
    assert detail["steps"]["registration"]["checker_on"] is False                # ABN Lookup is not switched on
    body = {"seller_entity_id": eid, "registration_number": "51 824 753 557", "valid_from": "2026-01-01"}
    bad = as_("admin").post(f"{CS}/AU/registration", json=body)
    assert bad.status_code == 400 and "check digits" in bad.json()["message"]
    reg = ok(as_("admin").post(f"{CS}/AU/registration", json={**body, "registration_number": "51 824 753 556"}))
    ok(as_("checker").post(f"{T}/registrations/{reg['registration_id']}/check/approve", json={"reason": "checked and agreed"}))
    items = ok(as_("admin").post(f"{CS}/AU/activations", json={"seller_entity_id": eid, "sale_types": SALE_TYPES,
                                                               "effective_from": "2026-01-01"}))["items"]
    assert [i["result"] for i in items] == ["created"] * 4
    for i in items:
        ok(as_("checker").post(f"{T}/activations/{i['activation_id']}/check/approve", json={"reason": "checked and agreed"}))
        ok(as_("tta").post(f"{T}/activations/{i['activation_id']}/approve", json={"reason": "checked and agreed"}))
    saas = _product(j, "SAASAU", "SaaS subscription")
    dig = next(c for c in ok(as_("maker").get(f"{CS}/tax-codes"))["items"] if c["code"] == "DIG")
    prop = ok(as_("maker").post(f"{CS}/products", json={"items": [{"product_id": saas.id, "tax_code_id": dig["tax_code_id"]}]}))
    ok(as_("checker").post(f"{T}/product-classifications/{prop['items'][0]['proposal_id']}/approve", json={"reason": "checked and agreed"}))
    buyer = _customer(j, "Melbourne Buyer Pty", country="Australia")
    res = ok(as_("maker").post(f"{CS}/customers", json={"items": [{
        "customer_id": buyer.id, "country_code": "AU", "subdivision_code": "VIC", "postal_code": "3000", "city": "Melbourne"}]}))
    assert res["items"][0]["result"] == "created" and res["items"][0]["warnings"] == []
    switch_on(j, client_for, eid)
    return {"eid": eid, "saas": saas, "buyer": buyer}


def _cfg(j):
    return BillingConfigurationService(j["db"]).get_configuration(j["org"].id)


def test_the_whole_australian_journey(j, client_for, live, monkeypatch):
    db = j["db"]
    entity = db.get(SellerLegalEntity, live["eid"])
    assert (entity.primary_tax_id, entity.primary_tax_id_type) == (ABN, "ABN")
    assert db.query(EntityTaxRegistration).filter(EntityTaxRegistration.seller_entity_id == live["eid"]).count() == 1
    maker = client_for(j["maker"])

    # quotation: GST worked out whatever rate the form held; it can be sent
    q = new_quotation(maker, live["eid"], live["buyer"], live["saas"], currency="AUD", typed_rate="7")
    assert D(str(q["tax_amount"])) == D(10) and D(str(q["total_amount"])) == D(110)
    view = ok(maker.post(f"{T}/quotations/{q['id']}/ensure-quote"))
    assert view["held"] is False and view["tax_word"] == "GST"
    db.expire_all()
    quo = db.get(Quotation, q["id"])
    t = _text(generate_quote_pdf(quo, live["buyer"], quo.items, _cfg(j), db))
    assert "Wattle Journey Pty Ltd" in t and PRINTED in t and "GST" in t and "110.00" in t and "VAT" not in t
    monkeypatch.setattr("app.modules.billing.services.quote_service.send_quote_email", lambda *a, **k: True)
    assert ok(maker.post(f"{QUO}/{q['id']}/send"))["status"].upper() == "SENT"

    # invoice: 100.00 of SaaS -> GST 10.00, issued as a Tax Invoice
    inv_id = new_invoice(j, maker, live["eid"], live["buyer"], live["saas"], currency="AUD")
    assert save(maker, inv_id)["quote"]["status"] == "QUOTED"
    assert ok(maker.get(f"{T}/invoices/{inv_id}/tax-summary"))["tax_word"] == "GST"
    ok(maker.post(f"{INV}/{inv_id}/finalize"))
    db.expire_all()
    inv = db.get(Invoice, inv_id)
    assert inv.status == InvoiceStatus.SENT and (inv.tax_amount, inv.total_amount) == (D("10.00"), D("110.00"))
    t = _text(generate_invoice_pdf(inv, live["buyer"], inv.items, _cfg(j), db))
    for item in ("TAX INVOICE", "Wattle Journey Pty Ltd", PRINTED, "NSW", "10%", "Subtotal excluding GST", "Melbourne Buyer Pty"):
        assert item in " ".join(t.split()), item
    assert "VAT" not in t

    # a credit note reverses the GST
    lines = [{"invoice_item_id": i.id, "fraction": "1"} for i in inv.items]
    note = ok(maker.post(f"{T}/invoices/{inv_id}/credit-notes", json={"lines": lines, "reason": "cancelled"}), 201)
    assert D(str(note.get("tax_amount") or note["credit_note"]["tax_amount"])) == D("10.00")
    from app.modules.billing.models import CreditNote
    from app.modules.billing.services.pdf_service import generate_credit_note_pdf

    db.expire_all()
    cn = db.query(CreditNote).filter(CreditNote.invoice_id == inv_id).one()
    t = _text(generate_credit_note_pdf(cn, live["buyer"], _cfg(j), db=db))
    assert "Adjustment Note" in t and f"Credit note {cn.credit_note_number}" in t and "GST credited" in t


def test_an_australian_digital_product_is_never_asked_for_a_sac(j, client_for, live):
    """A SAC is Indian. It is optional on the shared tax code DIG, and only the Indian rule pack asks for one (30 Dec 2026)."""
    from app.modules.tax.classification_service import ClassificationService

    row = ClassificationService(j["db"]).current(j["org"].id, live["saas"].id)
    assert row.tax_code.supply_category.name == "DIGITAL" and row.hsn_sac_code is None
    maker = client_for(j["maker"])
    inv_id = new_invoice(j, maker, live["eid"], live["buyer"], live["saas"], currency="AUD")
    quote = save(maker, inv_id)["quote"]
    assert quote["status"] == "QUOTED" and "SAC" not in str(quote)
    ok(maker.post(f"{INV}/{inv_id}/finalize"))
    j["db"].expire_all()
    assert j["db"].get(Invoice, inv_id).tax_amount == D("10.00")


def test_the_issuing_company_is_on_every_document_and_a_sent_one_never_says_draft(j, client_for, live, monkeypatch):
    """#228 on Australia: the company that bills, not the organization, on the tax invoice and both adjustment notes."""
    from app.modules.billing.models import CreditNote, CreditNoteStatus
    from app.modules.billing.services.pdf_service import generate_credit_note_pdf, generate_debit_note_pdf
    from app.modules.tax.governed_debit_service import GovernedDebitService

    db, maker, cfg = j["db"], client_for(j["maker"]), _cfg(j)
    cfg.company_name, cfg.address_line1, cfg.document_prefs_applied = "Parent Group NA", "9 Other Street", True
    db.commit()
    inv_id = new_invoice(j, maker, live["eid"], live["buyer"], live["saas"], currency="AUD")
    save(maker, inv_id)
    ok(maker.post(f"{INV}/{inv_id}/finalize"))
    db.expire_all()
    inv = db.get(Invoice, inv_id)
    lines = [{"invoice_item_id": i.id, "fraction": "0.5"} for i in inv.items]
    ok(maker.post(f"{T}/invoices/{inv_id}/credit-notes", json={"lines": lines, "reason": "Price corrected"}), 201)
    cn = db.query(CreditNote).filter(CreditNote.invoice_id == inv_id).one()
    cn.status = CreditNoteStatus.ISSUED
    db.commit()
    dn = GovernedDebitService(db).create(j["org"].id, j["maker"].id, inv_id, reason="Extra usage billed",
                                         lines=[{"invoice_item_id": inv.items[0].id, "net_amount": "20.00"}])
    cfg = _cfg(j)
    for title, pdf in (("TAX INVOICE", generate_invoice_pdf(inv, live["buyer"], inv.items, cfg, db)),
                       ("Adjustment Note", generate_credit_note_pdf(cn, live["buyer"], cfg, db=db)),
                       ("Adjustment Note", generate_debit_note_pdf(dn, live["buyer"], cfg, db=db))):
        t = " ".join(_text(pdf).split())
        for item in (title, "Wattle Journey Pty Ltd", "1 George Street", "Sydney", "2000", PRINTED):
            assert item in t, (title, item)
        assert "Parent Group NA" not in t and "9 Other Street" not in t and "DRAFT" not in t, title


def test_an_australian_activation_needs_a_reason_the_finance_check_and_a_free_approver(j, client_for):
    """#227 on Australia: 10-character reasons, the Finance Approver first, and who can decide."""
    from tests.privacy.conftest import make_super_admin
    from app.modules.auth.models import PlatformRole

    publish_au(j)
    as_ = lambda who: client_for(j[who])           # noqa: E731
    eid = ok(as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": "AUK", "legal_name": "Banksia Pty Ltd", "country_code": "AU", "subdivision_code": "NSW",
        "address_line1": "2 George Street", "city": "Sydney", "postal_code": "2000"}), 201)["id"]
    reg = ok(as_("admin").post(f"{CS}/AU/registration", json={"seller_entity_id": eid, "valid_from": "2026-01-01",
                                                               "registration_number": ABN}))
    ok(as_("checker").post(f"{T}/registrations/{reg['registration_id']}/check/approve", json={"reason": "checked and agreed"}))
    item = ok(as_("admin").post(f"{CS}/AU/activations", json={"seller_entity_id": eid, "sale_types": SALE_TYPES[:1],
                                                              "effective_from": "2026-01-01"}))["items"][0]
    act = f"{T}/activations/{item['activation_id']}"
    assert as_("tta").post(f"{act}/approve", json={"reason": "checked and agreed"}).status_code in (400, 403, 409)
    for who, path in (("checker", "check/approve"), ("tta", "approve")):
        short = as_(who).post(f"{act}/{path}", json={"reason": "seen"})
        assert short.status_code == 400 and "at least 10 characters" in short.json()["message"], short.text
        if who == "checker":
            ok(as_(who).post(f"{act}/{path}", json={"reason": "checked and agreed"}))
            other = make_super_admin(j["db"], "tta2@au.example", PlatformRole.TENANT_TAX_APPROVER)
            pending = ok(as_("tta").get("/api/v1/super-admin/tenant-tax-approvals"))["items"]
            row = next(i for i in pending if i["id"] == item["activation_id"] and i["kind"] == "activation")
            assert row["can_decide"] is True and set(row["who_can_decide"]["emails"]) == {j["tta"].email, other.email}
    assert ok(as_("tta").post(f"{act}/approve", json={"reason": "checked and agreed"}))["status"].upper() == "APPROVED"


def test_a_held_invoice_and_quotation_say_gst_and_never_zero_percent(j, client_for, live):
    db, maker = j["db"], client_for(j["maker"])
    raw = _product(j, "RAWAU", "Unclassified add-on")
    inv_id = new_invoice(j, maker, live["eid"], live["buyer"], raw, currency="AUD")
    _held(j, client_for, inv_id)
    db.expire_all()
    inv = db.get(Invoice, inv_id)
    t = _text(generate_invoice_pdf(inv, live["buyer"], inv.items, _cfg(j), db))
    assert "Total before GST" in t and "Not worked out yet" in t and "0%" not in t and "TAX INVOICE" not in t and "VAT" not in t
    q = new_quotation(maker, live["eid"], live["buyer"], raw, currency="AUD")
    r = maker.post(f"{QUO}/{q['id']}/send")
    assert r.status_code == 400 and "GST is worked out" in r.text
    quo = db.get(Quotation, q["id"])
    t = _text(generate_quote_pdf(quo, live["buyer"], quo.items, _cfg(j), db))
    assert "Total before GST" in t and "0%" not in t and "VAT" not in t


@pytest.mark.parametrize("case", ["new_zealand", "norfolk_island", "us_dollars", "no_address"])
def test_outside_the_pilot_is_held(j, client_for, live, case):
    buyer, currency = live["buyer"], "USD" if case == "us_dollars" else "AUD"
    if case != "us_dollars":
        buyer = _customer(j, f"Buyer {case}", country="Australia")
    address = {"new_zealand": {"country_code": "NZ"},
               "norfolk_island": {"country_code": "AU", "city": "Norfolk Island", "postal_code": "2899"}}.get(case)
    if address:
        res = ok(client_for(j["maker"]).post(f"{CS}/customers", json={"items": [{"customer_id": buyer.id, **address}]}))
        assert bool(res["items"][0]["warnings"]) is (case == "norfolk_island")
    _held(j, client_for, new_invoice(j, client_for(j["maker"]), live["eid"], buyer, live["saas"], currency=currency))


def test_the_abn_needs_an_australian_company_and_other_tenants_see_nothing(j, client_for, live, db_session):
    from tests.conftest import make_organization

    body = {"registration_number": ABN, "valid_from": "2026-01-01"}
    r = client_for(j["admin"]).post(f"{CS}/AU/registration", json={**body, "seller_entity_id": j["uk"].id})
    assert r.status_code == 400 and "not based in Australia" in r.json()["message"]
    org = make_organization(db_session, code="AUOT", name="Other Org")
    stranger = client_for(_user(db_session, "admin@auot.example", UserRole.ORG_ADMIN, org.id))
    assert stranger.get(f"{CS}/AU", params={"seller_entity_id": live["eid"]}).status_code == 404
