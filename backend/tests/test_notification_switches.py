"""Billing Configuration -> Notifications: each notify_* switch controls its
bell notification and, where one exists, the matching customer email
(payment receipt, subscription renewed / cancelled)."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest

from app.modules.billing.models import InvoiceItem, InvoiceStatus, PaymentStatus
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.notifications import in_app
from app.modules.notifications.models import InAppNotification
from tests.conftest import (
    make_customer, make_invoice, make_org_admin, make_organization, make_subscription,
    make_subscription_plan,
)

TODAY = date.today()


def _org(db, code, **flags):
    org = make_organization(db, code=code)
    make_org_admin(db, org.id)
    config = BillingConfigurationService(db).get_configuration(org.id)
    config.auto_send_invoices = False
    for k, v in flags.items():
        setattr(config, k, v)
    db.commit()
    return org


def _bells(db, org_id, kind):
    return db.query(InAppNotification).filter_by(organization_id=org_id, kind=kind).count()


@pytest.mark.parametrize("kind, flag", sorted(in_app.KIND_FLAGS.items()))
def test_each_switch_gates_its_bell_notification(db_session, kind, flag):
    on = _org(db_session, f"N{abs(hash(kind)) % 9999}A", **{flag: True})
    off = _org(db_session, f"N{abs(hash(kind)) % 9999}B", **{flag: False})
    assert in_app.notify_org(db_session, on.id, kind, "t") == 1
    assert in_app.notify_org(db_session, off.id, kind, "t") == 0


def test_invoice_created_overdue_and_paid_events(db_session):
    from app.modules.billing.services.payment_service import PaymentService

    org = _org(db_session, "NINV")
    cust = make_customer(db_session, org.id)
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="100.00",
                       invoice_number="NV-1")
    db_session.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description="x",
                               quantity="1", unit_price="100.00", total="100.00"))
    db_session.commit()
    svc = InvoiceService(db_session)
    svc.finalize_invoice(inv.id, org.id, None)
    assert _bells(db_session, org.id, in_app.INVOICE_ISSUED) == 1

    inv.due_date = TODAY - timedelta(days=2)
    db_session.commit()
    svc.mark_overdue(inv.id, org.id, None)
    assert _bells(db_session, org.id, in_app.INVOICE_OVERDUE) == 1

    pay = PaymentService(db_session).record_payment(org.id, cust.id, "NP-1", Decimal("100.00"), TODAY, 1,
                                                     currency="USD")
    PaymentService(db_session).allocate_payment(pay.id, org.id, inv.id, Decimal("100.00"), 1)
    assert _bells(db_session, org.id, in_app.INVOICE_PAID) == 1


def test_payment_failed_and_customer_created_events(db_session):
    from app.modules.billing.services.customer_service import CustomerService
    from app.modules.billing.services.payment_service import PaymentService

    org = _org(db_session, "NPAY", notify_customer_created=True)
    cust = CustomerService(db_session).create_customer(org.id, 1, company_name="Bell Co", email="bell@example.com")
    assert _bells(db_session, org.id, in_app.CUSTOMER_CREATED) == 1
    pay = PaymentService(db_session).record_payment(org.id, cust.id, "NP-F", Decimal("50.00"), TODAY, 1,
                                                     currency="USD", status=PaymentStatus.PENDING)
    PaymentService(db_session).update_payment_status(pay.id, org.id, "failed", 1)
    assert _bells(db_session, org.id, in_app.PAYMENT_FAILED) == 1


def test_customer_created_is_off_by_default(db_session):
    from app.modules.billing.services.customer_service import CustomerService

    org = _org(db_session, "NCUST")
    CustomerService(db_session).create_customer(org.id, 1, company_name="Quiet Co", email="q@example.com")
    assert _bells(db_session, org.id, in_app.CUSTOMER_CREATED) == 0


RECEIPT = "app.modules.billing.services.payment_service.send_payment_receipt_email"


@pytest.mark.parametrize("enabled", [True, False])
def test_payment_success_switch_controls_the_receipt_email(db_session, enabled):
    from app.modules.billing.services.payment_service import PaymentService

    org = _org(db_session, f"NRC{int(enabled)}", notify_payment_success=enabled, auto_send_receipts=True)
    cust = make_customer(db_session, org.id)
    with patch(RECEIPT, return_value=True) as send:
        PaymentService(db_session).record_payment(org.id, cust.id, "NR-1", Decimal("10.00"), TODAY, 1,
                                                  currency="USD")
    assert send.called is enabled
    assert _bells(db_session, org.id, in_app.PAYMENT_RECEIVED) == (1 if enabled else 0)


@pytest.mark.parametrize("enabled", [True, False])
def test_subscription_switches_control_renewed_and_cancelled_emails(db_session, enabled):
    from app.modules.billing.services.subscription_service import SubscriptionService

    org = _org(db_session, f"NSUB{int(enabled)}", notify_subscription_renewed=enabled,
               notify_subscription_cancelled=enabled)
    cust = make_customer(db_session, org.id)
    plan = make_subscription_plan(db_session, org.id)
    sub = make_subscription(db_session, org.id, cust.id, plan.id)
    svc = SubscriptionService(db_session)
    with patch("app.modules.billing.services.subscription_service.send_subscription_renewed_email",
               return_value=True) as renewed:
        svc.renew_subscription(sub.id, org.id, 1)
    assert renewed.called is enabled
    assert _bells(db_session, org.id, in_app.SUBSCRIPTION_RENEWED) == (1 if enabled else 0)
    with patch("app.services.email_service.send_tenant_subscription_cancelled_email", return_value=True) as cancelled:
        svc.cancel_subscription(sub.id, org.id, reason="test", updated_by=1, at_period_end=False)
    assert cancelled.called is enabled
    assert _bells(db_session, org.id, in_app.SUBSCRIPTION_CANCELLED) == (1 if enabled else 0)
