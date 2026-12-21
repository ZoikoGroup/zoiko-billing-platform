"""modules/billing/services/stripe_connect_service.py

Plane 2 — Stripe Connect onboarding and account management.

Each tenant owns exactly one Stripe Standard connected account per environment
(test / live).  Zoiko acts as the Connect Platform: it initiates the OAuth-
style onboarding redirect and syncs account status back via the
/stripe/connect/* endpoints.  The tenant (not Zoiko) is always the merchant
of record for charges made against their connected account.

Security model
--------------
- No per-tenant Stripe *secret* key is ever stored.  Every API call uses
  Zoiko's own STRIPE_SECRET_KEY plus the non-secret connected_account_id as
  the stripe_account header (on_behalf_of / Stripe-Account).
- connected_account_id is treated as a database identifier, not a caller-
  supplied credential: we look it up from our own DB row before trusting it.
- Stripe Connect client ID (STRIPE_CONNECT_CLIENT_ID) is the OAuth identifier
  for Zoiko's platform; it is NOT a secret and is safe to return in API
  responses.
"""
from __future__ import annotations
from app.core.time_utils import utc_now_naive

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, settings
from app.core.security import signing_secret
from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.billing.models import (
    IntegrationConnectionStatus,
    IntegrationEnvironment,
    StripeConnectedAccount,
    StripeOAuthState,
)
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.models import BillingAuditAction

logger = logging.getLogger("zoiko_billing")


def stripe_rejects_redirect_uri(authorize_url: str, timeout: float = 3.0) -> bool:
    """True only when Stripe's OAuth endpoint explicitly answers "Invalid
    redirect URI" for this authorize URL (the redirect is not registered in
    the platform's Connect settings). Opening the authorize page changes
    nothing on Stripe. Any other outcome (network error, timeout, a page
    that renders) is False: this check must never block a working flow."""
    request = urllib.request.Request(authorize_url, headers={"User-Agent": "Mozilla/5.0 (Zoiko Billing)"})
    try:
        with urllib.request.urlopen(request, timeout=timeout):  # noqa: S310 - fixed https Stripe URL
            return False
    except urllib.error.HTTPError as exc:
        if exc.code != 400:
            return False
        try:
            body = exc.read(4096).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return False
        return "invalid redirect uri" in body.lower()
    except Exception:  # noqa: BLE001 - network trouble: let the browser try
        return False

# ── Resilient tenant Stripe credential resolution ────────────────────────────
#
# Settings are cached at process start (app.config.settings = Settings() runs on
# import). A key added to .env after the server booted — or a server launched
# with a stale/incomplete environment — therefore read as "not configured"
# until a manual restart, which surfaced to merchants and their customers as
# "Online card payments are not enabled yet. Please contact the sender to
# complete payment." on the invoice payment page even though the key was
# present in .env. Re-read .env once, lazily, the first time a tenant Stripe
# credential is requested and adopt whatever is found, so the running process
# self-heals without a restart. Mirrors the Plane 1
# platform_stripe_service._platform_secret_key() fix.
_PLANE2_STRIPE_SETTING_NAMES = (
    "STRIPE_SECRET_KEY",
    "STRIPE_PUBLISHABLE_KEY",
    "STRIPE_WEBHOOK_SECRET",
    "STRIPE_WEBHOOK_CONNECT_SECRET",
    "STRIPE_CONNECT_CLIENT_ID",
)


def _adopt_plane2_stripe_settings(target) -> None:
    """Re-read .env and fill in any tenant Stripe credential that `target`
    still has blank. `target` is the module-global settings object (or a
    stand-in supplied by a test). Never raises — a config re-read must not
    break the payment path."""
    try:
        fresh = Settings()
    except Exception:  # noqa: BLE001 - never let a config re-read break checkout
        logger.warning("[stripe] Could not re-read .env for Stripe credentials")
        return
    adopted = []
    for name in _PLANE2_STRIPE_SETTING_NAMES:
        if not getattr(target, name, "") and getattr(fresh, name, ""):
            setattr(target, name, getattr(fresh, name))
            adopted.append(name)
    if adopted:
        logger.info("[stripe] Adopted %s from .env after startup", ", ".join(adopted))


def resolve_stripe_setting(name: str, target=None) -> str:
    """Return a tenant Stripe credential, self-healing from .env on first use.

    `target` defaults to this module's cached settings object; callers pass
    their own module-level `settings` so per-module test patches keep working.
    """
    current = settings if target is None else target
    value = getattr(current, name, "") or ""
    if value:
        return value
    _adopt_plane2_stripe_settings(current)
    return getattr(current, name, "") or ""


def resolve_stripe_secret_key(target=None) -> str:
    """The tenant Stripe secret key (STRIPE_SECRET_KEY), self-healed from .env."""
    return resolve_stripe_setting("STRIPE_SECRET_KEY", target)


def _stripe_module():
    """Lazy Stripe import — same pattern as StripeService so the app can boot
    without the package installed."""
    try:
        import stripe  # noqa: PLC0415
    except ImportError:
        raise BadRequestException(
            "The 'stripe' package is not installed. Add stripe to requirements.txt and reinstall."
        )
    key = resolve_stripe_secret_key()
    if not key:
        logger.warning("Stripe is not configured: STRIPE_SECRET_KEY is unset")
        raise BadRequestException(
            "Online card payments are not available yet. Please contact support."
        )
    stripe.api_key = key
    configure_stripe_runtime(stripe)
    return stripe


# API-1: the Stripe API version this codebase is written and tested
# against — stripe-python 15.6.1's own bundled default (see the installed
# package's stripe/_api_version.py: `_ApiVersion.CURRENT`). Pinned
# EXPLICITLY here (rather than left to "whatever the installed SDK
# defaults to") so an unrelated `pip install --upgrade stripe` can never
# silently change which API version our requests negotiate against.
# Bumping the stripe package version (requirements.txt) and bumping this
# constant must always be ONE deliberate, tested, joint change — never two
# independent drifts.
_PINNED_STRIPE_API_VERSION = "2026-08-26.dahlia"


def configure_stripe_runtime(stripe) -> None:
    """Process-wide Stripe transport hardening (applied once per process).

    - max_network_retries: the stripe-python SDK automatically retries
      transient connection errors / timeouts AND reuses ONE auto-generated
      idempotency key per logical POST across those transport retries, so a
      network blip can never double-charge.  We pin it from settings instead
      of relying on the SDK default so the policy is explicit and auditable.
    - timeout: bound each HTTP attempt (SDK default is 80s, far too long for
      an interactive request path).  Applied via RequestsClient; if the
      private http-client module ever moves, we degrade gracefully to the SDK
      default rather than breaking imports.
    - api_version: explicitly pinned (API-1) so every Stripe call — across
      both stripe_service.py and stripe_connect_service.py, which both route
      through this single function — negotiates against the exact API
      version this codebase was built and tested against, independent of
      whatever the installed SDK happens to default to.
    """
    retries = int(getattr(settings, "STRIPE_MAX_NETWORK_RETRIES", 2) or 0)
    if getattr(stripe, "max_network_retries", None) != retries:
        stripe.max_network_retries = retries
    timeout = float(getattr(settings, "STRIPE_TIMEOUT_SECONDS", 25) or 25)
    if getattr(stripe, "default_http_client", None) is None:
        try:
            from stripe import _http_client as _stripe_http_client  # noqa: PLC0415

            stripe.default_http_client = _stripe_http_client.RequestsClient(
                timeout=timeout,
            )
        except Exception:  # pragma: no cover - defensive; keep SDK defaults
            logger.warning("[stripe] Could not set custom HTTP client timeout; using SDK default")
    stripe.api_version = _PINNED_STRIPE_API_VERSION


def _resolve_environment() -> IntegrationEnvironment:
    """Derive test/live from the secret key prefix — sk_test_ means test.
    An UNCONFIGURED platform (empty key) resolves to TEST: no outbound call
    can happen anyway, and this keeps dev/test data out of the LIVE bucket.
    Uses the self-healing resolver so a key added to .env after boot is
    honoured (otherwise a live key would be misread as test)."""
    key = resolve_stripe_secret_key()
    return (
        IntegrationEnvironment.LIVE
        if key.startswith("sk_live_")
        else IntegrationEnvironment.TEST
    )


# ── Centralized connected-account resolution (GAP-1 remediation) ─────────────
#
# Single source of truth for "which Stripe account does THIS tenant's money
# movement go through".  Every financial Stripe call in StripeService resolves
# through resolve_connected_account()/resolve_connected_account_id() — account
# lookup logic must never be duplicated (or weakened) at call sites.
#
# Resolution chain (trusted backend data only):
#   authenticated organization_id → stripe_connected_accounts row (org + env)
#                                 → ACTIVE status + charges_enabled
#                                 → connected_account_id → Stripe-Account header
#
# Fail-safe: any missing/inactive/mis-scoped connection raises BEFORE any
# outbound Stripe request — no customer, session, intent, or refund is ever
# created against the platform account by accident.


def get_connected_account_row(
    db: Session,
    organization_id: int,
    env: Optional[IntegrationEnvironment] = None,
) -> Optional[StripeConnectedAccount]:
    """Return the tenant's connected-account row for the CURRENT environment
    (derived from the configured secret key), without status filtering."""
    if env is None:
        env = _resolve_environment()
    return (
        db.query(StripeConnectedAccount)
        .filter(
            StripeConnectedAccount.organization_id == organization_id,
            StripeConnectedAccount.environment == env,
        )
        .first()
    )


def resolve_connected_account(db: Session, organization_id: int) -> StripeConnectedAccount:
    """Resolve the tenant's ACTIVE connected Stripe account — fail-safe.

    Raises BadRequestException (never returns None, never falls back to the
    platform account) when:
      - no connection row exists for this org in the current environment;
      - the connection is not ACTIVE (pending onboarding, restricted, ...);
      - the connection exists but Stripe-side charges are disabled.
    """
    row = get_connected_account_row(db, organization_id)
    if row is None:
        raise BadRequestException(
            "Stripe is not connected for this organization. Complete Stripe Connect "
            "onboarding before processing payments."
        )
    if row.status != IntegrationConnectionStatus.ACTIVE:
        # BUG-8: plain words for the person reading it, not "(status=...)".
        reason = {
            "onboarding_incomplete": "Stripe setup isn't finished yet",
            "action_required": "Stripe needs more information from you",
            "restricted": "Stripe has restricted this account",
            "disabled": "this Stripe account is disabled",
        }.get(row.status.value, "the Stripe connection is not ready")
        raise BadRequestException(
            f"Stripe connection is not active for this organization: {reason}. "
            "Online payments start working once it is active."
        )
    if not row.charges_enabled:
        raise BadRequestException(
            "Stripe connection is active but charges are disabled for this "
            "account. Payments are blocked."
        )
    return row


# Safe, non-secret reason codes for "online payment is not available". They
# are returned to the public invoice page and the admin UI, and logged, so
# nobody has to guess which of the two conditions failed.
PAYMENT_UNAVAILABLE_PLATFORM_KEY_MISSING = "platform_key_missing"
PAYMENT_UNAVAILABLE_NOT_CONNECTED = "not_connected"
PAYMENT_UNAVAILABLE_ONBOARDING_INCOMPLETE = "onboarding_incomplete"
PAYMENT_UNAVAILABLE_CHARGES_DISABLED = "charges_disabled"

_ONBOARDING_STATUSES = (
    IntegrationConnectionStatus.PENDING_ONBOARDING,
    IntegrationConnectionStatus.ONBOARDING_INCOMPLETE,
    IntegrationConnectionStatus.ACTION_REQUIRED,
)


def online_payment_readiness(db: Session, organization_id: int, log: bool = True) -> Dict[str, Any]:
    """Whether customers of this org can pay online, and if not, why.

    Returns {"available": bool, "reason": None | one of the
    PAYMENT_UNAVAILABLE_* codes}. Checks the same two conditions every
    payment path enforces: the platform STRIPE_SECRET_KEY is set
    (StripeService.is_configured) and resolve_connected_account would
    succeed. Never includes or logs a secret.
    """
    from app.modules.billing.services.stripe_service import StripeService

    reason: Optional[str] = None
    if not StripeService.is_configured():
        reason = PAYMENT_UNAVAILABLE_PLATFORM_KEY_MISSING
    else:
        row = get_connected_account_row(db, organization_id)
        if row is None or row.status == IntegrationConnectionStatus.DISCONNECTED:
            reason = PAYMENT_UNAVAILABLE_NOT_CONNECTED
        elif row.status in _ONBOARDING_STATUSES:
            reason = PAYMENT_UNAVAILABLE_ONBOARDING_INCOMPLETE
        elif row.status != IntegrationConnectionStatus.ACTIVE or not row.charges_enabled:
            reason = PAYMENT_UNAVAILABLE_CHARGES_DISABLED

    if reason and log:
        logger.info(
            "online_payment_unavailable",
            extra={"event": "online_payment_unavailable", "organization_id": organization_id, "reason": reason},
        )
    return {"available": reason is None, "reason": reason}


def resolve_connected_account_id(db: Session, organization_id: int) -> str:
    """Convenience wrapper returning just the connected_account_id to pass as
    stripe_account=... on every financial Stripe API call."""
    return resolve_connected_account(db, organization_id).connected_account_id


# Marker on a connection the tenant revoked from the Stripe dashboard.
DEAUTHORIZED_REASON = "application_deauthorized"


# ── OAuth state (CON-2 CSRF remediation, P0-5 one-time nonce) ────────────────
#
# The OAuth `state` is a random nonce issued server-side. Only its HMAC is
# stored (stripe_oauth_states), bound to the user, organization, optional
# seller entity, environment and the exact redirect URI, with a short expiry.
# The callback consumes it atomically: a replay, an expired nonce, or any
# mismatch of the bound facts is refused, and nothing is exchanged with Stripe.

_OAUTH_STATE_TTL_SECONDS = int(getattr(settings, "STRIPE_OAUTH_STATE_TTL_SECONDS", 600))


def _oauth_state_secret() -> bytes:
    return signing_secret().encode()


def _state_hash(nonce: str) -> str:
    return hmac.new(_oauth_state_secret(), nonce.encode(), hashlib.sha256).hexdigest()


def issue_oauth_state(
    db: Session,
    organization_id: int,
    user_id: int,
    redirect_uri: str,
    seller_entity_id: Optional[int] = None,
    env: Optional[IntegrationEnvironment] = None,
) -> str:
    nonce = secrets.token_urlsafe(32)
    db.add(StripeOAuthState(
        state_hash=_state_hash(nonce),
        organization_id=int(organization_id),
        user_id=int(user_id),
        seller_entity_id=seller_entity_id,
        environment=env or _resolve_environment(),
        redirect_uri=redirect_uri,
        expires_at=utc_now_naive() + timedelta(seconds=_OAUTH_STATE_TTL_SECONDS),
    ))
    db.commit()
    return nonce


def consume_oauth_state(
    db: Session,
    state: Optional[str],
    organization_id: int,
    user_id: int,
    redirect_uri: Optional[str],
    env: Optional[IntegrationEnvironment] = None,
) -> Optional[int]:
    """Consume the nonce exactly once. Returns the bound seller_entity_id on
    success (may be None) and raises BadRequestException on every failure."""
    fail = BadRequestException(
        "Invalid, expired, or already-used OAuth state parameter. Restart the "
        "Connect onboarding flow."
    )
    if not state or not redirect_uri:
        raise fail
    row = db.query(StripeOAuthState).filter(StripeOAuthState.state_hash == _state_hash(state)).first()
    if row is None:
        raise fail
    now = utc_now_naive()
    expires = row.expires_at.replace(tzinfo=None) if row.expires_at.tzinfo else row.expires_at
    if (
        row.organization_id != int(organization_id)
        or row.user_id != int(user_id)
        or row.environment != (env or _resolve_environment())
        or not hmac.compare_digest(row.redirect_uri, redirect_uri)
        or expires < now
    ):
        raise fail
    # Atomic single-use: only one concurrent caller flips consumed_at.
    claimed = (
        db.query(StripeOAuthState)
        .filter(StripeOAuthState.id == row.id, StripeOAuthState.consumed_at.is_(None))
        .update({"consumed_at": now}, synchronize_session=False)
    )
    db.commit()
    if claimed != 1:
        raise fail
    return row.seller_entity_id


def _as_dict(obj: Any) -> Dict[str, Any]:
    """Plain dict from a Stripe SDK response (StripeObject in stripe>=15, dict
    in older SDKs / test doubles)."""
    if isinstance(obj, dict):
        return obj
    to_dict = getattr(obj, "to_dict", None)
    if callable(to_dict):
        result = to_dict()
        if isinstance(result, dict):
            return result
    raise TypeError(f"Unexpected Stripe response type: {type(obj).__name__}")


def _derive_status(acct: Dict[str, Any]) -> IntegrationConnectionStatus:
    """Map raw Stripe Account fields to our IntegrationConnectionStatus."""
    if not acct.get("details_submitted"):
        return IntegrationConnectionStatus.ONBOARDING_INCOMPLETE
    reqs = acct.get("requirements") or {}
    currently_due = reqs.get("currently_due") or []
    if currently_due:
        return IntegrationConnectionStatus.ACTION_REQUIRED
    if acct.get("charges_enabled") and acct.get("payouts_enabled"):
        return IntegrationConnectionStatus.ACTIVE
    if not acct.get("charges_enabled"):
        return IntegrationConnectionStatus.RESTRICTED
    return IntegrationConnectionStatus.RESTRICTED


class StripeConnectService:
    """Service for managing tenant Stripe Connect Standard accounts."""

    def __init__(self, db: Session):
        self.db = db
        self.audit = BillingAuditService(db)

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _get_account(
        self, organization_id: int, env: Optional[IntegrationEnvironment] = None,
    ) -> Optional[StripeConnectedAccount]:
        q = self.db.query(StripeConnectedAccount).filter(
            StripeConnectedAccount.organization_id == organization_id,
        )
        if env:
            q = q.filter(StripeConnectedAccount.environment == env)
        return q.first()

    def _require_account(self, organization_id: int) -> StripeConnectedAccount:
        row = self._get_account(organization_id)
        if row is None:
            raise NotFoundException("StripeConnectedAccount", organization_id)
        return row

    # ── OAuth onboarding URL (Standard account) ───────────────────────────

    def get_onboarding_url(
        self,
        organization_id: int,
        redirect_uri: str,
        user_id: int = 0,
        seller_entity_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Return the Stripe Connect OAuth URL the tenant's browser should be
        directed to.  We do NOT create the Account object here — Stripe creates
        it when the tenant completes the form; we receive the authorization_code
        in the callback endpoint below.

        The `state` parameter is ALWAYS issued server-side (HMAC-signed,
        organization-bound, short-TTL — see issue_oauth_state).  Client-supplied
        state values are ignored: they were the CON-2 CSRF vector.

        STRIPE_CONNECT_CLIENT_ID must be set to Zoiko's Connect Platform client_id.
        """
        if seller_entity_id is not None:
            from app.modules.tax.models import SellerLegalEntity  # noqa: PLC0415

            owned = (
                self.db.query(SellerLegalEntity.id)
                .filter(SellerLegalEntity.id == seller_entity_id,
                        SellerLegalEntity.organization_id == organization_id)
                .first()
            )
            if owned is None:
                raise NotFoundException("SellerLegalEntity", seller_entity_id)
        client_id = resolve_stripe_setting("STRIPE_CONNECT_CLIENT_ID")
        if not client_id:
            # The missing setting name is for operators (logs), not for end users.
            logger.warning("Stripe Connect is not configured: STRIPE_CONNECT_CLIENT_ID is unset")
            raise BadRequestException(
                "Stripe Connect is not available yet. Please contact Zoiko support to enable it."
            )
        params: Dict[str, str] = {
            "client_id": client_id,
            "response_type": "code",
            "scope": "read_write",
            "redirect_uri": redirect_uri,
            "stripe_user[business_type]": "company",
            "state": issue_oauth_state(
                self.db, organization_id, user_id, redirect_uri, seller_entity_id
            ),
        }
        base = "https://connect.stripe.com/oauth/authorize"
        url = base + "?" + urllib.parse.urlencode(params)
        if stripe_rejects_redirect_uri(url):
            # Stripe would stop the admin on a raw JSON error page. Say what
            # is wrong here instead; registering the URI is an operator task.
            logger.warning(
                "Stripe Connect rejects redirect_uri %s for org %s: add it under Stripe Dashboard > "
                "Settings > Connect > Onboarding options > OAuth > Redirects (same mode as client_id %s)",
                redirect_uri, organization_id, client_id,
            )
            origin = urllib.parse.urlsplit(redirect_uri)
            raise BadRequestException(
                f"Stripe isn't set up to return to this site ({origin.scheme}://{origin.netloc}) yet. "
                "Please contact Zoiko support to enable Stripe Connect for it."
            )
        return {"url": url, "client_id": client_id, "state": params["state"]}

    # ── OAuth callback (exchange code for account_id) ────────────────────

    def complete_oauth(
        self,
        organization_id: int,
        authorization_code: str,
        created_by: Optional[int] = None,
        state: Optional[str] = None,
        redirect_uri: Optional[str] = None,
    ) -> StripeConnectedAccount:
        """Exchange an OAuth authorization_code for a Stripe connected_account_id
        and persist the StripeConnectedAccount row.

        The `state` token issued by get_onboarding_url is MANDATORY and must
        verify (HMAC signature + organization binding + TTL) before any code
        exchange happens — this closes CON-2 (OAuth CSRF / account linking to
        the wrong tenant).

        Idempotent: if the organization already has a row for this environment,
        we sync the latest status from Stripe rather than creating a duplicate.
        """
        seller_entity_id = consume_oauth_state(self.db, state, organization_id, created_by or 0, redirect_uri)
        stripe = _stripe_module()
        env = _resolve_environment()

        # Exchange code → Stripe account id
        try:
            response = stripe.OAuth.token(  # type: ignore[attr-defined]
                grant_type="authorization_code",
                code=authorization_code,
            )
        except Exception as e:
            # Provider error text (request ids, codes) is for logs, not users.
            logger.warning("Stripe Connect OAuth token exchange failed for org %s: %s", organization_id, type(e).__name__)
            if "InvalidGrant" in type(e).__name__:
                raise BadRequestException(
                    "The Stripe authorization code is invalid or was already used. Please start connecting again."
                )
            raise BadRequestException(
                "Stripe could not complete the connection. Please try connecting again."
            )

        # stripe-python >= 15: responses are StripeObject, NOT dict subclasses,
        # so .get() raises AttributeError. Normalize before reading.
        token_data = _as_dict(response)
        account_id = token_data.get("stripe_user_id")
        if not account_id:
            logger.warning("Stripe OAuth response for org %s had no stripe_user_id", organization_id)
            raise BadRequestException(
                "Stripe did not return a connected account. Please try connecting again."
            )

        # Retrieve full account details for capability/status sync
        try:
            acct = _as_dict(stripe.Account.retrieve(account_id))
        except Exception as e:
            logger.warning("Could not retrieve Stripe account %s for org %s: %s", account_id, organization_id, e)
            raise BadRequestException(
                "Stripe account details could not be loaded. Please try again shortly."
            )

        status = _derive_status(acct)
        now = utc_now_naive()

        existing = self._get_account(organization_id, env)
        if existing:
            # Already has a row (duplicate callback, reconnect after disconnect, or
            # a different account) — point it at the account Stripe just returned
            # and sync the latest state. Never ACTIVE unless Stripe says so.
            existing.connected_account_id = account_id
            existing.disconnected_at = None
            self._sync_account_fields(existing, acct, status, now)
            try:
                self.db.commit()
                self.db.refresh(existing)
            except IntegrityError:
                self.db.rollback()
                logger.warning("Stripe account %s already linked to another organization (org %s)", account_id, organization_id)
                raise BadRequestException(
                    "This Stripe account is already connected to another organization."
                )
            except Exception:
                self.db.rollback()
                logger.exception("Could not save Stripe connection for org %s", organization_id)
                raise BadRequestException(
                    "Stripe authorized the connection but we could not save it. Please try again."
                )
            self.audit.log(
                organization_id, created_by, BillingAuditAction.UPDATE,
                "StripeConnectedAccount", existing.id,
                new_values={"status": status.value, "connected_account_id": account_id,
                            "seller_entity_id": seller_entity_id},
            )
            return existing

        row = StripeConnectedAccount(
            organization_id=organization_id,
            environment=env,
            connected_account_id=account_id,
            account_type="standard",
            country=acct.get("country"),
            default_currency=(acct.get("default_currency") or "").upper() or None,
            charges_enabled=bool(acct.get("charges_enabled")),
            payouts_enabled=bool(acct.get("payouts_enabled")),
            details_submitted=bool(acct.get("details_submitted")),
            capabilities=acct.get("capabilities"),
            requirements_currently_due=((acct.get("requirements") or {}).get("currently_due")),
            disabled_reason=(acct.get("requirements") or {}).get("disabled_reason"),
            status=status,
            connected_at=now if status == IntegrationConnectionStatus.ACTIVE else None,
            created_by=created_by,
        )
        self.db.add(row)
        try:
            self.db.commit()
            self.db.refresh(row)
        except IntegrityError:
            self.db.rollback()
            # Race: another request for this org created the row; return it.
            # If none exists for this org, the account belongs to another tenant.
            row = self._get_account(organization_id, env)
            if row is None:
                logger.warning("Stripe account %s already linked to another organization (org %s)", account_id, organization_id)
                raise BadRequestException(
                    "This Stripe account is already connected to another organization."
                )
        except Exception:
            self.db.rollback()
            logger.exception("Could not save Stripe connection for org %s", organization_id)
            raise BadRequestException(
                "Stripe authorized the connection but we could not save it. Please try again."
            )
        self.audit.log(
            organization_id, created_by, BillingAuditAction.CREATE,
            "StripeConnectedAccount", row.id,
            new_values={"connected_account_id": account_id, "status": status.value},
        )
        return row

    # ── Status sync ────────────────────────────────────────────────────────

    def sync_status(
        self, organization_id: int, updated_by: Optional[int] = None,
    ) -> StripeConnectedAccount:
        """Re-fetch the Stripe Account object and update our local status row.
        Called by a periodic job or by the tenant from the Settings UI.
        """
        row = self._require_account(organization_id)
        stripe = _stripe_module()
        try:
            acct = _as_dict(stripe.Account.retrieve(row.connected_account_id))
        except Exception as e:
            logger.warning("Could not retrieve Stripe account %s for org %s: %s", row.connected_account_id, organization_id, e)
            raise BadRequestException(
                "Stripe account details could not be loaded. Please try again shortly."
            )
        status = _derive_status(acct)
        self._sync_account_fields(row, acct, status, utc_now_naive())
        try:
            self.db.commit()
            self.db.refresh(row)
        except Exception:
            self.db.rollback()
            raise
        return row

    def _sync_account_fields(
        self,
        row: StripeConnectedAccount,
        acct: Dict[str, Any],
        status: IntegrationConnectionStatus,
        now: datetime,
    ) -> None:
        row.charges_enabled = bool(acct.get("charges_enabled"))
        row.payouts_enabled = bool(acct.get("payouts_enabled"))
        row.details_submitted = bool(acct.get("details_submitted"))
        row.capabilities = acct.get("capabilities")
        row.requirements_currently_due = ((acct.get("requirements") or {}).get("currently_due"))
        row.disabled_reason = ((acct.get("requirements") or {}).get("disabled_reason"))
        row.country = acct.get("country") or row.country
        row.default_currency = (acct.get("default_currency") or "").upper() or row.default_currency
        row.status = status
        row.last_synced_at = now
        if status == IntegrationConnectionStatus.ACTIVE and not row.connected_at:
            row.connected_at = now

    # ── Disconnect ────────────────────────────────────────────────────────

    def disconnect(
        self, organization_id: int, updated_by: Optional[int] = None,
    ) -> StripeConnectedAccount:
        """Mark the account as DISCONNECTED.  We do NOT call Stripe's deauth
        endpoint here — that must be triggered separately by the tenant from
        the Stripe dashboard or a future dedicated API call, because it has
        irreversible platform-side effects.  We simply stop using the account.
        """
        row = self._require_account(organization_id)
        row.status = IntegrationConnectionStatus.DISCONNECTED
        row.disconnected_at = utc_now_naive()
        try:
            self.db.commit()
            self.db.refresh(row)
        except Exception:
            self.db.rollback()
            raise
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.UPDATE,
            "StripeConnectedAccount", row.id,
            new_values={"status": IntegrationConnectionStatus.DISCONNECTED.value},
        )
        return row

    # ── Read ─────────────────────────────────────────────────────────────

    def get_status(self, organization_id: int) -> Optional[StripeConnectedAccount]:
        return self._get_account(organization_id)

    def get_status_dict(self, organization_id: int) -> Dict[str, Any]:
        """Return a safe, frontend-consumable status summary (no secrets).

        Scoped to the CURRENT Stripe environment (test/live from the secret
        key), exactly like resolve_connected_account -- the check every
        payment path uses. Unscoped, this could report an account connected
        in the other environment as "connected" while checkout correctly
        refused with "Stripe is not connected for this organization".
        "connected" also requires charges_enabled, for the same reason."""
        env = _resolve_environment()
        # Lets the UI disable "Connect Stripe" instead of failing on click.
        connect_configured = bool(resolve_stripe_setting("STRIPE_CONNECT_CLIENT_ID"))
        row = self._get_account(organization_id, env)
        readiness = online_payment_readiness(self.db, organization_id, log=False)
        if row is None:
            return {
                "connected": False,
                "status": IntegrationConnectionStatus.PENDING_ONBOARDING.value,
                "environment": env.value,
                "connect_configured": connect_configured,
                "online_payment_available": readiness["available"],
                "online_payment_reason": readiness["reason"],
            }
        return {
            "online_payment_available": readiness["available"],
            "online_payment_reason": readiness["reason"],
            "connected": row.status == IntegrationConnectionStatus.ACTIVE and bool(row.charges_enabled),
            "status": row.status.value,
            "environment": row.environment.value,
            "connect_configured": connect_configured,
            "connected_account_id": row.connected_account_id,
            "country": row.country,
            "default_currency": row.default_currency,
            "charges_enabled": row.charges_enabled,
            "payouts_enabled": row.payouts_enabled,
            "details_submitted": row.details_submitted,
            "capabilities": row.capabilities,
            "requirements_currently_due": row.requirements_currently_due,
            "disabled_reason": row.disabled_reason,
            "connected_at": row.connected_at.isoformat() if row.connected_at else None,
            "last_synced_at": row.last_synced_at.isoformat() if row.last_synced_at else None,
        }
