"""
main.py
-------
Entry point of the standalone Zoiko Billing Platform backend.

Serves ONLY this platform's own API under /api and its own auth surface.
Nothing from the old ZoikoOne codebase is imported at runtime.

Router mounting:
  - /api/auth            → auth + user management
  - /api/organizations   → org profile (own org) + super-admin org CRUD
  - /api/billing/...     → the extracted Billing module (its own prefix /billing)
  - /api/webhooks/stripe → Stripe webhook (deliberately outside the
                            subscription-gated billing_router, since Stripe
                            calls it unauthenticated)
  - /api/super-admin      → platform admin
"""

import logging
import re
import time
import uuid
import warnings
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.config import settings
from app.core.cors import (
    ALLOWED_ORIGINS as _cors_origins,
    parse_cors_origins,
    validate_production_cors,
)
from app.core.exceptions import (
    ZoikoException,
    zoiko_exception_handler,
    generic_exception_handler,
    pool_timeout_handler,
    data_error_handler,
    validation_exception_handler,
    http_exception_handler,
)
from app.core.rate_limiter import limiter
from app.database import initialize_database, verify_critical_columns_present

logger = logging.getLogger("zoiko_billing")

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(name)s] [%(levelname)s] %(message)s",
)

# ── Access-log redaction for security tokens in query strings ───────────────

_ACCESS_LOG_REDACT_RE = re.compile(r"(?i)([?&](?:token|code)=)[^&\s\"']+")


class _RedactSensitiveQueryFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            args = record.args
            if isinstance(args, tuple) and len(args) == 5:
                record.args = (
                    args[0],
                    args[1],
                    _ACCESS_LOG_REDACT_RE.sub(r"\1[REDACTED]", str(args[2])),
                    args[3],
                    args[4],
                )
            else:
                record.msg = _ACCESS_LOG_REDACT_RE.sub(r"\1[REDACTED]", record.getMessage())
                record.args = ()
        except Exception:
            pass
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactSensitiveQueryFilter())

from app.core.log_redaction import SensitiveDataFilter

_sensitive_data_filter = SensitiveDataFilter()
for _h in logging.root.handlers:
    _h.addFilter(_sensitive_data_filter)
logging.getLogger().addFilter(_sensitive_data_filter)
logging.getLogger("zoiko_billing").addFilter(_sensitive_data_filter)

# Suppress harmless SQLAlchemy cycle warning from document-conversion FKs
# (quotations ↔ invoices ↔ contracts ↔ subscriptions ↔ organizations ↔ users).
# All cross-table FKs are nullable with SET NULL; no INSERT ordering dependency exists.
warnings.filterwarnings(
    "ignore",
    message=".*Cannot correctly sort tables.*",
    category=Warning,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.core.startup_guards import validate_production_secrets
    validate_production_secrets(settings)
    from app.core.startup_guards import warn_local_urls
    warn_local_urls(settings)
    if not settings.DEBUG:
        mfa_key = (settings.MFA_ENCRYPTION_KEY or "").strip()
        if not mfa_key:
            logger.critical(
                "MFA_ENCRYPTION_KEY is not configured. Set a Fernet key before "
                "running Super Admin MFA in production."
            )
            raise SystemExit("MFA_ENCRYPTION_KEY must be configured in production.")
        try:
            from cryptography.fernet import Fernet

            Fernet(mfa_key.encode("utf-8"))
        except (TypeError, ValueError):
            logger.critical("MFA_ENCRYPTION_KEY is not a valid Fernet key.")
            raise SystemExit("MFA_ENCRYPTION_KEY must be a valid Fernet key in production.")
    from app.modules.notifications.template_registry import validate_template_registry
    validate_template_registry()
    validate_production_cors(_cors_origins, settings.DEBUG)
    from app.core import cache_service
    if cache_service.cache_ping():
        logger.info("Redis cache backend active (REDIS_URL configured).")
    else:
        logger.info(
            "Redis cache backend unavailable; using in-process fallback "
            "(set REDIS_URL to enable a shared cache)."
        )
    db_unreachable = False
    try:
        initialize_database()
    except Exception as exc:
        from sqlalchemy.exc import OperationalError

        db_unreachable = isinstance(exc, OperationalError)
        logger.warning(
            "Database initialization failed (%s). "
            "The backend will start but API endpoints requiring the database "
            "will return 503 until the database becomes reachable.",
            exc,
        )
        if db_unreachable:
            logger.warning(
                "Database unreachable: skipping the startup column, rule-pack and scheduler checks "
                "(each would wait for its own connection timeout). Restart once the database is back."
            )
    # Deliberately OUTSIDE the try/except above: a database that's
    # reachable but missing a column running code depends on is not a
    # transient condition like the connectivity/not-yet-migrated cases
    # tolerated above — see verify_critical_columns_present()'s docstring.
    # Raises SystemExit (uncaught here, same as the BILLING_SECRET_KEY/
    # MFA_ENCRYPTION_KEY checks above) rather than starting in a state that
    # will throw confusing errors on first use of that column.
    if not db_unreachable:
        verify_critical_columns_present()
    # ZB-TAX-ARCH-001 Phase 4d-0: refuse an unsafe provider secret store.
    from app.modules.tax.secret_store import verify_secret_store_at_startup
    verify_secret_store_at_startup()
    # ZB-TAX-ARCH-001 Phase 8: alert (P1) if pack code drifted from its
    # approved hash. Never stops the app; the engine fails closed per pack.
    from app.modules.tax.rule_pack_integrity import verify_rule_packs_at_startup
    if not db_unreachable:
        verify_rule_packs_at_startup()
    from app.core.worker_safety import warn_if_multiworker_without_redis
    warn_if_multiworker_without_redis(settings)
    # Item 384 (b): the rollout switches are in memory before the first request; requests never read them from the database.
    from app.core import rollout
    rollout.start_refresher()
    if settings.ENABLE_RECURRING_BILLING_SCHEDULER and db_unreachable:
        logger.warning("Recurring billing scheduler not started: the database was unreachable at startup.")
    elif settings.ENABLE_RECURRING_BILLING_SCHEDULER:
        from app.core.scheduler import start_scheduler
        start_scheduler()
    else:
        logger.info("Recurring billing scheduler disabled (ENABLE_RECURRING_BILLING_SCHEDULER=false).")
    # ZB-TAX-ARCH-001 Phase 4a-1: provider reconciliation has its own job,
    # independent of the billing scheduler flag above.
    from app.modules.tax import reconciliation_runner
    reconciliation_runner.start()
    # Do the slow one-time work now, not on the first request after a restart.
    from app.core.schema_revision import code_head
    from app.core.warmup import warm_up_routes
    code_head()
    warm_up_routes(app)
    logger.info("Zoiko Billing Platform backend is ready.")
    yield
    rollout.stop_refresher()
    reconciliation_runner.shutdown()
    if settings.ENABLE_RECURRING_BILLING_SCHEDULER:
        from app.core.scheduler import shutdown_scheduler
        shutdown_scheduler()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_exception_handler(ZoikoException, zoiko_exception_handler)
# R3-15: shared error envelope on framework errors (tax + finalize paths only; others keep FastAPI's default body).
from fastapi.exceptions import RequestValidationError as _RVE
from starlette.exceptions import HTTPException as _StarletteHTTPException

app.add_exception_handler(_RVE, validation_exception_handler)
app.add_exception_handler(_StarletteHTTPException, http_exception_handler)
from sqlalchemy.exc import DataError as _DataError, TimeoutError as _PoolTimeout

app.add_exception_handler(_DataError, data_error_handler)
app.add_exception_handler(_PoolTimeout, pool_timeout_handler)
app.add_exception_handler(Exception, generic_exception_handler)


# Security headers + X-Request-ID correlation + per-route metrics / SQL query
# counter / slow-request log, as ONE pure-ASGI middleware (replaces the two
# former BaseHTTPMiddleware @app.middleware("http") functions; same headers,
# same ordering relative to CORS/GZip). See core/request_middleware.py.
from app.core.db_slots import DbSlotMiddleware
from app.core.request_middleware import RequestContextMiddleware

app.add_middleware(DbSlotMiddleware)            # item 384: first added = innermost
app.add_middleware(RequestContextMiddleware)
# Item 328: how a reason was written (suggested, edited, typed), for the audit rows of that request.
from app.core.smart_reason import HEADER as _REASON_HEADER, SmartReasonMiddleware

app.add_middleware(SmartReasonMiddleware)

# ── CORS ─────────────────────────────────────────────────────────────────────
# _cors_origins is computed above (before `lifespan`), which refuses to boot
# in production if it is empty or contains a wildcard — see lifespan().

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=r".*" if settings.DEBUG else None,
    allow_credentials=True,
    allow_methods=["*"] if settings.DEBUG else ["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
    allow_headers=["*"] if settings.DEBUG else [
        "Authorization",
        "Content-Type",
        "Idempotency-Key",
        "X-Request-ID",
        _REASON_HEADER,
    ],
)

# ── Response compression ─────────────────────────────────────────────────────
# gzip-compress JSON responses that clear the minimum size threshold. Added
# AFTER (i.e. its middleware runs outside) CORSMiddleware, so CORS headers set
# on the response are preserved across the gzip transform. The frontend serves
# its own static assets; this only applies to the JSON API body.

app.add_middleware(GZipMiddleware, minimum_size=1000)

# ── Routers ──────────────────────────────────────────────────────────────────

from app.modules.auth.router import router as auth_router
from app.modules.auth.router import user_router as auth_user_router
from app.modules.organizations.router import router as organizations_router
from app.modules.notifications.router import router as in_app_notifications_router
from app.modules.super_admin.router import router as super_admin_router
from app.modules.super_admin.plan_management_router import router as super_admin_plan_management_router
from app.modules.chatbot.router import router as chatbot_router
from app.modules.chatbot.public_router import router as public_assistant_router
from app.modules.billing.router import billing_router
from app.modules.tax.router import router as tax_domain_router
from app.modules.tax.registry_router import admin_router as tax_registry_admin_router
from app.modules.tax.registry_router import reference_router as tax_registry_reference_router
from app.modules.billing.routers.quote_router import public_quote_router
from app.modules.billing.routers.invoice_router import public_invoice_router
from app.modules.billing.routers.webhook_router import router as stripe_webhook_router
from app.modules.commercial.commercial_billing_router import (
    router as commercial_billing_router,
    public_quote_router as commercial_public_quote_router,
    public_invoice_router as commercial_public_invoice_router,
)
from app.modules.commercial.platform_stripe_router import (
    checkout_router as commercial_stripe_checkout_router,
    webhook_router as commercial_stripe_webhook_router,
)
from app.modules.commercial.org_self_service_router import router as commercial_org_self_service_router
from app.modules.commercial.entitlement_router import router as commercial_entitlement_router

app.include_router(auth_router, prefix="/api")
from app.modules.auth.google_oauth import router as google_oauth_router
app.include_router(google_oauth_router, prefix="/api")
app.include_router(auth_user_router, prefix="/api")
app.include_router(organizations_router, prefix="/api")
app.include_router(in_app_notifications_router, prefix="/api")
app.include_router(super_admin_router, prefix="/api")
from app.modules.super_admin.webhook_inbox_router import router as webhook_inbox_router
app.include_router(webhook_inbox_router, prefix="/api")
from app.modules.super_admin.notification_router import router as super_admin_notifications_router
app.include_router(super_admin_notifications_router, prefix="/api")
app.include_router(super_admin_plan_management_router, prefix="/api")
app.include_router(commercial_billing_router, prefix="/api")
app.include_router(commercial_entitlement_router, prefix="/api")
app.include_router(chatbot_router, prefix="/api")
# Unauthenticated marketing-site assistant (zoikobilling.com widget).
app.include_router(public_assistant_router, prefix="/api")
# Billing is mounted at /billing (root), exactly like the ZoikoOne main
# platform — the billing frontend (modules/billing) calls /billing/* paths.
app.include_router(billing_router)
from app.modules.billing.routers.logo_router import public_router as public_logo_router, router as logo_router
app.include_router(logo_router)
app.include_router(public_logo_router)
# ZB-TAX-ARCH-001 tax domain (legal entities now; registry/quotes in later phases).
app.include_router(tax_domain_router)
# ZB-TAX-ARCH-001 Phase 1 global reference registry: non-tenant reads + role-gated pipeline.
app.include_router(tax_registry_reference_router)
app.include_router(tax_registry_admin_router)
from app.modules.tax.tenant_approvals_router import router as tenant_tax_approvals_router
app.include_router(tenant_tax_approvals_router)
from app.modules.tax.certification_router import router as tax_certification_router
app.include_router(tax_certification_router)
from app.modules.tax.fx_router import router as tax_fx_router
app.include_router(tax_fx_router)
from app.modules.tax.verification_router import router as tax_verification_router
app.include_router(tax_verification_router)
from app.modules.tax.provider_status_router import router as tax_provider_status_router  # noqa: E402  P2-6
app.include_router(tax_provider_status_router)
from app.modules.tax.ops_health_router import router as tax_ops_health_router  # noqa: E402  Task 12
app.include_router(tax_ops_health_router)
from app.modules.super_admin.staff_invite_router import router as staff_invite_router  # noqa: E402  Invite Zoiko staff
app.include_router(staff_invite_router)
from app.modules.super_admin.email_template_router import router as email_template_router  # noqa: E402  Email templates page
app.include_router(email_template_router)
from app.modules.super_admin.staff_invite_router import readiness_router as staff_readiness_router  # noqa: E402
app.include_router(staff_readiness_router)
from app.modules.super_admin.reconciliation_period_router import router as recon_period_router  # noqa: E402  Task 12
app.include_router(recon_period_router)
from app.modules.super_admin.role_alignment_router import router as role_alignment_router  # noqa: E402  15 Dec role alignment
app.include_router(role_alignment_router)
from app.modules.super_admin.rollout_router import router as rollout_router  # noqa: E402  17 Dec rollout controls
app.include_router(rollout_router)
from app.core.my_capabilities import router as my_capabilities_router  # noqa: E402  15 Dec capability list
app.include_router(my_capabilities_router)
from app.modules.tax.approvals_router import router as approvals_router  # noqa: E402  16 Dec Approvals inbox, period close, limits
app.include_router(approvals_router)
from app.modules.tax.my_actions_router import router as my_actions_router  # noqa: E402  29 Dec My actions
app.include_router(my_actions_router)
from app.modules.tax.launch_router import router as tax_launch_router  # noqa: E402  30 Dec launching a country (items 237 to 242)
app.include_router(tax_launch_router)
from app.modules.tax.migration_router import router as regime_migration_router  # noqa: E402  17 Dec legacy to governed migration
app.include_router(regime_migration_router)
from app.modules.tax.reason_help_router import router as reason_help_router  # noqa: E402  30 Dec suggested reasons (item 328)
app.include_router(reason_help_router)
# Public estimate links live OUTSIDE billing_router (which is gated by
# require_active_subscription) — the HMAC-signed token is the authentication.
app.include_router(public_quote_router, prefix="/billing")
# Public invoice view + payment links, same pattern.
app.include_router(public_invoice_router, prefix="/billing")
app.include_router(commercial_public_quote_router, prefix="/billing")
app.include_router(commercial_public_invoice_router, prefix="/billing")
app.include_router(commercial_stripe_checkout_router, prefix="/billing")
app.include_router(stripe_webhook_router, prefix="/api")
# New endpoint/secret, isolated from Plane 2's /api/webhooks/stripe above.
app.include_router(commercial_stripe_webhook_router, prefix="/api")
# Prefix baked into the router itself (/billing/workspace) — same pattern as
# billing_router — so it lives alongside /billing/workspace/* Plane 2 routes.
app.include_router(commercial_org_self_service_router)

# ── Root health ──────────────────────────────────────────────────────────────

@app.get("/", tags=["Health"])
def health_root():
    return {
        "name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "ok",
        **({"docs": "/docs"} if settings.DEBUG else {}),
    }


@app.get("/health", tags=["Health"])
def health_check():
    """Liveness: is the process up and able to respond at all. Does not
    imply the database is reachable -- see /ready for that.

    Also reports whether the Redis cache backend is actually connected —
    without this, the only way to confirm a deployed REDIS_URL is really
    working was to grep server logs for the one-line startup probe result.
    A "disconnected" reading here is not fatal (every cache_get_or_set call
    silently falls back to a process-local cache), but it means dashboard
    reads are not shared across instances/workers and this deploy is not
    getting the benefit Redis is there for."""
    from app.core import cache_service
    from app.database import check_connection

    return {
        "status": "ok",
        "database": "connected" if check_connection() else "unavailable",
        "redis": "connected" if cache_service.cache_ping() else "disconnected (using in-process fallback)",
    }


@app.get("/ready", tags=["Health"])
def readiness_check(response: Response):
    """Readiness: is the app able to serve real billing requests right now.
    Kept separate from /health (liveness) so an orchestrator restarts the
    process only when it's truly unresponsive, but pulls it out of the load
    balancer -- without restarting it -- purely for a transient DB outage.
    Never leaks connection details (host/credentials/stack traces)."""
    from app.database import check_connection

    db_ok = check_connection()
    response.status_code = status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE
    body = {"status": "ready" if db_ok else "not_ready", "checks": {"database": "ok" if db_ok else "unavailable"}}
    if db_ok:
        # Which migration the database is on versus the one this code ships. Informational: it does not change the
        # status code (the deploy smoke test compares them and fails the deploy loudly on a mismatch).
        from app.core.schema_revision import schema_status
        from app.database import engine

        body["schema"] = schema_status(engine)
    return body
