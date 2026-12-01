"""Tax calculation preferences: inclusive vs exclusive, per-line vs per-invoice
tax rounding (with the 1-minor-unit rule), rounding method and precision
(currency-aware), and auto-calculate tax. Totals always reconcile."""

from datetime import date
from decimal import Decimal

from app.modules.billing.models import InvoiceStatus
from app.modules.billing.services.calculation_service import compute_document, rounding_digits, round_amount
from app.modules.billing.services.document_prefs import DocumentPrefs, get_document_prefs
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_invoice, make_organization, make_tax_rate


def _prefs(**kw):
    return DocumentPrefs(applied=True, **kw)


def _lines(price, n, tax="18"):
    return [{"quantity": 1, "unit_price": Decimal(price), "tax_percentage": Decimal(tax)} for _ in range(n)]


def test_per_line_vs_per_invoice_tax_rounding_reconcile_with_the_one_cent_rule():
    items = _lines("0.35", 3)                      # raw tax per line 0.063 -> three lines 0.189
    per_line = compute_document(items, 0, "INR", _prefs(tax_rounding="per_line"))
    per_total = compute_document(items, 0, "INR", _prefs(tax_rounding="per_invoice"))
    assert per_line["tax_amount"] == Decimal("0.18") and [l["tax_amount"] for l in per_line["lines"]] == [Decimal("0.06")] * 3
    assert per_total["tax_amount"] == Decimal("0.19")                      # round(0.189) once
    assert sum(l["tax_amount"] for l in per_total["lines"]) == per_total["tax_amount"]   # lines add up to it
    for doc in (per_line, per_total):                                      # total = sum of line totals
        assert doc["total_amount"] == sum(l["total"] for l in doc["lines"])
        assert doc["total_amount"] == doc["subtotal"] + doc["tax_amount"]


def test_inclusive_prices_extract_the_tax_exclusive_ones_add_it():
    inclusive = compute_document([{**_lines("1180", 1)[0], "is_tax_inclusive": True}], 0, "INR", _prefs())
    exclusive = compute_document(_lines("1000", 1), 0, "INR", _prefs())
    assert (inclusive["subtotal"], inclusive["tax_amount"], inclusive["total_amount"]) == (Decimal("1000.00"), Decimal("180.00"), Decimal("1180.00"))
    assert (exclusive["subtotal"], exclusive["tax_amount"], exclusive["total_amount"]) == (Decimal("1000.00"), Decimal("180.00"), Decimal("1180.00"))


def test_rounding_method_and_precision_are_currency_aware():
    assert rounding_digits("JPY", _prefs(rounding_precision=2)) == 0       # JPY has no minor units
    assert rounding_digits("INR", _prefs(rounding_precision=0)) == 0
    assert rounding_digits("INR", _prefs()) == 2
    assert round_amount("10.001", "INR", _prefs(rounding_method="up")) == Decimal("10.01")
    assert round_amount("10.009", "INR", _prefs(rounding_method="down")) == Decimal("10.00")
    assert round_amount("2.5", "JPY", _prefs(rounding_method="half_even")) == Decimal("2")
    assert round_amount("3.5", "JPY", _prefs(rounding_method="half_up")) == Decimal("4")


def _draft(db, org, cust, number):
    return make_invoice(db, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="0", currency="INR", invoice_number=number)


def test_invoice_uses_the_orgs_inclusive_default_and_auto_tax(db_session):
    org = make_organization(db_session, code="CALC1")
    svc = BillingConfigurationService(db_session)
    svc.get_configuration(org.id)
    make_tax_rate(db_session, org.id, "G18", rate="18", is_default=True, currency_code="INR", name="GST 18%")
    db_session.commit()
    cust = make_customer(db_session, org.id, currency="INR")
    inv_svc = InvoiceService(db_session)

    exclusive_inv = _draft(db_session, org, cust, "C-1")
    inv_svc.add_item(exclusive_inv.id, org.id, description="Hosting", quantity=Decimal("1"), unit_price=Decimal("1000"))
    db_session.refresh(exclusive_inv)
    assert (exclusive_inv.tax_amount, exclusive_inv.total_amount) == (Decimal("180.00"), Decimal("1180.00"))   # auto tax, exclusive

    svc.update_configuration(org.id, 1, is_tax_inclusive_default=True)
    inclusive_inv = _draft(db_session, org, cust, "C-2")
    inv_svc.add_item(inclusive_inv.id, org.id, description="Hosting", quantity=Decimal("1"), unit_price=Decimal("1180"))
    db_session.refresh(inclusive_inv)
    assert (inclusive_inv.subtotal, inclusive_inv.tax_amount, inclusive_inv.total_amount) == (Decimal("1000.00"), Decimal("180.00"), Decimal("1180.00"))

    svc.update_configuration(org.id, 1, enable_auto_tax_calculation=False)
    manual_inv = _draft(db_session, org, cust, "C-3")
    inv_svc.add_item(manual_inv.id, org.id, description="Hosting", quantity=Decimal("1"), unit_price=Decimal("1000"))
    db_session.refresh(manual_inv)
    assert manual_inv.tax_amount == Decimal("0.00")                         # manual: no rate filled in
    assert get_document_prefs(db_session, org.id).auto_tax is False
