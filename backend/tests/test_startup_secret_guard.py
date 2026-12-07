"""tests/test_startup_secret_guard.py
------------------------------------
P0-3: production refuses to boot without a real BILLING_SECRET_KEY; no signing
path falls back to a hardcoded secret.
"""
import asyncio
import re
from pathlib import Path

import pytest
from unittest.mock import MagicMock

from app.config import settings
from app.core import startup_guards
from app.core.security import signing_secret


def _boot(monkeypatch):
    from app import main

    async def enter():
        await main.lifespan(main.app).__aenter__()

    return enter


@pytest.mark.parametrize("value", ["", "   ", "change-me-billing-platform-secret", "insecure-dev-secret"])
def test_production_refuses_empty_or_placeholder_secret(monkeypatch, value):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BILLING_SECRET_KEY", value)
    with pytest.raises(SystemExit, match="BILLING_SECRET_KEY"):
        startup_guards.validate_production_secrets(settings)


def test_lifespan_fails_in_production_with_empty_secret(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "BILLING_SECRET_KEY", "")
    with pytest.raises(SystemExit, match="BILLING_SECRET_KEY"):
        asyncio.run(_boot(monkeypatch)())


def test_production_with_a_real_secret_and_keys_passes(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BILLING_SECRET_KEY", "a-unique-production-secret-value")
    startup_guards.validate_production_secrets(settings)            # identifier keys set by conftest


def test_production_refuses_missing_identifier_keys(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BILLING_SECRET_KEY", "a-unique-production-secret-value")
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_HASH_KEY", "")
    with pytest.raises(SystemExit, match="TAX_IDENTIFIER"):
        startup_guards.validate_production_secrets(settings)


def test_development_still_boots_with_the_settings_default(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "BILLING_SECRET_KEY", "change-me-billing-platform-secret")
    startup_guards.validate_production_secrets(settings)
    assert signing_secret() == "change-me-billing-platform-secret"


def test_signing_never_uses_a_hardcoded_secret(monkeypatch):
    from app.modules.billing.services.stripe_connect_service import issue_oauth_state

    monkeypatch.setattr(settings, "BILLING_SECRET_KEY", "")
    with pytest.raises(RuntimeError):
        signing_secret()
    with pytest.raises(RuntimeError):
        issue_oauth_state(MagicMock(), 1, 1, 'https://x/cb')


def test_no_hardcoded_signing_fallback_left_in_the_backend():
    root = Path(__file__).resolve().parent.parent / "app"
    bad = re.compile(r"BILLING_SECRET_KEY[^\n]*\bor\b\s*[\"']|[\"']insecure-dev-secret[\"']")
    hits = [str(p) for p in root.rglob("*.py")
            if p.name != "startup_guards.py" and bad.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert hits == []
