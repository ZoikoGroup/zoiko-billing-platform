"""Item 400: acceptance fixtures of the UK telecommunications VAT invoice specification (v2.0, draft until Finance approves it).

Every fixture goes the whole way: the VAT decision, the issued invoice, and the texts its PDF, email and page print. The cases that
need what items 398 and 399 add (tax points per slice, reverse charge) are named here and skipped. All data is made up."""
import io
from decimal import Decimal as D

import pytest
from pypdf import PdfReader

from app.core.exceptions import BadRequestException
from app.modules.billing.models import InvoiceStatus
from app.modules.billing.services.pdf_service import generate_credit_note_pdf
from app.modules.tax.governed_credit_service import GovernedCreditService
from app.modules.tax.quote_models import CreditNoteTaxLine
from tests.test_tax_phase3b_packs import issue
from tests.test_vat_invoice_design_397 import PLANS, flat, invoice, pages, totals, uk, view, w  # noqa: F401 - fixtures

PLAN = "Booster Lite 30GB, SIM-only plan, 12-month term"


@pytest.mark.parametrize("case, lines, discounts, net, vat, total", [
    ("T01 two plans", PLANS, (), "31.33", "6.27", "37.60"),
    ("T02 three of one plan", [("19.79", 3, PLAN)], (), "49.47", "9.90", "59.37"),
    # A line keeps its discount as a percentage with two decimals, not as an amount. Both 25.26% and 25.27% of £19.79 are £5.00 when
    # rounded; only 25.26% also leads to these figures (25.27% gives £12.33 and £2.46).
    ("T03 £5 off the price with VAT", [("19.79", 1, PLAN)], ("25.26",), "12.32", "2.47", "14.79"),
    ("T04 half a period", [("9.895", 1, f"{PLAN} (pro rata 15/30 days)")], (), "8.25", "1.65", "9.90"),
])
def test_amounts(uk, case, lines, discounts, net, vat, total):  # noqa: F811
    inv = invoice(uk, lines, discounts=discounts)
    assert inv.status == InvoiceStatus.SENT
    assert (inv.total_amount - inv.tax_amount, inv.tax_amount, inv.total_amount) == (D(net), D(vat), D(total)), case
    assert sum(i.total for i in inv.items) == D(total) and sum(i.tax_amount for i in inv.items) == D(vat)
    v, text = view(uk, inv), flat(pages(uk, inv)[0])
    assert v["summary"]["rows"] == [["20%", f"£{net}", f"£{vat}"]] and v["balance_payable"] == f"£{total}"
    assert totals(v)["Subtotal excluding VAT"] == f"£{net}" and totals(v)["Total including VAT"] == f"£{total}"
    assert f"20% £{net} £{vat}" in text and f"Balance payable £{total}" in text


def test_t03_says_what_was_taken_off(uk):  # noqa: F811
    line = view(uk, invoice(uk, [("19.79", 1, PLAN)], discounts=("25.26",)))["lines"][0]
    assert line["notes"] == ["£19.79 less 25.26% discount (-£5.00)"] and (line["net_unit"], line["gross_unit"]) == ("£12.32", "£14.79")


def test_t18_a_full_credit_of_one_line_points_to_its_invoice(uk):  # noqa: F811
    db, org = uk["db"], uk["org"]
    inv = invoice(uk)
    item = next(i for i in inv.items if i.total == D("19.79"))
    note = GovernedCreditService(db).create(org.id, uk["maker"].id, inv.id, lines=[{"invoice_item_id": item.id, "fraction": "1"}],
                                            reason="Plan cancelled before it started")
    rows = db.query(CreditNoteTaxLine).filter(CreditNoteTaxLine.credit_note_id == note.id).all()
    assert [(r.credited_base, r.credited_tax) for r in rows] == [(D("-16.49"), D("-3.30"))]
    assert note.invoice_id == inv.id and rows[0].invoice_id == inv.id
    assert (note.subtotal, note.tax_amount, note.total_amount) == (D("16.49"), D("3.30"), D("19.79"))       # the amounts of the note: credited
    text = flat("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(generate_credit_note_pdf(note, inv.customer, uk["cfg"], db=db))).pages))
    assert "Credit Note" in text and "VAT INVOICE" not in text and inv.invoice_number in text
    assert all(x in text for x in ("16.49", "3.30", "19.79", "20%"))


@pytest.mark.parametrize("field, value, says", [
    ("legal_name", "NA", "legal name of the company"), ("address_line1", None, "address of the company"),
    ("primary_tax_id", None, "VAT number of the company"), ("primary_tax_id", "GB987654321", "not the one in its VAT registration"),
])
def test_t20_an_invoice_without_the_sellers_particulars_is_not_issued(uk, field, value, says):  # noqa: F811
    inv = invoice(uk, issued=False)
    setattr(uk["uk"], field, value)
    if field == "address_line1":
        uk["cfg"].address_line1 = None
    if field == "primary_tax_id" and value is None:
        uk["cfg"].vat_number = uk["cfg"].tax_number = None
    uk["db"].commit()
    with pytest.raises(BadRequestException) as refused:
        issue(uk, inv)
    uk["db"].rollback()
    uk["db"].refresh(inv)
    assert says in str(refused.value.detail) and inv.status == InvoiceStatus.DRAFT


@pytest.mark.parametrize("field, says", [("name", "customer's name"), ("billing_address", "customer's address")])
def test_t20_an_invoice_without_the_customers_particulars_is_not_issued(uk, field, says):  # noqa: F811
    buyer = uk["gb_business"]
    buyer.company_name = buyer.display_name = "Sample Buyer Ltd"
    buyer.billing_address = "2 Sample Road, Leeds"
    if field == "name":
        buyer.company_name = buyer.display_name = ""
    else:
        buyer.billing_address = None
    uk["db"].commit()
    inv = invoice(uk, issued=False, buyer=buyer)
    with pytest.raises(BadRequestException) as refused:
        issue(uk, inv)
    uk["db"].rollback()
    uk["db"].refresh(inv)
    assert says in str(refused.value.detail) and inv.status == InvoiceStatus.DRAFT


def test_t23_the_catalogue_s_internal_text_never_reaches_the_customer(uk):  # noqa: F811
    from app.modules.billing.services.invoice_service import InvoiceService
    from app.services.vat_invoice_email import invoice_html

    internal = "Source: website snapshot, pending commercial sign-off. Margin 41%."
    uk["svc"].description = internal
    uk["db"].commit()
    inv = invoice(uk, [("19.79", 1, PLAN)])
    svc = InvoiceService(uk["db"])
    page = svc.get_public_invoice(svc._public_invoice_token(inv))
    for shown in (flat(" ".join(pages(uk, inv))), invoice_html(view(uk, inv)), str(page)):
        assert "Booster Lite 30GB" in shown
        for words in ("website snapshot", "sign-off", "Margin", uk["svc"].code):
            assert words not in shown


# ── not built yet ────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("case, item, what", [
    *[(t, 398, "tax point slices") for t in ("T05", "T06", "T07", "T08")],
    *[(t, 399, "reverse charge") for t in ("T14", "T15", "T16")],
    ("T21", 398, "a VAT rate that changes between slices"),
])
def test_planned(case, item, what):
    pytest.skip(f"{case} ({what}) waits for item {item}.")
