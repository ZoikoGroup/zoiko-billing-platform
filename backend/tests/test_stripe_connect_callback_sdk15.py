"""Regression: stripe-python>=15 returns StripeObject (not dict) from
OAuth.token / Account.retrieve; the callback used .get() and 500'd."""
from unittest.mock import MagicMock, patch

import pytest
import stripe
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import BadRequestException
from app.database import Base
from app.modules.billing.models import IntegrationConnectionStatus as S, StripeConnectedAccount
from app.modules.billing.services import stripe_connect_service as scs
from app.modules.billing.services.stripe_connect_service import StripeConnectService, issue_oauth_state
from app.modules.organizations.models import Organization

URI = "https://a/billing/payments/stripe-connect/callback"


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setattr(scs.settings, "BILLING_SECRET_KEY", "unit-test-signing-secret")
    monkeypatch.setattr(scs.settings, "STRIPE_SECRET_KEY", "sk_test_x")
    e = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    for i in (1, 2):
        s.add(Organization(id=i, organization_name=f"o{i}", organization_code=f"o{i}"))
    s.commit()
    yield s
    s.close()


def _acct(aid="acct_1", active=False):
    return stripe.Account.construct_from({
        "id": aid, "object": "account", "charges_enabled": active, "payouts_enabled": active,
        "details_submitted": active, "country": "US", "default_currency": "usd",
        "capabilities": {"card_payments": "active" if active else "inactive"},
        "requirements": {"currently_due": [] if active else ["x"]},
    }, "k")


def _run(db, org=1, aid="acct_1", active=False, token_exc=None, state=None, uri=URI):
    state = state or issue_oauth_state(db, org, 5, URI)
    ms = MagicMock()
    if token_exc:
        ms.OAuth.token.side_effect = token_exc
    else:
        ms.OAuth.token.return_value = stripe.StripeObject.construct_from(
            {"stripe_user_id": aid, "scope": "read_write"}, "k")
    ms.Account.retrieve.return_value = _acct(aid, active)
    with patch.object(scs, "_stripe_module", return_value=ms):
        return StripeConnectService(db).complete_oauth(org, "code", created_by=5, state=state, redirect_uri=uri)


def test_stripeobject_response_persists_and_is_not_marked_connected(db):
    row = _run(db)
    assert row.connected_account_id == "acct_1" and row.organization_id == 1
    assert row.status == S.ONBOARDING_INCOMPLETE and row.connected_at is None
    assert StripeConnectService(db).get_status_dict(1)["connected"] is False


def test_active_account_is_connected(db):
    row = _run(db, active=True)
    assert row.status == S.ACTIVE and row.connected_at is not None
    assert StripeConnectService(db).get_status_dict(1)["connected"] is True


def test_invalid_state_never_reaches_stripe(db):
    with pytest.raises(BadRequestException):
        _run(db, state="bogus")


def test_wrong_redirect_uri_refused(db):
    with pytest.raises(BadRequestException):
        _run(db, uri="https://evil/cb")


def test_invalid_code_gives_safe_message(db):
    class InvalidGrantError(Exception):
        pass
    with pytest.raises(BadRequestException, match="invalid or was already used"):
        _run(db, token_exc=InvalidGrantError("secret details"))


def test_stripe_failure_is_safe_400(db):
    with pytest.raises(BadRequestException, match="try connecting again"):
        _run(db, token_exc=RuntimeError("boom"))


def test_duplicate_callback_reuses_row(db):
    _run(db)
    _run(db)
    assert db.query(StripeConnectedAccount).filter_by(organization_id=1).count() == 1


def test_reconnect_after_disconnect_updates_account(db):
    _run(db)
    StripeConnectService(db).disconnect(1)
    row = _run(db, aid="acct_2", active=True)
    assert row.connected_account_id == "acct_2" and row.disconnected_at is None
    assert row.status == S.ACTIVE


def test_account_owned_by_other_tenant_refused(db):
    _run(db, org=1)
    with pytest.raises(BadRequestException, match="another organization"):
        _run(db, org=2)


def test_db_failure_is_safe_400(db):
    st = issue_oauth_state(db, 1, 5, URI)
    real_commit = db.commit
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            return real_commit()
        if calls["n"] >= 2:
            raise RuntimeError("db down")
    ms = MagicMock()
    ms.OAuth.token.return_value = stripe.StripeObject.construct_from({"stripe_user_id": "acct_9"}, "k")
    ms.Account.retrieve.return_value = _acct("acct_9")
    with patch.object(scs, "_stripe_module", return_value=ms), patch.object(db, "commit", flaky):
        with pytest.raises(BadRequestException, match="could not save"):
            StripeConnectService(db).complete_oauth(1, "c", created_by=5, state=st, redirect_uri=URI)
