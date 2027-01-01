"""Australian GST pilot, release evidence (29 Dec 2026): the negative and edge cases of T01-T30, as
test_uk_pilot_evidence.py is for the UK. The rule under test: in scope -> 10%; out of scope -> blocked with a clear
reason, never a silent 10% or 0%.

One organization with an Indian company on manual tax and one governed Australian company (AU1). The registry, rate, rule
pack, codes and markets are set up by the steps of docs/tax/AU_PRODUCTION_SETUP.md (test_au_production_setup.py); the
company is set up by the right people through the API, on PostgreSQL. docs/tax/au_pilot_evidence/TEST_MATRIX.md maps every
test here to its row. All names, numbers and addresses are made up."""
import os
import re
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.main import app
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.billing.models import (
    CreditNote, Invoice, InvoiceStatus, InvoiceStatusHistory, Payment, PaymentAllocation, Product,
)
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax import tenant_migration as tm
from app.modules.tax.enums import EntityTaxRegime, TaxOperatingMode, TaxQuoteStatus, TransactionClass
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity
from app.modules.tax.quote_models import TaxQuote
from app.modules.tax.registry_seed import seed_registry
from tests import test_au_production_setup as setup
from tests.market_gates import draft_market
from tests._db_guard import is_local_database_url
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_uk_pilot_evidence import Many, _credit_body, _reads, refused, snapshot
from tests.privacy.test_uk_vat_full_check import (  # noqa: F401  (db_session is a fixture)
    CN, CS, CUS, INV, IS_PG, MIG, PAY, PG_URL, T, TODAY, WHY, World, _admin_sql, _credit, _mail, _migrate, _open, _patch,
    amounts, classify, db_session, download, estimate, flat, invoice, line_vat, lines, marks, ok,
)
from tests.privacy.test_uk_vat_full_check import draft as _draft
from tests.privacy.test_uk_vat_full_check import sent as _sent
from tests.test_tax_phase3b_packs import _user, published_rate

pytestmark = [pytest.mark.skipif(not IS_PG, reason="needs a local PostgreSQL in BILLING_DATABASE_URL (CI has one)"),
              pytest.mark.usefixtures("fixed_fx_rate")]
D = Decimal
SAAS = [("SaaS", "100.00", "1")]
SALE_TYPES = ["B2B_DIGITAL", "B2C_DIGITAL", "B2B_SERVICES", "B2C_SERVICES"]
ABN, PRINTED_ABN = "80000000001", "ABN 80 000 000 001"          # made up; correct check digits only
SELLER = ("Zoiko Test Australia Pty Ltd", "10 Example Street", "Sydney", "2000", PRINTED_ABN)
NOT_AU1 = ("Zoiko Test India", "Zoiko Test Group", "29ABCDE1234F1Z5", "GSTIN", "MG Road", "Bengaluru", "Karnataka", "VAT")


# ── the world ────────────────────────────────────────────────────────────────────────────────────────────────────

class AuWorld(World):
    @property
    def uk1(self):
        """The governed company. The shared helpers (draft, sent, estimate) call it uk1."""
        return self.db.query(SellerLegalEntity).filter_by(organization_id=self.org_id, entity_code="AU1").one()

    au1 = uk1


def _build(db, mp):
    seed_registry(db)
    maker = make_super_admin(db, "market.maker@example.com", PlatformRole.TAX_REVIEWER)
    lead = make_super_admin(db, "market.publisher@example.com", PlatformRole.TAX_PUBLISHER)
    db.commit()
    setup.rate(db, maker, lead, setup.sources(db, maker))
    setup.pack(db, maker, lead)
    setup.codes(db, maker, lead)
    setup.markets(db, maker, lead)
    db.commit()
    _patch(mp)                                                  # from here on both approvals are enforced

    org = make_organization(db, code="AUGST", name="Zoiko Test Group")
    for who, role in (("admin", UserRole.ORG_ADMIN), ("maker", UserRole.BILLING_ADMIN), ("finance", UserRole.FINANCE_APPROVER)):
        _user(db, f"{who}@example.com", role, org.id)
    make_super_admin(db, "zoiko.approver@example.com", PlatformRole.TENANT_TAX_APPROVER)
    primary = LegalEntityService(db).ensure_default_entity(org.id)
    db.commit()
    w = AuWorld(db)
    ok(w.as_("admin").patch(f"{T}/legal-entities/{primary.id}", json={
        "legal_name": "Zoiko Test India Pvt Ltd", "country_code": "IN", "address_line1": "12 MG Road", "city": "Bengaluru",
        "postal_code": "560001"}))
    cfg = BillingConfigurationService(db)
    cfg.get_configuration(org.id)
    cfg.update_configuration(org.id, db.query(User).filter_by(email="admin@example.com").one().id,
                             company_name="Zoiko Test India Pvt Ltd", country="India", address_line1="12 MG Road",
                             city="Bengaluru", state="Karnataka", postal_code="560001", gst_number="29ABCDE1234F1Z5",
                             invoice_watermark=None)

    eid = ok(w.as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": "AU1", "legal_name": SELLER[0], "country_code": "AU", "subdivision_code": "NSW",
        "address_line1": SELLER[1], "city": SELLER[2], "postal_code": SELLER[3]}), 201)["id"]
    reg = ok(w.as_("admin").post(f"{CS}/AU/registration", json={"seller_entity_id": eid, "registration_number": "80 000 000 001",
                                                                "valid_from": "2026-01-01"}))
    ok(w.as_("finance").post(f"{T}/registrations/{reg['registration_id']}/check/approve", json=WHY))
    items = ok(w.as_("admin").post(f"{CS}/AU/activations", json={"seller_entity_id": eid, "sale_types": SALE_TYPES,
                                                                 "effective_from": "2026-01-01"}))["items"]
    assert [i["result"] for i in items] == ["created"] * 4
    for i in items:
        ok(w.as_("finance").post(f"{T}/activations/{i['activation_id']}/check/approve", json=WHY))
        ok(w.as_("zoiko.approver").post(f"{T}/activations/{i['activation_id']}/approve", json=WHY))
    for name in ("SaaS", "Setup fee"):
        db.add(Product(organization_id=org.id, name=name, code=name.upper().replace(" ", "-"), default_price=100))
    db.commit()
    classify(w, "SaaS", "DIG-STD")
    classify(w, "Setup fee", "SVC-STD")
    mig = ok(w.as_("admin").post(MIG, json={"seller_entity_id": eid, "effective_date": TODAY.isoformat(),
                                            "reason": "Australian pilot: governed GST"}), 201)
    ok(w.as_("finance").post(f"{MIG}/{mig['id']}/approve", json=WHY))
    ok(w.as_("zoiko.approver").post(f"{MIG}/{mig['id']}/confirm", json=WHY))
    tm.apply_due(db, TODAY)
    db.commit()


@pytest.fixture(scope="module")
def template():
    """Built once; db_session (test_uk_vat_full_check) gives every test its own copy."""
    assert is_local_database_url(PG_URL)
    name = f"au_gst_tpl_{os.getpid()}"
    _admin_sql(f"DROP DATABASE IF EXISTS {name}", f"CREATE DATABASE {name}")
    _migrate(name)
    engine, db = _open(name)
    mp = pytest.MonkeyPatch()
    saved = dict(app.dependency_overrides)
    try:
        for gate in ("TAX_REGRESSION_REQUIRED", "TAX_RETRO_PREVIEW_REQUIRED", "TAX_RULE_PACK_RETENTION_REQUIRED"):
            mp.setattr(settings, gate, True)                    # every publishing gate on, as in production
        mp.setattr("app.database.email_session", sessionmaker(bind=engine, autoflush=False))
        _build(db, mp)
    finally:
        mp.undo()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved)
        db.close()
        engine.dispose()
    yield name
    _admin_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture()
def au(db_session, client_for, monkeypatch):  # noqa: F811
    assert db_session.get_bind().dialect.name == "postgresql"
    _patch(monkeypatch)
    w = AuWorld(db_session)
    w.mails = []
    monkeypatch.setattr("app.services.email_service._send_with_retry",
                        lambda cfg, msg, sender, to, **kw: w.mails.append(_mail(msg)))
    assert w.au1.tax_regime == EntityTaxRegime.GOVERNED and not w.au1.is_default
    return w


# ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────

def draft(w, cust, rows, *, currency="AUD", **over):
    return _draft(w, cust, rows, currency=currency, **over)


def sent(w, cust, rows, **over):
    return _sent(w, cust, rows, currency="AUD", **over)


def customer(w, name="Melbourne Buyer Pty Ltd", *, country=("AU", "Australia"), region="VIC", city="Melbourne", postal="3000",
             **over):
    c = ok(w.as_("maker").post(CUS, json={
        "company_name": name, "display_name": name, "currency": "AUD", "customer_type": "business",
        "email": f"{re.sub('[^a-z]+', '.', name.lower()).strip('.')}@example.com", "billing_country": country[1],
        "billing_address": f"5 Sample Road, {city} {postal}", **over}), 201)
    address = {"customer_id": c["id"], "country_code": country[0], "postal_code": postal, "city": city}
    if region:
        address["subdivision_code"] = region
    res = ok(w.as_("maker").post(f"{CS}/customers", json={"items": [address]}))
    assert res["items"][0]["result"] == "created", res
    return c


def held(w, inv_id, quote, *words):
    """No GST was worked out: not 10%, not 0%, and the draft PDF says so."""
    assert quote is None or (quote["status"] not in ("QUOTED", "VALIDATED") and quote.get("tax_amount") is None), quote
    message = refused(w, inv_id, *words)
    pdf = download(w, "invoices", inv_id)
    assert marks(pdf) == ["DRAFT"] and "Not worked out yet" in pdf and "0%" not in pdf and "tax invoice" not in pdf.lower(), pdf
    return message


def pay(w, cust, inv_id, amount):
    p = ok(w.as_("maker").post(PAY, json={"customer_id": cust["id"], "amount": amount, "currency": "AUD",
                                          "payment_type": "manual", "payment_date": TODAY.isoformat()}), 201)
    ok(w.as_("maker").post(f"{PAY}/{p['id']}/allocate", json={"invoice_id": inv_id, "amount": amount}), 201)
    w.db.expire_all()


def debit(w, inv_id, net, reason="Extra usage billed"):
    item = ok(w.as_("maker").get(f"{INV}/{inv_id}/items"))[0]
    return ok(w.as_("maker").post(f"{T}/invoices/{inv_id}/debit-notes", json={
        "lines": [{"invoice_item_id": item["id"], "net_amount": net}], "reason": reason}), 201)


def seller_is_au1(content):
    s = flat(content)
    for part in SELLER:
        assert part in s, f"missing {part!r} in: {s}"
    for other in NOT_AU1:
        assert other.lower() not in s.lower(), f"{other!r} printed in: {s}"


# ── T01, T29, T30: the pack in force and the trail behind one invoice ────────────────────────────────────────────

def test_t01_t29_an_issued_invoice_can_be_traced_back_to_the_exact_rule_pack_code_and_product_code(au):
    from app.modules.tax.rule_pack_integrity import compute_hash
    from app.modules.tax.rule_pack_retention import load_manifest
    from app.modules.tax.rule_packs.au_gst_v3 import AuGstDomesticServicesV3 as Pack

    listed = load_manifest()[(Pack.code, "3")]["code_hash"]
    inv_id = sent(au, customer(au), [("SaaS", "100.00", "1"), ("Setup fee", "50.00", "1")])
    q = au.db.get(TaxQuote, au.db.get(Invoice, inv_id).tax_quote_id)
    assert q.status == TaxQuoteStatus.COMMITTED and q.rule_pack_code_hash == listed == compute_hash(Pack)
    rows = sorted(q.lines, key=lambda l: l.line_number)
    assert [(l.outcome.name, D(l.effective_rate), l.tax_code) for l in rows] == [
        ("STANDARD", D("10"), "DIG-STD"), ("STANDARD", D("10"), "SVC-STD")]
    trail = ok(au.as_("maker").get(f"{INV}/{inv_id}/status-history"))
    assert [h["to_status"].lower() for h in trail].count("sent") == 1 and trail[0]["changed_by"]


def test_t19_t30_a_later_rate_change_never_reaches_earlier_tax_dates_or_issued_invoices(au):
    """A test-only 12% from tomorrow. Today's invoices stay at 10%; tomorrow's take 12%."""
    from app.modules.tax.enums import RateVersionStatus
    from app.modules.tax.registry_models import TaxComponent, TaxLegalSourceRevision, TaxRateVersion

    cust = customer(au)
    issued = sent(au, cust, SAAS)
    waiting, q = draft(au, cust, SAAS)
    assert D(q["totals"]["tax_amount"]) == D("10")
    before, pdf = snapshot(au, issued), download(au, "invoices", issued)
    tomorrow = TODAY + timedelta(days=1)
    component = au.db.query(TaxComponent).filter_by(code="AU-GST").one()
    old = au.db.query(TaxRateVersion).filter_by(component_id=component.id, tax_code="STANDARD", product_scope="GENERAL").one()
    source = au.db.get(TaxLegalSourceRevision, old.source_revision_id)
    old.status, old.superseded_at = RateVersionStatus.SUPERSEDED, datetime.utcnow()
    au.db.flush()
    published_rate(au.db, component, source, "10", old.valid_from, tomorrow)
    published_rate(au.db, component, source, "12", tomorrow)
    au.db.commit()
    assert snapshot(au, issued) == before and download(au, "invoices", issued) == pdf
    ok(au.as_("maker").post(f"{T}/invoices/{waiting}/ensure-quote"))
    ok(au.as_("maker").post(f"{INV}/{waiting}/finalize"))
    assert amounts(invoice(au, waiting)) == (D("100"), D("10"), D("110"))
    _, q = draft(au, cust, SAAS, tax_date=tomorrow.isoformat())
    assert q["status"] == "QUOTED" and D(q["totals"]["tax_amount"]) == D("12"), q
    assert amounts(_credit(au, issued, "1")) == (D("100"), D("10"), D("110"))


# ── T02 to T05, T15: what is taxed ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["business", "individual"])
@pytest.mark.parametrize("product", ["SaaS", "Setup fee"])
def test_t02_t05_businesses_and_consumers_pay_10_percent_on_digital_and_services(au, kind, product):
    inv_id = sent(au, customer(au, customer_type=kind), [(product, "100.00", "1")])
    assert amounts(invoice(au, inv_id)) == (D("100"), D("10"), D("110"))
    pdf = flat(download(au, "invoices", inv_id))
    seller_is_au1(pdf)
    assert "TAX INVOICE" in pdf and "10%" in pdf and "Melbourne Buyer Pty Ltd" in pdf


@pytest.mark.parametrize("place,region,postal", [("Jervis Bay", None, "2540"), ("Canberra", "ACT", "2600"), ("Darwin", "NT", "0800")])
def test_t03_jervis_bay_the_act_and_the_nt_are_invoiced_with_gst(au, place, region, postal):
    inv_id = sent(au, customer(au, region=region, city=place, postal=postal), SAAS)
    assert amounts(invoice(au, inv_id)) == (D("100"), D("10"), D("110"))


# ── T06, T07, T08, T12: who sells ────────────────────────────────────────────────────────────────────────────────

def test_t06_a_company_without_an_abn_cannot_ask_for_gst_or_be_switched_to_it(au):
    eid = ok(au.as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": "AU2", "legal_name": "Unregistered Pty Ltd", "country_code": "AU", "subdivision_code": "NSW",
        "address_line1": "1 Other Street", "city": "Sydney", "postal_code": "2000"}), 201)["id"]
    c = au.as_("admin")
    r = c.post(f"{CS}/AU/activations", json={"seller_entity_id": eid, "sale_types": ["B2B_DIGITAL"], "effective_from": "2026-01-01"})
    assert r.status_code == 400 and "ABN" in r.json()["message"], r.text
    for url, body in ((MIG, {"seller_entity_id": eid, "effective_date": TODAY.isoformat(), "reason": "Trying without an ABN"}),
                      (f"{T}/legal-entities/{eid}/regime", {"tax_regime": "governed", "reason": "Trying without an ABN"})):
        assert c.post(url, json=body).status_code == 400, url
    c.patch(f"{T}/legal-entities/{eid}", json={"tax_regime": "governed"})
    au.db.expire_all()
    assert au.db.get(SellerLegalEntity, eid).tax_regime == EntityTaxRegime.LEGACY_MANUAL


@pytest.mark.parametrize("day,ends", [("2025-12-31", False), (TODAY.isoformat(), True)])
def test_t06_no_gst_when_the_company_is_not_registered_on_the_tax_date(au, day, ends):
    """AU1 is registered from 1 January 2026; in the second case its registration ends today."""
    cust = customer(au)
    issued = sent(au, cust, SAAS)
    before = snapshot(au, issued)
    if ends:
        reg = au.db.query(EntityTaxRegistration).filter_by(organization_id=au.org_id, seller_entity_id=au.au1.id).one()
        ok(au.as_("admin").patch(f"{T}/registrations/{reg.id}", json={"valid_to": TODAY.isoformat()}))
        au.as_("finance").post(f"{T}/registrations/{reg.id}/check/approve", json=WHY)
        au.db.expire_all()
        assert reg.valid_to == TODAY
    inv_id, q = draft(au, cust, SAAS, tax_date=day)
    held(au, inv_id, q)
    assert D(str(invoice(au, inv_id)["tax_amount"] or 0)) == 0
    assert snapshot(au, issued) == before


def test_t07_another_organizations_company_cannot_be_the_seller(au):
    other = make_organization(au.db, code="OTHER", name="Other Org")
    entity = LegalEntityService(au.db).ensure_default_entity(other.id)
    au.db.commit()
    r = au.as_("maker").post(INV, json={"customer_id": customer(au)["id"], "issue_date": TODAY.isoformat(),
                                       "seller_entity_id": entity.id, "currency": "AUD"})
    assert r.status_code in (400, 404), r.text


@pytest.mark.parametrize("number", [None, "", "80000000002", "8000000000", "GB123456789"])
def test_t08_an_automatic_gst_company_without_a_valid_abn_cannot_issue(au, number):
    inv_id, _ = draft(au, customer(au), SAAS)
    r = au.as_("admin").patch(f"{T}/legal-entities/{au.au1.id}", json={"primary_tax_id": number})
    # A wrong number is refused where it is typed (item 381); an empty one because the number is read-only there (item 319).
    assert r.status_code == 400 and ("ABN" if number else "comes from the company's registration") in r.text, r.text
    au.db.expire_all()
    assert au.au1.primary_tax_id == ABN
    au.au1.primary_tax_id = number                              # and a record without it can't issue either
    au.db.commit()
    refused(au, inv_id, "valid ABN")
    assert marks(download(au, "invoices", inv_id)) == ["DRAFT"]


def test_t08_an_abn_that_is_not_the_registered_one_cannot_issue(au):
    """51 824 753 556 has correct check digits but belongs to somebody else. Putting the right one back is enough."""
    inv_id, _ = draft(au, customer(au), SAAS)
    assert au.as_("admin").patch(f"{T}/legal-entities/{au.au1.id}", json={"primary_tax_id": "51824753556"}).status_code == 400
    au.au1.primary_tax_id = "51824753556"
    au.db.commit()
    refused(au, inv_id, "ABN", "GST registration")
    ok(au.as_("admin").patch(f"{T}/legal-entities/{au.au1.id}", json={"primary_tax_id": ABN}))
    ok(au.as_("maker").post(f"{INV}/{inv_id}/finalize"))
    assert PRINTED_ABN in download(au, "invoices", inv_id)


def test_t08_without_an_address_the_invoice_warns_still_issues_and_never_shows_another_companys(au):
    """The Act asks for the supplier's identity and ABN, not its address: a warning only (Tax Lead, 29 Dec 2026). The Indian
    company's address is not printed in its place."""
    inv_id, _ = draft(au, customer(au), SAAS)
    ok(au.as_("admin").patch(f"{T}/legal-entities/{au.au1.id}", json={"address_line1": None, "city": None, "postal_code": None}))
    warning = invoice(au, inv_id)["tax_invoice_warning"]
    assert "Add the address" in warning and "You can still issue it" in warning
    ok(au.as_("maker").post(f"{INV}/{inv_id}/finalize"))
    pdf = flat(download(au, "invoices", inv_id))
    assert SELLER[0] in pdf and PRINTED_ABN in pdf and not any(o in pdf for o in NOT_AU1), pdf


def test_t08_a_company_cannot_lose_its_legal_name(au):
    for name in (None, "", "   "):
        r = au.as_("admin").patch(f"{T}/legal-entities/{au.au1.id}", json={"legal_name": name})
        au.db.expire_all()
        assert r.status_code in (400, 422) and au.au1.legal_name == SELLER[0], (name, r.text)


def test_t12_a_company_outside_australia_cannot_charge_gst(au):
    primary = LegalEntityService(au.db).get_default_entity(au.org_id)
    c = au.as_("admin")
    r = c.post(f"{CS}/AU/registration", json={"seller_entity_id": primary.id, "registration_number": ABN, "valid_from": "2026-01-01"})
    assert r.status_code == 400 and "not based in Australia" in r.json()["message"], r.text
    e = estimate(au, customer(au), SAAS, seller=primary.id, currency="AUD")
    assert (e["action"], e["totals"]) == ("not_governed", None)


# ── T09: who buys, from A$1,000 ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("net,total,blocked", [("909.09", "1000.00", True), ("909.08", "999.99", False)])
def test_t09_from_1000_dollars_including_gst_the_buyer_must_be_identified(au, net, total, blocked):
    cust = customer(au)
    r = au.as_("maker").put(f"{CUS}/{cust['id']}", json={"company_name": "  ", "display_name": "  "})
    if r.status_code != 200:
        pytest.fail(f"a customer can no longer lose its name; update the matrix: {r.text}")
    inv_id, q = draft(au, cust, [("SaaS", net, "1")])
    assert D(str(q["totals"]["total_amount"])) == D(total)
    if blocked:
        refused(au, inv_id, "customer's name or ABN", "$1,000")
        ok(au.as_("maker").put(f"{CUS}/{cust['id']}", json={"company_name": "Named Later Pty Ltd", "display_name": "Named Later Pty Ltd"}))
    ok(au.as_("maker").post(f"{INV}/{inv_id}/finalize"))
    assert D(str(invoice(au, inv_id)["total_amount"])) == D(total)


# ── T10, T11, T13: outside Australia, and the external territories ───────────────────────────────────────────────

@pytest.mark.parametrize("name,country,over", [
    ("Auckland Buyer Ltd", ("NZ", "New Zealand"), {}), ("London Person", ("GB", "United Kingdom"), {"customer_type": "individual"}),
    ("Delhi Buyer Pvt Ltd", ("IN", "India"), {})])
@pytest.mark.parametrize("product", ["SaaS", "Setup fee"])
def test_t10_t11_a_sale_to_an_overseas_customer_is_blocked_with_the_reason(au, name, country, over, product):
    cust = customer(au, name, country=country, region=None, city="City", postal="10115", **over)
    inv_id, q = draft(au, cust, [(product, "100.00", "1")])
    message = held(au, inv_id, q)
    assert re.search(country[0] + r"\b|" + country[1] + "|this customer's country|outside|not covered|Australia", message), message
    assert "GST-free" not in download(au, "invoices", inv_id)                # nor a treatment nobody decided


@pytest.mark.parametrize("city,postal,country", [
    ("Norfolk Island", "2899", "AU"), ("Christmas Island", "6798", "AU"), ("Cocos (Keeling) Islands", "6799", "AU"),
    ("Burnt Pine", "2899", "AU"), ("Settlement", "6798", "AU"), ("Home Island", "6799", "AU"),
    ("Kingston", "2899", "NF"), ("Settlement", "6798", "CX"), ("West Island", "6799", "CC")])
def test_t10_an_external_territory_address_is_held(au, city, postal, country):
    cust = customer(au, "Island Buyer Pty Ltd", country=(country, "Australia"), region=None, city=city, postal=postal)
    held(au, *draft(au, cust, SAAS))


# ── T14, T16, T17: what is sold ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["GST-free course", "Input-taxed loan fee", "Setup and training bundle"])
def test_t14_t16_t17_a_product_never_becomes_standard_rated_without_two_people(au, name):
    au.db.add(Product(organization_id=au.org_id, name=name, code=name.upper().replace(" ", "-"), default_price=100))
    au.db.commit()
    cust = customer(au)
    held(au, *draft(au, cust, [(name, "100.00", "1")]))
    inv_id, q = draft(au, cust, [("SaaS", "100.00", "1"), (name, "50.00", "1")])
    held(au, inv_id, q)
    for code in ("DIG-STD", "SVC-STD"):
        tc = next(c for c in ok(au.as_("maker").get(f"{CS}/tax-codes"))["items"] if c["code"] == code)
        prop = ok(au.as_("maker").post(f"{CS}/products", json={"items": [{"product_id": au.product(name).id,
                                                                          "tax_code_id": tc["tax_code_id"]}]}))["items"][0]
        url = f"{T}/product-classifications/{prop['proposal_id']}"
        held(au, inv_id, ok(au.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))["quote"])
        assert au.as_("maker").post(f"{url}/approve", json=WHY).status_code in (400, 403)
        ok(au.as_("finance").post(f"{url}/reject", json={"reason": "Not standard rated, ask Tax"}))
        held(au, inv_id, ok(au.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))["quote"])


def test_t14_a_line_typed_by_hand_is_held(au):
    inv_id, _ = draft(au, customer(au), SAAS)
    ok(au.as_("maker").put(f"{INV}/{inv_id}/items", json={"items": [{"line_number": 1, "description": "Something else",
                                                                    "quantity": "1", "unit_price": "100", "tax_percentage": "10"}]}))
    held(au, inv_id, ok(au.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))["quote"])


def test_an_invoice_in_us_dollars_is_held(au):
    held(au, *draft(au, customer(au), SAAS, currency="USD"))


# ── T18: prices with and without GST ─────────────────────────────────────────────────────────────────────────────

def test_t18_110_dollars_including_gst_is_100_plus_10(au):
    incl = {"is_tax_inclusive": True}
    inv_id = sent(au, customer(au), [("SaaS", "110.00", "1", incl)])
    assert amounts(invoice(au, inv_id)) == (D("100.00"), D("10.00"), D("110.00"))
    for s in (flat(download(au, "invoices", inv_id)), flat(au.mails[-1].pdf)):
        assert "100.00" in s and "10.00" in s and "110.00" in s and "121.00" not in s, s
    e = estimate(au, customer(au, "Second Buyer Pty Ltd"), [("SaaS", "110.00", "1", incl)], currency="AUD")
    assert (D(str(e["totals"]["tax_amount"])), D(str(e["totals"]["total_amount"]))) == (D("10.00"), D("110.00"))


def test_t18_inclusive_and_exclusive_prices_on_one_invoice_are_held(au):
    held(au, *draft(au, customer(au), [("SaaS", "110.00", "1", {"is_tax_inclusive": True}), ("Setup fee", "50.00", "1")]))


def test_gst_is_rounded_once_on_the_invoice(au):
    """3 x 33.33: 10.00 on the total, 9.99 line by line (Tax Lead decision 1c)."""
    inv_id = sent(au, customer(au), [("SaaS", "33.33", "1")] * 3)
    assert amounts(invoice(au, inv_id)) == (D("99.99"), D("10.00"), D("109.99"))
    assert sum(t for _, _, t in line_vat(au, inv_id)) == D("10.00")


# ── T20, T22, T23: the same request twice ────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["finalize", "send-email"])
def test_t20_two_identical_issue_requests_at_once_issue_one_invoice(au, path):
    inv_id, _ = draft(au, customer(au), SAAS)
    out = Many(au).post(*[(f"{INV}/{inv_id}/{path}", None)] * 2, hold=inv_id)
    assert sorted(r.status_code for r in out) == [200, 409], [r.text[:300] for r in out]
    assert au.db.query(TaxQuote).filter_by(document_id=inv_id, status=TaxQuoteStatus.COMMITTED).count() == 1
    assert au.db.query(InvoiceStatusHistory).filter_by(invoice_id=inv_id, to_status=InvoiceStatus.SENT.value).count() == 1
    assert amounts(invoice(au, inv_id)) == (D("100"), D("10"), D("110"))
    assert len(au.mails) == (1 if path == "send-email" else 0)


def test_t22_credits_can_never_add_up_to_more_than_the_invoice(au):
    inv_id = sent(au, customer(au), SAAS)
    before = snapshot(au, inv_id)
    _credit(au, inv_id, "0.4")
    r = au.as_("maker").post(f"{T}/invoices/{inv_id}/credit-notes", json=_credit_body(au, inv_id, "0.7"))
    assert r.status_code == 400 and "100%" in r.text, r.text
    assert amounts(_credit(au, inv_id, "0.6")) == (D("60"), D("6"), D("66"))
    after = snapshot(au, inv_id)
    assert after[2:] == before[2:] and after[0] == before[0]


def test_t20_two_identical_full_credit_requests_at_once_credit_the_invoice_once(au):
    inv_id = sent(au, customer(au), SAAS)
    out = Many(au).post(*[(f"{T}/invoices/{inv_id}/credit-notes", _credit_body(au, inv_id, "1"))] * 2)
    notes = au.db.query(CreditNote).filter_by(organization_id=au.org_id, invoice_id=inv_id).all()
    assert len(notes) == 1 and notes[0].total_amount == D("110"), [(r.status_code, r.text[:200]) for r in out]


def test_t23_a_replayed_payment_settles_once(au):
    cust = customer(au)
    inv_id = sent(au, cust, SAAS)
    body = {"customer_id": cust["id"], "amount": "110.00", "currency": "AUD", "payment_type": "manual",
            "payment_date": TODAY.isoformat(), "transaction_id": "bank-ref-0001"}
    many = Many(au)
    out = many.post(*[(PAY, body)] * 2)
    assert {r.status_code for r in out} <= {200, 201, 409} and any(r.status_code == 201 for r in out), [r.text[:300] for r in out]
    payment = au.db.query(Payment).filter_by(organization_id=au.org_id).one()
    many.post(*[(f"{PAY}/{payment.id}/allocate", {"invoice_id": inv_id, "amount": "110.00"})] * 2)
    assert au.db.query(PaymentAllocation).filter_by(invoice_id=inv_id).count() == 1
    inv = invoice(au, inv_id)
    assert (inv["status"].lower(), D(inv["balance_due"])) == ("paid", D("0"))


# ── T21: every copy the same ─────────────────────────────────────────────────────────────────────────────────────

def test_t21_the_pdf_the_public_page_the_email_and_the_api_agree(au):
    inv_id = sent(au, customer(au), [("SaaS", "100.00", "1"), ("Setup fee", "50.00", "2")])
    api, mail = invoice(au, inv_id), au.mails[-1]
    assert amounts(api) == (D("200"), D("20"), D("220"))
    token = ok(au.as_("maker").get(f"{INV}/{inv_id}/public-link"))["token"]
    page = ok(TestClient(app).get(f"/billing/invoices/public/{token}"))
    assert page["display"]["tax_label"] == "GST"
    assert [D(page[k].replace(",", "")) for k in ("subtotal", "tax_amount", "total_amount")] == [D("200"), D("20"), D("220")]
    pdf = download(au, "invoices", inv_id)
    assert flat(pdf) == flat(mail.pdf) and marks(pdf) == []
    seller_is_au1(pdf)
    for content in (pdf, mail.text, str(page)):
        for part in (api["invoice_number"], "Melbourne Buyer Pty Ltd", SELLER[0], "200.00", "20.00", "220.00", "GST"):
            assert part in flat(content), (part, flat(content)[:1500])
        assert "VAT" not in re.sub(r"'[a-z_]+'", "", content.replace("vat_", "")), flat(content)[:1500]


def test_t21_t22_an_adjustment_notes_pdf_email_and_api_agree(au):
    inv_id = sent(au, customer(au), SAAS)
    note = _credit(au, inv_id, "0.5")
    ok(au.as_("maker").post(f"{CN}/{note['credit_note_id']}/send-email"))
    assert amounts(ok(au.as_("maker").get(f"{CN}/{note['credit_note_id']}"))) == amounts(note) == (D("50"), D("5"), D("55"))
    pdf = flat(download(au, "credit-notes", note["credit_note_id"]))
    assert pdf == flat(au.mails[-1].pdf)
    seller_is_au1(pdf)
    for part in ("Adjustment Note", f"Credit note {note['credit_note_number']}", "Service cancelled", "GST credited", "55.00",
                 invoice(au, inv_id)["invoice_number"]):
        assert part in pdf, (part, pdf)


# ── T24, T25: other people, and changing the GST afterwards ──────────────────────────────────────────────────────

def test_t24_another_organization_and_zoiko_staff_cannot_read_or_change_the_invoice_or_its_pdf(au):
    inv_id = sent(au, customer(au), SAAS)
    note = _credit(au, inv_id, "0.5")
    before = snapshot(au, inv_id)
    other = make_organization(au.db, code="OTHER", name="Other Org")
    for who, role in (("other.admin", UserRole.ORG_ADMIN), ("other.maker", UserRole.BILLING_ADMIN), ("other.finance", UserRole.FINANCE_APPROVER)):
        _user(au.db, f"{who}@example.com", role, other.id)
    make_super_admin(au.db, "platform.admin@example.com", PlatformRole.PLATFORM_ADMINISTRATOR)
    au.db.commit()
    for who in ("other.admin", "other.maker", "other.finance", "platform.admin", "zoiko.approver"):
        c = au.as_(who)
        for url in (*_reads(inv_id), f"{CN}/{note['credit_note_id']}", f"{T}/credit-notes/{note['credit_note_id']}/pdf"):
            r = c.get(url)
            assert r.status_code in (400, 401, 403, 404) and SELLER[0] not in r.text, (who, url, r.status_code, r.text[:300])
        for url in ("void", "cancel", "send-email", "finalize", "recalculate"):
            r = c.post(f"{INV}/{inv_id}/{url}", json={"reason": "Not mine to change"})
            assert r.status_code in (400, 401, 403, 404), (who, url, r.status_code)
    assert snapshot(au, inv_id) == before
    token = ok(au.as_("maker").get(f"{INV}/{inv_id}/public-link"))["token"]
    ok(au.as_("maker").post(f"{INV}/{inv_id}/public-link/revoke"))
    for guess in (token, str(inv_id), token[:-2] + "AA"):
        r = TestClient(app, raise_server_exceptions=False).get(f"/billing/invoices/public/{guess}")
        assert r.status_code in (400, 404, 422) and SELLER[0] not in r.text, guess


def test_t25_nobody_can_change_the_gst_of_an_issued_invoice_except_by_an_adjustment_note(au):
    inv_id = sent(au, customer(au), SAAS)
    before, pdf = snapshot(au, inv_id), download(au, "invoices", inv_id)
    make_super_admin(au.db, "platform.admin@example.com", PlatformRole.PLATFORM_ADMINISTRATOR)
    new_line = {**lines(au, *SAAS)[0], "tax_percentage": "0", "unit_price": "50.00"}
    attempts = [
        ("put", f"{INV}/{inv_id}", {"discount_percentage": "50", "tax_date": "2026-01-02"}),
        ("put", f"{INV}/{inv_id}", {"tax_amount": "0", "total_amount": "100"}),
        ("put", f"{INV}/{inv_id}/items", {"items": [new_line]}),
        ("post", f"{INV}/{inv_id}/items", new_line),
        ("post", f"{INV}/{inv_id}/recalculate", None),
        ("post", f"{INV}/{inv_id}/finalize", None),
        ("post", f"{INV}/{inv_id}/complete-save", None),
        ("post", f"{T}/quotes", {"document_type": "invoice", "document_id": inv_id}),
        ("post", f"{T}/invoices/{inv_id}/ensure-quote", None),
        ("post", f"{T}/invoices/{inv_id}/commit", {}),
    ]
    for who in ("admin", "maker", "finance", "platform.admin", "zoiko.approver"):
        for method, url, body in attempts:
            r = getattr(au.as_(who), method)(url, json=body)
            assert r.status_code < 500, (who, method, url, r.text)
            assert snapshot(au, inv_id) == before, (who, method, url, r.status_code, r.text[:300])
    assert download(au, "invoices", inv_id) == pdf
    assert D(_credit(au, inv_id, "0.5")["tax_amount"]) == D("5")             # the way that is allowed
    after = snapshot(au, inv_id)
    assert (after[0], after[2:]) == (before[0], before[2:])


# ── T27, T28: something breaks, and the off switch ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("broken", ["pdf", "smtp"])
def test_t27_a_failed_pdf_or_email_leaves_a_draft_and_the_retry_works(au, monkeypatch, broken):
    inv_id, _ = draft(au, customer(au), SAAS)

    def boom(*a, **k):
        raise RuntimeError("test failure")

    with monkeypatch.context() as m:
        m.setattr("app.modules.billing.services.pdf_service.generate_invoice_pdf" if broken == "pdf"
                  else "app.services.email_service._send_with_retry", boom)
        r = au.as_("maker").post(f"{INV}/{inv_id}/send-email")
        assert r.status_code == 400 and "test failure" not in r.text, r.text
    au.db.expire_all()
    inv = au.db.get(Invoice, inv_id)
    assert (inv.status, inv.sent_at, inv.tax_quote_id) == (InvoiceStatus.DRAFT, None, None) and au.mails == []
    ok(au.as_("maker").post(f"{INV}/{inv_id}/send-email"))
    assert amounts(invoice(au, inv_id)) == (D("100"), D("10"), D("110")) and len(au.mails) == 1


def test_t28_suspending_the_australian_market_stops_new_invoices_and_nothing_else(au):
    from app.modules.tax.policy_service import MarketAvailabilityService
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    cust = customer(au)
    issued = sent(au, cust, SAAS)
    before, pdf = snapshot(au, issued), download(au, "invoices", issued)
    ready, q = draft(au, cust, SAAS)
    assert q["status"] == "QUOTED"
    maker = au.db.query(User).filter_by(email="market.maker@example.com").one()
    checker = au.db.query(User).filter_by(email="market.publisher@example.com").one()
    svc = MarketAvailabilityService(au.db)
    for name in SALE_TYPES:
        row = draft_market(svc, actor_id=maker.id, jurisdiction_id=au.db.query(TaxJurisdiction).filter_by(code="AU").one().id,
                        tax_type_id=au.db.query(TaxTypeDefinition).filter_by(code="GST").one().id,
                        transaction_class=TransactionClass[name], mode=TaxOperatingMode.SUSPENDED, gates=None)
        svc.validate(actor_id=maker.id, version_id=row.id)
        svc.submit(actor_id=maker.id, version_id=row.id, reason="Pilot paused")
        svc.approve(actor_id=checker.id, version_id=row.id, reason="checked and agreed")
        svc.publish(actor_id=checker.id, version_id=row.id, reason="checked and agreed")
    au.db.commit()
    refused(au, ready)
    held(au, *draft(au, cust, SAAS))
    assert snapshot(au, issued) == before and download(au, "invoices", issued) == pdf
    assert D(_credit(au, issued, "1")["tax_amount"]) == D("10")
