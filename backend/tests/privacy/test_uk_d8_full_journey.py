"""UK Part D, D8: the whole UK journey through the real endpoints, on a test database only.

An org admin chooses the United Kingdom, adds a company and its VAT number, and asks for services and digital
services. The Finance Approver and Zoiko's tenant tax approver (different people) approve. Products get a tax code and
customers a confirmed address. The move to governed tax is requested, approved, confirmed and applied. Then a 100.00
SaaS invoice gets VAT 20.00 with nobody typing a rate, is issued, is paid through the (fake) Stripe for 120.00 GBP, and
a credit note reverses the VAT.

Held cases (never 0%): a French customer, a EUR invoice, a product with no approved code, an unconfirmed address, no tax
date, the rule pack not published, an activation still waiting. Also: one person cannot request and approve, tenants
are isolated, and a manual (IN) company next to the governed UK one behaves exactly as before.

Rule pack version 3, the sources and the market are approved and published in this test database only."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole, UserRole
from app.modules.billing.models import Invoice, InvoiceStatus, Product
from app.modules.billing.services.customer_service import CustomerService
from app.modules.tax import tenant_migration as tm
from app.modules.tax.enums import EntityTaxRegime, TenantApprovalStatus
from app.modules.tax.models import EntityTaxActivation, SellerLegalEntity
from app.modules.tax.quote_models import TaxQuote
from tests.privacy.conftest import make_super_admin
from tests.test_tax_phase3b_packs import _user
from tests.test_uk_b5_digital_pack import _publish, w as b5_world  # noqa: F401

T = "/api/v1/tax"
CS = f"{T}/country-setup"
MIG = f"{T}/regime-migrations"
INV = "/billing/invoices"
TODAY = date.today()
SALE_TYPES = ["B2B_SERVICES", "B2C_SERVICES", "B2B_DIGITAL", "B2C_DIGITAL"]
D = Decimal


@pytest.fixture(autouse=True)
def _no_entitlement_limit(monkeypatch):
    """The test database has no entitlement definitions (as in test_invoice_create_save_flow.py)."""
    from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService

    monkeypatch.setattr(EntitlementEnforcementService, "assert_within_limit", lambda *a, **k: None)


@pytest.fixture()
def j(b5_world, db_session, monkeypatch):
    """The B5 world (GB registry, rates, sources, digital tax codes, market open) plus the people of the journey."""
    monkeypatch.setattr(settings, "TENANT_REGIME_MIGRATION", True)
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)      # MFA step-up: covered elsewhere
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"tax_activation.checker": "enforce"})
    w = b5_world
    w["tta"] = make_super_admin(db_session, "tta@d8.example", PlatformRole.TENANT_TAX_APPROVER)
    return w


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def _product(w, code, name):
    p = Product(organization_id=w["org"].id, name=name, code=code, default_price=100)
    w["db"].add(p)
    w["db"].commit()
    return p


def _customer(w, name, country="United Kingdom"):
    return CustomerService(w["db"]).create_customer(
        w["org"].id, w["maker"].id, company_name=name, display_name=name, currency="GBP",
        email=f"{name.lower().replace(' ', '.')}@buyer.example", billing_country=country, billing_address="5 Sample Road")


# ── the setup, as the admin and the approvers do it ──────────────────────────────────────────────────────────────

def set_up_uk(w, client_for, *, publish=True, approve_activations=True):
    as_ = lambda who: client_for(w[who])           # noqa: E731  (client_for overrides the user globally: one at a time)
    if publish:
        _publish(w, "3")                                                    # test database only
    # 1. the admin chooses the United Kingdom
    gb = next(c for c in ok(as_("admin").get(f"{CS}/countries"))["items"] if c["country"] == "GB")
    assert gb["status"] == ("ready" if publish else "preparing"), gb
    # 2. adds the company
    eid = ok(as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": "UKD8", "legal_name": "Albion Journey Ltd", "country_code": "GB",
        "address_line1": "10 Fleet Street", "city": "London", "postal_code": "EC4Y 1AA"}), 201)["id"]
    # 2b. this organization already has a governed UK company on the default series: the page says so, and the admin
    # gives the new company its own series (D-UKD-11). Without it every new invoice of the new company is refused.
    if publish and w.get("governed"):
        num = ok(as_("admin").get(f"{CS}/GB", params={"seller_entity_id": eid}))["steps"]["review"]["numbering"]
        assert num["clash_with"] and "own series" in num["message"] and num["can_change"] is True, num
        ok(as_("admin").put(f"{T}/legal-entities/{eid}/numbering", json={"invoice_series_code": "ALB",
                                                                      "credit_note_series_code": "ALBC"}))
        num = ok(as_("admin").get(f"{CS}/GB", params={"seller_entity_id": eid}))["steps"]["review"]["numbering"]
        assert num["clash_with"] == [] and num["message"] is None and num["example"].startswith("ALB/"), num
    # 3. its VAT number: held for the Finance Approver
    reg = ok(as_("admin").post(f"{CS}/GB/registration", json={"seller_entity_id": eid, "registration_number": "GB 123 4567 89",
                                                       "valid_from": "2026-01-01"}))
    ok(as_("checker").post(f"{T}/registrations/{reg['registration_id']}/check/approve", json={"reason": "seen the certificate"}))
    # 4. services and digital services
    items = ok(as_("admin").post(f"{CS}/GB/activations", json={"seller_entity_id": eid, "sale_types": SALE_TYPES,
                                                        "effective_from": "2026-01-01"}))["items"]
    assert [i["result"] for i in items] == ["created"] * 4
    if approve_activations:
        for i in items:
            ok(as_("checker").post(f"{T}/activations/{i['activation_id']}/check/approve", json={"reason": "checked and agreed"}))
            ok(as_("tta").post(f"{T}/activations/{i['activation_id']}/approve", json={"reason": "checked and agreed"}))
    # 5. a product's tax code, chosen by a person and approved by the Finance Approver
    saas = _product(w, "SAASD8", "SaaS subscription")
    dig = next(c for c in ok(as_("maker").get(f"{CS}/tax-codes"))["items"] if c["code"] == "DIG")
    prop = ok(as_("maker").post(f"{CS}/products", json={"items": [{"product_id": saas.id, "tax_code_id": dig["tax_code_id"]}]}))
    ok(as_("checker").post(f"{T}/product-classifications/{prop['items'][0]['proposal_id']}/approve", json={"reason": "checked and agreed"}))
    # 6. a customer's tax address, confirmed by a person
    buyer = _customer(w, "Leeds Buyer Ltd")
    res = ok(as_("maker").post(f"{CS}/customers", json={"items": [{"customer_id": buyer.id, "country_code": "GB",
                                                            "subdivision_code": "ENG", "postal_code": "LS1 1AA",
                                                            "city": "Leeds"}]}))
    assert res["items"][0]["result"] == "created"
    return {"eid": eid, "saas": saas, "buyer": buyer, "dig": dig}


def switch_on(w, client_for, eid):
    as_ = lambda who: client_for(w[who])           # noqa: E731
    mig = ok(as_("admin").post(MIG, json={"seller_entity_id": eid, "effective_date": TODAY.isoformat(),
                                   "reason": "UK pilot: governed VAT"}), 201)
    ok(as_("checker").post(f"{MIG}/{mig['id']}/approve", json={"reason": "checked and agreed"}))
    ok(as_("tta").post(f"{MIG}/{mig['id']}/confirm", json={"reason": "checked and agreed"}))
    tm.apply_due(w["db"], TODAY)
    w["db"].expire_all()
    assert w["db"].get(SellerLegalEntity, eid).tax_regime == EntityTaxRegime.GOVERNED
    return mig


def new_invoice(w, client, eid, customer, product, *, price="100", currency="GBP", tax_date=TODAY):
    body = {"customer_id": customer.id, "issue_date": TODAY.isoformat(), "due_date": (TODAY + timedelta(days=30)).isoformat(),
            "seller_entity_id": eid, "currency": currency}
    if tax_date is not None:
        body["tax_date"] = tax_date.isoformat()
    inv = ok(client.post(INV, json=body), 201)
    ok(client.put(f"{INV}/{inv['id']}/items", json={"items": [{
        "line_number": 1, "product_id": product.id, "description": product.name, "quantity": "1",
        "unit_price": price, "tax_percentage": "0"}]}))
    return inv["id"]


def save(client, inv_id):
    """What the screen does after saving a draft: one call, no rate typed, no button for the user."""
    return ok(client.post(f"{T}/invoices/{inv_id}/ensure-quote"))


# ── the journey ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_whole_uk_journey(j, client_for, monkeypatch):
    s = set_up_uk(j, client_for)
    switch_on(j, client_for, s["eid"])
    maker = client_for(j["maker"])
    detail = ok(client_for(j["admin"]).get(f"{CS}/GB", params={"seller_entity_id": s["eid"]}))
    assert detail["steps"]["review"]["governed"] is True and detail["steps"]["sale_types"]["done"] is True

    # a 100.00 SaaS invoice gets VAT 20.00 with no typing
    inv_id = new_invoice(j, maker, s["eid"], s["buyer"], s["saas"])
    out = save(maker, inv_id)
    assert out["action"] == "created" and out["quote"]["status"] == "QUOTED"
    body = ok(maker.get(f"{INV}/{inv_id}"))
    assert D(body["tax_amount"]) == D("20.00") and D(body["total_amount"]) == D("120.00")

    # issued; the PDF carries the Part A fields
    ok(maker.post(f"{INV}/{inv_id}/finalize"))
    db = j["db"]
    db.expire_all()
    inv = db.get(Invoice, inv_id)
    assert inv.status == InvoiceStatus.SENT and inv.tax_amount == D("20.00")
    from app.modules.billing.services.pdf_service import generate_invoice_pdf
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from tests.test_uk_vat_documents import _text

    text = _text(generate_invoice_pdf(inv, s["buyer"], inv.items, BillingConfigurationService(db).get_configuration(j["org"].id), db))
    assert "Albion Journey Ltd" in text and "GB123456789" in text                  # seller legal name and VAT number
    assert "20%" in text and "20.00" in text and "120.00" in text                    # rate, VAT and total
    assert "Leeds Buyer Ltd" in text

    # paid through the fake Stripe: 120.00 GBP
    from app.modules.billing.services.stripe_service import StripeService
    event = {"id": "evt_d8", "object": "event", "type": "payment_intent.succeeded", "livemode": False,
             "data": {"object": {"id": "pi_d8", "object": "payment_intent", "amount_received": 12000, "currency": "gbp",
                                 "metadata": {"invoice_id": str(inv_id), "organization_id": str(j["org"].id)},
                                 "latest_charge": "ch_d8"}}}
    StripeService(db)._process_verified_event(event)
    db.expire_all()
    inv = db.get(Invoice, inv_id)
    assert inv.status == InvoiceStatus.PAID and inv.balance_due == 0

    # a credit note reverses the VAT
    lines = [{"invoice_item_id": i.id, "fraction": "1"} for i in inv.items]
    note = ok(maker.post(f"{T}/invoices/{inv_id}/credit-notes", json={"lines": lines, "reason": "cancelled service"}), 201)
    assert D(str(note.get("tax_amount") or note["credit_note"]["tax_amount"])) == D("20.00")


# ── held, never 0% ───────────────────────────────────────────────────────────────────────────────────────────────

def _held(j, client_for, inv_id):
    maker = client_for(j["maker"])
    out = save(maker, inv_id)
    q = out["quote"]
    assert q is None or q["status"] not in ("QUOTED", "VALIDATED"), out
    assert q is None or q.get("tax_amount") in (None, "None")                    # never a guessed or 0% figure
    r = maker.post(f"{INV}/{inv_id}/finalize")
    assert r.status_code == 400, r.text
    assert j["db"].get(Invoice, inv_id).status == InvoiceStatus.DRAFT
    return r.json()["message"]


@pytest.fixture()
def live(j, client_for):
    s = set_up_uk(j, client_for)
    switch_on(j, client_for, s["eid"])
    return s


def test_a_uk_digital_product_is_never_asked_for_a_sac(j, client_for, live):
    """A SAC is Indian. It is optional on the shared tax code DIG, and only the Indian rule pack asks for one (30 Dec 2026)."""
    from app.modules.tax.classification_service import ClassificationService

    row = ClassificationService(j["db"]).current(j["org"].id, live["saas"].id)
    assert row.tax_code.supply_category.name == "DIGITAL" and row.hsn_sac_code is None
    maker = client_for(j["maker"])
    inv_id = new_invoice(j, maker, live["eid"], live["buyer"], live["saas"], currency="GBP")
    quote = save(maker, inv_id)["quote"]
    assert quote["status"] == "QUOTED" and "SAC" not in str(quote)
    ok(maker.post(f"{INV}/{inv_id}/finalize"))
    j["db"].expire_all()
    assert j["db"].get(Invoice, inv_id).tax_amount == D("20.00")


def test_a_french_customer_is_held(j, client_for, live):
    fr = _customer(j, "Paris Client SA", country="France")
    ok(client_for(j["maker"]).post(f"{CS}/customers", json={"items": [{"customer_id": fr.id, "country_code": "FR"}]}))
    _held(j, client_for, new_invoice(j, client_for(j["maker"]), live["eid"], fr, live["saas"]))


def test_a_eur_invoice_is_held(j, client_for, live):
    _held(j, client_for, new_invoice(j, client_for(j["maker"]), live["eid"], live["buyer"], live["saas"], currency="EUR"))


def test_a_product_without_an_approved_code_is_held(j, client_for, live):
    raw = _product(j, "RAWD8", "Unclassified add-on")
    _held(j, client_for, new_invoice(j, client_for(j["maker"]), live["eid"], live["buyer"], raw))


def test_a_customer_without_a_confirmed_address_is_held(j, client_for, live):
    nobody = _customer(j, "No Address Ltd")                  # billing country typed, tax address never confirmed
    _held(j, client_for, new_invoice(j, client_for(j["maker"]), live["eid"], nobody, live["saas"]))


def test_an_invoice_without_a_tax_date_is_held(j, client_for, live):
    msg = _held(j, client_for, new_invoice(j, client_for(j["maker"]), live["eid"], live["buyer"], live["saas"], tax_date=None))
    assert msg


def test_with_the_rule_pack_not_published_nothing_switches_on(j, client_for):
    s = set_up_uk(j, client_for, publish=False, approve_activations=False)
    acts = j["db"].query(EntityTaxActivation).filter(EntityTaxActivation.seller_entity_id == s["eid"]).all()
    ok(client_for(j["checker"]).post(f"{T}/activations/{acts[0].id}/check/approve", json={"reason": "checked and agreed"}))
    ok(client_for(j["tta"]).post(f"{T}/activations/{acts[0].id}/approve", json={"reason": "checked and agreed"}))
    # approved, but nothing backs it: the switch to governed tax is refused
    ready = ok(client_for(j["admin"]).get(f"{MIG}/readiness/{s['eid']}"))
    item = next(i for i in ready["items"] if i["key"] == "activation_approved")
    assert item["status"] == "blocker" and "published rule pack" in item["detail"]
    r = client_for(j["admin"]).post(MIG, json={"seller_entity_id": s["eid"], "effective_date": TODAY.isoformat(),
                                                "reason": "UK pilot: governed VAT"})
    assert r.status_code == 400 and "Not ready" in r.json()["message"]
    assert j["db"].get(SellerLegalEntity, s["eid"]).tax_regime != EntityTaxRegime.GOVERNED


def test_an_activation_still_waiting_keeps_the_company_on_manual_tax(j, client_for):
    s = set_up_uk(j, client_for, approve_activations=False)
    acts = j["db"].query(EntityTaxActivation).filter(EntityTaxActivation.seller_entity_id == s["eid"]).all()
    assert all(a.status == TenantApprovalStatus.PROPOSED for a in acts)
    r = client_for(j["admin"]).post(MIG, json={"seller_entity_id": s["eid"], "effective_date": TODAY.isoformat(),
                                                "reason": "UK pilot: governed VAT"})
    # Item 231: the move can be asked for while Zoiko still decides the sale types, but it cannot be confirmed before them.
    assert r.status_code == 201, r.text
    ok(client_for(j["checker"]).post(f"{MIG}/{r.json()['id']}/approve", json={"reason": "checked and agreed"}))
    refused = client_for(j["tta"]).post(f"{MIG}/{r.json()['id']}/confirm", json={"reason": "checked and agreed"})
    assert refused.status_code == 400 and "No longer ready" in refused.json()["message"]
    assert j["db"].get(SellerLegalEntity, s["eid"]).tax_regime != EntityTaxRegime.GOVERNED
    maker = client_for(j["maker"])
    inv_id = new_invoice(j, maker, s["eid"], s["buyer"], s["saas"])
    assert save(maker, inv_id)["action"] == "not_governed"


# ── people, tenants, and manual companies ────────────────────────────────────────────────────────────────────────

def test_the_same_person_cannot_request_and_approve(j, client_for):
    s = set_up_uk(j, client_for, approve_activations=False)
    acts = j["db"].query(EntityTaxActivation).filter(EntityTaxActivation.seller_entity_id == s["eid"]).all()
    r = client_for(j["admin"]).post(f"{T}/activations/{acts[0].id}/check/approve", json={"reason": "checked and agreed"})
    assert r.status_code in (400, 403)
    for a in acts:
        ok(client_for(j["checker"]).post(f"{T}/activations/{a.id}/check/approve", json={"reason": "checked and agreed"}))
        ok(client_for(j["tta"]).post(f"{T}/activations/{a.id}/approve", json={"reason": "checked and agreed"}))
    mig = ok(client_for(j["admin"]).post(MIG, json={"seller_entity_id": s["eid"], "effective_date": TODAY.isoformat(),
                                                    "reason": "UK pilot: governed VAT"}), 201)
    r = client_for(j["admin"]).post(f"{MIG}/{mig['id']}/approve", json={"reason": "checked and agreed"})
    assert r.status_code in (400, 403), r.text


def test_another_tenant_sees_nothing(j, client_for, live, db_session):
    from tests.conftest import make_organization

    org = make_organization(db_session, code="D8OT", name="Other Org")
    inv_id = new_invoice(j, client_for(j["maker"]), live["eid"], live["buyer"], live["saas"])
    stranger = client_for(_user(db_session, "admin@d8ot.example", UserRole.ORG_ADMIN, org.id))
    assert stranger.get(f"{CS}/GB", params={"seller_entity_id": live["eid"]}).status_code == 404
    assert stranger.post(f"{CS}/GB/registration", json={"seller_entity_id": live["eid"], "registration_number": "GB999999973",
                                                        "valid_from": "2026-01-01"}).status_code == 404
    assert stranger.post(f"{CS}/GB/activations", json={"seller_entity_id": live["eid"], "sale_types": ["B2B_SERVICES"],
                                                       "effective_from": "2026-01-01"}).status_code == 404
    assert stranger.post(f"{T}/invoices/{inv_id}/ensure-quote").status_code == 404
    assert stranger.get(f"{INV}/{inv_id}").status_code == 404


def test_a_manual_company_next_to_the_governed_uk_one_is_unchanged(j, client_for, live):
    in_id = ok(client_for(j["admin"]).post(f"{T}/legal-entities", json={
        "entity_code": "IND8", "legal_name": "Zoiko India Pvt Ltd", "country_code": "IN", "address_line1": "1 MG Road",
        "city": "Bengaluru", "postal_code": "560001"}), 201)["id"]
    buyer = _customer(j, "Mumbai Buyer", country="India")
    maker = client_for(j["maker"])
    body = {"customer_id": buyer.id, "issue_date": TODAY.isoformat(), "seller_entity_id": in_id, "currency": "INR"}
    inv = ok(maker.post(INV, json=body), 201)
    ok(maker.put(f"{INV}/{inv['id']}/items", json={"items": [{"line_number": 1, "description": "Consulting",
                                                               "quantity": "1", "unit_price": "1000", "tax_percentage": "18"}]}))
    assert save(maker, inv["id"])["action"] == "not_governed"
    got = ok(maker.get(f"{INV}/{inv['id']}"))
    assert D(got["tax_amount"]) == D("180.00") and D(got["total_amount"]) == D("1180.00")       # typed tax, as today
    assert j["db"].query(TaxQuote).filter(TaxQuote.document_id == inv["id"]).count() == 0
    # and the governed UK company still works the VAT out
    uk = new_invoice(j, maker, live["eid"], live["buyer"], live["saas"])
    assert save(maker, uk)["quote"]["status"] == "QUOTED"


def test_a_company_whose_record_has_no_vat_number_is_asked_for_it_before_switching_on(j, client_for):
    """D-UKD-13, found in the manual run on an existing company: its registration was recorded but its company record
    (which every invoice prints) had no VAT number. The page says so; entering the same number again fills it."""
    s = set_up_uk(j, client_for)
    db = j["db"]
    company = db.get(SellerLegalEntity, s["eid"])
    company.primary_tax_id = None                                   # as for a company registered before Part D
    db.commit()
    admin = lambda: client_for(j["admin"])                          # noqa: E731
    steps = ok(admin().get(f"{CS}/GB", params={"seller_entity_id": s["eid"]}))["steps"]
    assert steps["registration"]["done"] is False and steps["registration"]["printed_on_invoices"] is False
    assert steps["review"]["vat_number_missing"] is True
    other = admin().post(f"{CS}/GB/registration", json={"seller_entity_id": s["eid"], "registration_number": "GB987654321",
                                                         "valid_from": "2026-01-01"})
    assert other.status_code == 400 and "different from the one you entered" in other.json()["message"]
    same = ok(admin().post(f"{CS}/GB/registration", json={"seller_entity_id": s["eid"], "registration_number": "GB 123 4567 89",
                                                           "valid_from": "2026-01-01"}))
    assert same["result"] == "exists"
    steps = ok(admin().get(f"{CS}/GB", params={"seller_entity_id": s["eid"]}))["steps"]
    assert steps["registration"]["done"] is True and steps["review"]["vat_number_missing"] is False
    switch_on(j, client_for, s["eid"])


def test_a_held_draft_pdf_never_shows_zero_percent(j, client_for, live):
    """D-UKD-14, found in local testing: a governed draft whose VAT was held printed "0%" and "Supplies with no VAT
    charged". It now says the VAT is not worked out yet; once worked out, the PDF shows 20%."""
    from app.modules.billing.services.pdf_service import generate_invoice_pdf
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from tests.test_uk_vat_documents import _text

    db, maker = j["db"], client_for(j["maker"])
    plain = _product(j, "PLAIND8", "Unclassified thing")
    inv_id = new_invoice(j, maker, live["eid"], live["buyer"], plain)
    _held(j, client_for, inv_id)
    db.expire_all()
    inv = db.get(Invoice, inv_id)
    cfg = BillingConfigurationService(db).get_configuration(j["org"].id)
    text = _text(generate_invoice_pdf(inv, live["buyer"], inv.items, cfg, db))
    assert "Not worked out yet" in text and "Total before VAT" in text
    assert "0%" not in text and "no VAT charged" not in text
    ok_id = new_invoice(j, maker, live["eid"], live["buyer"], live["saas"])
    save(maker, ok_id)
    db.expire_all()
    inv = db.get(Invoice, ok_id)
    text = _text(generate_invoice_pdf(inv, live["buyer"], inv.items, cfg, db))
    assert "20%" in text and "Not worked out yet" not in text


# ── quotations (D-UKD-15) ────────────────────────────────────────────────────────────────────────────────────────

QUO = "/billing/quotations"


def new_quotation(client, eid, customer, product, *, price="100", currency="GBP", typed_rate="0"):
    """What the quotation screen does: create, add the lines (the typed rate is whatever the form held), recalculate."""
    q = ok(client.post(QUO, json={"customer_id": customer.id, "seller_entity_id": eid, "currency": currency,
                                  "valid_until": (TODAY + timedelta(days=30)).isoformat()}), 201)
    ok(client.post(f"{QUO}/{q['id']}/items/bulk", json={"items": [{
        "line_number": 1, "product_id": product.id, "description": product.name, "quantity": "1",
        "unit_price": price, "tax_percentage": typed_rate}]}), 201)
    return ok(client.post(f"{QUO}/{q['id']}/recalculate"))


def test_a_quotation_gets_uk_vat_automatically(j, client_for, live, monkeypatch):
    """Saving a quotation of the governed UK company works out 20% VAT, whatever rate the form held; sending keeps it."""
    maker = client_for(j["maker"])
    q = new_quotation(maker, live["eid"], live["buyer"], live["saas"], typed_rate="7")
    assert Decimal(str(q["tax_amount"])) == Decimal("20") and Decimal(str(q["total_amount"])) == Decimal("120")
    view = ok(maker.post(f"{T}/quotations/{q['id']}/ensure-quote"))
    assert view["held"] is False and view["action"] == "fresh"
    assert Decimal(str(view["quote"]["totals"]["tax_amount"])) == Decimal("20")
    items = ok(maker.get(f"{QUO}/{q['id']}/items"))
    assert Decimal(str(items[0]["tax_percentage"])) == Decimal("20")
    monkeypatch.setattr("app.modules.billing.services.quote_service.send_quote_email", lambda *a, **k: True)
    sent = ok(maker.post(f"{QUO}/{q['id']}/send"))
    assert sent["status"].upper() == "SENT" and Decimal(str(sent["tax_amount"])) == Decimal("20")


def test_a_held_quotation_is_never_zero_percent_and_cannot_be_sent(j, client_for, live, monkeypatch):
    from app.modules.billing.models import Quotation
    from app.modules.billing.services.pdf_service import generate_quote_pdf
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from tests.test_uk_vat_documents import _text

    maker = client_for(j["maker"])
    raw = _product(j, "RAWQ8", "Unclassified quote item")
    q = new_quotation(maker, live["eid"], live["buyer"], raw)
    view = ok(maker.post(f"{T}/quotations/{q['id']}/ensure-quote"))
    assert view["held"] is True and view["next_steps"]
    monkeypatch.setattr("app.modules.billing.services.quote_service.send_quote_email", lambda *a, **k: True)
    r = maker.post(f"{QUO}/{q['id']}/send")
    assert r.status_code == 400 and "VAT is worked out" in r.text
    db = j["db"]
    db.expire_all()
    quo = db.get(Quotation, q["id"])
    assert quo.status.name == "DRAFT"
    cfg = BillingConfigurationService(db).get_configuration(j["org"].id)
    text = _text(generate_quote_pdf(quo, live["buyer"], quo.items, cfg, db))
    assert "Not worked out yet" in text and "Total before VAT" in text and "0%" not in text


def test_a_quotation_for_a_french_customer_or_in_euros_is_held(j, client_for, live):
    maker = client_for(j["maker"])
    fr = _customer(j, "Paris Quote SA", country="France")
    ok(client_for(j["maker"]).post(f"{CS}/customers", json={"items": [{"customer_id": fr.id, "country_code": "FR"}]}))
    for q in (new_quotation(maker, live["eid"], fr, live["saas"]),
              new_quotation(maker, live["eid"], live["buyer"], live["saas"], currency="EUR")):
        assert ok(maker.post(f"{T}/quotations/{q['id']}/ensure-quote"))["held"] is True


def test_a_manual_company_quotation_is_unchanged(j, client_for, live):
    """The typed rate still decides for a manual-tax seller, and the endpoint does nothing."""
    in_id = ok(client_for(j["admin"]).post(f"{T}/legal-entities", json={
        "entity_code": "INQ8", "legal_name": "Zoiko India Quote Pvt Ltd", "country_code": "IN",
        "address_line1": "1 MG Road", "city": "Bengaluru", "postal_code": "560001"}), 201)["id"]
    buyer = _customer(j, "Mumbai Quote Buyer", country="India")
    maker = client_for(j["maker"])
    q = ok(maker.post(QUO, json={"customer_id": buyer.id, "seller_entity_id": in_id, "currency": "INR"}), 201)
    ok(maker.post(f"{QUO}/{q['id']}/items/bulk", json={"items": [{
        "line_number": 1, "description": "Consulting", "quantity": "1", "unit_price": "1000",
        "tax_percentage": "18"}]}), 201)
    q = ok(maker.post(f"{QUO}/{q['id']}/recalculate"))
    assert D(q["tax_amount"]) == D("180.00") and D(q["total_amount"]) == D("1180.00")       # typed tax, as today
    assert ok(maker.post(f"{T}/quotations/{q['id']}/ensure-quote"))["action"] == "not_governed"
    assert j["db"].query(TaxQuote).filter(TaxQuote.document_type == "quote", TaxQuote.document_id == q["id"]).count() == 0


def test_another_tenant_cannot_work_out_a_quotation(j, client_for, live, db_session):
    from tests.conftest import make_organization

    q = new_quotation(client_for(j["maker"]), live["eid"], live["buyer"], live["saas"])
    org = make_organization(db_session, code="D8OQ", name="Other Quote Org")
    stranger = client_for(_user(db_session, "admin@d8oq.example", UserRole.ORG_ADMIN, org.id))
    assert stranger.post(f"{T}/quotations/{q['id']}/ensure-quote").status_code == 404
    assert stranger.get(f"{QUO}/{q['id']}").status_code == 404
