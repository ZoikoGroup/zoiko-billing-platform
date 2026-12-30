"""The Australian tenant flow, end to end, with the customers used in production on 30 Dec 2026 (testing round, item 276).

Organization AMAZONS: an Org Admin and a Finance Approver, and Zoiko's own Tenant Tax Approver. AU1 is set up and moved to
automatic tax through the API; AU2, in the same organization, stays on manual tax; a second organization has its own
Australian company. The registry, rate, rule pack v3 and markets are set up as in docs/tax/AU_PRODUCTION_SETUP.md, with the
real rule pack. Runs on PostgreSQL, every test on its own copy of the database.

A test marked `later(n)` checks something item n still has to build. It is a strict expected failure: once that item is
merged the test passes, the run says so, and the mark has to go. All names, numbers and addresses are made up."""
import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app.modules.auth.models import PlatformRole, User, UserPlatformRole, UserRole
from app.modules.billing.models import CreditNote, Invoice, InvoiceStatus, Product
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax import tenant_migration as tm
from app.modules.tax.enums import EntityTaxRegime, TaxQuoteStatus
from app.modules.tax.models import SellerLegalEntity
from app.modules.tax.quote_models import TaxQuote
from app.modules.tax.registry_seed import seed_registry
from tests import test_au_production_setup as setup
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_au_pilot_evidence import template  # noqa: F401  (calls _build, which `build_this_world` replaces)
from tests.privacy.test_uk_pilot_evidence import _reads, refused, snapshot
from tests.privacy.test_uk_vat_full_check import (  # noqa: F401  (db_session is a fixture)
    CN, CS, CUS, INV, IS_PG, MIG, T, TODAY, WHY, World, _mail, _patch, amounts, classify, db_session, download, flat, invoice,
    line_vat, marks, ok,
)
from tests.test_tax_phase3b_packs import _user

pytestmark = [pytest.mark.skipif(not IS_PG, reason="needs a local PostgreSQL in BILLING_DATABASE_URL (CI has one)"),
              pytest.mark.usefixtures("fixed_fx_rate")]
D = Decimal
SALE_TYPES = ["B2B_SERVICES", "B2C_SERVICES", "B2B_DIGITAL", "B2C_DIGITAL"]
SAAS, SETUP = "SaaS Plan", "Setup fee"                                                  # DIG-STD and SVC-STD, A$200 each
AU1, AU2, AU3 = "Test AU Pty Ltd", "Test AU Two Pty Ltd", "Test AU Three Pty Ltd"
ABNS = {"AU1": "80000000001", "AU2": "80000000033", "AU3": "80000000065", "ELSE": "80000000097"}     # correct check digits only
MELBOURNE = {"line1": "1 Collins Street", "city": "Melbourne", "subdivision_code": "VIC", "postal_code": "3000"}
AUCKLAND = {"line1": "1 Queen Street", "city": "Auckland", "postal_code": "1010"}

#: name -> (country on the form, the separate address fields, customer type, confirmed?)
CUSTOMERS = {
    "Test customer Melbourne Ltd": ("AU", MELBOURNE, "business", True),
    "Test consumer Melbourne": ("AU", MELBOURNE, "individual", True),
    "Test customer Auckland 2 Ltd": ("NZ", AUCKLAND, "business", True),
    "Test customer Norfolk Ltd": ("AU", {"line1": "1 Taylors Road", "city": "Norfolk Island", "postal_code": "2899"}, "business", True),
    "Test customer Christmas Island": ("AU", {"line1": "1 Sample Road", "city": "Christmas Island", "postal_code": "6798"}, "business", True),
    "Test customer No country": (None, {"line1": "1 Sample Street", "city": "Sampletown"}, "business", False),
    "Test customer Unconfirmed": ("AU", MELBOURNE, "business", False),
}
#: What the person is told, now and with the plain wording of item 270.
UNCONFIRMED = r"not confirmed|no confirmed country"
ABROAD = r"\bNZ is not in|New Zealand"
TERRITORY = r"external territory"


def later(item, what):
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"item {item}: {what}")


def finding(number, what):
    """A bug or open question found in this round, outside items 252-276: docs/tax/AU_TENANT_FLOW_TEST.md."""
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"finding {number}: {what}")


# ── the world ────────────────────────────────────────────────────────────────────────────────────────────────────

class Amazons(World):
    """The admin prepares everything, as in production: there is no separate billing admin."""

    def as_(self, who):
        return super().as_("admin" if who == "maker" else who)

    def company(self, code):
        self.db.expire_all()
        return self.db.query(SellerLegalEntity).filter_by(organization_id=self.org_id, entity_code=code).one()

    @property
    def uk1(self):                                              # the name the shared helpers use for the governed company
        return self.company("AU1")

    def customer(self, name):
        found = ok(self.as_("admin").get(CUS, params={"search": name, "page_size": 50}))
        rows = [c for c in found["items"] if c["company_name"] == name]
        assert len(rows) == 1, (name, found)
        return rows[0]


def new_company(w, who, code, name, **over):
    return ok(w.as_(who).post(f"{T}/legal-entities", json={
        "entity_code": code, "legal_name": name, "country_code": "AU", "subdivision_code": "NSW", "timezone": "Australia/Sydney",
        "address_line1": "1 George Street", "city": "Sydney", "postal_code": "2000", **over}), 201)["id"]


def request_abn(w, who, eid, number):
    return ok(w.as_(who).post(f"{CS}/AU/registration", json={
        "seller_entity_id": eid, "registration_number": number, "valid_from": "2026-01-01"}))["registration_id"]


def request_sales(w, who, eid, types=SALE_TYPES):
    items = ok(w.as_(who).post(f"{CS}/AU/activations", json={
        "seller_entity_id": eid, "sale_types": types, "effective_from": "2026-01-01"}))["items"]
    assert [i["result"] for i in items] == ["created"] * len(types), items
    return [i["activation_id"] for i in items]


def on_the_form(w, name, country, address, kind="business", who="admin", **over):
    """What the New customer form sends: the printed address, and its separate fields next to it (item 204)."""
    text = ", ".join(v for v in address.values())
    return ok(w.as_(who).post(CUS, json={
        "company_name": name, "display_name": name, "currency": "AUD", "customer_type": kind,
        "email": f"{re.sub('[^a-z0-9]+', '.', name.lower()).strip('.')}@example.com", "billing_address": text,
        "billing_country": {"AU": "Australia", "NZ": "New Zealand"}.get(country),
        "custom_fields": {"billing_address_parts": {**address, "text": text}}, **over}), 201)


def confirm(w, customer_id, country, address, who="admin"):
    return ok(w.as_(who).post(f"{CS}/customers", json={
        "items": [{"customer_id": customer_id, "country_code": country, **address}]}))["items"][0]


def move(w, eid):
    m = ok(w.as_("admin").post(MIG, json={"seller_entity_id": eid, "effective_date": TODAY.isoformat(),
                                          "reason": "Australian pilot: automatic GST"}), 201)
    ok(w.as_("finance").post(f"{MIG}/{m['id']}/approve", json=WHY))
    ok(w.as_("zoiko.approver").post(f"{MIG}/{m['id']}/confirm", json=WHY))
    tm.apply_due(w.db, TODAY)
    w.db.commit()


def build(db, mp):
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

    make_super_admin(db, "zoiko.approver@example.com", PlatformRole.TENANT_TAX_APPROVER)
    org = make_organization(db, code="AMAZONS", name="AMAZONS")
    for who, role in (("admin", UserRole.ORG_ADMIN), ("finance", UserRole.FINANCE_APPROVER)):
        _user(db, f"{who}@example.com", role, org.id)
    db.commit()
    w = Amazons(db)
    eid = new_company(w, "admin", "AU1", AU1)
    reg = request_abn(w, "admin", eid, "80 000 000 001")
    ok(w.as_("finance").post(f"{T}/registrations/{reg}/check/approve", json=WHY))
    for i in request_sales(w, "admin", eid):
        ok(w.as_("finance").post(f"{T}/activations/{i}/check/approve", json=WHY))
        ok(w.as_("zoiko.approver").post(f"{T}/activations/{i}/approve", json=WHY))
    for name, code in ((SAAS, "AU-SAAS-001"), (SETUP, "AU-SETUP-001")):
        db.add(Product(organization_id=org.id, name=name, code=code, default_price=200, currency="AUD"))
    db.commit()
    classify(w, SAAS, "DIG-STD")
    classify(w, SETUP, "SVC-STD")
    ok(w.as_("admin").put(f"{T}/legal-entities/{eid}/numbering", json={"invoice_series_code": "AU1", "credit_note_series_code": "CAU1"}))
    move(w, eid)
    for name, (country, address, kind, confirmed) in CUSTOMERS.items():
        c = on_the_form(w, name, country, address, kind, billed_by_entity_id=eid)
        if confirmed:
            assert confirm(w, c["id"], country, address)["result"] == "created"

    # AU2: an ABN and a series of its own; no sale types and no move, so it stays on manual tax
    two = new_company(w, "admin", "AU2", AU2, address_line1="2 George Street")
    reg = request_abn(w, "admin", two, ABNS["AU2"])
    ok(w.as_("finance").post(f"{T}/registrations/{reg}/check/approve", json=WHY))
    ok(w.as_("admin").put(f"{T}/legal-entities/{two}/numbering", json={"invoice_series_code": "AU2", "credit_note_series_code": "CAU2"}))

    # The other organization, with its own Australian company and customer
    other = make_organization(db, code="OTHERAU", name="Other Org")
    for who, role in (("other.admin", UserRole.ORG_ADMIN), ("other.finance", UserRole.FINANCE_APPROVER)):
        _user(db, f"{who}@example.com", role, other.id)
    db.commit()
    new_company(w, "other.admin", "AU1", "Elsewhere Pty Ltd", address_line1="9 Other Street")
    on_the_form(w, "Elsewhere Buyer Ltd", "AU", MELBOURNE, who="other.admin")
    db.commit()


@pytest.fixture(scope="module", autouse=True)
def build_this_world():
    """`template` builds whatever _build of its own module makes; here that is AMAZONS."""
    from tests.privacy import test_au_pilot_evidence as shared

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(shared, "_build", build)
        yield


@pytest.fixture()
def w(build_this_world, db_session, client_for, monkeypatch):  # noqa: F811
    assert db_session.get_bind().dialect.name == "postgresql"
    _patch(monkeypatch)
    world = Amazons(db_session)
    world.mails = []
    monkeypatch.setattr("app.modules.commercial.entitlement_enforcement.customer_capacity", lambda *a, **k: (None, None))   # no plans here
    monkeypatch.setattr("app.services.email_service._send_with_retry",
                        lambda cfg, msg, sender, to, **kw: world.mails.append(_mail(msg)))
    assert world.company("AU1").tax_regime == EntityTaxRegime.GOVERNED
    assert world.company("AU2").tax_regime == EntityTaxRegime.LEGACY_MANUAL
    return world


# ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────

def draft(w, customer, products=(SAAS,), *, company="AU1", rate="0"):
    """Saved as the invoice page does it. `rate` is what a person typed: used on manual tax, ignored on automatic tax."""
    c = w.as_("admin")
    inv = ok(c.post(INV, json={
        "customer_id": customer["id"], "issue_date": TODAY.isoformat(), "tax_date": TODAY.isoformat(), "currency": "AUD",
        "due_date": (TODAY + timedelta(days=30)).isoformat(), "seller_entity_id": w.company(company).id}), 201)
    ok(c.put(f"{INV}/{inv['id']}/items", json={"items": [
        {"line_number": n, "product_id": w.product(p).id, "description": p, "unit_price": "200.00", "quantity": "1",
         "tax_percentage": rate, "price_source": "negotiated"} for n, p in enumerate(products, start=1)]}))
    return inv["id"], ok(c.post(f"{T}/invoices/{inv['id']}/ensure-quote"))["quote"]


def issued(w, name="Test customer Melbourne Ltd", products=(SAAS,), **over):
    inv_id, _ = draft(w, w.customer(name), products, **over)
    ok(w.as_("admin").post(f"{INV}/{inv_id}/send-email"))
    w.db.expire_all()
    assert w.db.get(Invoice, inv_id).status == InvoiceStatus.SENT
    return inv_id


def request_credit(w, inv_id, fraction="1", reason="Service cancelled early", **over):
    rows = ok(w.as_("admin").get(f"{INV}/{inv_id}/items"))
    return w.as_("admin").post(f"{T}/invoices/{inv_id}/credit-notes", json={
        "lines": [{"invoice_item_id": r["id"], "fraction": fraction} for r in rows], "reason": reason, **over})


def credited(w, inv_id, *a, **over):
    note = ok(request_credit(w, inv_id, *a, **over), 201)
    assert w.as_("admin").post(f"{CN}/{note['credit_note_id']}/approve", params=WHY).status_code in (400, 403)      # not the maker
    ok(w.as_("finance").post(f"{CN}/{note['credit_note_id']}/approve", params=WHY))
    ok(w.as_("admin").post(f"{CN}/{note['credit_note_id']}/issue"))
    w.db.expire_all()
    return note


def held(w, inv_id, quote, reason):
    """Not issued, nothing sent, no GST guessed (neither 10% nor 0%), and the reason is the expected one."""
    assert quote is None or (quote["status"] not in ("QUOTED", "VALIDATED") and quote.get("tax_amount") is None), quote
    message = refused(w, inv_id)
    assert re.search(reason, message), message
    assert D(str(invoice(w, inv_id)["tax_amount"] or 0)) == 0
    pdf = download(w, "invoices", inv_id)
    assert marks(pdf) == ["DRAFT"] and "Not worked out yet" in pdf and "Tax Invoice" not in pdf and not re.search(r"\b1?0%", pdf), pdf
    return message


# ── 1. setup ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_1_the_whole_setup_step_by_step_and_nobody_approves_their_own_step(w):
    """A third company, from nothing to its first automatic invoice, with a refusal tried at every step."""
    admin, finance, zoiko = (lambda: w.as_("admin")), (lambda: w.as_("finance")), (lambda: w.as_("zoiko.approver"))
    refusal = (400, 403, 409)
    eid = new_company(w, "admin", "AU3", AU3, address_line1="3 George Street")
    states = lambda: {k: v.get("state") or v for k, v in ok(admin().get(f"{CS}/AU", params={"seller_entity_id": eid}))["steps"].items()}  # noqa: E731
    sale = lambda: {(i["state"], i["waiting_for"]) for i in  # noqa: E731
                    ok(admin().get(f"{CS}/AU", params={"seller_entity_id": eid}))["steps"]["sale_types"]["items"]}

    # ABN: waits for the Finance Approver; no sale type can be asked for before it
    assert admin().post(f"{CS}/AU/registration", json={"seller_entity_id": eid, "registration_number": "80 000 000 066",
                                                       "valid_from": "2026-01-01"}).status_code == 400
    reg = request_abn(w, "admin", eid, ABNS["AU3"])
    waiting = ok(finance().get("/api/v1/approvals"))["items"]
    assert [i["key"] for i in waiting] == [f"registration:{reg}"], waiting
    assert admin().post(f"{T}/registrations/{reg}/check/approve", json=WHY).status_code in refusal
    ok(finance().post(f"{T}/registrations/{reg}/check/approve", json=WHY))

    # Sale types: Finance Approver first, then Zoiko, and never a person who published the market
    ids = request_sales(w, "admin", eid)
    first = f"{T}/activations/{ids[0]}"
    assert zoiko().post(f"{first}/approve", json=WHY).status_code in refusal
    assert admin().post(f"{first}/check/approve", json=WHY).status_code in refusal
    for i in ids:
        ok(finance().post(f"{T}/activations/{i}/check/approve", json=WHY))
    assert sale() == {("waiting", "Zoiko's Tenant Tax Approver")}
    assert finance().post(f"{first}/approve", json=WHY).status_code in refusal
    publisher = w.db.query(User).filter_by(email="market.publisher@example.com").one()
    w.db.add(UserPlatformRole(user_id=publisher.id, platform_role=PlatformRole.TENANT_TAX_APPROVER))
    w.db.commit()
    r = w.as_("market.publisher").post(f"{first}/approve", json=WHY)
    assert r.status_code == 403 and "published this market" in r.text, r.text
    for i in ids:
        ok(zoiko().post(f"{T}/activations/{i}/approve", json=WHY))
    assert sale() == {("approved", None)}

    # Product tax code: proposed by the admin, approved by the Finance Approver
    w.db.add(Product(organization_id=w.org_id, name="Third plan", code="AU-SAAS-003", default_price=200))
    w.db.commit()
    code = next(c for c in ok(admin().get(f"{CS}/tax-codes"))["items"] if c["code"] == "DIG-STD")
    prop = ok(admin().post(f"{CS}/products", json={"items": [{"product_id": w.product("Third plan").id,
                                                              "tax_code_id": code["tax_code_id"]}]}))["items"][0]["proposal_id"]
    assert admin().post(f"{T}/product-classifications/{prop}/approve", json=WHY).status_code in refusal
    ok(finance().post(f"{T}/product-classifications/{prop}/approve", json=WHY))

    # Customer: listed as not confirmed until a person confirms the address
    c = on_the_form(w, "Third Buyer Ltd", "AU", MELBOURNE, billed_by_entity_id=eid)
    step = lambda: [i["name"] for i in ok(admin().get(f"{CS}/AU", params={"seller_entity_id": eid}))["steps"]["customers"]["here"]["items"]]  # noqa: E731
    assert "Third Buyer Ltd" in step()
    assert confirm(w, c["id"], "AU", MELBOURNE) == {"customer_id": c["id"], "result": "created", "address_id": pytest.approx(1, abs=10**6),
                                                    "warnings": []}
    assert "Third Buyer Ltd" not in step()

    # Series, then the dry run on an invoice issued with a typed 10%: same GST, nothing saved
    numbers = ok(admin().put(f"{T}/legal-entities/{eid}/numbering", json={"invoice_series_code": "AU3", "credit_note_series_code": "CAU3"}))
    assert numbers["example_invoice_number"].startswith(f"AU3/{TODAY.year}/")
    manual = issued(w, "Third Buyer Ltd", ("Third plan",), company="AU3", rate="10")
    assert amounts(invoice(w, manual)) == (D("200"), D("20"), D("220"))
    before = invoice(w, manual)
    dry = ok(admin().post(f"{MIG}/dry-run/{eid}"))
    assert dry["saved"] is False and dry["summary"] == {"checked": 1, "differ": 0, "not_determined": 0}, dry
    assert D(dry["invoices"][0]["governed_tax"]) == D("20") and invoice(w, manual) == before
    assert w.company("AU3").tax_regime == EntityTaxRegime.LEGACY_MANUAL

    # The move: Finance Approver, then Zoiko; each person only their own step
    m = f"{MIG}/{ok(admin().post(MIG, json={'seller_entity_id': eid, 'effective_date': TODAY.isoformat(), 'reason': 'Third company'}), 201)['id']}"
    assert admin().post(f"{m}/approve", json=WHY).status_code in refusal
    assert zoiko().post(f"{m}/confirm", json=WHY).status_code in refusal
    ok(finance().post(f"{m}/approve", json=WHY))
    assert finance().post(f"{m}/confirm", json=WHY).status_code in refusal
    assert w.company("AU3").tax_regime == EntityTaxRegime.LEGACY_MANUAL
    ok(zoiko().post(f"{m}/confirm", json=WHY))
    tm.apply_due(w.db, TODAY)
    w.db.commit()
    assert w.company("AU3").tax_regime == EntityTaxRegime.GOVERNED and states()

    # Automatic: the typed 0% is ignored
    inv = invoice(w, issued(w, "Third Buyer Ltd", ("Third plan",), company="AU3"))
    assert amounts(inv) == (D("200"), D("20"), D("220")) and inv["invoice_number"].startswith(f"AU3/{TODAY.year}/")


# ── 2. the four sale types ───────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["Test customer Melbourne Ltd", "Test consumer Melbourne"])
@pytest.mark.parametrize("product,code", [(SAAS, "DIG-STD"), (SETUP, "SVC-STD")])
def test_2_each_sale_type_is_issued_at_10_percent_with_a_full_tax_invoice(w, name, product, code):
    from app.modules.tax.rule_pack_integrity import compute_hash
    from app.modules.tax.rule_packs.au_gst_v3 import AuGstDomesticServicesV3 as Pack

    inv_id = issued(w, name, (product,))
    inv = invoice(w, inv_id)
    assert amounts(inv) == (D("200"), D("20"), D("220"))
    assert re.fullmatch(rf"AU1/{TODAY.year}/0*1", inv["invoice_number"]), inv["invoice_number"]
    q = w.db.get(TaxQuote, w.db.get(Invoice, inv_id).tax_quote_id)
    assert q.status == TaxQuoteStatus.COMMITTED and q.rule_pack_code_hash == compute_hash(Pack)
    assert [(l.outcome.name, D(l.effective_rate), l.tax_code) for l in q.lines] == [("STANDARD", D("10"), code)]
    pdf = flat(download(w, "invoices", inv_id))
    for part in ("Tax Invoice", inv["invoice_number"], AU1, "1 George Street", "ABN 80 000 000 001", name, product, "10%",
                 "Total excluding GST", "200.00", "20.00", "220.00"):
        assert part in pdf, (part, pdf)
    assert "DRAFT" not in pdf and pdf == flat(w.mails[-1].pdf)


def test_2_net_gst_and_total_are_printed_for_each_line_and_the_gst_is_locked(w):
    inv_id = issued(w, products=(SAAS, SETUP))
    assert amounts(invoice(w, inv_id)) == (D("400"), D("40"), D("440"))
    assert line_vat(w, inv_id) == [(SAAS, D("10"), D("20")), (SETUP, D("10"), D("20"))]
    pdf = flat(download(w, "invoices", inv_id))
    for product in (SAAS, SETUP):
        assert re.search(rf"{product}.{{0,80}}200\.00.{{0,40}}20\.00.{{0,20}}220\.00", pdf), (product, pdf)
    before = snapshot(w, inv_id)
    for method, url, body in (("put", f"{INV}/{inv_id}", {"tax_amount": "0", "total_amount": "400"}),
                              ("post", f"{INV}/{inv_id}/recalculate", None), ("post", f"{T}/invoices/{inv_id}/ensure-quote", None)):
        assert getattr(w.as_("admin"), method)(url, json=body).status_code < 500
        assert snapshot(w, inv_id) == before, url


# ── 3. adjustment notes ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("fraction,expected", [("1", ("200", "20", "220")), ("0.5", ("100", "10", "110"))])
@pytest.mark.parametrize("name", ["Test customer Melbourne Ltd", "Test consumer Melbourne"])
@pytest.mark.parametrize("product", [SAAS, SETUP])
def test_3_an_adjustment_note_reverses_the_gst_exactly_and_prints_the_reason(w, product, name, fraction, expected):
    inv_id = issued(w, name, (product,))
    note = credited(w, inv_id, fraction)
    assert amounts(note) == tuple(map(D, expected))
    pdf = flat(download(w, "credit-notes", note["credit_note_id"]))
    for part in ("Adjustment Note", invoice(w, inv_id)["invoice_number"], "Service cancelled early", "ABN 80 000 000 001",
                 f"{D(expected[1]):.2f}", f"{D(expected[2]):.2f}"):
        assert part in pdf, (part, pdf)


def test_3_a_one_word_reason_can_be_saved_but_never_approved_or_issued(w):
    """The draft is saved, so the reason can still be corrected; the Finance Approver's approval is where it stops."""
    inv_id = issued(w)
    note = ok(request_credit(w, inv_id, reason="Cancelled"), 201)["credit_note_id"]
    r = w.as_("finance").post(f"{CN}/{note}/approve", params=WHY)
    assert r.status_code == 400 and "at least two words" in r.json()["message"], r.text
    assert w.as_("admin").post(f"{CN}/{note}/issue").status_code == 400
    w.db.expire_all()
    assert w.db.get(CreditNote, note).status.name == "DRAFT"


def test_3_a_note_to_the_customer_is_printed_instead_of_the_reason(w):
    note = credited(w, issued(w), customer_note="Refund for the unused month")
    pdf = flat(download(w, "credit-notes", note["credit_note_id"]))
    assert "Refund for the unused month" in pdf and "Service cancelled early" not in pdf


# ── 4. held ──────────────────────────────────────────────────────────────────────────────────────────────────────

HELD = [("Test customer Auckland 2 Ltd", ABROAD), ("Test customer Norfolk Ltd", TERRITORY), ("Test customer Christmas Island", TERRITORY),
        ("Test customer No country", UNCONFIRMED), ("Test customer Unconfirmed", UNCONFIRMED)]


@pytest.mark.parametrize("name,reason", HELD, ids=[n.removeprefix("Test customer ") for n, _ in HELD])
def test_4_a_customer_outside_the_pilot_is_held_and_stays_held_after_recalculate(w, name, reason):
    inv_id, q = draft(w, w.customer(name))
    first = held(w, inv_id, q, reason)
    others = {ABROAD, TERRITORY, UNCONFIRMED} - {reason}
    assert not any(re.search(o, first) for o in others), first                         # its own reason, not another one's
    ok(w.as_("admin").post(f"{INV}/{inv_id}/recalculate"))
    held(w, inv_id, ok(w.as_("admin").post(f"{T}/invoices/{inv_id}/ensure-quote"))["quote"], reason)
    assert w.mails == []


def test_4_confirming_the_address_is_all_an_unconfirmed_customer_needs(w):
    c = w.customer("Test customer Unconfirmed")
    inv_id, q = draft(w, c)
    held(w, inv_id, q, UNCONFIRMED)
    assert confirm(w, c["id"], "AU", MELBOURNE)["result"] == "created"
    r = w.as_("admin").post(f"{INV}/{inv_id}/send-email")       # the total is new to the person: nothing goes out unseen
    assert r.status_code == 400 and r.json()["code"] == "TAX_CHANGED_REVIEW" and "220.00" in r.json()["message"], r.text
    assert w.mails == []
    ok(w.as_("admin").post(f"{INV}/{inv_id}/send-email"))
    assert len(w.mails) == 1
    assert amounts(invoice(w, inv_id)) == (D("200"), D("20"), D("220"))


def test_4_an_address_without_a_country_cannot_be_confirmed(w):
    c = w.customer("Test customer No country")
    row = confirm(w, c["id"], "", {"city": "Sampletown"})
    assert row["result"] == "error" and "country" in row["message"].lower(), row


@later(270, "the reason names the country, in plain words, and says that nothing was sent")
def test_4_the_auckland_reason_names_new_zealand_and_says_nothing_was_sent(w):
    inv_id, _ = draft(w, w.customer("Test customer Auckland 2 Ltd"))
    message = refused(w, inv_id)
    assert "New Zealand" in message and "Nothing was sent" in message and "NOT_DETERMINED" not in message, message


@finding(3, "a customer without a country gets the words of an unconfirmed address, which cannot be confirmed without a country")
def test_4_a_missing_country_has_its_own_reason(w):
    missing, unconfirmed = (refused(w, draft(w, w.customer(f"Test customer {n}"))[0]) for n in ("No country", "Unconfirmed"))
    assert missing != unconfirmed, missing


# ── 5. imported customers ────────────────────────────────────────────────────────────────────────────────────────

IMPORTS = {"NZ": ("Test customer Auckland Ltd", "1 Queen Street, Auckland 1010", "Test customer Auckland 2 Ltd", ABROAD),
           "NF": ("Test customer Norfolk (import)", "1 Taylors Road, Burnt Pine, Norfolk Island 2899", "Test customer Norfolk Ltd", TERRITORY)}


def imported(w, country):
    """The import wizard's two calls, with the columns of the file used in production."""
    name, address, _, _ = IMPORTS[country]
    text = ("Company Name *,Display Name,Email,Customer Type,Status,Billing Address,Billing Country,Payment Terms,Currency\n"
            f'{name},{name},import.{country.lower()}@example.com,business,active,"{address}",{country},net_30,AUD\n')
    preview = ok(w.as_("admin").post(f"{CUS}/import/preview", files={"file": ("customers.csv", text.encode(), "text/csv")}))
    done = ok(w.as_("admin").post(f"{CUS}/import/confirm", json={"session_id": preview["session_id"]}))
    assert (done["imported"], done["failed"]) == (1, 0), done["failed_details"]
    c = w.customer(name)
    ok(w.as_("admin").put(f"{CUS}/{c['id']}", json={"billed_by_entity_id": w.company("AU1").id}))
    return c


def test_5_an_imported_new_zealand_customer_is_never_invoiced_with_a_guessed_gst(w):
    """Whatever the import fills in, the invoice is held."""
    inv_id, q = draft(w, imported(w, "NZ"))
    held(w, inv_id, q, f"{UNCONFIRMED}|{ABROAD}")


@pytest.mark.parametrize("country", [
    pytest.param("NZ", marks=later(274, "the import fills in the tax address")),
    pytest.param("NF", marks=later("274/263", "the import fills in the tax address, and Norfolk Island is a territory of Australia"))])
def test_5_an_imported_customer_is_held_for_the_same_reason_as_one_typed_by_hand(w, country):
    _, _, by_hand, reason = IMPORTS[country]
    typed = held(w, *draft(w, w.customer(by_hand)), reason)
    assert held(w, *draft(w, imported(w, country)), reason) == typed


# ── 6. two companies in one organization ─────────────────────────────────────────────────────────────────────────

def test_6_au2_stays_on_manual_tax_with_its_own_numbers_and_au1_is_not_touched(w):
    one = issued(w)
    before, pdf = snapshot(w, one), download(w, "invoices", one)
    c = on_the_form(w, "Second Company Buyer Ltd", "AU", MELBOURNE, billed_by_entity_id=w.company("AU2").id)
    # The typed rate is used as typed, and an address nobody confirmed does not hold a manual invoice
    two = issued(w, c["company_name"], company="AU2", rate="10")
    zero = issued(w, c["company_name"], company="AU2", rate="0")
    assert amounts(invoice(w, two)) == (D("200"), D("20"), D("220")) and amounts(invoice(w, zero)) == (D("200"), D("0"), D("200"))
    assert w.db.get(Invoice, two).tax_quote_id is None
    s = flat(download(w, "invoices", two))
    assert AU2 in s and "2 George Street" in s and "ABN 80 000 000 033" in s and "80 000 000 001" not in s and "1 George Street" not in s
    states = {k: {i["state"] for i in ok(w.as_("admin").get(f"{CS}/AU", params={"seller_entity_id": w.company(k).id}))["steps"]["sale_types"]["items"]}
              for k in ("AU1", "AU2")}
    assert states["AU1"] == {"approved"} and "approved" not in states["AU2"], states
    assert snapshot(w, one) == before and download(w, "invoices", one) == pdf
    assert invoice(w, issued(w))["invoice_number"].endswith("2")                        # AU1's own count goes on: 1, then 2


@finding(1, "a company on manual tax ignores its own series and takes the organization's (INV-2026-00001)")
def test_6_au2_invoices_are_numbered_in_the_au2_series(w):
    number = invoice(w, issued(w, company="AU2", rate="10"))["invoice_number"]
    assert number.startswith("AU2/"), number


# ── 7. two organizations ─────────────────────────────────────────────────────────────────────────────────────────

def test_7_neither_organization_can_read_or_change_the_other(w):
    inv_id = issued(w)
    note = credited(w, inv_id, "0.5")
    before = snapshot(w, inv_id)
    eid, buyer = w.company("AU1").id, w.customer("Test customer Melbourne Ltd")
    theirs = w.db.query(User).filter_by(email="other.admin@example.com").one().organization_id
    their_company = w.db.query(SellerLegalEntity).filter_by(organization_id=theirs, entity_code="AU1").one().id
    their_buyer = next(c for c in ok(w.as_("other.admin").get(CUS))["items"])
    no = (400, 401, 403, 404)

    for who in ("other.admin", "other.finance"):
        c = w.as_(who)
        for url in (*_reads(inv_id), f"{CN}/{note['credit_note_id']}", f"{T}/credit-notes/{note['credit_note_id']}/pdf", f"{CUS}/{buyer['id']}",
                    f"{T}/legal-entities/{eid}", f"{T}/legal-entities/{eid}/numbering", f"{T}/customers/{buyer['id']}/tax-evidence",
                    f"{CS}/AU?seller_entity_id={eid}"):
            r = c.get(url)
            assert r.status_code in no and AU1 not in r.text and "Melbourne Ltd" not in r.text, (who, url, r.status_code, r.text[:300])
        for url in (CUS, INV, CN, f"{T}/legal-entities", f"{T}/registrations", f"{T}/activations", f"{CS}/AU"):
            r = c.get(url)
            assert AU1 not in r.text and "Test customer" not in r.text and "80000000001" not in r.text, (who, url, r.text[:300])

    abroad = w.as_("other.admin")
    writes = [("patch", f"{T}/legal-entities/{eid}", {"legal_name": "Taken Over Pty Ltd"}),
              ("put", f"{T}/legal-entities/{eid}/numbering", {"invoice_series_code": "XX"}),
              ("put", f"{CUS}/{buyer['id']}", {"company_name": "Taken Over Ltd"}),
              ("post", f"{CS}/AU/registration", {"seller_entity_id": eid, "registration_number": ABNS["ELSE"], "valid_from": "2026-01-01"}),
              ("post", MIG, {"seller_entity_id": eid, "effective_date": TODAY.isoformat(), "reason": "Not my company"}),
              ("post", f"{MIG}/dry-run/{eid}", None),
              ("post", f"{T}/invoices/{inv_id}/credit-notes", {"lines": [{"invoice_item_id": 1, "fraction": "1"}], "reason": "Not my invoice"}),
              ("post", INV, {"customer_id": their_buyer["id"], "issue_date": TODAY.isoformat(), "seller_entity_id": eid, "currency": "AUD"}),
              ("post", INV, {"customer_id": buyer["id"], "issue_date": TODAY.isoformat(), "seller_entity_id": their_company, "currency": "AUD"}),
              *[("post", f"{INV}/{inv_id}/{x}", {"reason": "Not my invoice"}) for x in ("void", "cancel", "send-email", "finalize", "recalculate")]]
    for method, url, body in writes:
        r = getattr(abroad, method)(url, json=body)
        assert r.status_code in no, (method, url, body, r.status_code, r.text[:300])
    row = confirm(w, buyer["id"], "NZ", AUCKLAND, who="other.admin")
    assert row["result"] == "error", row
    # and the other way round
    for method, url, body in (("patch", f"{T}/legal-entities/{their_company}", {"legal_name": "Taken Over Pty Ltd"}),
                              ("get", f"{T}/legal-entities/{their_company}", None), ("get", f"{CUS}/{their_buyer['id']}", None)):
        r = w.as_("admin").get(url) if method == "get" else w.as_("admin").patch(url, json=body)
        assert r.status_code in no and "Elsewhere" not in r.text, (method, url, r.status_code)
    assert snapshot(w, inv_id) == before and w.company("AU1").legal_name == AU1
    assert amounts(invoice(w, issued(w))) == (D("200"), D("20"), D("220"))              # the address is still Melbourne's


# ── 8. documents ─────────────────────────────────────────────────────────────────────────────────────────────────

def one_clean_address(text):
    """Wherever the seller's address is printed (its block, and the footer), the town is in it once and no comma is doubled."""
    found = re.findall(r"1 George Street(.*?)\b2000\b", text, re.S)
    assert found, flat(text)
    for rest in found:
        assert len(re.findall("sydney", rest, re.I)) == 1 and not re.search(r",\s*,", rest), rest


@pytest.mark.parametrize("document", [
    pytest.param(d, marks=later(275, "the printed address has no repeated town and no doubled comma")) for d in ("invoice", "adjustment note", "email")])
def test_8_the_sellers_town_is_printed_once(w, document):
    """As typed in production: the town and a comma at the end of the street, and the town again in its own field."""
    ok(w.as_("admin").patch(f"{T}/legal-entities/{w.company('AU1').id}", json={"address_line1": "1 George Street, Sydney,", "city": "sydney"}))
    inv_id = issued(w)
    text = (w.mails[-1].text if document == "email" else download(w, "invoices", inv_id) if document == "invoice"
            else download(w, "credit-notes", credited(w, inv_id)["credit_note_id"]))
    one_clean_address(text)


def test_8_the_sellers_address_typed_field_by_field_is_printed_once(w):
    inv_id = issued(w)
    for text in (download(w, "invoices", inv_id), w.mails[-1].text, download(w, "credit-notes", credited(w, inv_id)["credit_note_id"])):
        one_clean_address(text)


@later(256, "the estimate gives the heading the PDF will have")
def test_8_the_preview_gets_the_heading_of_the_pdf(w):
    c = w.customer("Test customer Melbourne Ltd")
    e = ok(w.as_("admin").post(f"{T}/invoices/estimate", json={
        "customer_id": c["id"], "seller_entity_id": w.company("AU1").id, "currency": "AUD", "tax_date": TODAY.isoformat(),
        "items": [{"product_id": w.product(SAAS).id, "quantity": "1", "unit_price": "200.00"}]}))
    assert D(str(e["totals"]["tax_amount"])) == D("20")
    assert e.get("document_title") == "Tax Invoice" and "Tax Invoice" in download(w, "invoices", issued(w))


@later(258, "the email uses the name on the PDF")
def test_8_the_credit_note_email_says_adjustment_note(w):
    note = credited(w, issued(w))
    w.mails.clear()
    ok(w.as_("admin").post(f"{CN}/{note['credit_note_id']}/send-email"))
    mail = w.mails[-1]
    assert "Adjustment Note" in flat(mail.pdf)
    assert "adjustment note" in mail.subject.lower() and "adjustment note" in mail.text.lower(), (mail.subject, mail.text)
    assert "credit note" not in mail.subject.lower(), mail.subject


@finding(2, "the credit note page asks for the customer's billing address and the server does not send it")
def test_8_the_credit_note_page_shows_the_customers_address(w):
    note = ok(w.as_("admin").get(f"{CN}/{credited(w, issued(w))['credit_note_id']}"))
    assert note["customer_name"] == "Test customer Melbourne Ltd"
    assert "1 Collins Street" in (note.get("customer_billing_address") or ""), sorted(note)


@finding(4, "nothing fills new_this_month, so the Customers page always says '0 joined this month'")
def test_8_customers_added_today_joined_this_month(w):
    kpi = ok(w.as_("admin").get(f"{CUS}/kpi"))
    assert kpi["new_customers_30d"] == len(CUSTOMERS)
    assert kpi["new_this_month"] == len(CUSTOMERS), kpi


@finding(5, "the invoice timeline shows InvoiceStatus.SENT instead of plain words")
def test_8_the_timeline_names_each_status_in_plain_words(w):
    rows = ok(w.as_("admin").get(f"{INV}/{issued(w)}/timeline"))
    titles = [r["title"] for r in rows["entries"] if r["event_type"] == "status_change"]
    assert "Status changed to sent" in titles and not any("InvoiceStatus" in t for t in titles), titles
