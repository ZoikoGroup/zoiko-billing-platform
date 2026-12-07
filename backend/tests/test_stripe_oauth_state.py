"""P0-5: Stripe Connect OAuth state is a one-time nonce bound to user,
organization, seller entity, environment and redirect URI, with expiry."""
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import BadRequestException
from app.database import Base
from app.modules.billing.models import IntegrationEnvironment, StripeOAuthState
from app.modules.billing.services import stripe_connect_service as scs
from app.modules.billing.services.stripe_connect_service import (
    StripeConnectService,
    consume_oauth_state,
    issue_oauth_state,
)

URI = "https://app.example/billing/payments/stripe-connect/callback"
TEST = IntegrationEnvironment.TEST
LIVE = IntegrationEnvironment.LIVE


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


@pytest.fixture(autouse=True)
def _signing(monkeypatch):
    monkeypatch.setattr(scs.settings, "BILLING_SECRET_KEY", "unit-test-signing-secret")


def issue(db, org=1, user=5, uri=URI, seller=None, env=TEST):
    return issue_oauth_state(db, org, user, uri, seller_entity_id=seller, env=env)


def test_valid_state_is_consumed_once_and_returns_seller(db):
    state = issue(db, seller=None)
    assert consume_oauth_state(db, state, 1, 5, URI, TEST) is None
    with pytest.raises(BadRequestException):  # replay
        consume_oauth_state(db, state, 1, 5, URI, TEST)


def test_only_a_hash_is_stored(db):
    state = issue(db)
    row = db.query(StripeOAuthState).one()
    assert state not in row.state_hash and len(row.state_hash) == 64


@pytest.mark.parametrize("kw", [
    {"org": 2}, {"user": 6}, {"uri": "https://evil.example/cb"}, {"env": LIVE},
])
def test_any_mismatch_is_refused_and_does_not_burn_the_nonce(db, kw):
    state = issue(db)
    args = dict(org=1, user=5, uri=URI, env=TEST)
    args.update(kw)
    with pytest.raises(BadRequestException):
        consume_oauth_state(db, state, args["org"], args["user"], args["uri"], args["env"])
    # The legitimate caller can still use it.
    assert consume_oauth_state(db, state, 1, 5, URI, TEST) is None


def test_expired_state_is_refused(db):
    state = issue(db)
    row = db.query(StripeOAuthState).one()
    row.expires_at = datetime.utcnow() - timedelta(seconds=1)
    db.commit()
    with pytest.raises(BadRequestException):
        consume_oauth_state(db, state, 1, 5, URI, TEST)


def test_missing_garbage_or_missing_redirect_refused(db):
    state = issue(db)
    for st, uri in ((None, URI), ("", URI), ("garbage", URI), (state, None)):
        with pytest.raises(BadRequestException):
            consume_oauth_state(db, st, 1, 5, uri, TEST)


def test_seller_binding_round_trips(db):
    state = issue(db, seller=42)
    assert consume_oauth_state(db, state, 1, 5, URI, TEST) == 42


def test_replayed_state_never_reaches_stripe(db):
    state = issue(db)
    stripe = MagicMock()
    stripe.OAuth.token.return_value = {"stripe_user_id": "acct_1"}
    stripe.Account.retrieve.return_value = {
        "charges_enabled": True, "payouts_enabled": True, "details_submitted": True,
        "requirements": {}, "country": "US", "default_currency": "usd",
    }
    with patch.object(scs, "_stripe_module", return_value=stripe):
        StripeConnectService(db).complete_oauth(1, "code", created_by=5, state=state, redirect_uri=URI)
        assert stripe.OAuth.token.call_count == 1
        with pytest.raises(BadRequestException):
            StripeConnectService(db).complete_oauth(1, "code", created_by=5, state=state, redirect_uri=URI)
    assert stripe.OAuth.token.call_count == 1


def test_cross_tenant_state_never_reaches_stripe(db):
    state = issue(db, org=2, user=9)
    stripe = MagicMock()
    with patch.object(scs, "_stripe_module", return_value=stripe):
        with pytest.raises(BadRequestException):
            StripeConnectService(db).complete_oauth(1, "code", created_by=5, state=state, redirect_uri=URI)
    stripe.OAuth.token.assert_not_called()
