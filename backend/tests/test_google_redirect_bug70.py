"""BUG-70: Google sign-in must not send production users to localhost."""

from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from starlette.requests import Request

from app.core.startup_guards import warn_local_urls
from app.modules.auth import google_oauth


def _request(host, proto=None, forwarded_host=None):
    headers = [(b"host", host.encode())]
    if proto:
        headers.append((b"x-forwarded-proto", proto.encode()))
    if forwarded_host:
        headers.append((b"x-forwarded-host", forwarded_host.encode()))
    return Request({"type": "http", "method": "GET", "scheme": "http", "path": "/", "headers": headers,
                    "query_string": b"", "server": (host, 80)})


def test_localhost_default_is_replaced_by_the_public_address(monkeypatch):
    monkeypatch.setattr(google_oauth.settings, "GOOGLE_REDIRECT_URI", "http://localhost:5173/api/auth/google/callback")
    monkeypatch.setattr(google_oauth.settings, "FRONTEND_URL", "http://localhost:5173")
    req = _request("backend:8001", proto="https", forwarded_host="app.zoikobilling.com")
    assert google_oauth._redirect_uri(req) == "https://app.zoikobilling.com/api/auth/google/callback"
    assert google_oauth._frontend_url(req) == "https://app.zoikobilling.com"


def test_a_real_configured_address_is_kept(monkeypatch):
    monkeypatch.setattr(google_oauth.settings, "GOOGLE_REDIRECT_URI", "https://api.example.com/api/auth/google/callback")
    monkeypatch.setattr(google_oauth.settings, "FRONTEND_URL", "https://app.example.com")
    req = _request("other.example.com", proto="https")
    assert google_oauth._redirect_uri(req) == "https://api.example.com/api/auth/google/callback"
    assert google_oauth._frontend_url(req) == "https://app.example.com"


def test_local_development_keeps_localhost(monkeypatch):
    monkeypatch.setattr(google_oauth.settings, "GOOGLE_REDIRECT_URI", "http://localhost:5173/api/auth/google/callback")
    req = _request("localhost:8001")
    assert google_oauth._redirect_uri(req) == "http://localhost:5173/api/auth/google/callback"


def test_login_sends_google_the_public_callback(monkeypatch):
    monkeypatch.setattr(google_oauth.settings, "GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setattr(google_oauth.settings, "GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setattr(google_oauth.settings, "GOOGLE_REDIRECT_URI", "http://localhost:5173/api/auth/google/callback")
    response = google_oauth.google_login.__wrapped__(_request("app.zoikobilling.com", proto="https"))
    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["redirect_uri"] == ["https://app.zoikobilling.com/api/auth/google/callback"]


def test_startup_names_settings_left_on_localhost():
    settings = SimpleNamespace(FRONTEND_URL="https://app.zoikobilling.com",
                               GOOGLE_REDIRECT_URI="http://localhost:5173/api/auth/google/callback")
    assert warn_local_urls(settings, production=True) == ["GOOGLE_REDIRECT_URI"]
    assert warn_local_urls(settings, production=False) == []
