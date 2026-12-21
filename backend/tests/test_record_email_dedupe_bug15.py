"""BUG-15: "Email Receipt" on a refund failed with "Could not deliver the email".

The email engine dedupes on event_id+template+recipient. The refund, write-off,
credit-note and payment-receipt emails passed no event_id, so the key fell
back to template+recipient: once a customer had one refund email, every later
one (a resend, or a different refund) was dropped as a DUPLICATE and reported
as not delivered."""
from datetime import datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app.modules.billing.models import Refund, RefundStatus, RefundType
from app.modules.billing.services.refund_service import RefundService, _email_event_id
from app.services.email_service import send_payment_receipt_email
from tests.conftest import make_customer, make_organization

SMTP = {"host": "smtp.example.test", "port": "587", "username": "u", "password": "p",
        "from_email": "no-reply@example.test", "use_tls": "true"}


@pytest.fixture
def smtp():
    with patch("app.services.email_service._get_smtp_settings", return_value=SMTP), \
         patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        mock_smtp.return_value = MagicMock()
        yield mock_smtp


def _refund(db, org, cust, number):
    r = Refund(organization_id=org.id, customer_id=cust.id, refund_number=number, refund_type=list(RefundType)[0],
               status=RefundStatus.COMPLETED, amount=Decimal("25.00"), currency="USD",
               completed_at=datetime(2026, 12, 1), reason="Overcharge")
    db.add(r)
    db.commit()
    return r


def test_email_receipt_can_be_resent_after_the_automatic_email(db_session, smtp):
    db = db_session
    org = make_organization(db, code="B15", name="B15 Org")
    cust = make_customer(db, org.id, code="B15C", email="refund.customer@example.com")
    db.commit()
    svc = RefundService(db)
    r1 = _refund(db, org, cust, "RF-1")
    auto = svc._send_email_best_effort(r1, org.id, 1, trigger="completed")
    assert auto["email_delivered"] is True
    # the button: a manual resend, twice
    assert svc.send_refund_via_email(r1.id, org.id, 1)["email_delivered"] is True
    assert svc.send_refund_via_email(r1.id, org.id, 1)["email_delivered"] is True
    # a second refund for the same customer is not a "duplicate" of the first
    r2 = _refund(db, org, cust, "RF-2")
    assert svc._send_email_best_effort(r2, org.id, 1, trigger="completed")["email_delivered"] is True
    # but the automatic email for one refund still goes out only once
    assert svc._send_email_best_effort(r2, org.id, 1, trigger="completed")["email_delivered"] is False


def test_event_ids_are_per_record_and_unique_per_resend():
    assert _email_event_id("refund", 5, "completed") == "refund:5:completed"
    a, b = _email_event_id("refund", 5, "manual_resend"), _email_event_id("refund", 5, "manual_resend")
    assert a != b and a.startswith("refund:5:resend:")


def test_each_payment_gets_its_own_receipt(db_session, smtp):
    db = db_session
    org = make_organization(db, code="B15P", name="B15 Pay")
    db.commit()
    kw = dict(email="payer@example.com", customer_name="Payer", payment_date="2026-12-01", amount="10.00",
              currency="USD", organization_id=org.id, db=db)
    assert send_payment_receipt_email(payment_number="PAY-1", event_id=f"payment_receipt:{org.id}:1", **kw) is True
    assert send_payment_receipt_email(payment_number="PAY-2", event_id=f"payment_receipt:{org.id}:2", **kw) is True
    assert send_payment_receipt_email(payment_number="PAY-2", event_id=f"payment_receipt:{org.id}:2", **kw) is False
    # helpers called without an event_id still key on the payment number
    assert send_payment_receipt_email(payment_number="PAY-3", **kw) is True


def test_write_off_and_credit_note_emails_pass_validation_and_resend(db_session, smtp):
    from app.services.email_service import send_credit_note_email, send_write_off_email
    db = db_session
    org = make_organization(db, code="B15W", name="B15 WO")
    db.commit()
    common = dict(email="wo.customer@example.com", customer_name="Cust", currency="USD", organization_id=org.id, db=db)
    for i in (1, 2):
        assert send_write_off_email(write_off_number="WO-1", write_off_date="2026-12-01", amount="5.00",
                                    event_id=f"write_off:1:resend:{i}", invoice_number="INV-9", **common) is True
        assert send_credit_note_email(credit_note_number="CN-1", issue_date="2026-12-01", total_amount="5.00",
                                      event_id=f"credit_note:1:resend:{i}", **common) is True
    # a write-off that is not tied to an invoice still sends
    assert send_write_off_email(write_off_number="WO-2", write_off_date="2026-12-01", amount="5.00",
                                event_id="write_off:2:executed", **common) is True
