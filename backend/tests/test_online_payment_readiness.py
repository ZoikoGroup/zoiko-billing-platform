"""Public invoice "Pay online — unavailable": the reason must be diagnosable.

online_payment_readiness() reports which of the two conditions failed
(platform STRIPE_SECRET_KEY, or the org's Connect account) as a safe reason
code, and the public invoice payload carries that code so the page can say
something accurate.
"""

import pytest

from app.modules.billing.models import (
    IntegrationConnectionStatus,
    IntegrationEnvironment,
    StripeConnectedAccount,
)
from app.modules.billing.services import stripe_connect_service as scs
from app.modules.billing.services.stripe_service import StripeService
from tests.conftest import make_organization


@pytest.fixture()
def platform_key(monkeypatch):
    monkeypatch.setattr(StripeService, "is_configured", staticmethod(lambda: True))
    monkeypatch.setattr(scs, "_resolve_environment", lambda: IntegrationEnvironment.TEST)


def _account(db, org_id, status, charges_enabled):
    db.add(StripeConnectedAccount(
        organization_id=org_id, environment=IntegrationEnvironment.TEST,
        connected_account_id="acct_test_123", status=status, charges_enabled=charges_enabled,
    ))
    db.flush()


def test_platform_key_missing(db_session, monkeypatch):
    monkeypatch.setattr(StripeService, "is_configured", staticmethod(lambda: False))
    org = make_organization(db_session, code="RDY0")
    assert scs.online_payment_readiness(db_session, org.id) == {"available": False, "reason": "platform_key_missing"}


def test_not_connected(db_session, platform_key):
    org = make_organization(db_session, code="RDY1")
    assert scs.online_payment_readiness(db_session, org.id)["reason"] == "not_connected"


@pytest.mark.parametrize("status", [
    IntegrationConnectionStatus.PENDING_ONBOARDING,
    IntegrationConnectionStatus.ONBOARDING_INCOMPLETE,
    IntegrationConnectionStatus.ACTION_REQUIRED,
])
def test_onboarding_incomplete(db_session, platform_key, status):
    org = make_organization(db_session, code=f"RDY-{status.value[:6]}")
    _account(db_session, org.id, status, charges_enabled=False)
    assert scs.online_payment_readiness(db_session, org.id)["reason"] == "onboarding_incomplete"


def test_charges_disabled(db_session, platform_key):
    org = make_organization(db_session, code="RDY3")
    _account(db_session, org.id, IntegrationConnectionStatus.ACTIVE, charges_enabled=False)
    assert scs.online_payment_readiness(db_session, org.id)["reason"] == "charges_disabled"


def test_available(db_session, platform_key):
    org = make_organization(db_session, code="RDY4")
    _account(db_session, org.id, IntegrationConnectionStatus.ACTIVE, charges_enabled=True)
    assert scs.online_payment_readiness(db_session, org.id) == {"available": True, "reason": None}
    # Matches the gate every payment path enforces.
    assert scs.resolve_connected_account(db_session, org.id).connected_account_id == "acct_test_123"


def test_reason_is_logged_without_secrets(db_session, monkeypatch, caplog):
    monkeypatch.setattr(StripeService, "is_configured", staticmethod(lambda: False))
    org = make_organization(db_session, code="RDY5")
    with caplog.at_level("INFO", logger="zoiko_billing"):
        scs.online_payment_readiness(db_session, org.id)
    records = [r for r in caplog.records if r.getMessage() == "online_payment_unavailable"]
    assert records and records[0].reason == "platform_key_missing"
    assert records[0].organization_id == org.id
    assert "sk_" not in caplog.text
