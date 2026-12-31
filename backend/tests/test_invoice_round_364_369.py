"""Items 364 to 369 (31 Dec 2026): the invoice email and PDF, sent through the real send path. All data is made up."""
import io
import json
import re
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from pypdf import PdfReader

import app.services.email_service as es
from app.modules.billing.models import Invoice, InvoiceItem, InvoiceStatus, Product
from app.modules.billing.services import issue_warnings, line_codes
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.pdf_service import generate_invoice_pdf
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax import company_name
from app.modules.tax.models import SellerLegalEntity
from tests.conftest import make_customer, make_org_admin, make_organization

COMPANIES = {
    "GB": dict(legal_name="Brightwater Demo Ltd", address_line1="10 Example Street", city="London", postal_code="EC1A 1AA",
               primary_tax_id="GB123456789", primary_tax_id_type="VAT"),
    "AU": dict(legal_name="Kangaroo Demo Pty Ltd", address_line1="1 George Street", city="Sydney", subdivision_code="AU-NSW", postal_code="2000",
               primary_tax_id="51824753556", primary_tax_id_type="ABN"),
    "IN": dict(legal_name="Bharat Demo Pvt Ltd", address_line1="12 MG Road", city="Bengaluru", subdivision_code="IN-KA", postal_code="560001",
               primary_tax_id="29ABCDE1234F1Z5", primary_tax_id_type="GSTIN"),
}
CURRENCY = {"GB": "GBP", "AU": "AUD", "IN": "INR"}


@pytest.fixture
def world(db_session, monkeypatch):
    mails = []
    monkeypatch.setattr(es, "_send_with_retry", lambda smtp, msg, *a, **k: mails.append(msg))
    monkeypatch.setattr("app.database.email_session", lambda: _Kept(db_session))
    db = db_session

    def make(country, group="STANDARD", code="PRD-STAND-001", billing=None, **company):
        n = db.query(SellerLegalEntity).count()
        org = make_organization(db, code=f"R364{n}", name="Demo Traders")
        cfg = BillingConfigurationService(db).get_configuration(org.id)
        cfg.company_name, cfg.billing_email, cfg.support_email = "Demo Traders", billing, None
        own = {**COMPANIES[country], **company}
        own.setdefault("display_name", own["legal_name"])
        e = SellerLegalEntity(organization_id=org.id, entity_code=f"E{n}", is_default=False, is_active=True, country_code=country, **own)
        db.add(e)
        c = make_customer(db, org.id, code=f"C{n}", currency=CURRENCY[country])
        p = Product(organization_id=org.id, name="Standard product", code=code, default_price="1299.00", currency=CURRENCY[country], gst_vat_group=group)
        db.add(p)
        db.flush()
        inv = Invoice(organization_id=org.id, customer_id=c.id, seller_entity_id=e.id, invoice_number=f"INV-{n}", status=InvoiceStatus.DRAFT,
                      issue_date=date.today(), due_date=date.today() + timedelta(days=30), subtotal="1299.00", tax_amount="233.82",
                      total_amount="1532.82", paid_amount="0", balance_due="1532.82", currency=CURRENCY[country])
        db.add(inv)
        db.flush()
        db.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, product_id=p.id, description="Product licence", quantity="1",
                           unit_price="1299.00", tax_percentage="18", tax_amount="233.82", total="1532.82"))
        db.commit()
        return org, e, inv, p

    def send(org, inv):
        InvoiceService(db).send_invoice_via_email(inv.id, org.id, make_org_admin(db, org.id).id)
        return _parts(mails[-1])

    return dict(db=db, make=make, send=send)


class _Kept:
    """The test's own session: closing it after an email would end the test."""

    def __init__(self, db):
        self._db = db

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self._db, name)


def _parts(msg):
    out = {p.get_content_type(): p.get_payload(decode=True) for p in msg.walk() if not p.is_multipart()}
    return dict(html=out["text/html"].decode(), text=out["text/plain"].decode(), pdf=_pdf(out["application/pdf"]), msg=msg)


def _pdf(content):
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(content)).pages)


# ── 364 ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("paid,balance", [("0.00", "1,532.82"), ("500.00", "1,032.82"), ("1,532.82", "0.00")])
def test_364_every_amount_stands_with_its_own_label(monkeypatch, paid, balance):
    seen = []
    monkeypatch.setattr(es, "send_approval_email", lambda email, template, context, **k: seen.append(context) or True)
    es.send_invoice_email("a@example.com", "Buyer", "INV-1", "2026-12-31", "2027-01-30", "1,532.82", currency="INR", balance_due=balance,
                          subtotal="1,299.00", tax_amount="233.82", amount_paid=paid)
    html = es._render_template(es._load_template("invoice_sent.html"), es._merge_context(es._branding_defaults(), seen[0], False))
    want = [("Subtotal", "1,299.00"), ("Tax", "233.82"), ("Invoice total", "1,532.82"), ("Amount paid", paid), ("Balance due (INR)", balance)]
    rows = [[re.sub("<[^>]+>", "", c) for c in re.findall(r"(?s)<td[^>]*>(.*?)</td>", r)] for r in re.findall(r"(?s)<tr>(.*?)</tr>", seen[0]["totals_html"])]
    assert rows == [[f"{label}:", value] for label, value in want]
    text = es._html_to_text(html)
    assert "\n".join(f"{label}: {value}" for label, value in want) in text
    assert " ".join(f"{label}: {value}" for label, value in want) in " ".join(text.split())        # also as one running line
    assert "@media" not in text and "&nbsp;" not in text and "{{" not in text


# ── 365 ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("group,printed", [("STANDARD", "—"), (None, "—"), ("998314", "998314"), ("84713010", "84713010")])
def test_365_the_column_shows_a_real_code_or_a_dash(world, group, printed):
    org, _, inv, _ = world["make"]("IN", group=group, billing="billing@example.com")
    warned = [w["key"] for w in InvoiceService(world["db"]).issue_warnings(inv)]
    assert ("hsn" in warned) is (printed == "—")
    pdf = world["send"](org, inv)["pdf"]
    assert "STANDARD" not in pdf and "PRD-STAND-001" in pdf
    assert re.search(rf"PRD-STAND-001\s+Product licence\s+{printed}\s+1", pdf), pdf


def test_365_a_line_typed_without_a_product_is_warned_about_too(world):
    org, e, inv, p = world["make"]("IN", group="998314", contact_email="in@example.com")
    assert issue_warnings.before_saving(world["db"], org.id, e.id, [p.id]) == []
    for by_hand in ([p.id, 0], [None]):
        (w,) = issue_warnings.before_saving(world["db"], org.id, e.id, by_hand)
        assert w["key"] == "hsn" and w["text"].startswith("A line has no product")


def test_365_the_approved_tax_code_comes_first(world, monkeypatch):
    from app.modules.tax.enums import TenantApprovalStatus as S
    from app.modules.tax.models import ProductTaxClassification as PTC

    org, _, _, p = world["make"]("IN", group="998314")
    db = world["db"]
    for status, code in ((S.PROPOSED, "111111"), (S.APPROVED, "998315")):
        db.add(PTC(organization_id=org.id, product_id=p.id, tax_code_id=1, hsn_sac_code=code, status=status, created_at=p.created_at))
    db.flush()
    assert line_codes.product_codes(db, org.id, [p.id, None]) == {p.id: {"code": "PRD-STAND-001", "hsn": "998315"}}
    assert line_codes.product_codes(db, org.id + 999, [p.id]) == {}                      # never another organization's product


@pytest.mark.parametrize("code,lines", [("PRD-STAND-001", ["PRD-STAND-001"]), ("998314", ["998314"]),
                                        ("PRD-STANDARD-LICENCE-YEARLY-0001", None), ("ABCDEFGHIJKLMNOPQRSTUVWXYZ", ["ABCDEFGHIJKLMNOPQRSTUVWXYZ"])])
def test_365_a_code_is_never_cut_inside_a_word(code, lines):
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth

    width = (line_codes.code_width([code]) - 3) * mm
    got, size = line_codes.fit(code, width)
    assert "".join(got) == code and all(stringWidth(g, "Helvetica", size) <= width + 0.1 for g in got)
    assert got == lines if lines else all(g.endswith("-") for g in got[:-1])


def test_the_wizard_asks_the_address_the_server_has(world):
    """The address in smartHelpService.js (its own test checks that side)."""
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_user
    from app.database import get_db
    from app.main import app

    org, e, _, p = world["make"]("IN", legal_name="NA", display_name=None)
    user = make_org_admin(world["db"], org.id)
    app.dependency_overrides.update({get_db: lambda: world["db"], get_current_user: lambda: user})
    try:
        r = TestClient(app).get("/billing/invoices/issue-warnings", params={"seller_entity_id": e.id, "product_id": [p.id, 0]})
    finally:
        app.dependency_overrides.pop(get_db), app.dependency_overrides.pop(get_current_user)
    assert r.status_code == 200 and [w["key"] for w in r.json()["items"]] == ["name", "hsn", "reply"], r.text


def test_365_no_warning_outside_india(world):
    org, _, inv, _ = world["make"]("GB", billing="billing@example.com", contact_email="uk@example.com")
    assert InvoiceService(world["db"]).issue_warnings(inv) == []


# ── 366 ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["NA", "n/a", "N/A", "Test", "Company", "Your company", "AB", " x ", "", None])
def test_366_not_a_name(name):
    assert company_name.real(name) == ""


@pytest.mark.parametrize("name", ["IBM", "Test Kitchen Ltd", "Company Shop Ltd"])
def test_366_a_name(name):
    assert company_name.real(name) == name


@pytest.mark.parametrize("country", ["GB", "AU", "IN"])
def test_366_a_placeholder_is_never_printed_and_is_warned_about(world, country):
    org, e, inv, _ = world["make"](country, legal_name="NA", billing="billing@example.com", contact_email="own@example.com")
    warned = {w["key"]: w for w in InvoiceService(world["db"]).issue_warnings(inv)}
    assert warned["name"]["text"].startswith('Company name looks like a placeholder ("NA")')
    mail = world["send"](org, inv)
    assert mail["msg"]["From"].startswith("Demo Traders <")
    for content in (mail["pdf"], mail["text"]):
        assert "Demo Traders" in content and not re.search(r"\bNA\b", content), content


def test_366_the_name_in_billing_settings(world):
    from types import SimpleNamespace

    org, e, inv, _ = world["make"]("GB")
    db = world["db"]
    BillingConfigurationService(db).get_configuration(org.id).company_name = "Test"
    e.is_default = True
    db.commit()
    warned = issue_warnings.before_saving(db, org.id, e.id, [])
    assert [w["key"] for w in warned] == ["name", "reply"] and warned[0]["link"] == "/billing/settings"
    assert "Demo Traders" in world["send"](org, inv)["pdf"]


# ── 367 ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_367_a_reply_goes_to_the_company(world):
    org, e, inv, _ = world["make"]("IN", contact_email="accounts@example.com", billing="office@example.com")
    assert world["send"](org, inv)["msg"]["Reply-To"] == "accounts@example.com"
    org, e, inv, _ = world["make"]("IN", billing="office@example.com")
    cfg = BillingConfigurationService(world["db"]).get_configuration(org.id)
    cfg.support_email, e.is_default = "help@example.com", True
    world["db"].commit()
    assert world["send"](org, inv)["msg"]["Reply-To"] == "office@example.com"              # the billing email, not the support one


def test_367_without_a_billing_email_it_says_where_a_reply_goes(world):
    org, e, inv, _ = world["make"]("GB")
    said = {w["key"]: w["text"] for w in InvoiceService(world["db"]).issue_warnings(inv)}["reply"]
    assert said.endswith("it goes to Zoiko, not to you.")
    assert world["send"](org, inv)["msg"]["Reply-To"] is None
    world["db"].refresh(inv)
    assert [w["key"] for w in InvoiceService(world["db"]).issue_warnings(inv)] == ["reply"]       # issued: only what matters for sending again
    BillingConfigurationService(world["db"]).get_configuration(org.id).billing_email = "office@example.com"
    said = issue_warnings.before_saving(world["db"], org.id, e.id, [])[0]["text"]
    assert said.endswith("it goes to office@example.com.")


# ── 368 and 369 ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("country", ["GB", "AU", "IN"])
def test_368_369_zoiko_is_not_the_seller_and_the_footer_names_the_company_once(world, country):
    org, e, inv, _ = world["make"](country, contact_email="own@example.com")
    mail = world["send"](org, inv)
    assert "via Zoiko Billing" not in mail["pdf"] and mail["pdf"].count("Powered by Zoiko Billing") == 1
    assert "immutable" not in mail["html"]
    note = "This is your final invoice. Any change will come as a separate credit note or new invoice."
    footer = mail["text"].split(note)[1]
    assert footer.count(e.legal_name) == 1 and footer.count("Sent via Zoiko Billing") == 1, footer


# ── 358 still holds ─────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("country", ["GB", "AU"])
def test_an_issued_invoice_keeps_its_details(world, country):
    org, e, inv, _ = world["make"](country, contact_email="own@example.com")
    db = world["db"]
    first = world["send"](org, inv)
    e.legal_name = e.display_name = "Renamed Ltd"
    e.address_line1 = "99 New Street"
    db.commit()
    db.expire_all()
    again = _pdf(generate_invoice_pdf(inv, inv.customer, inv.items, BillingConfigurationService(db).get_configuration(org.id), db=db))
    assert again == first["pdf"] and "Renamed" not in again and "99 New Street" not in again
    second = world["send"](org, inv)
    assert second["pdf"] == first["pdf"] and "Renamed" not in second["text"]


def test_a_name_saved_before_this_change_is_printed_as_it_was(world, monkeypatch):
    """Item 358 comes first: the clean-up is made when a document is issued, never on one that is issued already."""
    from app.modules.billing.services import issued_details

    org, e, inv, _ = world["make"]("GB", legal_name="NA", contact_email="own@example.com")
    monkeypatch.setattr(company_name, "real", lambda v: str(v or "").strip())
    first = world["send"](org, inv)["pdf"]
    monkeypatch.undo()
    issued_details.drop(inv)
    again = _pdf(generate_invoice_pdf(inv, inv.customer, inv.items, BillingConfigurationService(world["db"]).get_configuration(org.id), db=world["db"]))
    assert re.search(r"\bNA\b", first) and again == first
