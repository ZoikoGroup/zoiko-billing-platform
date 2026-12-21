"""BUG-61: Collections & Receivables agrees with the Payments page.
BUG-65: the promise-to-pay list names the customer.
BUG-66: the email call-to-action button never outgrows a phone screen."""

from datetime import date, timedelta
from pathlib import Path

from app.modules.billing.models import InvoiceStatus, PaymentStatus, PromiseToPay, PromiseToPayStatus
from app.modules.billing.repositories.promise_to_pay import PromiseToPayRepository
from app.modules.billing.schemas import PromiseToPayResponse
from app.modules.billing.services.collection_service import CollectionService
from tests.conftest import make_customer, make_invoice, make_organization, make_payment


def test_collections_stats_include_collected_and_receivables_without_any_case(db_session):
    org = make_organization(db_session, code="BUG61")
    cust = make_customer(db_session, org.id)
    make_payment(db_session, org.id, cust.id, amount="118000.00", status=PaymentStatus.CLEARED, payment_number="P-1")
    make_payment(db_session, org.id, cust.id, amount="50.00", status=PaymentStatus.PENDING, payment_number="P-2")
    late = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="300.00", invoice_number="INV-LATE")
    late.due_date = date.today() - timedelta(days=10)
    make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="200.00", invoice_number="INV-NOW")
    db_session.commit()

    stats = CollectionService(db_session).get_dashboard_stats(org.id)

    assert stats["total_count"] == 0                      # no collection case exists ...
    assert stats["total_collected"] == 118000.0           # ... yet the cleared money shows, as on Payments
    assert stats["real_total_outstanding"] == 500.0
    assert stats["open_invoice_count"] == 2
    assert stats["real_overdue_amount"] == 300.0
    assert stats["overdue_invoice_count"] == 1
    assert stats["avg_days_overdue"] == 10


def test_collections_queue_rows_carry_name_and_currency(db_session):
    org = make_organization(db_session, code="BUG61Q")
    cust = make_customer(db_session, org.id, currency="INR")
    cust.display_name = "Apex Technologies Pvt Ltd"
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="10.00", invoice_number="INV-Q")
    inv.due_date, inv.currency = date.today() - timedelta(days=3), "INR"
    db_session.commit()

    [row] = CollectionService(db_session).get_collections_queue(org.id)
    assert row["customer_name"] == "Apex Technologies Pvt Ltd"
    assert row["currency"] == "INR" and row["invoice_number"] == "INV-Q"


def test_promise_list_returns_customer_name_invoice_and_currency(db_session):
    org = make_organization(db_session, code="BUG65")
    cust = make_customer(db_session, org.id, currency="INR")
    cust.display_name = "Apex Technologies Pvt Ltd"
    inv = make_invoice(db_session, org.id, cust.id, total_amount="20000.00", invoice_number="INV-2026-00017")
    inv.currency = "INR"
    db_session.add(PromiseToPay(organization_id=org.id, customer_id=cust.id, invoice_id=inv.id,
                                promise_amount="20000.00", promise_date=date.today(), status=PromiseToPayStatus.FULFILLED))
    db_session.commit()

    [item] = PromiseToPayRepository(db_session).list_paginated(org.id)["items"]
    out = PromiseToPayResponse.model_validate(item)
    assert out.customer_name == "Apex Technologies Pvt Ltd"
    assert out.invoice_number == "INV-2026-00017" and out.currency == "INR"


TEMPLATES = Path(__file__).resolve().parents[2] / "app" / "email_templates"


def test_cta_button_fits_a_phone_screen_in_every_template():
    files = [p for p in TEMPLATES.glob("*.html") if 'class="cta-button"' in p.read_text(encoding="utf-8")]
    assert len(files) >= 5
    for path in files:
        html = path.read_text(encoding="utf-8")
        # 100% width plus 40px side padding made the button 80px wider than the email.
        assert "cta-button { width: 100% !important" not in html, path.name
        assert "max-width:100%; box-sizing:border-box;" in html, path.name
