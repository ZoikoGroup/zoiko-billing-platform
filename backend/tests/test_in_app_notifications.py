"""Org admins get bell notifications for billing events.

Production bug: org "NA"'s admin received no in-app notifications. There
was no in-app notification store for org users at all -- the bell was a
plain link to a page rebuilt from overdue/aging queries -- so nothing an
invoice, payment or quote did could ever show up there.
"""

from datetime import date
from decimal import Decimal

from app.modules.billing.models import InvoiceItem, InvoiceStatus, Quotation, QuoteStatus
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.payment_service import PaymentService
from app.modules.billing.services.quote_service import QuoteService
from app.modules.notifications import in_app
from app.modules.notifications.models import InAppNotification
from tests.conftest import make_customer, make_invoice, make_org_admin, make_organization


def _setup(db):
    org = make_organization(db, code="BELL1")
    admin = make_org_admin(db, org.id)
    cust = make_customer(db, org.id, code="BELLC")
    return org, admin, cust


def test_issuing_an_invoice_notifies_the_org_admin(db_session):
    org, admin, cust = _setup(db_session)
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.DRAFT,
                       total_amount="2400.00", invoice_number="INV-BELL-1")
    db_session.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1,
                               description="Consulting", quantity="1", unit_price="2400.00", total="2400.00"))
    db_session.commit()

    InvoiceService(db_session).finalize_invoice(inv.id, org.id, admin.id)

    feed = in_app.list_for_user(db_session, admin)
    assert feed["unread_count"] == 1
    item = feed["items"][0]
    assert item["kind"] == "invoice_issued"
    assert "INV-BELL-1" in item["title"]
    assert item["link"] == f"/billing/invoices/{inv.id}"
    assert in_app.unread_count(db_session, admin) == 1


def test_payment_and_quote_acceptance_notify(db_session):
    org, admin, cust = _setup(db_session)
    PaymentService(db_session).record_payment(
        organization_id=org.id, customer_id=cust.id, payment_number="PAY-BELL-1",
        amount=Decimal("500.00"), payment_date=date.today(), created_by=admin.id,
    )
    quote = Quotation(organization_id=org.id, customer_id=cust.id, quote_number="QTE-BELL-1",
                      status=QuoteStatus.SENT, subtotal="100", total_amount="100", currency="USD",
                      valid_until=date.today())
    db_session.add(quote)
    db_session.commit()
    QuoteService(db_session).accept_quote(quote.id, org.id, admin.id)

    kinds = {i["kind"] for i in in_app.list_for_user(db_session, admin)["items"]}
    assert {"payment_received", "quote_accepted"} <= kinds


def test_mark_read_and_isolation(db_session):
    org, admin, _ = _setup(db_session)
    other_org = make_organization(db_session, code="BELL2")
    other_admin = make_org_admin(db_session, other_org.id)
    in_app.notify_and_commit(db_session, org.id, "invoice_issued", "Invoice X issued")

    assert in_app.unread_count(db_session, other_admin) == 0  # never another org's bell
    assert in_app.unread_count(db_session, admin) == 1
    in_app.mark_read(db_session, admin)
    assert in_app.unread_count(db_session, admin) == 0
    assert db_session.query(InAppNotification).filter_by(user_id=admin.id).one().read_at is not None


def test_email_delivery_status_reports_blank_smtp(db_session, monkeypatch):
    org, _, _ = _setup(db_session)
    import app.services.email_service as es
    monkeypatch.setattr(es, "_get_smtp_settings", lambda db=None: {"host": "", "from_email": ""})
    status = in_app.email_delivery_status(db_session, org.id)
    assert status["smtp_configured"] is False
    assert status["last_attempt"] is None
