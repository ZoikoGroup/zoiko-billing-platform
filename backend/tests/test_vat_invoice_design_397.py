"""Item 397: the VAT invoice design. One set of facts for the PDF, the email and the customer's page. All data is made up."""
import io
import re
from datetime import date
from decimal import Decimal as D

import pytest
from pypdf import PdfReader

from app.modules.billing.models import BillingConfiguration, InvoiceStatus
from app.modules.billing.services import issued_details, vat_invoice
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.pdf_service import generate_invoice_pdf
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.commercial.enums import BillingClassification as C
from app.modules.tax.auto_quote import ensure_current_quote
from app.modules.tax.enums import TaxOutcome
from tests.test_uk_vat_documents import _synthetic_quote
from tests.test_tax_phase3b_packs import AuGstDomesticServices, UkVatDomesticServices, build_world, draft, govern, issue, publish_pack

BANNER = "TEST — NOT A VALID VAT INVOICE"
PLANS = [("19.79", 1, "Booster Lite 30GB, SIM-only plan, 12-month term"), ("17.81", 1, "Booster Lite 30GB, SIM-only plan, 24-month term")]


@pytest.fixture()
def w(db_session):
    world = build_world(db_session, org_code="P397")
    BillingConfigurationService(db_session).get_configuration(world["org"].id)
    cfg = world["cfg"] = db_session.query(BillingConfiguration).filter(BillingConfiguration.organization_id == world["org"].id).one()
    cfg.company_name, cfg.vat_number, cfg.country = "Example Mobile", "GB123456789", "United Kingdom"
    cfg.billing_email, cfg.invoice_terms = "billing@example.com", "Pay by bank transfer to Example Bank."
    world["uk"].legal_name, world["uk"].display_name, world["uk"].contact_email = "Example Mobile UK Ltd", "Example Mobile", "billing@example.com"
    buyer = world["gb_consumer"]
    buyer.company_name, buyer.display_name, buyer.billing_address, buyer.billing_country = "Sample Buyer Ltd", "Sample Buyer", "2 Sample Road\nLeeds", "GB"
    db_session.commit()
    return world


@pytest.fixture()
def uk(w):
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    return w


def invoice(w, lines=PLANS, *, inclusive=True, discounts=(), issued=True, entity=None, currency="GBP", buyer=None, **fields):
    inv = draft(w, [(w["svc"], price, qty) for price, qty, _ in lines], entity=entity, currency=currency, buyer=buyer)
    inv.issue_date, inv.due_date, inv.payment_terms = inv.tax_date, date(2026, 7, 1), "net_30"
    for field, value in fields.items():
        setattr(inv, field, value)
    for n, (item, line) in enumerate(zip(sorted(inv.items, key=lambda i: i.line_number), lines)):
        item.is_tax_inclusive, item.description, item.price_source = inclusive, line[2], "negotiated"
        item.discount_percentage = D(discounts[n]) if n < len(discounts) else D("0")
    w["db"].commit()
    ensure_current_quote(w["db"], w["org"].id, w["maker"].id, inv.id)
    if issued:
        issue(w, inv)
    w["db"].refresh(inv)
    return inv


def view(w, inv):
    return vat_invoice.view(w["db"], inv, sorted(inv.items, key=lambda i: i.line_number), inv.customer, w["cfg"])


def pages(w, inv):
    pdf = generate_invoice_pdf(inv, inv.customer, sorted(inv.items, key=lambda i: i.line_number), w["cfg"], db=w["db"])
    return [p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages]


def flat(text):
    return re.sub(r"\s+", " ", text)


def totals(v):
    return {t["label"]: t["value"] for t in v["totals"]}


# ── figures ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_golden_invoice(uk):
    v = view(uk, invoice(uk))
    assert [(x["net_unit"], x["gross_unit"], x["rate"], x["net"], x["tax"], x["gross"]) for x in v["lines"]] == [
        ("£16.49", "£19.79", "20%", "£16.49", "£3.30", "£19.79"), ("£14.84", "£17.81", "20%", "£14.84", "£2.97", "£17.81")]
    assert v["summary"] == {"title": "VAT SUMMARY", "columns": ["VAT rate", "Taxable net", "VAT charged"], "rows": [["20%", "£31.33", "£6.27"]]}
    assert totals(v) == {"Subtotal excluding VAT": "£31.33", "VAT at 20%": "£6.27", "Total including VAT": "£37.60",
                         "Payments / credits allocated": "£0.00"}
    assert v["balance"] == {"label": "BALANCE DUE / GBP", "amount": "£37.60", "note": "Pay by 1 July 2026"} and v["balance_payable"] == "£37.60"
    assert v["title"] == "VAT INVOICE" and v["statements"] == ["Prices include VAT where applicable."]


def test_a_price_per_unit_that_is_not_whole_pence_shows_its_decimals(uk):
    line = view(uk, invoice(uk, [("19.79", 3, "Booster Lite 30GB")]))["lines"][0]
    assert (line["qty"], line["net_unit"], line["gross_unit"]) == ("3", "£16.491667", "£19.79")
    assert (line["net"], line["tax"], line["gross"]) == ("£49.47", "£9.90", "£59.37")


def test_prices_without_vat_and_a_payment(uk):
    inv = invoice(uk, [("10.00", 2, "Support")], inclusive=False)
    inv.paid_amount, inv.balance_due, inv.status = D("4.00"), D("20.00"), InvoiceStatus.PARTIALLY_PAID
    uk["db"].commit()
    v = view(uk, inv)
    assert (v["lines"][0]["net_unit"], v["lines"][0]["gross_unit"], v["lines"][0]["gross"]) == ("£10.00", "£12.00", "£24.00")
    assert v["statements"] == [] and totals(v)["Payments / credits allocated"] == "£4.00" and v["balance_payable"] == "£20.00"


def test_a_zero_rate_has_its_own_row(w):
    inv = draft(w, [(w["svc"], "19.79", 1), (w["zrs"], "5.00", 1)])
    for item, rate, tax in zip(inv.items, ("20", "0"), ("3.96", "0")):
        item.tax_percentage, item.tax_amount, item.total = D(rate), D(tax), item.unit_price + D(tax)
    inv.subtotal, inv.tax_amount, inv.total_amount = D("24.79"), D("3.96"), D("28.75")
    w["db"].commit()
    _synthetic_quote(w["db"], w["org"].id, inv, [(inv.items[0], TaxOutcome.STANDARD, "20"), (inv.items[1], TaxOutcome.ZERO_RATED, "0")])
    v = view(w, inv)
    assert [r[0] for r in v["summary"]["rows"]] == ["20%", "0% (zero-rated)"] and v["summary"]["rows"][1] == ["0% (zero-rated)", "£5.00", "£0.00"]
    assert totals(v)["VAT at 20%"] == "£3.96" and totals(v)["Subtotal excluding VAT"] == "£24.79"


@pytest.mark.parametrize("before_tax", [False, True])
def test_totals_add_up_with_a_discount_and_shipping_on_a_company_that_types_its_tax(w, monkeypatch, before_tax):
    monkeypatch.setattr("app.modules.billing.services.calculation_service.discount_before_tax_enabled", lambda org: before_tax)
    inv = draft(w, [(w["svc"], "19.79", 1), (w["svc"], "17.81", 1)])
    for item in inv.items:
        item.tax_percentage, item.is_tax_inclusive = D("20"), True
    inv.discount_percentage, inv.shipping_amount = D("10"), D("4.00")
    w["db"].commit()
    InvoiceService(w["db"]).recalculate_invoice(inv.id, w["org"].id)
    v = view(w, inv)
    value = lambda text: D(text.replace("£", "").replace(",", ""))  # noqa: E731
    t = [value(x["value"]) for x in v["totals"][:-1]]
    parts, (net, tax, total) = t[:-3], t[-3:]
    assert sum(parts) == net and net + tax == total == inv.total_amount and v["title"] == "INVOICE"
    assert sum(value(r[2]) for r in v["summary"]["rows"]) == tax == inv.tax_amount
    assert any("already taken off every line" in s for s in v["statements"]) is before_tax


def test_tax_rounded_once_for_the_invoice_still_adds_up(w):
    inv = draft(w, [(w["svc"], "17.81", 1)] * 5)
    for item in inv.items:
        item.tax_percentage, item.is_tax_inclusive = D("20"), True
    w["cfg"].document_prefs_applied = False
    w["db"].commit()
    InvoiceService(w["db"]).recalculate_invoice(inv.id, w["org"].id)
    v = view(w, inv)
    assert v["summary"]["rows"] == [["20%", "£74.21", "£14.84"]]
    assert list(totals(v).values())[:3] == ["£74.21", "£14.84", "£89.05"]


# ── what it says ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_page(uk):
    inv = invoice(uk, notes="Auto-generated from subscription SUB-1")
    (text,) = pages(uk, inv)
    text = flat(text)
    for words in ("VAT INVOICE", "EXAMPLE MOBILE UK", "SUPPLIER Example Mobile UK Ltd", "VAT No: GB123456789", "Billing support: billing@example.com",
                  "Invoice date 1 Jun 2026", "VAT tax point 1 Jun 2026", "Payment due 1 Jul 2026", "Payment terms Net 30", "Currency GBP",
                  "BILL TO Sample Buyer Ltd 2 Sample Road Leeds", f"Account: {inv.customer.customer_code}", "BALANCE DUE / GBP £37.60",
                  "Booster Lite 30GB SIM-only plan, 12-month term", "VAT SUMMARY", "INVOICE TOTALS", "Balance payable £37.60",
                  f"Quote {inv.invoice_number} when making payment.", "Pay by bank transfer to Example Bank.",
                  "Powered by Zoiko Billing", "Page 1 of 1"):
        assert words in text, words
    for words in ("Signatory", "Amount in words", "pounds", "Auto-generated", "TEST", "automatically generated"):
        assert words not in text, words


def test_a_note_to_the_customer_is_printed(uk):
    assert "Thank you for your order." in flat(pages(uk, invoice(uk, notes="Thank you for your order."))[0])


def test_one_page_for_two_lines_and_page_x_of_y_for_a_hundred(uk):
    assert len(pages(uk, invoice(uk))) == 1
    inv = invoice(uk, [("1.20", 1, f"Plan {n}, per line per month") for n in range(1, 101)])
    many = pages(uk, inv)
    assert len(many) > 1
    for n, text in enumerate(many, start=1):
        assert f"Page {n} of {len(many)}" in text and inv.invoice_number in text
    assert all("Gross/unit" in text for text in many if "per line per month" in text or "Per line per month" in text)


@pytest.mark.parametrize("text, title, detail", [
    ("Connect 1GB SIM-only plan (24-month), per line per month", "Connect 1GB SIM-only plan (24-month)", "Per line per month"),
    ("Plan (12 months, per line), monthly", "Plan (12 months, per line)", "Monthly"),
    ("Booster Lite (subscription SUB-7) (x2)", "Booster Lite", "Subscription SUB-7 (x2)"),
    ("Subscription SUB-7 — Gold", "Subscription SUB-7", "Gold"),
    ("Support", "Support", ""), ("", "", ""),
])
def test_the_line_text_in_two(text, title, detail):
    assert vat_invoice.split_description(text) == (title, detail)


@pytest.mark.parametrize("start, following, text", [
    (date(2027, 1, 1), date(2027, 2, 1), "1–31 Jan 2027"), (date(2027, 1, 15), date(2027, 2, 15), "15 Jan – 14 Feb 2027"),
    (date(2026, 12, 1), date(2027, 12, 1), "1 Dec 2026 – 30 Nov 2027"),
])
def test_the_service_period(uk, start, following, text):
    inv = invoice(uk, issued=False)
    for item in inv.items:
        item.pricing_details = {"service_period": vat_invoice.service_period(start, following)}
    uk["db"].commit()
    assert view(uk, inv)["service_period"] == text and f"Service period: {text}" in flat(pages(uk, inv)[0])
    inv.items[0].pricing_details = None                                # only one line has a period: it is said on that line
    uk["db"].commit()
    v = view(uk, inv)
    assert v["service_period"] is None and [bool(x["notes"]) for x in v["lines"]].count(True) == 1


def test_no_period_for_a_one_time_charge_or_an_older_line(uk):
    assert vat_invoice.service_period(date(2027, 1, 1), None) is None
    assert view(uk, invoice(uk))["service_period"] is None


# ── test organizations ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", list(C))
def test_an_issued_invoice_has_the_banner_only_in_sandbox_demo_and_qa_automation(uk, kind):
    uk["org"].billing_classification = kind
    uk["db"].commit()
    test = kind in (C.SANDBOX, C.DEMO, C.QA_AUTOMATION)
    drafted, issued = (flat(pages(uk, invoice(uk, issued=i))[0]) for i in (False, True))
    assert (BANNER in issued, "NOT A VALID" in issued) == (test, test)
    assert (BANNER if test else "DRAFT — NOT A VALID VAT INVOICE") in drafted           # a draft always says it


def test_the_banner_is_remembered_at_issue(uk):
    uk["org"].billing_classification = C.SANDBOX
    uk["db"].commit()
    inv = invoice(uk)
    uk["org"].billing_classification = C.COMMERCIAL_STANDALONE
    uk["db"].commit()
    assert view(uk, inv)["test_banner"] == BANNER and view(uk, invoice(uk, issued=False))["test_banner"] == "DRAFT — NOT A VALID VAT INVOICE"


# ── which design ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_an_invoice_issued_before_keeps_its_design(uk, monkeypatch):
    with monkeypatch.context() as m:                                   # issued with its details saved, before this design
        m.setattr(issued_details, "VAT_INVOICE_DESIGN", None)
        saved = invoice(uk)
    assert view(uk, saved) is None and "AMOUNT DUE" in pages(uk, saved)[0]
    assert view(uk, invoice(uk))["design"] == 2

    from app.modules.billing.document_snapshot_models import DocumentIssuerSnapshot as Row
    from tests.conftest import make_invoice

    old = make_invoice(uk["db"], uk["org"].id, uk["gb_consumer"].id, status=InvoiceStatus.SENT, currency="GBP", invoice_number="OLD-1")
    old.seller_entity_id = uk["uk"].id
    uk["db"].commit()
    assert uk["db"].query(Row).filter(Row.invoice_id == old.id).count() == 0 and view(uk, old) is None


def test_reading_live_details_does_not_bring_the_old_design_back(uk, monkeypatch):
    from app.config import settings

    inv = invoice(uk)
    monkeypatch.setattr(settings, "ISSUED_DOCUMENTS_READ_LIVE", True)
    assert view(uk, inv)["title"] == "VAT INVOICE"


def test_a_draft_whose_vat_is_not_known_never_says_zero(uk):
    inv = draft(uk, [(uk["svc"], "19.79", 1)], tax_date=None)
    for item in inv.items:
        item.is_tax_inclusive = True
    uk["db"].commit()
    from unittest.mock import patch

    with patch("app.modules.billing.services.pdf_service._governed_draft_without_tax", lambda db, i: True):
        v = view(uk, inv)
    assert v["lines"][0]["rate"] == "Not worked out" and v["lines"][0]["tax"] == v["lines"][0]["net"] == "—"
    assert totals(v)["VAT"] == "Not worked out yet" and v["title"] == "INVOICE"


def test_australia_has_the_same_layout_with_gst_words(w):
    w["au"].primary_tax_id, w["au"].primary_tax_id_type, w["au"].address_line1, w["au"].city = "51824753556", "ABN", "1 Test Street", "Sydney"
    w["org"].billing_classification = C.SANDBOX
    publish_pack(w, AuGstDomesticServices.code)
    govern(w, w["au"])
    inv = invoice(w, [("11.00", 1, "Support")], entity=w["au"], currency="AUD", buyer=w["au_buyer"])
    v = view(w, inv)
    assert v["title"] == "TAX INVOICE" and v["test_banner"] == "TEST — NOT A VALID TAX INVOICE"
    assert v["summary"]["title"] == "GST SUMMARY" and totals(v)["GST at 10%"] == "$1.00" and totals(v)["Total including GST"] == "$11.00"
    assert "ABN 51 824 753 556" in v["supplier"]["lines"] and "VAT" not in flat(pages(w, inv)[0])


def test_a_company_that_types_its_tax_gets_the_layout_without_the_vat_invoice_title(w):
    inv = draft(w, [(w["svc"], "19.79", 1)])
    assert view(w, inv)["title"] == "INVOICE"


# ── the email and the customer's page print the same texts ───────────────────────────────────────────────────────

def figures_of(v):
    return [v["balance_payable"], *(t["value"] for t in v["totals"]), *(c for r in v["summary"]["rows"] for c in r),
            *(x[k] for x in v["lines"] for k in ("net", "tax", "gross", "gross_unit"))]


def test_the_email_and_the_page_say_what_the_pdf_says(uk, monkeypatch):
    from app.services import email_service

    uk["org"].billing_classification = C.SANDBOX
    uk["gb_consumer"].email = "buyer@example.com"
    uk["db"].commit()
    inv, sent = invoice(uk, notes="Auto-generated from subscription SUB-1"), {}
    monkeypatch.setattr(email_service, "send_approval_email", lambda to, template, context, **k: sent.update(template=template, context=context, **k) or True)
    svc = InvoiceService(uk["db"])
    svc.send_invoice_via_email(inv.id, uk["org"].id, uk["maker"].id)

    pdf = flat("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(sent["attachments"][0][1])).pages))
    mail = email_service._html_to_text(sent["context"]["invoice_html"])
    page = svc.get_public_invoice(svc._public_invoice_token(inv))
    assert sent["template"] == "vat_invoice_sent.html" and page["vat_invoice"] == view(uk, inv) and page["notes"] == ""
    for words in (BANNER, "VAT INVOICE", "Example Mobile UK Ltd", "Sample Buyer Ltd", "VAT tax point", *figures_of(page["vat_invoice"])):
        assert words in pdf and words in flat(mail), words
    assert "Auto-generated" not in str(sent["context"]["notes"]) + mail and "Subtotal excluding VAT: £31.33" in mail


def test_text_typed_by_a_person_is_plain_text_in_the_email(uk):
    from app.services.vat_invoice_email import invoice_html

    html = invoice_html(view(uk, invoice(uk, [("10.00", 1, "<b>Plan</b>, <img src=x>")])))
    assert "<img" not in html and "&lt;b&gt;Plan&lt;/b&gt;" in html


def test_the_email_template_has_every_text(uk):
    from pathlib import Path

    from app.services import email_service

    template = (Path(email_service.TEMPLATE_DIR) / "vat_invoice_sent.html").read_text(encoding="utf-8")
    old = (Path(email_service.TEMPLATE_DIR) / "invoice_sent.html").read_text(encoding="utf-8-sig")
    names = lambda t: set(re.findall(r"\{\{(?:#if )?(\w+)\}\}", t))  # noqa: E731
    assert names(template) - names(old) == {"invoice_html"}


def test_an_older_invoice_keeps_its_email_and_page(uk, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(issued_details, "VAT_INVOICE_DESIGN", None)
        inv = invoice(uk)
    svc = InvoiceService(uk["db"])
    page = svc.get_public_invoice(svc._public_invoice_token(inv))
    assert page["vat_invoice"] is None and page["total_excluding_tax"] == "31.33"


# ── the time a line bills ────────────────────────────────────────────────────────────────────────────────────────

def test_lines_keep_their_period_when_a_draft_is_saved_again_and_a_copy_has_none(w):
    svc, org = InvoiceService(w["db"]), w["org"].id
    inv = draft(w, [(w["svc"], "10.00", 1)])
    kept = {"service_period": {"start": "2027-01-01", "end": "2027-01-31"}}
    inv.items[0].pricing_details = kept
    w["db"].commit()
    line = dict(product_id=w["svc"].id, description="Plan", quantity=1, unit_price=12, price_source="negotiated")
    svc.bulk_set_items(inv.id, org, [line, {**line, "pricing_details": {"service_period": {"start": "2020-01-01", "end": "2020-01-31"}}}])
    assert [i.pricing_details for i in svc.list_items(inv.id, org)] == [kept, None]
    copy = svc.duplicate_invoice(inv.id, org, w["maker"].id)
    assert not any((i.pricing_details or {}).get("service_period") for i in svc.list_items(copy.id, org))


def test_a_subscription_invoice_keeps_the_time_it_bills(db_session):
    from app.modules.billing.models import Invoice
    from app.modules.billing.services.subscription_service import SubscriptionService
    from tests.conftest import make_customer, make_organization, make_subscription, make_subscription_plan

    org = make_organization(db_session, code="S397")
    customer, plan = make_customer(db_session, org.id, code="S397C"), make_subscription_plan(db_session, org.id, code="S397P")
    today = date.today()
    sub = make_subscription(db_session, org.id, customer.id, plan.id, next_billing_at=today)
    db_session.commit()
    SubscriptionService(db_session).generate_invoice(sub.id, org.id, created_by=1)
    line = db_session.query(Invoice).filter(Invoice.subscription_id == sub.id).one().items[0]
    db_session.refresh(sub)
    assert line.pricing_details == {"service_period": vat_invoice.service_period(today, sub.current_term_end)}
    assert sub.current_term_start == today and sub.current_term_end > today
