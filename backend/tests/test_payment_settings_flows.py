"""Payments Settings that were saved but never applied, now wired:
numbering, receipts (on/off + subject), partial payments and the refund
window."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import InvoiceStatus, PaymentStatus
from app.modules.billing.services.payment_service import PaymentService
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_invoice, make_organization

TODAY = date.today()
RECEIPT = "app.modules.billing.services.payment_service.send_payment_receipt_email"


def _config(db, org_id, extra=None, legacy=False, **columns):
    """legacy=True: values saved before the rules were enforced (no review
    marker); otherwise as saved from the page after the change."""
    config = BillingConfigurationService(db).get_configuration(org_id)
    if extra is not None:
        config.payment_extra_settings = dict(extra) if legacy else {**extra, "_settings_version": 2}
    for k, v in columns.items():
        setattr(config, k, v)
    db.commit()


def _pay(db, org_id, cust_id, amount="100.00", number=None, when=TODAY):
    return PaymentService(db).record_payment(
        org_id, cust_id, number, Decimal(amount), when, 1, currency="USD",
    )


def test_payment_numbers_and_receipt_subject_from_settings(db_session):
    org = make_organization(db_session, code="PAYNUM")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, {"default_payment_prefix": "RCPT-", "receipt_email_subject": "Thanks for paying"},
            auto_send_receipts=True)
    with patch(RECEIPT, return_value=True) as send:
        payment = _pay(db_session, org.id, cust.id)
    assert payment.payment_number == "RCPT-00001"
    assert send.call_args.kwargs["subject"] == "Thanks for paying"

    _config(db_session, org.id, {"auto_generate_payment_number": False})
    with pytest.raises(BadRequestException):
        _pay(db_session, org.id, cust.id)


@pytest.mark.parametrize("extra, column", [({"enable_receipts": False}, True), ({}, False)])
def test_receipts_can_be_turned_off(db_session, extra, column):
    org = make_organization(db_session, code=f"NORCPT{int(column)}")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, extra, auto_send_receipts=column)
    with patch(RECEIPT, return_value=True) as send:
        _pay(db_session, org.id, cust.id)
    send.assert_not_called()


def test_partial_payment_rules(db_session):
    org = make_organization(db_session, code="PARTIAL")
    cust = make_customer(db_session, org.id)
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="1000.00",
                       invoice_number="INV-PART")
    svc = PaymentService(db_session)

    _config(db_session, org.id, {}, enable_partial_payments=False)
    p = _pay(db_session, org.id, cust.id, "400.00")
    with pytest.raises(BadRequestException, match="Partial payments are turned off"):
        svc.allocate_payment(p.id, org.id, inv.id, Decimal("400.00"), 1)

    _config(db_session, org.id, {"partial_payment_min_percent": "25"}, enable_partial_payments=True)
    small = _pay(db_session, org.id, cust.id, "100.00")
    with pytest.raises(BadRequestException, match="at least 25"):
        svc.allocate_payment(small.id, org.id, inv.id, Decimal("100.00"), 1)
    assert svc.allocate_payment(p.id, org.id, inv.id, Decimal("400.00"), 1).id
    # Gateway money already collected is always applied.
    assert svc.allocate_payment(small.id, org.id, inv.id, Decimal("100.00"), 1, enforce_partial_rules=False).id


def test_refund_window_from_policy(db_session):
    from app.modules.billing.services.refund_service import RefundService

    org = make_organization(db_session, code="RFWIN")
    cust = make_customer(db_session, org.id)
    old = _pay(db_session, org.id, cust.id, when=TODAY - timedelta(days=20))
    assert old.status == PaymentStatus.CLEARED
    svc = RefundService(db_session)

    _config(db_session, org.id, {"refund_policy": "within_14_days"})
    with pytest.raises(BadRequestException, match="14-day refund window"):
        svc._check_refund_window(org.id, old)
    _config(db_session, org.id, {"refund_policy": "within_30_days"})
    svc._check_refund_window(org.id, old)  # inside the window
    _config(db_session, org.id, {"refund_policy": "no_refunds"})
    with pytest.raises(BadRequestException, match="turned off"):
        svc._check_refund_window(org.id, old)
    _config(db_session, org.id, {})  # never saved: no limit
    svc._check_refund_window(org.id, old)


def test_values_saved_before_the_change_are_not_enforced_until_saved_again(db_session):
    from app.modules.billing.services.refund_service import RefundService
    from app.modules.billing.services.settings_service import settings_reviewed

    org = make_organization(db_session, code="LEGPAY")
    cust = make_customer(db_session, org.id)
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="1000.00",
                       invoice_number="INV-LEG")
    old_payment = _pay(db_session, org.id, cust.id, "100.00", when=TODAY - timedelta(days=60))
    _config(db_session, org.id, {"refund_policy": "within_30_days", "partial_payment_min_percent": "50"},
            legacy=True, enable_partial_payments=False)

    # Legacy values: no refund window, any part payment.
    RefundService(db_session)._check_refund_window(org.id, old_payment)
    assert PaymentService(db_session).allocate_payment(old_payment.id, org.id, inv.id, Decimal("100.00"), 1).id

    # Saving the page (any save of the blob) stamps the review marker.
    BillingConfigurationService(db_session).update_configuration(
        org.id, 1, payment_extra_settings={"refund_policy": "within_30_days"},
    )
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    assert settings_reviewed(config.payment_extra_settings)
    with pytest.raises(BadRequestException, match="30-day refund window"):
        RefundService(db_session)._check_refund_window(org.id, old_payment)


def test_receipt_email_passes_the_template_contract(db_session):
    """ZB-PAY-002 requires payment_reference; receipts failed validation."""
    from app.services import email_service

    captured = {}

    def fake_send(email, template, context, db=None, organization_id=None, **kwargs):
        captured.update(context)
        return True

    with patch.object(email_service, "send_approval_email", side_effect=fake_send):
        email_service.send_payment_receipt_email(email="a@b.c", customer_name="A", payment_number="PAY-9",
                                                 payment_date="2026-12-01", amount="10", currency="USD")
    from app.modules.notifications.template_registry import TEMPLATE_REGISTRY

    required = TEMPLATE_REGISTRY["ZB-PAY-002"].required_variables
    missing = [v for v in required if v not in captured and v != "company_name"]  # company_name is added by the renderer
    assert missing == [] and captured["payment_reference"] == "PAY-9"


def test_payment_settings_page_save_round_trips_every_field(db_session):
    """Every key the Payments Settings page sends survives update_configuration
    (clean_blob validates the typed ones and must not drop any)."""
    org = make_organization(db_session, code="PAYSAVE")
    page = {
        "auto_generate_payment_number": True, "default_payment_prefix": "RCPT-", "payment_number_format": "{PREFIX}{NUMBER}",
        "partial_payment_min_percent": 10, "refund_policy": "within_30_days", "auto_refund_on_cancel": True,
        "enable_receipts": False, "receipt_email_subject": "Thanks", "payment_notes": "IBAN 1",
        "enable_collections": True, "collections_auto_assign": True, "default_collection_priority": None,
    }
    BillingConfigurationService(db_session).update_configuration(org.id, 1, payment_extra_settings=page)
    stored = BillingConfigurationService(db_session).get_configuration(org.id).payment_extra_settings
    for key, value in page.items():
        assert stored[key] == value, key


@pytest.mark.parametrize("bad, message", [
    ({"refund_policy": "forever"}, "Refund policy"),
    ({"partial_payment_min_percent": 150}, "0 to 99"),
    ({"partial_payment_min_percent": "abc"}, "0 to 99"),
    ({"payment_number_format": "{PREFIX}"}, "{NUMBER}"),
])
def test_payment_settings_reject_values_the_server_cannot_apply(bad, message):
    from app.modules.billing.services import org_settings

    with pytest.raises(BadRequestException, match=message.replace("{", r"\{").replace("}", r"\}")):
        org_settings.clean_blob("payment_extra_settings", bad)
