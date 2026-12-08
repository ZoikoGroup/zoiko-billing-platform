"""Stripe Connect onboarding: a redirect URI Stripe has not registered is
reported in the app, instead of sending the admin to Stripe's raw
"Invalid redirect URI" JSON page."""
import io
import urllib.error
from unittest.mock import patch

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.services import stripe_connect_service as scs

URL = "https://connect.stripe.com/oauth/authorize?client_id=ca_x&redirect_uri=http%3A%2F%2Flocalhost%3A5173%2Fcb"


def _http_error(code, body):
    return urllib.error.HTTPError(URL, code, "err", {}, io.BytesIO(body.encode()))


def test_invalid_redirect_answer_is_detected():
    body = '{"error":{"message":"Invalid request: Invalid redirect URI \'http://localhost:5173/cb\'."}}'
    with patch.object(scs.urllib.request, "urlopen", side_effect=_http_error(400, body)):
        assert scs.stripe_rejects_redirect_uri(URL) is True


@pytest.mark.parametrize("side_effect", [
    _http_error(400, '{"error":{"message":"Invalid client_id"}}'),
    _http_error(500, "oops"),
    TimeoutError("slow"),
    OSError("no network"),
])
def test_anything_else_never_blocks_the_flow(side_effect):
    with patch.object(scs.urllib.request, "urlopen", side_effect=side_effect):
        assert scs.stripe_rejects_redirect_uri(URL) is False


def test_onboarding_url_refuses_an_unregistered_redirect(db_session):
    with patch.object(scs, "resolve_stripe_setting", return_value="ca_test_123"), \
            patch.object(scs, "issue_oauth_state", return_value="state"), \
            patch.object(scs, "stripe_rejects_redirect_uri", return_value=True):
        with pytest.raises(BadRequestException) as exc:
            scs.StripeConnectService(db_session).get_onboarding_url(1, "http://localhost:5173/billing/payments/stripe-connect/callback")
    assert "http://localhost:5173" in exc.value.message
    assert "ca_test_123" not in exc.value.message


def test_onboarding_url_returned_when_redirect_is_registered(db_session):
    with patch.object(scs, "resolve_stripe_setting", return_value="ca_test_123"), \
            patch.object(scs, "issue_oauth_state", return_value="state"), \
            patch.object(scs, "stripe_rejects_redirect_uri", return_value=False):
        out = scs.StripeConnectService(db_session).get_onboarding_url(1, "https://app.example.test/cb")
    assert out["url"].startswith("https://connect.stripe.com/oauth/authorize?")
