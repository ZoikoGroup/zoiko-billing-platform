"""Billing Configuration -> Invoicing / General / Payments settings that now
take effect: default due days, invoice notes, auto numbering, currency
precision and symbol position, show discount / tax breakdown / shipping on
the PDF, email and public page, and supported payment methods on the
public page."""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import CurrencySymbolPosition, InvoiceItem, InvoiceStatus
from app.modules.billing.services.document_lines import format_document_totals
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.pdf_service import _fmt_money
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.utils.money_display import money_display
from tests.conftest import make_customer, make_invoice, make_organization

TODAY = date.today()


def _config(db, org_id, **values):
    config = BillingConfigurationService(db).get_configuration(org_id)
    for k, v in values.items():
        setattr(config, k, v)
    db.commit()
    return config


def test_due_date_notes_and_numbering_defaults(db_session):
    org = make_organization(db_session, code="INVDEF")
    cust = make_customer(db_session, org.id)
    cust.payment_terms = None
    _config(db_session, org.id, default_due_days=45, invoice_notes="Thanks for your business.")
    svc = InvoiceService(db_session)
    inv = svc.create_invoice(org.id, 1, cust.id, None, issue_date=TODAY)
    assert inv.due_date == TODAY + timedelta(days=45)
    assert inv.notes == "Thanks for your business."
    # The customer's payment terms win over Default Due Days.
    cust.payment_terms = "net_15"
    db_session.commit()
    assert svc.create_invoice(org.id, 1, cust.id, None, issue_date=TODAY).due_date == TODAY + timedelta(days=15)

    _config(db_session, org.id, auto_generate_invoice_number=False)
    with pytest.raises(BadRequestException, match="automatic numbering is off"):
        svc.create_invoice(org.id, 1, cust.id, None, issue_date=TODAY, due_date=TODAY)
    assert svc.create_invoice(org.id, 1, cust.id, "MY-INV-1", issue_date=TODAY, due_date=TODAY).id


def test_currency_precision_and_symbol_position():
    cfg = SimpleNamespace(currency_precision=3, currency_symbol_position=CurrencySymbolPosition.AFTER)
    assert _fmt_money("1234.5", "USD") == "USD 1,234.50"  # outside a document: unchanged
    with money_display(cfg):
        assert _fmt_money("1234.5", "USD") == "1,234.500 USD"
    with money_display(SimpleNamespace(currency_precision=2, currency_symbol_position="before")):
        assert _fmt_money("1.2345", "KWD") == "KWD 1.235"  # never fewer than the currency's 3 decimals


def test_show_switches_on_email_totals():
    doc = SimpleNamespace(subtotal=Decimal("100"), discount_amount=Decimal("10"), discount_percentage=Decimal("10"),
                          tax_amount=Decimal("18"), shipping_amount=Decimal("5"), total_amount=Decimal("113"))
    on = SimpleNamespace(show_discount=True, show_tax_breakdown=True, show_shipping=True)
    off = SimpleNamespace(show_discount=False, show_tax_breakdown=False, show_shipping=False)
    with money_display(on):
        t = format_document_totals(doc, "USD")
    assert (t["discount_amount"], t["tax_amount"], t["shipping_amount"]) == ("10.00", "18.00", "5.00")
    with money_display(off):
        t = format_document_totals(doc, "USD")
    assert (t["discount_amount"], t["tax_amount"], t["shipping_amount"]) == ("", "", "")
    assert t["total_amount"] == "113.00"  # the total itself never changes


def test_public_invoice_display_switches_and_payment_methods(db_session):
    org = make_organization(db_session, code="PUBDISP")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, show_discount=False, show_tax_breakdown=True, show_shipping=True,
            currency_symbol_position=CurrencySymbolPosition.AFTER,
            supported_payment_methods=["credit_card", "upi", "cash"])
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="100.00",
                       invoice_number="PUB-1")
    db_session.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description="x",
                               quantity="1", unit_price="100.00", total="100.00"))
    db_session.commit()
    svc = InvoiceService(db_session)
    link = svc.get_public_invoice_link(inv.id, org.id)
    token = link.get("token") or link["url"].rstrip("/").split("/")[-1]
    data = svc.get_public_invoice(token)
    display = data["display"]
    assert {k: display[k] for k in ("show_discount", "show_tax_breakdown", "show_shipping", "currency_position")} == {
        "show_discount": False, "show_tax_breakdown": True, "show_shipping": True, "currency_position": "after"}
    # Tax-tab preferences ride along (a new org: its tax label, nothing hidden, no custom watermark/template).
    assert display["hide_tax_column"] is False and display["watermark"] is None and display["template"] == "standard"
    gateways = data.get("payment", {}).get("gateways", data.get("gateways"))
    assert gateways == ["credit_card", "upi", "cash"]
