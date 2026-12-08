"""Stripe Checkout must send the buyer back to the app that started checkout
when that app is a local dev frontend, not to FRONTEND_URL (often the deployed
site), and must never take the return host from an arbitrary Origin header."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import settings
from app.core import cors
from app.core.cors import checkout_return_base, request_origin
from app.core.request_middleware import RequestContextMiddleware


@pytest.fixture(autouse=True)
def _config(monkeypatch):
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://app.zoikobilling.com/")
    monkeypatch.setattr(
        cors,
        "ALLOWED_ORIGINS",
        [
            "https://app.zoikobilling.com",
            "https://zoikobilling.com",
            "http://localhost:5173",
            "http://127.0.0.1:5174",
            "http://[::1]:5173",
        ],
    )


@pytest.mark.parametrize(
    "origin",
    ["http://localhost:5173", "http://127.0.0.1:5174", "http://[::1]:5173", "http://localhost:5173/"],
)
def test_allowed_loopback_origin_is_used(origin):
    assert checkout_return_base(origin) == origin.rstrip("/")


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "",
        "http://localhost:9999",          # loopback, but not an allowed origin
        "https://evil.example.com",       # not allowed
        "https://zoikobilling.com",       # allowed for CORS, but not the app
        "https://app.zoikobilling.com",
        "null",
    ],
)
def test_everything_else_falls_back_to_frontend_url(origin):
    assert checkout_return_base(origin) == "https://app.zoikobilling.com"


def test_middleware_exposes_the_request_origin_and_resets_it():
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.get("/base")
    def base():  # sync: runs in the threadpool, like the real endpoints
        return {"base": checkout_return_base()}

    client = TestClient(app)
    assert client.get("/base", headers={"Origin": "http://localhost:5173"}).json() == {"base": "http://localhost:5173"}
    assert client.get("/base", headers={"Origin": "https://evil.example.com"}).json() == {"base": "https://app.zoikobilling.com"}
    assert client.get("/base").json() == {"base": "https://app.zoikobilling.com"}
    assert request_origin.get() is None
