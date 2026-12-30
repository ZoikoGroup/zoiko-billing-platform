"""
app/core/startup_guards.py
--------------------------
Refuse to boot in production with a missing or placeholder secret
(GAP_MAP P0-3, Doc 03 gate G5). Production = ENVIRONMENT/APP_ENV is not a
development value (see tax.secret_store.is_production). Development keeps
working with the settings default. Never logs a secret value.
"""
import logging

logger = logging.getLogger("zoiko_billing")

SECRET_PLACEHOLDERS = frozenset({
    "change-me-billing-platform-secret",
    "change-me-to-a-long-random-string",
    "insecure-dev-secret",
})


def validate_signing_secret(value, production: bool) -> None:
    secret = (value or "").strip() if isinstance(value, str) else ""
    if production and (not secret or secret in SECRET_PLACEHOLDERS):
        logger.critical("BILLING_SECRET_KEY is empty or a default placeholder. Set a unique secret before running "
                        "in production.")
        raise SystemExit("BILLING_SECRET_KEY must be overridden with a unique secret in production.")


def validate_production_secrets(settings, production: bool | None = None) -> None:
    if production is None:
        from app.modules.tax.secret_store import is_production

        production = is_production()
    validate_signing_secret(settings.BILLING_SECRET_KEY, production)
    if production:
        from app.modules.tax.identifier_crypto import IdentifierKeyError, validate_keys_at_startup

        try:
            validate_keys_at_startup()
        except IdentifierKeyError as exc:
            logger.critical("Tax identifier keys are not usable: %s", exc)
            raise SystemExit("TAX_IDENTIFIER_ENCRYPTION_KEY and TAX_IDENTIFIER_HASH_KEY must be set in production.")


def warn_local_urls(settings, production: bool | None = None) -> list:
    """Name production settings still pointing at localhost (BUG-70).

    Only a warning: Google sign-in falls back to the address the request
    came in on, but links in emails (FRONTEND_URL) cannot, and Google's
    console must list the real callback URL."""
    if production is None:
        from app.modules.tax.secret_store import is_production

        production = is_production()
    if not production:
        return []
    from urllib.parse import urlsplit

    names = []
    for name in ("FRONTEND_URL", "PUBLIC_API_URL", "GOOGLE_REDIRECT_URI"):
        value = getattr(settings, name, "") or ""
        if (urlsplit(value).hostname or "").lower() in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}:
            names.append(name)
            logger.warning("%s points at localhost (%s); set it to the public address in the server environment.", name, value)
    return names
