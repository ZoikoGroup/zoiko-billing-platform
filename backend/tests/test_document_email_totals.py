"""Invoice / quote emails show product details and totals that reconcile.

Production bug: INV-2026-00016's email showed Subtotal 3,000 -> Tax 0 ->
Amount paid 0 -> Balance due 2,400. The 20% (600) discount row was missing,
because the invoice totals renderer had no Discount row (the quote renderer
did). Line items showed only description / qty / rate / amount.
"""

import re
from datetime import date, timedelta
from decimal import Decimal

from app.modules.billing.models import Invoice, InvoiceItem, InvoiceStatus, Product
from app.modules.billing.services.document_lines import format_document_totals, format_line_items
from app.services.email_service import _render_invoice_totals_html, _render_quote_items_html, _render_quote_totals_html
from tests.conftest import make_customer, make_organization


def _amounts(html):
    """[(label, value), ...] from the rendered totals rows."""
    cells = re.findall(r"<td[^>]*>([^<]*)</td>", html)
    assert all(label.endswith(":") for label in cells[0::2])
    return list(zip([label[:-1] for label in cells[0::2]], cells[1::2]))


def _num(text):
    return Decimal(text.replace(",", "").replace("-", "") or "0")


def _seed(db):
    org = make_organization(db, code="EMAILTOT")
    cust = make_customer(db, org.id, code="EMT1", currency="INR")
    product = Product(organization_id=org.id, name="Annual Support", code="SUP-001",
                      description="Support plan", unit_label="seat", default_price="1500.00", currency="INR")
    db.add(product)
    db.flush()
    inv = Invoice(
        organization_id=org.id, customer_id=cust.id, invoice_number="INV-2026-00016",
        status=InvoiceStatus.SENT, issue_date=date.today(), due_date=date.today() + timedelta(days=15),
        subtotal="3000.00", discount_percentage="20.00", discount_amount="600.00",
        tax_amount="432.00", total_amount="2832.00", paid_amount="1000.00", balance_due="1832.00",
        currency="INR",
    )
    db.add(inv)
    db.flush()
    item = InvoiceItem(
        organization_id=org.id, invoice_id=inv.id, line_number=1, product_id=product.id,
        description="Support plan - 2 seats", quantity="2", unit_price="1500.00",
        discount_percentage="20", discount_amount="600.00", tax_percentage="18", tax_amount="432.00",
        total="2832.00",
    )
    db.add(item)
    db.flush()
    return org, inv, item


def test_invoice_totals_include_discount_and_reconcile(db_session):
    org, inv, _ = _seed(db_session)
    t = format_document_totals(inv, "INR", paid_amount=inv.paid_amount)
    html = _render_invoice_totals_html(
        t["subtotal"], t["tax_amount"], t["amount_paid"], t["balance_due"], "INR",
        discount_amount=t["discount_amount"], discount_percentage=t["discount_percentage"],
        total_amount=t["total_amount"],
    )
    rows = _amounts(html)
    labels = [label for label, _ in rows]
    assert labels == ["Subtotal", "Discount (20%)", "Tax", "Invoice total", "Amount paid", "Balance due (INR)"]      # each ends with a colon (item 364)

    v = {label: _num(value) for label, value in rows}
    assert v["Subtotal"] - v["Discount (20%)"] + v["Tax"] == v["Invoice total"]
    assert v["Invoice total"] - v["Amount paid"] == v["Balance due (INR)"]


def test_no_discount_row_when_there_is_no_discount(db_session):
    _, inv, _ = _seed(db_session)
    inv.discount_amount = Decimal("0")
    inv.discount_percentage = Decimal("0")
    t = format_document_totals(inv, "INR", paid_amount=inv.paid_amount)
    html = _render_invoice_totals_html(t["subtotal"], t["tax_amount"], t["amount_paid"], t["balance_due"], "INR",
                                       discount_amount=t["discount_amount"], total_amount=t["total_amount"])
    assert "Discount" not in html


def test_quote_totals_reconcile(db_session):
    _, inv, _ = _seed(db_session)  # same columns as a quote
    t = format_document_totals(inv, "INR")
    rows = _amounts(_render_quote_totals_html(t["subtotal"], t["discount_amount"], t["tax_amount"],
                                              t["total_amount"], "INR", discount_percentage=t["discount_percentage"]))
    v = {label: _num(value) for label, value in rows}
    assert v["Subtotal"] - v["Discount (20%)"] + v["Tax"] == v["Total (INR)"]


def test_line_items_show_product_details(db_session):
    org, _, item = _seed(db_session)
    rows = format_line_items(db_session, org.id, [item], "INR", total_attr="total")
    assert rows == [{
        "name": "Annual Support",
        "description": "Support plan - 2 seats",
        "sku": "SUP-001",
        "quantity": "2",
        "unit": "seat",
        "unit_price": "1,500.00",
        "discount": "20% (600.00)",
        "tax": "18% (432.00)",
        "total_amount": "2,832.00",
    }]
    html = _render_quote_items_html(rows, "INR")
    for text in ("Annual Support", "Support plan - 2 seats", "SKU: SUP-001", "2 seat", "1,500.00",
                 "20% (600.00)", "18% (432.00)", "2,832.00", "DISC", "TAX"):
        assert text in html, text
