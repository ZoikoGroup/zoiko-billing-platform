"""Spec v2.0, invoice layout: the design's own invoice, and what a UK document that is not a VAT invoice says. All data is made up."""
from datetime import date

import pytest

from app.config import settings
from tests.test_vat_invoice_design_397 import C, flat, invoice, pages, uk, view, w  # noqa: F401 - fixtures

TERM = "Booster Lite 30GB, SIM-only plan, {}-month term. Monthly charge per line."
LINES = [("19.79", 1, TERM.format(12)), ("17.81", 1, TERM.format(24))]
DATES = dict(issue_date=date(2026, 12, 31), tax_date=date(2026, 12, 31), due_date=date(2027, 1, 30), invoice_number="INV/2026/00004")
WARNING = "NOT A VALID VAT INVOICE"


def test_the_invoice_of_the_design(uk):  # noqa: F811
    uk["uk"].registration_number = "01234567"
    uk["db"].commit()
    found = pages(uk, invoice(uk, LINES, **DATES))
    assert len(found) == 1
    text = flat(found[0])
    for words in ("EXAMPLE MOBILE UK", "VAT INVOICE INV/2026/00004", "SUPPLIER Example Mobile UK Ltd", "VAT No: GB123456789", "Company No: 01234567",
                  "Invoice date 31 Dec 2026", "VAT tax point 31 Dec 2026", "Payment due 30 Jan 2027", "Payment terms Net 30", "Currency GBP",
                  "BALANCE DUE / GBP £37.60 Pay by 30 January 2027", "Description Qty Net/unit Gross/unit Rate Net VAT Gross",
                  "Booster Lite 30GB SIM-only plan, 12-month term. Monthly charge per line.", "24-month term. Monthly charge per line.",
                  "1 £16.49 £19.79 20% £16.49 £3.30 £19.79", "1 £14.84 £17.81 20% £14.84 £2.97 £17.81", "Prices include VAT where applicable.",
                  "20% £31.33 £6.27", "Subtotal excluding VAT £31.33", "VAT at 20% £6.27", "Total including VAT £37.60",
                  "Payments / credits allocated £0.00", "Balance payable £37.60", "Quote INV/2026/00004 when making payment.", "Page 1 of 1"):
        assert words in text, words
    for words in ("Signatory", "in words", WARNING):
        assert words not in text, words


@pytest.mark.parametrize("setting, tax_date, shown", [
    ("on", date(2026, 12, 31), "31 Dec 2026"), ("off", date(2026, 12, 31), None), ("off", date(2026, 12, 20), "20 Dec 2026")])
def test_the_tax_point(uk, monkeypatch, setting, tax_date, shown):  # noqa: F811
    monkeypatch.setattr(settings, "UK_ALWAYS_SHOW_TAX_POINT", setting)
    inv = invoice(uk, LINES, **{**DATES, "tax_date": tax_date})
    assert dict(view(uk, inv)["details"]).get("VAT tax point") == shown


@pytest.mark.parametrize("setting", ["on", "off"])
def test_a_draft_without_a_tax_point_says_so(uk, monkeypatch, setting):  # noqa: F811
    monkeypatch.setattr(settings, "UK_ALWAYS_SHOW_TAX_POINT", setting)
    inv = invoice(uk, LINES, issued=False, **{**DATES, "tax_date": date(2026, 12, 20)})
    assert dict(view(uk, inv)["details"])["VAT tax point"] == "20 Dec 2026"
    inv.tax_date = None
    uk["db"].commit()
    assert dict(view(uk, inv)["details"])["VAT tax point"] == "Not set yet"
    assert "VAT tax point Not set yet" in flat(pages(uk, inv)[0])


def test_the_setting_off_hides_it_on_a_draft_too_when_it_is_the_invoice_date(uk, monkeypatch):  # noqa: F811
    inv = invoice(uk, LINES, issued=False, **DATES)
    assert dict(view(uk, inv)["details"])["VAT tax point"] == "31 Dec 2026"
    monkeypatch.setattr(settings, "UK_ALWAYS_SHOW_TAX_POINT", "off")
    assert "VAT tax point" not in dict(view(uk, inv)["details"])


def test_the_tax_point_is_shown_unless_switched_off():
    assert type(settings).model_fields["UK_ALWAYS_SHOW_TAX_POINT"].default == "on"


def test_a_draft_says_what_it_is_and_prints_no_number(uk):  # noqa: F811
    uk["org"].billing_classification = C.COMMERCIAL_STANDALONE
    uk["db"].commit()
    inv = invoice(uk, LINES, issued=False)
    text = flat(pages(uk, inv)[0])
    assert f"DRAFT — {WARNING}" in text and inv.invoice_number not in text and "Quote" not in text


def test_the_email_that_issues_a_draft_is_an_invoice(uk, monkeypatch):  # noqa: F811
    import io

    from pypdf import PdfReader

    from app.modules.billing.services.invoice_service import InvoiceService
    from app.services import email_service

    uk["org"].billing_classification = C.COMMERCIAL_STANDALONE
    uk["gb_consumer"].email = "buyer@example.com"
    uk["db"].commit()
    inv, sent = invoice(uk, LINES, issued=False), {}
    monkeypatch.setattr(email_service, "send_approval_email", lambda to, template, context, **k: sent.update(context=context, **k) or True)
    InvoiceService(uk["db"]).send_invoice_via_email(inv.id, uk["org"].id, uk["maker"].id)
    pdf = flat(PdfReader(io.BytesIO(sent["attachments"][0][1])).pages[0].extract_text())
    for shown in (pdf, sent["context"]["invoice_html"]):
        assert WARNING not in shown and inv.invoice_number in shown
