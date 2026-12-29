"""BUG-59: the invoice PDF's Terms & Conditions start at the left margin when
there are no bank details beside them; with bank details they keep two columns."""

import io
from decimal import Decimal

import pytest
from pypdf import PdfReader

from app.modules.billing.services.pdf_service import generate_invoice_pdf
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_invoice, make_invoice_item, make_organization


def _x_positions(pdf):
    """{text: left edge in points} for every piece of text on page one."""
    found = {}

    def visit(text, cm, tm, *_):
        if text.strip():
            found[text.strip()] = cm[0] * tm[4] + cm[2] * tm[5] + cm[4]

    PdfReader(io.BytesIO(pdf)).pages[0].extract_text(visitor_text=visit)
    return found


def _left(found, needle):
    return next(x for text, x in found.items() if needle in text)


@pytest.fixture
def render(db_session):
    org = make_organization(db_session, code="TERMS59")
    customer = make_customer(db_session, org.id, currency="INR")
    invoice = make_invoice(db_session, org.id, customer.id, total_amount="100.00", currency="INR", invoice_number="T-59")
    item = make_invoice_item(db_session, org.id, invoice.id, unit_price="100.00", total="100.00")
    item.tax_amount = Decimal("0")
    db_session.commit()

    def _render(**settings):
        service = BillingConfigurationService(db_session)
        config = service.get_configuration(org.id)
        for key, value in settings.items():
            setattr(config, key, value)
        return _x_positions(generate_invoice_pdf(invoice, customer, [item], config, db_session))

    return _render


def test_terms_start_at_the_left_margin_without_bank_details(render):
    found = render()
    margin = _left(found, "Amount in Words") if any("Amount in Words" in t for t in found) else 60
    assert not any("Payment Details" in text for text in found)
    assert _left(found, "Terms & Conditions") < 100
    assert _left(found, "Payment is due within") < 100
    assert abs(_left(found, "Terms & Conditions") - margin) < 40


def test_terms_sit_beside_bank_details_when_there_are_any(render):
    found = render(bank_name="State Bank", bank_account_number="12345678")
    assert _left(found, "Payment Details") < 100
    assert _left(found, "Terms & Conditions") > 250


@pytest.mark.parametrize("value,currency,words", [
    ("5083", "GBP", "Five thousand and eighty-three pounds only"),
    ("1250000.50", "USD", "One million two hundred and fifty thousand dollars and fifty cents only"),
    ("123.456", "KWD", "One hundred and twenty-three KWD and 456/1000 only"),
    ("1200", "JPY", "One thousand two hundred JPY only"),
    ("0", "EUR", "Zero euros only"),
    ("118000", "INR", "One lakh eighteen thousand rupees only"),
    ("118000", "", "One lakh eighteen thousand rupees only"),
])
def test_amount_in_words_names_the_invoice_currency(value, currency, words):
    from app.modules.billing.services.pdf_service import _amount_in_words

    assert _amount_in_words(value, currency) == words
