"""UK VAT pilot, release evidence (ZB-PC-03-UKVAT-001, 28 Dec 2026): the negative and edge cases of T01-T30.

The rule under test: in scope -> the right VAT; out of scope -> blocked with a clear reason, never a silent 20% or 0%.
Same world as test_uk_vat_full_check (one Indian organization, one governed UK company, everything done through the API by
the right people) on PostgreSQL. docs/tax/uk_pilot_evidence/TEST_MATRIX.md maps every test here to its memo row."""
import re
import threading
import time
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.core.dependencies import get_current_user
from app.core.security import create_access_token
from app.database import get_db
from app.main import app
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.billing.models import (
    CreditNote, Invoice, InvoiceStatus, InvoiceStatusHistory, Payment, PaymentAllocation, Product,
)
from app.modules.tax.enums import EntityTaxRegime, TaxOperatingMode, TaxQuoteStatus, TransactionClass
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.models import SellerLegalEntity
from app.modules.tax.quote_models import TaxQuote
from tests.market_gates import draft_market
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_uk_vat_full_check import (  # noqa: F401
    CN, CS, CUS, INV, IS_PG, MIG, PAY, SELLER, T, TODAY, WHY, _credit, amounts, customer, db_session, download, draft, estimate,
    flat, invoice, line_vat, lines, marks, ok, pay, seller_is_uk1, sent, template, uk, x,
)
from tests.test_tax_phase3b_packs import GATES, _user, published_rate

pytestmark = [pytest.mark.skipif(not IS_PG, reason="needs a local PostgreSQL in BILLING_DATABASE_URL (CI has one)"),
              pytest.mark.usefixtures("fixed_fx_rate")]
D = Decimal
SAAS = [("SaaS", "100.00", "1")]


# ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────

def refused(w, inv_id, *words):
    """Neither way of issuing works, the reason says why, and nothing reached the customer or changed on the invoice."""
    sent_before = len(w.mails)
    for path in ("finalize", "send-email"):
        r = w.as_("maker").post(f"{INV}/{inv_id}/{path}")
        assert r.status_code == 400, (path, r.status_code, r.text)
        message = r.json()["message"]
        for word in words:
            assert word.lower() in message.lower(), (path, word, message)
        assert "Traceback" not in message and "SELECT" not in message
    w.db.expire_all()
    inv = w.db.get(Invoice, inv_id)
    assert inv.status == InvoiceStatus.DRAFT and inv.sent_at is None and len(w.mails) == sent_before
    return message


def held(w, inv_id, quote, *words):
    """No VAT was worked out: not 20%, not 0%, and the draft PDF says so."""
    assert quote is None or (quote["status"] not in ("QUOTED", "VALIDATED") and quote.get("tax_amount") is None), quote
    message = refused(w, inv_id, *words)
    pdf = download(w, "invoices", inv_id)
    assert marks(pdf) == ["DRAFT"] and "Not worked out yet" in pdf and "20%" not in pdf and "0%" not in pdf, pdf
    return message


def buyer(w, name, country, address, *, postal=None, city=None, **over):
    c = ok(w.as_("maker").post(CUS, json={
        "company_name": name, "display_name": name, "currency": "GBP", "customer_type": "business",
        "email": f"{name.lower().replace(' ', '.')}@example.com", "billing_country": country[1], "billing_address": address,
        **over}), 201)
    res = ok(w.as_("maker").post(f"{CS}/customers", json={"items": [{"customer_id": c["id"], "country_code": country[0],
                                                                     "postal_code": postal, "city": city}]}))
    assert res["items"][0]["result"] == "created", res
    return c


def snapshot(w, inv_id):
    """Everything about an issued invoice that must never change."""
    w.db.expire_all()
    inv = w.db.get(Invoice, inv_id)
    q = w.db.get(TaxQuote, inv.tax_quote_id)
    return (inv.invoice_number, inv.status, inv.tax_date, inv.subtotal, inv.tax_amount, inv.total_amount, inv.tax_quote_id,
            q.status, q.rule_pack_version_id, q.rule_pack_code_hash, q.tax_amount, tuple(line_vat(w, inv_id)))


class Many:
    """Requests that arrive at the same time: every request gets its own database session, as in production."""

    def __init__(self, w):
        w.db.rollback()
        w.db.expire_all()
        factory = sessionmaker(bind=w.db.get_bind(), autoflush=False, autocommit=False)

        def db():
            s = factory()
            try:
                yield s
            finally:
                s.close()

        def who(request: Request, s=Depends(get_db)):
            return s.query(User).filter(User.email == request.headers["x-test-user"]).one()

        self.w, self.db, self.who = w, db, who

    def post(self, *calls, who="maker", hold=None):
        """calls: (url, json[, headers]). Returns the responses in order. hold: an invoice id whose row stays locked
        until every request has read it as a draft and is waiting, so the requests really overlap."""
        app.dependency_overrides[get_db] = self.db
        app.dependency_overrides[get_current_user] = self.who
        gate, out = threading.Barrier(len(calls), timeout=30), [None] * len(calls)

        def run(i, url, body, headers=None):
            client = TestClient(app, raise_server_exceptions=False)
            gate.wait()
            out[i] = client.post(url, json=body, headers={"x-test-user": f"{who}@example.com", **(headers or {})})

        threads = [threading.Thread(target=run, args=(i, *c)) for i, c in enumerate(calls)]
        if hold:
            self.w.db.query(Invoice.id).filter(Invoice.id == hold).with_for_update().one()
        [t.start() for t in threads]
        if hold:
            waiting = text("select count(*) from pg_stat_activity where datname = current_database() and wait_event_type = 'Lock'")
            until = time.monotonic() + 45
            with self.w.db.get_bind().connect() as watch:
                while watch.execute(waiting).scalar() < len(calls):
                    watch.rollback()
                    assert time.monotonic() < until, "the requests never overlapped"
                    time.sleep(0.05)
            self.w.db.rollback()
        [t.join(60) for t in threads]
        assert all(r is not None for r in out), "a request never finished (deadlock?)"
        self.w.db.rollback()
        self.w.db.expire_all()
        return out


# ── T01, T29, T30: the pack in force and the trail behind one invoice ────────────────────────────────────────────

def test_t01_t29_an_issued_invoice_can_be_traced_back_to_the_exact_rule_pack_code_registration_and_product_code(uk):
    from app.modules.tax.rule_pack_integrity import compute_hash
    from app.modules.tax.rule_pack_retention import load_manifest
    from app.modules.tax.rule_packs.gb_vat_v3 import UkVatDomesticServicesV3 as Pack

    listed = load_manifest()[(Pack.code, "3")]["code_hash"]
    inv_id = sent(uk, customer(uk), [("SaaS", "100.00", "1"), ("Setup fee", "50.00", "1")])
    inv = uk.db.get(Invoice, inv_id)
    q = uk.db.get(TaxQuote, inv.tax_quote_id)
    assert q.status == TaxQuoteStatus.COMMITTED and q.rule_pack_code_hash == listed == compute_hash(Pack)
    assert q.context_fingerprint and q.document_hash
    assert [(l.outcome.name, D(l.effective_rate), l.transaction_class.name) for l in sorted(q.lines, key=lambda l: l.line_number)] == [
        ("STANDARD", D("20"), "B2C_DIGITAL"), ("STANDARD", D("20"), "B2C_SERVICES")]
    assert [l.tax_code for l in sorted(q.lines, key=lambda l: l.line_number)] == ["DIG-STD", "SVC-STD"]
    assert q.decision_facts and "GB" in str(q.decision_facts)
    trail = ok(uk.as_("maker").get(f"{INV}/{inv_id}/status-history"))
    assert [h["to_status"].lower() for h in trail].count("sent") == 1 and trail[0]["changed_by"]


def test_t19_t30_a_later_rate_change_never_reaches_earlier_tax_dates_or_issued_invoices(uk):
    """A test-only 25% from tomorrow. Today's invoices stay at 20%, before and after it is published; tomorrow's take 25%."""
    from datetime import datetime

    from app.modules.tax.enums import RateVersionStatus
    from app.modules.tax.registry_models import TaxComponent, TaxRateVersion

    cust = customer(uk)
    issued = sent(uk, cust, SAAS)
    waiting, q = draft(uk, cust, SAAS)
    assert D(q["totals"]["tax_amount"]) == D("20")
    before, pdf_before = snapshot(uk, issued), download(uk, "invoices", issued)
    tomorrow = TODAY + timedelta(days=1)

    component = uk.db.query(TaxComponent).filter_by(code="GB-VAT").one()
    old = uk.db.query(TaxRateVersion).filter_by(component_id=component.id, tax_code="STANDARD", product_scope="GENERAL").one()
    from app.modules.tax.registry_models import TaxLegalSourceRevision

    source = uk.db.get(TaxLegalSourceRevision, old.source_revision_id)
    # As the pipeline does it: the open-ended 20% is superseded by a 20% that ends, then the new rate starts.
    old.status, old.superseded_at = RateVersionStatus.SUPERSEDED, datetime.utcnow()
    uk.db.flush()
    published_rate(uk.db, component, source, "20", old.valid_from, tomorrow)
    published_rate(uk.db, component, source, "25", tomorrow)
    uk.db.commit()

    assert snapshot(uk, issued) == before and download(uk, "invoices", issued) == pdf_before
    ok(uk.as_("maker").post(f"{T}/invoices/{waiting}/ensure-quote"))
    ok(uk.as_("maker").post(f"{INV}/{waiting}/finalize"))
    assert amounts(invoice(uk, waiting)) == (D("100"), D("20"), D("120"))
    future, q = draft(uk, cust, SAAS, tax_date=tomorrow.isoformat())
    assert q["status"] == "QUOTED" and D(q["totals"]["tax_amount"]) == D("25"), q
    note = _credit(uk, issued, "1")                                          # credited at the rate it was charged at
    assert amounts(note) == (D("100"), D("20"), D("120"))


# ── T06: the seller is not VAT-registered ────────────────────────────────────────────────────────────────────────

def test_t06_a_company_without_a_vat_registration_cannot_ask_for_vat_or_be_switched_to_it(uk):
    eid = ok(uk.as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": "UK2", "legal_name": "Unregistered UK Ltd", "country_code": "GB", "address_line1": "1 Other Street",
        "city": "Leeds", "postal_code": "LS1 1AA", "timezone": "Europe/London"}), 201)["id"]
    c = uk.as_("admin")
    r = c.post(f"{CS}/GB/activations", json={"seller_entity_id": eid, "sale_types": ["B2B_DIGITAL"], "effective_from": "2026-01-01"})
    assert r.status_code == 400 and "VAT registration number first" in r.json()["message"], r.text
    r = c.post(MIG, json={"seller_entity_id": eid, "effective_date": TODAY.isoformat(), "reason": "Trying without a VAT number"})
    assert r.status_code == 400, r.text
    r = c.post(f"{T}/legal-entities/{eid}/regime", json={"tax_regime": "governed", "reason": "Trying without a VAT number"})
    assert r.status_code == 400, r.text
    r = c.patch(f"{T}/legal-entities/{eid}", json={"tax_regime": "governed"})
    uk.db.expire_all()
    assert uk.db.get(SellerLegalEntity, eid).tax_regime == EntityTaxRegime.LEGACY_MANUAL, r.text
    e = estimate(uk, customer(uk), SAAS, seller=eid)
    assert (e["action"], e["totals"]) == ("not_governed", None)


def test_t06_an_invoice_dated_before_the_vat_registration_is_blocked(uk):
    """UK1 is registered from 1 January 2026. The day before, it cannot charge VAT."""
    inv_id, q = draft(uk, customer(uk), SAAS, tax_date="2025-12-31")
    held(uk, inv_id, q)


def test_t06_an_invoice_dated_after_the_vat_registration_ended_is_blocked(uk):
    cust = customer(uk)
    issued = sent(uk, cust, SAAS)
    before = snapshot(uk, issued)
    from app.modules.tax.models import EntityTaxRegistration

    reg = uk.db.query(EntityTaxRegistration).filter_by(organization_id=uk.org_id, seller_entity_id=uk.uk1.id).one()
    r = uk.as_("admin").patch(f"{T}/registrations/{reg.id}", json={"valid_to": TODAY.isoformat()})
    ok(r)
    uk.as_("finance").post(f"{T}/registrations/{reg.id}/check/approve", json=WHY)
    uk.db.expire_all()
    assert reg.valid_to == TODAY
    inv_id, q = draft(uk, cust, SAAS)
    held(uk, inv_id, q)
    assert snapshot(uk, issued) == before


# ── T07, T08: who issues ─────────────────────────────────────────────────────────────────────────────────────────

def test_t07_another_organizations_company_cannot_be_the_seller(uk):
    other = make_organization(uk.db, code="OTHER", name="Other Org")
    entity = LegalEntityService(uk.db).ensure_default_entity(other.id)
    uk.db.commit()
    r = uk.as_("maker").post(INV, json={"customer_id": customer(uk)["id"], "issue_date": TODAY.isoformat(),
                                       "seller_entity_id": entity.id, "currency": "GBP"})
    assert r.status_code in (400, 404), r.text


@pytest.mark.parametrize("missing,words", [
    ({"address_line1": None}, "address"), ({"address_line1": "  "}, "address"), ({"postal_code": None, "city": None}, "address"),
    ({"primary_tax_id": None}, "VAT"), ({"primary_tax_id": "GB999999973"}, "VAT")])
def test_t08_a_governed_uk_company_without_its_own_name_address_and_registered_vat_number_cannot_issue(uk, missing, words):
    cust = customer(uk)
    inv_id, _ = draft(uk, cust, SAAS)
    r = uk.as_("admin").patch(f"{T}/legal-entities/{uk.uk1.id}", json=missing)
    if r.status_code != 200:                                    # refused on the company page: the invoice can never lack it
        assert r.status_code in (400, 422), r.text
        return
    refused(uk, inv_id, words)
    assert marks(download(uk, "invoices", inv_id)) == ["DRAFT"]


def test_t08_a_company_cannot_lose_its_legal_name(uk):
    for name in (None, "", "   "):
        r = uk.as_("admin").patch(f"{T}/legal-entities/{uk.uk1.id}", json={"legal_name": name})
        uk.db.expire_all()
        assert r.status_code in (400, 422) and uk.uk1.legal_name == SELLER[0], (name, r.text)


# ── T09: who buys ────────────────────────────────────────────────────────────────────────────────────────────────

def test_t09_a_business_customer_without_an_address_is_blocked_until_it_is_added(uk):
    """With or without a VAT number: a business can ask for a full VAT invoice, which states the customer's address."""
    cust = customer(uk, "No Street Ltd", billing_address=None)
    inv_id, _ = draft(uk, cust, SAAS)
    refused(uk, inv_id, "customer's address")
    ok(uk.as_("maker").put(f"{CUS}/{cust['id']}", json={"billing_address": "7 Real Street, Leeds, LS1 1AA"}))
    ok(uk.as_("maker").post(f"{INV}/{inv_id}/finalize"))
    assert "7 Real Street" in download(uk, "invoices", inv_id)


def test_t09_a_blank_customer_name_never_reaches_an_invoice(uk):
    for name in ("", "   ", None):
        r = uk.as_("maker").post(CUS, json={"company_name": name, "display_name": name, "email": "a@example.com", "currency": "GBP"})
        if r.status_code == 201:                                             # spaces only: never on an invoice
            cust = customer(uk, "Named Later Ltd")
            ok(uk.as_("maker").put(f"{CUS}/{cust['id']}", json={"company_name": name, "display_name": name}))
            inv_id, _ = draft(uk, cust, SAAS)
            refused(uk, inv_id, "customer's name")
        else:
            assert r.status_code in (400, 422), (name, r.text)


# ── T10, T11, T12, T13: across borders ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name,country,over", [
    ("Berlin Buyer GmbH", ("DE", "Germany"), {"vat_number": "DE811234567"}),
    ("Paris Person", ("FR", "France"), {"customer_type": "individual"}),
    ("Sydney Buyer Pty Ltd", ("AU", "Australia"), {}),
    ("Dublin Buyer Ltd", ("IE", "Ireland"), {"vat_number": "IE6388047V"})])
@pytest.mark.parametrize("product", ["SaaS", "Setup fee"])
def test_t10_t11_a_sale_to_an_overseas_customer_is_blocked_with_the_reason(uk, name, country, over, product):
    cust = buyer(uk, name, country, "1 Overseas Road", city="City", postal="10115", **over)
    inv_id, q = draft(uk, cust, [(product, "100.00", "1")])
    message = held(uk, inv_id, q)
    assert re.search(country[0] + r"\b|" + country[1] + "|this customer's country|outside|cross-border|not covered|UK", message), message
    assert "reverse charge" not in download(uk, "invoices", inv_id).lower()      # T13: no wording for a case that is not sold


def test_t12_a_company_outside_the_uk_cannot_charge_uk_vat(uk):
    primary = LegalEntityService(uk.db).get_default_entity(uk.org_id)
    c = uk.as_("admin")
    r = c.post(f"{CS}/GB/registration", json={"seller_entity_id": primary.id, "registration_number": "GB123456789",
                                             "valid_from": "2026-01-01"})
    assert r.status_code == 400, r.text
    r = c.post(MIG, json={"seller_entity_id": primary.id, "effective_date": TODAY.isoformat(), "reason": "Trying from India"})
    assert r.status_code == 400, r.text
    e = estimate(uk, customer(uk), SAAS, seller=primary.id)
    assert (e["action"], e["totals"]) == ("not_governed", None)


# ── T14, T16, T17: what is sold ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["VAT exempt training", "Zero-rated book", "Setup and training bundle"])
def test_t14_t16_t17_a_product_without_an_approved_code_is_held_even_next_to_approved_ones(uk, name):
    uk.db.add(Product(organization_id=uk.org_id, name=name, code=name.upper().replace(" ", "-"), default_price=100))
    uk.db.commit()
    codes = {c["code"] for c in ok(uk.as_("maker").get(f"{CS}/tax-codes"))["items"]}
    assert codes >= {"DIG-STD", "SVC-STD"}
    cust = customer(uk)
    inv_id, q = draft(uk, cust, [(name, "100.00", "1")])
    held(uk, inv_id, q)
    inv_id, q = draft(uk, cust, [("SaaS", "100.00", "1"), (name, "50.00", "1")])
    held(uk, inv_id, q)
    # asking for a standard-rated code changes nothing until a second person agrees, and it can be refused
    tc = next(c for c in ok(uk.as_("maker").get(f"{CS}/tax-codes"))["items"] if c["code"] == "SVC-STD")
    prop = ok(uk.as_("maker").post(f"{CS}/products", json={"items": [{"product_id": uk.product(name).id,
                                                                      "tax_code_id": tc["tax_code_id"]}]}))["items"][0]
    q = ok(uk.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))["quote"]
    held(uk, inv_id, q)
    assert uk.as_("maker").post(f"{T}/product-classifications/{prop['proposal_id']}/approve", json=WHY).status_code in (400, 403)
    ok(uk.as_("finance").post(f"{T}/product-classifications/{prop['proposal_id']}/reject", json={"reason": "Not standard rated, ask Tax"}))
    q = ok(uk.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))["quote"]
    held(uk, inv_id, q)


def test_t14_a_line_typed_by_hand_is_held(uk):
    inv_id, _ = draft(uk, customer(uk), SAAS)
    ok(uk.as_("maker").put(f"{INV}/{inv_id}/items", json={"items": [{"line_number": 1, "description": "Something else",
                                                                    "quantity": "1", "unit_price": "100", "tax_percentage": "20"}]}))
    q = ok(uk.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))["quote"]
    held(uk, inv_id, q)


# ── T18 / E: VAT-inclusive prices ────────────────────────────────────────────────────────────────────────────────

def test_t18_100_pounds_including_vat_is_83_33_plus_16_67(uk):
    incl = {"is_tax_inclusive": True}
    inv_id = sent(uk, customer(uk), [("SaaS", "100.00", "1", incl)])
    assert amounts(invoice(uk, inv_id)) == (D("83.33"), D("16.67"), D("100.00"))
    for s in (flat(download(uk, "invoices", inv_id)), flat(uk.mails[-1].pdf)):
        for part in ("£83.33", "£16.67", "£100.00"):
            assert part in s, (part, s)
        assert "£120.00" not in s and "£116.67" not in s
    e = estimate(uk, customer(uk, "Second Buyer Ltd"), [("SaaS", "100.00", "1", incl)])
    assert (D(str(e["totals"]["tax_amount"])), D(str(e["totals"]["total_amount"]))) == (D("16.67"), D("100.00"))


def test_t18_inclusive_and_exclusive_prices_on_one_invoice_are_held(uk):
    inv_id, q = draft(uk, customer(uk), [("SaaS", "100.00", "1", {"is_tax_inclusive": True}), ("Setup fee", "50.00", "1")])
    held(uk, inv_id, q)


# ── T20, T22, T23 / G: the same request twice ────────────────────────────────────────────────────────────────────

def _issued_once(w, inv_id):
    inv = w.db.get(Invoice, inv_id)
    assert inv.status == InvoiceStatus.SENT and inv.invoice_number
    assert w.db.query(Invoice).filter_by(organization_id=w.org_id, invoice_number=inv.invoice_number).count() == 1
    committed = w.db.query(TaxQuote).filter_by(organization_id=w.org_id, document_id=inv_id, status=TaxQuoteStatus.COMMITTED).all()
    assert [q.id for q in committed] == [inv.tax_quote_id]
    assert w.db.query(InvoiceStatusHistory).filter_by(invoice_id=inv_id, to_status=InvoiceStatus.SENT.value).count() == 1
    assert amounts(invoice(w, inv_id)) == (D("100"), D("20"), D("120"))


@pytest.mark.parametrize("path", ["finalize", "send-email"])
def test_t20_two_identical_issue_requests_at_once_issue_one_invoice(uk, path):
    inv_id, _ = draft(uk, customer(uk), SAAS)
    out = Many(uk).post(*[(f"{INV}/{inv_id}/{path}", None)] * 2, hold=inv_id)
    codes = sorted(r.status_code for r in out)
    assert codes == [200, 409], [(r.status_code, r.text[:300]) for r in out]
    _issued_once(uk, inv_id)
    assert len(uk.mails) == (1 if path == "send-email" else 0)


def test_t20_issue_and_email_at_once_issue_one_invoice(uk):
    inv_id, _ = draft(uk, customer(uk), SAAS)
    Many(uk).post((f"{INV}/{inv_id}/finalize", None), (f"{INV}/{inv_id}/send-email", None), hold=inv_id)
    _issued_once(uk, inv_id)
    assert len(uk.mails) <= 1


def test_t20_a_retry_after_a_timeout_does_not_issue_again(uk):
    inv_id, _ = draft(uk, customer(uk), SAAS)
    key = {"Idempotency-Key": "timeout-1"}
    first = ok(uk.as_("maker").post(f"{INV}/{inv_id}/finalize", headers=key))
    again = ok(uk.as_("maker").post(f"{INV}/{inv_id}/finalize", headers=key))
    assert first["invoice_number"] == again["invoice_number"]
    uk.as_("maker").post(f"{INV}/{inv_id}/finalize")                        # and without a key
    uk.db.expire_all()
    _issued_once(uk, inv_id)


def test_t20_many_invoices_at_once_get_different_numbers_in_one_series(uk):
    cust = customer(uk)
    body = {"customer_id": cust["id"], "issue_date": TODAY.isoformat(), "tax_date": TODAY.isoformat(), "seller_entity_id": uk.uk1.id,
            "currency": "GBP"}
    out = Many(uk).post(*[(INV, body)] * 6)
    assert [r.status_code for r in out] == [201] * 6, [r.text[:300] for r in out]
    numbers = sorted(r.json()["invoice_number"] for r in out)
    assert len(set(numbers)) == 6, numbers
    tails = sorted(int(re.search(r"(\d+)$", n).group(1)) for n in numbers)
    assert tails == list(range(tails[0], tails[0] + 6)), numbers


def _credit_body(w, inv_id, fraction):
    rows = ok(w.as_("maker").get(f"{INV}/{inv_id}/items"))
    return {"lines": [{"invoice_item_id": r["id"], "fraction": fraction} for r in rows], "reason": "Service cancelled"}


def test_t22_credits_can_never_add_up_to_more_than_the_invoice(uk):
    inv_id = sent(uk, customer(uk), SAAS)
    before = snapshot(uk, inv_id)
    _credit(uk, inv_id, "0.4")
    r = uk.as_("maker").post(f"{T}/invoices/{inv_id}/credit-notes", json=_credit_body(uk, inv_id, "0.7"))
    assert r.status_code == 400 and "100%" in r.text, r.text
    rest = _credit(uk, inv_id, "0.6")
    assert amounts(rest) == (D("60"), D("12"), D("72"))
    after = snapshot(uk, inv_id)
    assert after[2:] == before[2:] and after[0] == before[0]


def test_t20_two_identical_full_credit_requests_at_once_credit_the_invoice_once(uk):
    inv_id = sent(uk, customer(uk), SAAS)
    body = _credit_body(uk, inv_id, "1")
    out = Many(uk).post(*[(f"{T}/invoices/{inv_id}/credit-notes", body)] * 2)
    assert sorted(r.status_code for r in out) == [201, 400], [r.text[:300] for r in out]
    notes = uk.db.query(CreditNote).filter_by(organization_id=uk.org_id, invoice_id=inv_id).all()
    assert len(notes) == 1 and sum(n.total_amount for n in notes) == D("120"), [(r.status_code, r.text[:200]) for r in out]
    refused_text = next(r for r in out if r.status_code == 400).json()["message"]
    assert "beyond 100%" in refused_text and notes[0].credit_note_number in refused_text and "Void" in refused_text, refused_text
    cn_id = notes[0].id
    ok(uk.as_("finance").post(f"{CN}/{cn_id}/approve", params=WHY))
    out = Many(uk).post(*[(f"{CN}/{cn_id}/issue?apply=true", None)] * 2)     # issued once, however often it is pressed
    assert sorted(r.status_code for r in out) == [200, 400], [r.text[:300] for r in out]
    assert D(invoice(uk, inv_id)["balance_due"]) == 0


def test_t20_two_partial_credit_requests_at_once_can_both_exist_but_never_pass_100_percent(uk):
    inv_id = sent(uk, customer(uk), SAAS)
    url = f"{T}/invoices/{inv_id}/credit-notes"
    out = Many(uk).post(*[(url, _credit_body(uk, inv_id, "0.5"))] * 2)
    assert [r.status_code for r in out] == [201, 201], [r.text[:300] for r in out]                 # together exactly 100%
    out = Many(uk).post(*[(url, _credit_body(uk, inv_id, "0.01"))] * 2)
    assert [r.status_code for r in out] == [400, 400], [r.text[:300] for r in out]
    notes = uk.db.query(CreditNote).filter_by(organization_id=uk.org_id, invoice_id=inv_id).all()
    assert (sum(n.subtotal for n in notes), sum(n.tax_amount for n in notes), sum(n.total_amount for n in notes)) == (D(100), D(20), D(120))

    other = sent(uk, customer(uk, "Second Buyer Ltd"), SAAS)
    out = Many(uk).post(*[(f"{T}/invoices/{other}/credit-notes", _credit_body(uk, other, "0.6"))] * 2)
    assert sorted(r.status_code for r in out) == [201, 400], [r.text[:300] for r in out]


def _forced_twin(w, note_id, tag):
    """A second credit note like the ones the old code could store: a copy with its own number, written past the check."""
    from sqlalchemy import inspect

    from app.modules.tax.quote_models import CreditNoteTaxLine

    def copy(row, **over):
        values = {c.key: getattr(row, c.key) for c in inspect(type(row)).column_attrs if c.key != "id"}
        return type(row)(**{**values, **over})
    old = w.db.get(CreditNote, note_id)
    twin = copy(old, credit_note_number=f"{old.credit_note_number}-{tag}", numbering_sequence=old.numbering_sequence + 1000 * tag)
    w.db.add(twin)
    w.db.flush()
    for line in w.db.query(CreditNoteTaxLine).filter_by(credit_note_id=note_id).all():
        w.db.add(copy(line, credit_note_id=twin.id))
    w.db.commit()
    return twin.id


@pytest.mark.parametrize("fraction", ["1", "0.6"])
def test_t20_duplicates_stored_before_the_lock_are_stopped_at_approval_and_at_issue(uk, fraction):
    from tests.privacy.test_credit_note_flow import propose

    first = propose(uk, sent(uk, customer(uk), SAAS), fraction)["credit_note_id"]
    draft_twin, approved_twin = _forced_twin(uk, first, 1), _forced_twin(uk, first, 2)
    many = Many(uk)
    out = many.post(*[(f"{CN}/{i}/approve?reason=Checked+against+the+order", None) for i in (first, draft_twin)], who="finance")
    assert sorted(r.status_code for r in out) == [200, 400], [r.text[:300] for r in out]
    assert "beyond 100%" in next(r for r in out if r.status_code == 400).text
    uk.db.expire_all()
    approved = next(i for i in (first, draft_twin) if uk.db.get(CreditNote, i).status.value == "approved")
    twin = uk.db.get(CreditNote, approved_twin)                                 # both approved, as the old code allowed
    twin.status = uk.db.get(CreditNote, approved).status
    uk.db.commit()
    out = Many(uk).post(*[(f"{CN}/{i}/issue?apply=true", None) for i in (approved, approved_twin)])
    assert sorted(r.status_code for r in out) == [200, 400], [r.text[:300] for r in out]
    uk.db.expire_all()
    assert sum(1 for i in (first, draft_twin, approved_twin)
               if uk.db.get(CreditNote, i).status.value in ("issued", "partially_applied", "fully_applied")) == 1


def test_t20_the_same_debit_note_twice_at_once_is_charged_once(uk):
    from app.modules.billing.debit_note_models import DebitNote

    inv_id = sent(uk, customer(uk), SAAS)
    item = ok(uk.as_("maker").get(f"{INV}/{inv_id}/items"))[0]
    body = {"lines": [{"invoice_item_id": item["id"], "net_amount": "10.00"}], "reason": "Additional usage"}
    out = Many(uk).post(*[(f"{T}/invoices/{inv_id}/debit-notes", body)] * 2)
    assert sorted(r.status_code for r in out) == [201, 400], [r.text[:300] for r in out]
    assert "already adds exactly this" in next(r for r in out if r.status_code == 400).text
    ok(uk.as_("maker").post(f"{T}/invoices/{inv_id}/debit-notes", json={**body, "reason": "Additional usage in week 2"}), 201)
    assert uk.db.query(DebitNote).filter_by(invoice_id=inv_id).count() == 2


def test_t20_a_manual_tax_invoice_cannot_be_credited_twice_either(uk):
    from tests.privacy.test_credit_note_flow import manual_customer, manual_invoice

    cust = manual_customer(uk)
    inv_id = manual_invoice(uk, cust)                                           # 1000 + 180 = 1180
    body = {"customer_id": cust["id"], "invoice_id": inv_id, "credit_note_type": "full_credit", "subtotal": "1000.00",
            "tax_amount": "180.00", "total_amount": "1180.00", "currency": "INR", "issue_date": TODAY.isoformat(), "reason": "Cancelled"}
    out = Many(uk).post(*[(CN, body)] * 2)
    assert sorted(r.status_code for r in out) == [201, 400], [r.text[:300] for r in out]
    assert "beyond 100%" in next(r for r in out if r.status_code == 400).text


def test_t23_a_replayed_payment_settles_once(uk):
    cust = customer(uk)
    inv_id = sent(uk, cust, SAAS)
    body = {"customer_id": cust["id"], "amount": "120.00", "currency": "GBP", "payment_type": "manual",
            "payment_date": TODAY.isoformat(), "transaction_id": "bank-ref-0001"}
    mails = len(uk.mails)
    many = Many(uk)
    out = many.post(*[(PAY, body)] * 2)
    assert {r.status_code for r in out} <= {200, 201, 409} and any(r.status_code == 201 for r in out), [r.text[:300] for r in out]
    uk.as_("maker").post(PAY, json=body)                                    # and once more, later
    payment = uk.db.query(Payment).filter_by(organization_id=uk.org_id).one()
    assert len(uk.mails) - mails <= 1
    many.post(*[(f"{PAY}/{payment.id}/allocate", {"invoice_id": inv_id, "amount": "120.00"})] * 2)
    assert uk.db.query(PaymentAllocation).filter_by(invoice_id=inv_id).count() == 1
    inv = invoice(uk, inv_id)
    assert (inv["status"].lower(), D(inv["paid_amount"]), D(inv["balance_due"])) == ("paid", D("120"), D("0"))


# ── T21: one invoice, one credit note, every copy the same ───────────────────────────────────────────────────────

def test_t21_the_pdf_the_public_page_the_email_and_the_api_agree(uk):
    cust = customer(uk, "York Trading Ltd", vat_number="GB987654321")
    inv_id = sent(uk, cust, [("SaaS", "100.00", "1"), ("Setup fee", "50.00", "2")])
    api, mail = invoice(uk, inv_id), uk.mails[-1]
    assert amounts(api) == (D("200"), D("40"), D("240"))
    link = ok(uk.as_("maker").get(f"{INV}/{inv_id}/public-link"))
    page = ok(TestClient(app).get(f"/billing/invoices/public/{link['token']}"))
    assert page["invoice_number"] == api["invoice_number"] and page["display"]["tax_label"] == "VAT"
    assert [D(page[k].replace(",", "")) for k in ("subtotal", "tax_amount", "total_amount")] == [D("200"), D("40"), D("240")]
    assert [(i["description"], D(i["tax_percentage"]), D(i["tax_amount"])) for i in page["items"]] == line_vat(uk, inv_id)
    pdf = download(uk, "invoices", inv_id)
    assert flat(pdf) == flat(mail.pdf)                                      # the attachment is the document
    for content in (pdf, mail.text, str(page)):
        seller_is_uk1(content.replace("None", ""))
        for part in (api["invoice_number"], "York Trading Ltd", "SaaS", "Setup fee", "200.00", "40.00", "240.00", "VAT"):
            assert part in flat(content), (part, flat(content)[:1500])
    for content in (pdf, mail.html):
        assert "20%" in content


def test_t21_a_credit_notes_pdf_email_and_api_agree(uk):
    inv_id = sent(uk, customer(uk), SAAS)
    note = _credit(uk, inv_id, "0.5")
    ok(uk.as_("maker").post(f"{CN}/{note['credit_note_id']}/send-email"))
    api = ok(uk.as_("maker").get(f"{CN}/{note['credit_note_id']}"))
    assert amounts(api) == amounts(note) == (D("50"), D("10"), D("60"))
    pdf, mail = download(uk, "credit-notes", note["credit_note_id"]), uk.mails[-1]
    assert flat(pdf) == flat(mail.pdf)
    for part in (note["credit_note_number"], "50.00", "10.00", "60.00", "20%", invoice(uk, inv_id)["invoice_number"]):
        assert part in flat(pdf), part
    assert note["credit_note_number"] in mail.text and "60.00" in mail.text


# ── T24: other people ────────────────────────────────────────────────────────────────────────────────────────────

def _reads(inv_id):
    return (f"{INV}/{inv_id}", f"{INV}/{inv_id}/items", f"{INV}/{inv_id}/public-link", f"{INV}/{inv_id}/timeline",
            f"{INV}/{inv_id}/status-history", f"{INV}/{inv_id}/communications", f"{T}/invoices/{inv_id}/pdf",
            f"{T}/invoices/{inv_id}/credit-notes/creditable")


def test_t24_another_organization_cannot_read_or_change_the_invoice(uk):
    inv_id = sent(uk, customer(uk), SAAS)
    note = _credit(uk, inv_id, "0.5")
    before = snapshot(uk, inv_id)
    other = make_organization(uk.db, code="OTHER", name="Other Org")
    for who, role in (("other.admin", UserRole.ORG_ADMIN), ("other.maker", UserRole.BILLING_ADMIN), ("other.finance", UserRole.FINANCE_APPROVER)):
        _user(uk.db, f"{who}@example.com", role, other.id)
    uk.db.commit()
    for who in ("other.admin", "other.maker", "other.finance"):
        c = uk.as_(who)
        for url in (*_reads(inv_id), f"{CN}/{note['credit_note_id']}", f"{T}/credit-notes/{note['credit_note_id']}/pdf"):
            r = c.get(url)
            assert r.status_code in (400, 403, 404) and not re.search("Zoiko Test UK|120\\.0", r.text), (who, url, r.status_code, r.text)
        for url in ("void", "cancel", "send-email", "finalize", "recalculate"):
            assert c.post(f"{INV}/{inv_id}/{url}", json={"reason": "Not mine to change"}).status_code in (400, 403, 404), (who, url)
        assert c.post(f"{T}/invoices/{inv_id}/credit-notes", json={"lines": [{"invoice_item_id": 1, "fraction": "1"}],
                                                                   "reason": "Not mine to change"}).status_code in (400, 403, 404)
        assert ok(c.get(INV))["total"] == 0
    assert snapshot(uk, inv_id) == before


def test_t24_zoiko_staff_do_not_read_a_tenants_invoice(uk):
    inv_id = sent(uk, customer(uk), SAAS)
    make_super_admin(uk.db, "platform.admin@example.com", PlatformRole.PLATFORM_ADMINISTRATOR)
    for who in ("platform.admin", "zoiko.approver"):
        c = uk.as_(who)
        for url in _reads(inv_id):
            r = c.get(url)
            assert r.status_code in (400, 401, 403, 404) and "Zoiko Test UK" not in r.text, (who, url, r.status_code, r.text[:300])


def test_t24_stale_expired_and_missing_tokens_are_refused(uk):
    inv_id = sent(uk, customer(uk), SAAS)
    maker = uk.db.query(User).filter_by(email="maker@example.com").one()
    claims = {"user_id": maker.id, "role": maker.role.value, "organization_id": maker.organization_id}
    app.dependency_overrides.pop(get_current_user)
    app.dependency_overrides[get_db] = lambda: uk.db
    c = TestClient(app, raise_server_exceptions=False)

    def get(token, url):
        return c.get(url, headers={"Authorization": f"Bearer {token}"} if token else {}).status_code

    good = create_access_token(claims)
    assert get(good, f"{INV}/{inv_id}") == 200
    bad = [None, "x.y.z", good[:-3] + "abc", create_access_token(claims, timedelta(minutes=-5)),
           create_access_token({**claims, "organization_id": maker.organization_id + 1}),
           create_access_token({**claims, "role": UserRole.ORG_ADMIN.value})]
    for token in bad:
        for url in _reads(inv_id):
            assert get(token, url) == 401, (token, url)


def test_t24_a_guessed_or_withdrawn_public_link_shows_nothing(uk):
    inv_id = sent(uk, customer(uk), SAAS)
    token = ok(uk.as_("maker").get(f"{INV}/{inv_id}/public-link"))["token"]
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get(f"/billing/invoices/public/{token}").status_code == 200
    import base64

    plain = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
    parts = plain.split(".")
    forged = base64.urlsafe_b64encode(".".join([parts[0], str(inv_id + 1), *parts[2:]]).encode()).decode().rstrip("=")
    for guess in (str(inv_id), forged, token[:-2] + "AA", "abc"):
        r = c.get(f"/billing/invoices/public/{guess}")
        assert r.status_code in (400, 404, 422) and "Zoiko Test UK" not in r.text, (guess, r.status_code, r.text)
    ok(uk.as_("maker").post(f"{INV}/{inv_id}/public-link/revoke"))
    assert c.get(f"/billing/invoices/public/{token}").status_code in (400, 404)


# ── T25: nobody rewrites the VAT of an issued invoice ────────────────────────────────────────────────────────────

def test_t25_nobody_can_change_the_vat_of_an_issued_invoice(uk):
    cust = customer(uk)
    inv_id = sent(uk, cust, SAAS)
    before, pdf = snapshot(uk, inv_id), download(uk, "invoices", inv_id)
    make_super_admin(uk.db, "platform.admin@example.com", PlatformRole.PLATFORM_ADMINISTRATOR)
    make_super_admin(uk.db, "support@example.com", PlatformRole.SUPPORT_AGENT if hasattr(PlatformRole, "SUPPORT_AGENT")
                     else PlatformRole.AUDITOR)
    new_line = {**lines(uk, *SAAS)[0], "tax_percentage": "0", "unit_price": "50.00"}
    attempts = [
        ("put", f"{INV}/{inv_id}", {"discount_percentage": "50", "tax_date": "2026-01-02", "seller_entity_id": None}),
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
    for who in ("admin", "maker", "finance", "platform.admin", "support", "zoiko.approver"):
        for method, url, body in attempts:
            r = getattr(uk.as_(who), method)(url, json=body)
            assert r.status_code < 500, (who, method, url, r.text)
            assert snapshot(uk, inv_id) == before, (who, method, url, r.status_code, r.text[:300])
    assert download(uk, "invoices", inv_id) == pdf
    assert D(_credit(uk, inv_id, "0.5")["tax_amount"]) == D("10")            # the way that is allowed


def test_t25_a_typed_rate_on_a_draft_is_ignored(uk):
    inv_id, _ = draft(uk, customer(uk), SAAS)
    ok(uk.as_("maker").put(f"{INV}/{inv_id}/items", json={"items": [{**lines(uk, *SAAS)[0], "tax_percentage": "5"}]}))
    r = uk.as_("maker").post(f"{INV}/{inv_id}/finalize")
    if r.status_code == 400:                                                 # the total changed: look again, then issue
        ok(uk.as_("maker").post(f"{INV}/{inv_id}/finalize"))
    assert amounts(invoice(uk, inv_id)) == (D("100"), D("20"), D("120"))


# ── T27: something breaks half way ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("broken", ["pdf", "smtp"])
def test_t27_a_failed_pdf_or_email_leaves_a_draft_and_the_retry_works(uk, monkeypatch, broken):
    inv_id, _ = draft(uk, customer(uk), SAAS)
    number = uk.db.get(Invoice, inv_id).invoice_number

    def boom(*a, **k):
        raise RuntimeError("test failure")

    with monkeypatch.context() as m:
        m.setattr("app.modules.billing.services.pdf_service.generate_invoice_pdf" if broken == "pdf"
                  else "app.services.email_service._send_with_retry", boom)
        r = uk.as_("maker").post(f"{INV}/{inv_id}/send-email")
        assert r.status_code == 400 and "not marked as sent" in r.json()["message"] and "test failure" not in r.text, r.text
    uk.db.expire_all()
    inv = uk.db.get(Invoice, inv_id)
    assert (inv.status, inv.sent_at, inv.tax_quote_id, inv.invoice_number) == (InvoiceStatus.DRAFT, None, None, number)
    assert uk.db.query(TaxQuote).filter_by(document_id=inv_id, status=TaxQuoteStatus.COMMITTED).count() == 0 and uk.mails == []
    assert marks(download(uk, "invoices", inv_id)) == ["DRAFT"]
    ok(uk.as_("maker").post(f"{INV}/{inv_id}/send-email"))
    uk.db.expire_all()
    _issued_once(uk, inv_id)
    assert len(uk.mails) == 1 and marks(uk.mails[0].pdf) == []


# ── T28: stopping the pilot ──────────────────────────────────────────────────────────────────────────────────────

def _still_open(w, inv_id, before, pdf):
    """An issued invoice, its PDF, its public link and its credit note all still work."""
    assert snapshot(w, inv_id) == before and download(w, "invoices", inv_id) == pdf
    token = ok(w.as_("maker").get(f"{INV}/{inv_id}/public-link"))["token"]
    assert TestClient(app).get(f"/billing/invoices/public/{token}").status_code == 200
    assert D(_credit(w, inv_id, "1")["tax_amount"]) == D("20")


def test_t28_suspending_the_uk_market_stops_new_invoices_and_nothing_else(uk):
    """The switch: a SUSPENDED version of each UK sale type, prepared by a tax reviewer and published by a tax publisher."""
    from app.modules.tax.policy_models import TaxMarketAvailabilityVersion
    from app.modules.tax.policy_service import MarketAvailabilityService
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    cust = customer(uk)
    issued = sent(uk, cust, SAAS)
    before, pdf = snapshot(uk, issued), download(uk, "invoices", issued)
    ready, q = draft(uk, cust, SAAS)                                         # worked out, not issued yet
    assert q["status"] == "QUOTED"

    maker = uk.db.query(User).filter_by(platform_role=PlatformRole.TAX_REVIEWER).first()
    checker = uk.db.query(User).filter_by(email="market.publisher@example.com").one()
    gb = uk.db.query(TaxJurisdiction).filter_by(code="GB").one()
    vat = uk.db.query(TaxTypeDefinition).filter_by(code="VAT").one()
    svc = MarketAvailabilityService(uk.db)

    def publish(mode, gates=None):
        for cls in (TransactionClass.B2B_DIGITAL, TransactionClass.B2C_DIGITAL, TransactionClass.B2B_SERVICES, TransactionClass.B2C_SERVICES):
            row = draft_market(svc, actor_id=maker.id, jurisdiction_id=gb.id, tax_type_id=vat.id, transaction_class=cls, mode=mode, gates=gates)
            svc.validate(actor_id=maker.id, version_id=row.id)
            assert row.validation_errors is None, row.validation_errors
            svc.submit(actor_id=maker.id, version_id=row.id, reason="Pilot paused")
            with pytest.raises(Exception):
                svc.approve(actor_id=maker.id, version_id=row.id)            # still two people
            svc.approve(actor_id=checker.id, version_id=row.id)
            svc.publish(actor_id=checker.id, version_id=row.id)
        uk.db.commit()

    publish(TaxOperatingMode.SUSPENDED)
    refused(uk, ready)
    inv_id, q = draft(uk, cust, SAAS)
    message = held(uk, inv_id, q)
    assert "suspended" in message.lower() or "not available" in message.lower() or "not open" in message.lower(), message
    _still_open(uk, issued, before, pdf)
    publish(TaxOperatingMode.NATIVE_RULEPACK_APPROVED, GATES)                # and on again
    ok(uk.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))
    ok(uk.as_("maker").post(f"{INV}/{inv_id}/finalize"))
    assert uk.db.query(TaxMarketAvailabilityVersion).filter_by(mode=TaxOperatingMode.SUSPENDED).count() == 4


def test_t28_the_emergency_breaker_stops_issuing_at_once_and_nothing_else(uk):
    """Faster and wider: one switch that pauses issuing for every tenant and country."""
    from app.modules.super_admin.kill_switch_service import TENANT_INVOICE_FINALIZATION, BillingKillSwitchService

    cust = customer(uk)
    issued = sent(uk, cust, SAAS)
    before, pdf = snapshot(uk, issued), download(uk, "invoices", issued)
    ready, _ = draft(uk, cust, SAAS)
    actor = uk.db.query(User).filter_by(email="market.publisher@example.com").one()
    svc = BillingKillSwitchService(uk.db)
    svc.set_enabled(TENANT_INVOICE_FINALIZATION, False, reason="Pilot paused", actor_id=actor.id)
    uk.db.commit()
    refused(uk, ready, "paused")
    _still_open(uk, issued, before, pdf)
    svc.set_enabled(TENANT_INVOICE_FINALIZATION, True, reason="Pilot resumed", actor_id=actor.id)
    uk.db.commit()
    ok(uk.as_("maker").post(f"{INV}/{ready}/finalize"))
