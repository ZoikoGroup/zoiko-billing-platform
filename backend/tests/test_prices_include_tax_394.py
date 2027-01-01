"""Item 394: prices that include tax. The same figures everywhere, and a subtotal without tax on the older calculation too.
All data is made up."""
import io
from decimal import Decimal as D

import pytest
from pypdf import PdfReader

from app.modules.billing.models import BillingConfiguration, InvoiceStatus
from app.modules.billing.services.calculation_service import CalculationService, compute_document
from app.modules.billing.services.document_lines import format_document_totals, format_line_items, tax_layout_totals
from app.modules.billing.services.document_prefs import DocumentPrefs
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.quote_service import QuoteService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax.auto_quote import ensure_current_quote
from app.modules.tax.estimate import estimate_invoice_tax
from app.modules.tax.quote_models import TaxQuoteLine
from app.services.email_service import _html_to_text, _render_invoice_totals_html, _render_quote_items_html
from tests.conftest import make_quotation, make_quotation_item
from tests.test_tax_phase3b_packs import TAX_DATE, UkVatDomesticServices, build_world, draft, govern, issue, publish_pack

TWO = ("19.79", "17.81")


@pytest.fixture(autouse=True)
def issued_before_item_397(monkeypatch):
    """This file checks the layout of invoices issued before item 397. They keep it; the new one has its own tests
    (test_vat_invoice_design_397)."""
    monkeypatch.setattr("app.modules.billing.services.vat_invoice._design", lambda db, invoice: (False, False))


def lines(prices, inclusive=True, rate="20"):
    return [dict(quantity=1, unit_price=D(p), tax_percentage=D(rate), is_tax_inclusive=inclusive) for p in prices]


def figures(t):
    return t["subtotal"], t["tax_amount"], t["total_amount"]


# ── the older calculation: subtotal without tax; VAT and total as before ─────────────────────────────────────────

@pytest.mark.parametrize("prices, inclusive, expected", [
    (TWO, True, ("31.33", "6.27", "37.60")),
    (("19.79",), True, ("16.49", "3.30", "19.79")),
    (("17.81",), True, ("14.84", "2.97", "17.81")),
    (("0.05",), True, ("0.04", "0.01", "0.05")),
    (TWO, False, ("37.60", "7.52", "45.12")),                       # prices without tax: unchanged
])
@pytest.mark.parametrize("before_tax", [False, True])
def test_older_calculation(prices, inclusive, expected, before_tax):
    t = CalculationService.summarize_document_totals(lines(prices, inclusive), D("0"), "GBP", discount_before_tax=before_tax)
    assert figures(t) == tuple(D(v) for v in expected)


@pytest.mark.parametrize("before_tax", [False, True])
def test_older_calculation_with_an_invoice_discount_still_adds_up(before_tax):
    t = CalculationService.summarize_document_totals(lines(TWO), D("10"), "GBP", discount_before_tax=before_tax)
    assert t["subtotal"] == D("31.33") and t["subtotal"] - t["discount_amount"] + t["tax_amount"] == t["total_amount"]
    # VAT and total are what they were before this item
    assert (t["tax_amount"], t["total_amount"]) == ((D("5.64"), D("33.84")) if before_tax else (D("6.27"), D("33.84")))


def test_mixed_lines_follow_their_own_product_and_a_zero_rate_takes_nothing_out():
    t = CalculationService.summarize_document_totals(lines(["19.79"]) + lines(["17.81"], inclusive=False), D("0"), "GBP")
    assert figures(t) == (D("34.30"), D("6.86"), D("41.16"))        # 16.49 + 17.81, 3.30 + 3.56
    assert figures(CalculationService.summarize_document_totals(lines(TWO, rate="0"), D("0"), "GBP")) == (D("37.60"), 0, D("37.60"))


def test_five_lines_per_line_rounding_is_kept():
    """5 x £17.81: £14.85 with VAT rounded per line (what we do), £14.84 when it is rounded once for the invoice. The older
    calculation has always rounded once; its VAT is deliberately not changed here."""
    five = lines(["17.81"] * 5)
    assert figures(compute_document(five, D("0"), "GBP", DocumentPrefs(applied=True))) == (D("74.20"), D("14.85"), D("89.05"))
    assert compute_document(five, D("0"), "GBP", DocumentPrefs(applied=True, tax_rounding="per_invoice"))["tax_amount"] == D("14.84")
    assert figures(CalculationService.summarize_document_totals(five, D("0"), "GBP")) == (D("74.21"), D("14.84"), D("89.05"))


# ── stored documents ─────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def w(db_session):
    world = build_world(db_session, org_code="P394")
    BillingConfigurationService(db_session).get_configuration(world["org"].id)
    world["cfg"] = db_session.query(BillingConfiguration).filter(BillingConfiguration.organization_id == world["org"].id).one()
    world["cfg"].company_name, world["cfg"].vat_number, world["cfg"].country = "Example Mobile Ltd", "GB123456789", "United Kingdom"
    return world


def invoice(w, prices=TWO, inclusive=True, rate="20"):
    inv = draft(w, [(w["svc"], p, 1) for p in prices])
    for item in inv.items:
        item.is_tax_inclusive, item.tax_percentage, item.price_source = inclusive, D(rate), "negotiated"
        item.description = f"Booster Lite 30GB, line {item.line_number}"
    w["db"].commit()
    return inv


def test_a_draft_on_the_older_calculation_and_an_issued_one_is_left_alone(w):
    w["cfg"].document_prefs_applied = False
    inv, issued = invoice(w), invoice(w)
    issued.status, issued.subtotal, issued.tax_amount, issued.total_amount = InvoiceStatus.SENT, D("37.60"), D("6.27"), D("37.60")
    w["db"].commit()
    svc = InvoiceService(w["db"])
    svc.recalculate_invoice(inv.id, w["org"].id)
    assert (inv.subtotal, inv.tax_amount, inv.total_amount) == (D("31.33"), D("6.27"), D("37.60"))
    assert [(i.tax_amount, i.total) for i in inv.items] == [(D("3.30"), D("19.79")), (D("2.97"), D("17.81"))]
    with pytest.raises(Exception, match="finalized"):
        svc.recalculate_invoice(issued.id, w["org"].id)
    w["db"].refresh(issued)
    assert issued.subtotal == D("37.60")


def test_a_quote_on_the_older_calculation(w):
    w["cfg"].document_prefs_applied = False
    quote = make_quotation(w["db"], w["org"].id, w["gb_consumer"].id)
    for n, price in enumerate(TWO, start=1):
        item = make_quotation_item(w["db"], w["org"].id, quote.id, line_number=n, unit_price=price)
        item.quantity, item.is_tax_inclusive, item.tax_percentage, item.discount_percentage = D("1"), True, D("20"), D("0")
    w["db"].commit()
    out = QuoteService(w["db"]).recalculate_quote(quote.id, w["org"].id)
    assert (out.subtotal, out.tax_amount, out.total_amount) == (D("31.33"), D("6.27"), D("37.60"))


def rendered(w, inv):
    """What the email shows, designed and as plain text, built the way send_invoice_via_email builds it."""
    totals = format_document_totals(inv, "GBP", paid_amount=0)
    layout = tax_layout_totals(w["db"], inv, inv.items, w["cfg"], "GBP")
    rows = format_line_items(w["db"], w["org"].id, inv.items, "GBP")
    html = _render_quote_items_html(rows, "GBP", layout["tax_label"]) + _render_invoice_totals_html(
        totals["subtotal"], totals["tax_amount"], totals["amount_paid"], totals["balance_due"], "GBP", discount_amount=totals["discount_amount"],
        total_amount=totals["total_amount"], tax_label=layout["tax_label"], total_excluding_tax=layout["total_excluding_tax"],
        prices_include_tax=layout["prices_include_tax"])
    return html, _html_to_text(html)


@pytest.mark.parametrize("prices, inclusive, net, vat, total, per_line", [
    (TWO, True, "31.33", "6.27", "37.60", [("16.49", "3.30", "19.79"), ("14.84", "2.97", "17.81")]),
    (TWO, False, "37.60", "7.52", "45.12", [("19.79", "3.96", "23.75"), ("17.81", "3.56", "21.37")]),
    (("0.05",), True, "0.04", "0.01", "0.05", [("0.04", "0.01", "0.05")]),
    (("17.81",) * 5, True, "74.20", "14.85", "89.05", [("14.84", "2.97", "17.81")] * 5),
])
def test_estimate_saved_invoice_pdf_email_and_public_page_agree(w, prices, inclusive, net, vat, total, per_line):
    from app.modules.billing.services.pdf_service import generate_invoice_pdf

    db, org = w["db"], w["org"]
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    inv = invoice(w, prices, inclusive, rate="0")
    money = [tuple(D(v) for v in line) for line in per_line]

    # the wizard: the server's estimate
    est = estimate_invoice_tax(db, org.id, customer_id=inv.customer_id, seller_entity_id=w["uk"].id, currency="GBP", tax_date=TAX_DATE,
                               items=[dict(product_id=w["svc"].id, quantity=1, unit_price=D(p), is_tax_inclusive=inclusive) for p in prices])
    t = est["totals"]
    assert (t["total_excluding_tax"], t["tax_amount"], t["total_amount"]) == (D(net), D(vat), D(total))
    assert [(x["taxable"], x["tax_amount"], x["line_total"]) for x in est["lines"]] == money

    # the saved invoice and its tax quote
    ensure_current_quote(db, org.id, w["maker"].id, inv.id)
    issue(w, inv)
    db.refresh(inv)
    assert (inv.subtotal, inv.tax_amount, inv.total_amount) == (D(net), D(vat), D(total))
    stored = db.query(TaxQuoteLine).filter(TaxQuoteLine.tax_quote_id == inv.tax_quote_id).order_by(TaxQuoteLine.line_number)
    assert [(x.taxable_base, x.tax_amount, x.line_total) for x in stored] == money
    page = InvoiceService(db).get_invoice(inv.id, org.id)
    from app.modules.billing.services.invoice_credits import attach_credits

    attach_credits(db, org.id, [page])
    assert page.total_excluding_tax == D(net)

    # the page the customer opens from the email
    svc = InvoiceService(db)
    shown = svc.get_public_invoice(svc._public_invoice_token(inv))
    assert (D(str(shown["subtotal"])), D(str(shown["tax_amount"])), D(str(shown["total_amount"]))) == (D(net), D(vat), D(total))
    assert [x["price_includes_tax"] for x in shown["items"]] == [inclusive] * len(prices)

    # the PDF: one line for the net, and the note only when every price includes VAT
    pdf = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(generate_invoice_pdf(inv, inv.customer, inv.items, w["cfg"], db=db))).pages)
    assert "Subtotal" not in pdf and pdf.count("Total excluding VAT") == 1
    assert ("Prices include VAT" in pdf) is inclusive
    for figure in (net, vat, total, *(v for line in per_line for v in line)):
        assert figure in pdf, figure

    # the email, both versions
    for body in rendered(w, inv):
        assert "Subtotal" not in body and body.count("Total excluding VAT") == 1
        assert ("Prices include VAT" in body) is inclusive
        for figure in (net, vat, total, *(v for line in per_line for v in line[1:])):
            assert figure in body, figure
    assert f"Total excluding VAT: {net}" in body and f"VAT: {vat}" in body and f"Total: {total}" in body


def test_a_discount_keeps_the_subtotal_line(w):
    html = _render_invoice_totals_html("37.60", "6.77", "0.00", "40.61", "GBP", discount_amount="3.76", total_amount="40.61",
                                       tax_label="VAT", total_excluding_tax="33.84")
    text = _html_to_text(html)
    assert text.index("Subtotal: 37.60") < text.index("Discount: -3.76") < text.index("Total excluding VAT: 33.84") < text.index("VAT: 6.77")


def test_other_sellers_keep_their_email(w):
    assert "Subtotal: 10.00" in _html_to_text(_render_invoice_totals_html("10.00", "1.80", "0.00", "11.80", "INR", total_amount="11.80"))
    w["uk"].country_code = "IN"
    assert tax_layout_totals(w["db"], invoice(w), [], w["cfg"], "INR") == {}


def test_mixed_prices_say_what_to_do(w):
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    out = estimate_invoice_tax(w["db"], w["org"].id, customer_id=w["gb_consumer"].id, seller_entity_id=w["uk"].id, currency="GBP", tax_date=TAX_DATE,
                               items=[dict(product_id=w["svc"].id, quantity=1, unit_price=D(p), is_tax_inclusive=inc) for p, inc in zip(TWO, (True, False))])
    assert out["action"] == "held" and "Some prices on this invoice include tax and others don't" in out["next_steps"]


def test_the_overcollection_share_does_not_move():
    """The overcollection estimate keeps the same share for a discount taken from prices that include tax."""
    from types import SimpleNamespace

    from app.modules.tax.report_service import _discount_share

    old = SimpleNamespace(subtotal=D("37.60"), discount_amount=D("3.76"), discount_percentage=D("10"), currency="GBP")
    new = SimpleNamespace(subtotal=D("31.33"), discount_amount=D("3.76"), discount_percentage=D("10"), currency="GBP")
    assert _discount_share(old, D("0"))[1] == _discount_share(new, D("0"))[1] == D("0.1")
