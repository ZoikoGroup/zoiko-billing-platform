"""Branding rule (24 Dec 2026): only mail a tenant sends to its OWN customers (invoices, receipts, quotes, dunning, statements,
contracts) carries the tenant's branding. Everything Zoiko Billing sends to a tenant about its Zoiko account (trial, plan,
Zoiko subscription billing, lifecycle, plan version published ...) is sent as "Zoiko Billing". Only the SMTP socket is faked."""
import email as email_lib
from email import policy
from email.utils import parseaddr

import pytest

from app.config import settings
from app.modules.notifications.template_state_service import NotificationTemplateStateService
from app.services import email_service as es
from app.services.email_foundation.audience import tenant_branded
from tests.conftest import make_organization

MAILS = []
TO = "owner@customer.example"


class FakeSMTP:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, **k):
        pass

    def login(self, *a):
        pass

    def sendmail(self, frm, to, raw):
        MAILS.append(email_lib.message_from_string(raw, policy=policy.default))


@pytest.fixture(autouse=True)
def _smtp(monkeypatch):
    MAILS.clear()
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    monkeypatch.setattr("smtplib.SMTP_SSL", FakeSMTP)
    for key, value in dict(SMTP_HOST="smtp.test", SMTP_PORT="587", SMTP_USERNAME="u", SMTP_PASSWORD="p",
                           SMTP_FROM_EMAIL="no-reply@zoikobilling.test", SMTP_USE_TLS="true").items():
        monkeypatch.setattr(settings, key, value, raising=False)


PLATFORM = [
    "ZB-COM-003", "ZB-COM-004", "ZB-COM-015", "ZB-COM-014",          # trial ending / expired / converted, recovery window
    "ZB-COM-006", "ZB-COM-008", "ZB-COM-016", "ZB-GAP-003",          # Zoiko plan changed / renewal
    "ZB-COM-009", "ZB-COM-010", "ZB-COM-011",                        # Zoiko subscription billing
    "ZB-GAP-006", "ZB-GAP-004",                                      # org lifecycle, plan version published
    "ZB-SEC-003", "ZB-OPS-001", "ZB-ORG-001", "ZB-ONB-001",
]
TENANT = ["ZB-INV-006", "ZB-INV-011", "ZB-INV-013", "ZB-INV-018", "ZB-INV-019", "ZB-PAY-002", "ZB-PAY-013", "ZB-CHG-006",
          "ZB-COL-001", "ZB-COL-011", "ZB-SUB-005", "ZB-CON-001", "ZB-CON-002", "ZB-GAP-002"]


@pytest.mark.parametrize("tid", PLATFORM)
def test_zoiko_account_mail_is_platform_branded(tid):
    assert es.uses_platform_branding(tid, organization_id=7) is True and not tenant_branded(tid)


@pytest.mark.parametrize("tid", TENANT)
def test_mail_to_a_tenants_own_customers_keeps_the_tenant_branding(tid):
    assert es.uses_platform_branding(tid, organization_id=7) is False and tenant_branded(tid)


def test_the_notification_carrier_and_untagged_mail_follow_the_caller():
    assert es.uses_platform_branding("ZB-GEN-000", organization_id=7) is False
    assert es.uses_platform_branding(None, organization_id=7) is False
    assert es.uses_platform_branding("ZB-INV-006", organization_id=7, context={es._PLATFORM_BRANDING_KEY: True}) is True
    assert es.uses_platform_branding("ZB-INV-006", organization_id=None) is True


def _sender(msg):
    return parseaddr(msg["From"])[0]


def test_a_trial_notice_to_a_tenant_is_sent_as_zoiko_billing(db_session):
    org = make_organization(db_session, code="BRT", name="Acme Tenant Ltd")
    assert es.send_trial_expired_email(email=TO, recipient_first_name="Ow", organization_name="Acme Tenant Ltd",
                                       organization_id=org.id, db=db_session)
    assert _sender(MAILS[0]) == "Zoiko Billing"


def test_an_org_lifecycle_notice_is_sent_as_zoiko_billing(db_session):
    org = make_organization(db_session, code="BRL", name="Acme Tenant Ltd")
    assert es.send_org_lifecycle_changed_email(email=TO, recipient_first_name="Ow", organization_name="Acme Tenant Ltd",
                                               target_state="suspended", reason="Unpaid", organization_id=org.id, db=db_session)
    assert _sender(MAILS[0]) == "Zoiko Billing"


def test_a_tenants_past_due_notice_to_its_customer_keeps_the_tenant_name(db_session):
    org = make_organization(db_session, code="BRP", name="Acme Tenant Ltd")
    NotificationTemplateStateService(db_session).set_enabled("ZB-INV-013", True, reason="tenants agreed")
    db_session.commit()
    assert es.send_past_due_notice_email(email=TO, customer_name="Cu", subscription_number="SUB-1", plan_name="Growth",
                                         days_overdue="5", overdue_amount="49.00", currency="USD",
                                         organization_id=org.id, db=db_session)
    assert _sender(MAILS[0]) != "Zoiko Billing"
