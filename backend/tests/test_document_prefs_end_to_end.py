"""End to end: an INR invoice with GST 18%.

Inclusive vs exclusive, per-line vs per-total tax rounding; the PDF, the email
totals and the public invoice payload all show "GST", the GSTIN and the same
totals. A quote converted to an invoice keeps its tax treatment. The Compact
template changes the PDF, and the tax-type toggles limit which rates a picker
offers."""

import io
from datetime import date, timedelta
from decimal import Decimal

import pytest
from pypdf import PdfReader

from app.modules.billing.models import InvoiceStatus, QuoteStatus, TaxType
from app.modules.billing.services.document_lines import format_document_totals
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.pdf_service import generate_invoice_pdf
from app.modules.billing.services.quote_service import QuoteService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.utils.money_display import money_display
from app.services.email_service import _render_invoice_totals_html
from tests.conftest import make_customer, make_invoice, make_organization, make_quotation, make_tax_rate

GSTIN = "29ABCDE1234F1Z5"


def _text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


def _org(db, code, **prefs):
    org = make_organization(db, code=code)
    org.currency, org.country = "INR", "India"
    db.commit()
    svc = BillingConfigurationService(db)
    config = svc.get_configuration(org.id)
    config.auto_send_invoices = False
    make_tax_rate(db, org.id, "G18", rate="18", is_default=True, currency_code="INR", name="GST 18%")
    db.commit()
    svc.update_configuration(org.id, 1, tax_label="GST", tax_id_label="GSTIN", tax_number=GSTIN, **prefs)
    return org, make_customer(db, org.id, currency="INR")


def _invoice(db, org, cust, number, lines):
    inv = make_invoice(db, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="0", currency="INR", invoice_number=number)
    svc = InvoiceService(db)
    for desc, price in lines:
        svc.add_item(inv.id, org.id, description=desc, quantity=Decimal("1"), unit_price=Decimal(price))
    db.refresh(inv)
    return inv


def _render_all(db, org, cust, inv):
    """The same invoice as the PDF, the email totals block and the public page see it."""
    config = BillingConfigurationService(db).get_configuration(org.id)
    items = sorted(inv.items, key=lambda i: i.line_number or 0)
    pdf = _text(generate_invoice_pdf(inv, cust, items, config, db))
    with money_display(config):
        totals = format_document_totals(inv, "INR")
        email = _render_invoice_totals_html(
            totals["subtotal"], totals["tax_amount"], "", "", "INR", total_amount=totals["total_amount"])
    inv.status = InvoiceStatus.SENT                     # a public link needs an issued invoice
    db.commit()
    svc = InvoiceService(db)
    public = svc.get_public_invoice(svc._public_invoice_token(inv))
    return pdf, email, public, totals


@pytest.mark.parametrize("inclusive", [False, True])
def test_gst_label_gstin_and_identical_totals_in_pdf_email_and_public_page(db_session, inclusive):
    db = db_session
    org, cust = _org(db, f"E2E{int(inclusive)}", is_tax_inclusive_default=inclusive)
    price = "1180" if inclusive else "1000"
    inv = _invoice(db, org, cust, f"E2E-{int(inclusive)}", [("Hosting", price)])
    assert (inv.subtotal, inv.tax_amount, inv.total_amount) == (Decimal("1000.00"), Decimal("180.00"), Decimal("1180.00"))

    pdf, email, public, totals = _render_all(db, org, cust, inv)
    assert "GST" in pdf and f"GSTIN: {GSTIN}" in pdf and "1,180.00" in pdf
    assert "GST" in email and "Tax<" not in email and totals["total_amount"].endswith("1,180.00")
    assert public["display"]["tax_label"] == "GST" and public["seller_registration"] == f"GSTIN: {GSTIN}"
    assert public["total_amount"] == "1,180.00" and public["tax_amount"] == "180.00"


def test_per_line_and_per_invoice_tax_rounding_give_consistent_documents(db_session):
    db = db_session
    results = {}
    for mode in ("per_line", "per_invoice"):
        org, cust = _org(db, f"RND-{mode}", tax_rounding_method=mode)
        inv = _invoice(db, org, cust, f"R-{mode}", [("A", "0.35"), ("B", "0.35"), ("C", "0.35")])
        line_tax = sum((i.tax_amount for i in inv.items), Decimal("0"))
        assert line_tax == inv.tax_amount                                  # lines add up to the document tax
        assert inv.total_amount == inv.subtotal + inv.tax_amount           # and the total reconciles
        pdf, _, public, _ = _render_all(db, org, cust, inv)
        assert public["tax_amount"] == f"{inv.tax_amount:,.2f}" and f"{inv.total_amount:,.2f}" in pdf
        results[mode] = inv.tax_amount
    assert results == {"per_line": Decimal("0.18"), "per_invoice": Decimal("0.19")}   # the documented 1-cent rule


def test_show_tax_off_keeps_totals_and_hides_the_tax_lines_everywhere(db_session):
    db = db_session
    org, cust = _org(db, "NOTAX", show_tax_on_invoice=False)
    inv = _invoice(db, org, cust, "NT-1", [("Hosting", "1000")])
    pdf, email, public, totals = _render_all(db, org, cust, inv)
    assert inv.total_amount == Decimal("1180.00") and "1,180.00" in pdf
    assert "GST" not in pdf.replace("GSTIN", "") and totals["tax_amount"] == ""
    assert public["display"]["show_tax_breakdown"] is False and public["display"]["hide_tax_column"] is True


def test_quote_converted_to_an_invoice_keeps_the_tax_treatment(db_session):
    db = db_session
    org, cust = _org(db, "QCONV", is_tax_inclusive_default=True)
    quote = make_quotation(db, org.id, cust.id, status=QuoteStatus.DRAFT, total_amount="0", currency="INR", quote_number="Q-1")
    quotes = QuoteService(db)
    quotes.add_item(quote.id, org.id, description="Hosting", quantity=Decimal("1"), unit_price=Decimal("1180"))
    db.refresh(quote)
    assert (quote.subtotal, quote.tax_amount, quote.total_amount) == (Decimal("1000.00"), Decimal("180.00"), Decimal("1180.00"))

    quote.status = QuoteStatus.ACCEPTED
    db.commit()
    invoice = quotes.convert_to_invoice(quote.id, org.id, 1, "QC-INV-1", date.today(), date.today() + timedelta(days=30))
    db.refresh(invoice)
    assert all(i.is_tax_inclusive for i in invoice.items)                  # the treatment travelled with the lines
    assert (invoice.subtotal, invoice.tax_amount, invoice.total_amount) == (Decimal("1000.00"), Decimal("180.00"), Decimal("1180.00"))


def test_compact_template_changes_the_pdf(db_session):
    db = db_session
    org, cust = _org(db, "CMPCT")
    inv = _invoice(db, org, cust, "CP-1", [("Hosting", "1000")])
    config = BillingConfigurationService(db).get_configuration(org.id)
    items = sorted(inv.items, key=lambda i: i.line_number or 0)
    standard = _text(generate_invoice_pdf(inv, cust, items, config, db))
    BillingConfigurationService(db).update_configuration(org.id, 1, invoice_template="compact")
    config = BillingConfigurationService(db).get_configuration(org.id)
    compact = _text(generate_invoice_pdf(inv, cust, items, config, db))
    assert "HSN/SAC" in standard and "Code" in standard
    assert "HSN/SAC" not in compact and "Code" not in compact and "Hosting" in compact


def test_tax_type_toggles_limit_the_rates_a_picker_offers(db_session):
    from app.modules.billing.services.document_prefs import selectable_tax_types

    db = db_session
    org, cust = _org(db, "TYPES")
    assert selectable_tax_types(db, org.id) is None or "gst" in selectable_tax_types(db, org.id)
    svc = BillingConfigurationService(db)
    svc.update_configuration(org.id, 1, gst_enabled=True, sales_tax_enabled=False, service_tax_enabled=False)
    allowed = selectable_tax_types(db, org.id)
    assert "gst" in allowed and "sales_tax" not in allowed and "vat" not in allowed and "service_tax" not in allowed
    svc.update_configuration(org.id, 1, sales_tax_enabled=True)
    assert {"gst", "sales_tax", "vat"} <= set(selectable_tax_types(db, org.id))
