"""
config.py
---------
Environment configuration for the standalone Zoiko Billing Platform.

Fully independent of the main ZoikoOne platform: its own database
(BILLING_DATABASE_URL), its own JWT secret (BILLING_SECRET_KEY), its own
CORS origins and its own token namespace. Nothing here is shared with the
old repo's app.config.
"""

from pathlib import Path
from typing import Literal, Optional

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Anchored to THIS file's directory (backend/.env), not the process CWD.
# With a bare ".env", launching uvicorn from any other working directory
# (repo root, an IDE launcher, a service manager) silently skipped the file,
# left BILLING_DATABASE_URL empty and — under DEBUG — fell back to the local
# SQLite dev database. Registrations then landed in a different database than
# the one the properly-launched server reads, surfacing as
# "Invalid email or password." for accounts that genuinely exist.
_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Database (own, separate from the main platform) ────────────────
    BILLING_DATABASE_URL: str = ""

    # ── JWT / Auth (own secret — never reuse the main platform's) ──────
    BILLING_SECRET_KEY: str = "change-me-billing-platform-secret"
    ALGORITHM: str = "HS256"
    # Distinct issuer/token-namespace so tokens from this platform can
    # never be confused with (or accepted by) the main platform.
    JWT_ISSUER: str = "zoiko-billing-platform"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    LOGIN_MAX_FAILED_ATTEMPTS: int = 5
    LOGIN_LOCKOUT_MINUTES: int = 15

    # ── Google Sign-In (OAuth 2.0 authorization-code flow) ─────────────
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:5173/api/auth/google/callback"

    # ── App Info ──────────────────────────────────────────────────────
    APP_NAME: str = "Zoiko Billing Platform Backend"
    APP_VERSION: str = "1.0.0"
    APP_PORT: int = 8001
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"

    @field_validator("LOG_LEVEL", mode="before")
    @classmethod
    def normalize_log_level(cls, value):
        if isinstance(value, str):
            normalized = value.strip().upper()
            valid = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
            if normalized in valid:
                return normalized
        return value

    @field_validator("DEBUG", mode="before")
    @classmethod
    def normalize_debug(cls, value):
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"release", "prod", "production", "false", "0", "off", "no"}:
                return False
            if normalized in {"dev", "development", "true", "1", "yes", "on"}:
                return True
        return value

    # ── CORS ──────────────────────────────────────────────────────────
    # Local dev origins + the zoikobilling.com marketing site (hosts the
    # public assistant widget which calls this API from the visitor's browser).
    BILLING_CORS_ORIGINS: str = (
        "http://localhost:5173,http://localhost:5174,http://localhost:5175,"
        "http://127.0.0.1:5173,http://127.0.0.1:5174,"
        "http://localhost:3000,http://127.0.0.1:3000,"
        "https://zoikobilling.com,https://www.zoikobilling.com"
    )

    # ── Public-facing links ─────────────────────────────────────────────
    FRONTEND_URL: str = "http://localhost:5173"
    # Where the public reaches this API. Only needed when it is not the web app's own address: uploaded logos are loaded from it.
    PUBLIC_API_URL: str = ""
    # Item 358: true = issued invoices, credit notes and debit notes show today's company and customer details again instead of the
    # ones saved when they were issued (those are still saved). Only for undoing item 358 without a migration.
    ISSUED_DOCUMENTS_READ_LIVE: bool = False
    MARKETING_SITE_URL: str = "https://zoikobilling.com"
    # Email domain for the temporary tenant logins issued on approved support
    # access. Never receives mail; it only has to be a valid address format.
    SUPPORT_ACCESS_ACCOUNT_DOMAIN: str = "support-access.zoikobilling.com"

    # ── Email / SMTP ──────────────────────────────────────────────────
    SMTP_HOST: str = ""
    SMTP_PORT: str = "587"
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "no-reply@billing.zoiko.example"
    SMTP_USE_TLS: str = "true"
    # Reply-To / support address on Zoiko-branded mail (security mail and mail to staff). Platform Settings (category "email",
    # key support_email) overrides it. Empty = no Reply-To header.
    PLATFORM_SUPPORT_EMAIL: str = ""

    # ── Super Admin setup key ─────────────────────────────────────────
    # Required to run scripts/seed_super_admin.py and to create Super
    # Admin accounts. Never create a Super Admin through public /auth/register.
    SETUP_KEY: str = ""

    # ── Super Admin MFA (TOTP) — release-blocker pass, Blocker 4 ────────
    # Separate key from BILLING_SECRET_KEY — see core/mfa_crypto.py.
    MFA_ENCRYPTION_KEY: str = ""
    MFA_ISSUER_NAME: str = "Zoiko Billing"
    MFA_MAX_FAILED_ATTEMPTS: int = 5
    MFA_LOCKOUT_MINUTES: int = 15
    MFA_PENDING_TOKEN_EXPIRE_MINUTES: int = 10
    # Dev-only escape hatch: skip MFA step-up entirely (login is unaffected
    # either way). Exists so local development is not blocked on provisioning
    # an authenticator for every seeded super-admin.
    #
    # Hard-refused unless DEBUG is on — see _guard_mfa_bypass. This is a
    # development convenience, not a way to run production without step-up.
    MFA_STEP_UP_BYPASS: bool = False
    # MFA step-up is retired: privileged actions (break-glass, circuit-breaker
    # changes, approval decisions) no longer ask for a one-time code, and the
    # MFA UI has been removed. The enrollment tables, service and endpoints are
    # kept so the control can be restored by setting this to true (and
    # restoring the UI) — see step_up_required().
    MFA_STEP_UP_ENABLED: bool = False
    # ZB-TAX-ARCH-001 Phase 1: approving or publishing a tax reference rate
    # always requires a fresh MFA factor, independent of the platform-wide
    # MFA_STEP_UP_ENABLED retirement above (the dev-only MFA_STEP_UP_BYPASS
    # still applies). Turning this off is a deliberate, reviewable decision.
    TAX_REGISTRY_STEP_UP_REQUIRED: bool = True
    # MFA switches (23 Dec 2026), server environment only, default OFF (set true to turn MFA on). false = that kind of MFA off without deleting anything
    # (enrolments stay); see app/modules/auth/mfa_switch.py and "Turning MFA on" in SUPER_ADMIN_TAX_GUIDE.md.
    TENANT_MFA_ENABLED: bool = False
    SUPER_ADMIN_MFA_REQUIRED: bool = False
    # Invite Zoiko staff (22 Dec 2026): only these company domains may be invited as platform staff (comma separated).
    PLATFORM_STAFF_EMAIL_DOMAINS: str = "zoikogroup.com,zoikobilling.com"
    PLATFORM_STAFF_INVITE_EXPIRY_DAYS: int = 7
    # Owner bootstrap (22 Dec 2026): the email of the platform owner. Server environment only, never editable in the UI.
    # Empty (the default) = the feature is off. See docs/tax-implementation/DECISIONS.md D-2026-12-22-5.
    PLATFORM_OWNER_EMAIL: str = ""
    # ZB-TAX-ARCH-001 Phase 5d: tenant tax approvals (connection mode change,
    # regime switch, provider activation, provider void) need a fresh factor
    # from the tenant approver. Independent of TAX_REGISTRY_STEP_UP_REQUIRED:
    # neither setting turns the other off. The dev-only MFA_STEP_UP_BYPASS
    # is still refused outside DEBUG (below).
    TAX_TENANT_STEP_UP_REQUIRED: bool = True
    # Phase 5d-F: a newly enrolled or re-enrolled MFA factor cannot satisfy tax
    # step-up (tenant or platform) for this many hours, so a stolen password
    # or session can't enrol a fresh factor and approve straight away.
    TAX_STEP_UP_NEW_FACTOR_DELAY_HOURS: int = 24
    # Phase 6 PR 2: tax monitoring (app/modules/tax/monitoring.py). Alerts go
    # to the Attention Engine; thresholds are per deployment.
    TAX_MONITORING_ENABLED: bool = True
    TAX_MONITORING_INTERVAL_MINUTES: int = 5
    TAX_ALERT_OUTBOX_OLDEST_AGE_MINUTES: int = 30
    TAX_ALERT_HEARTBEAT_STALE_MINUTES: int = 15
    TAX_ALERT_RATE_WINDOW_MINUTES: int = 60
    TAX_ALERT_RATE_MIN_QUOTES: int = 10
    TAX_ALERT_PROVIDER_UNAVAILABLE_RATE: float = 0.2
    TAX_ALERT_NOT_DETERMINED_RATE: float = 0.5
    TAX_ALERT_REVIEW_BACKLOG: int = 5
    TAX_ALERT_SECRET_STORE_FAILURES: int = 1
    # ZB-TAX-ARCH-001 Phase 8 PR 2: scheduled activation.
    TAX_ACTIVATION_INTERVAL_MINUTES: int = 1
    TAX_ALERT_ACTIVATION_LATE_MINUTES: int = 10
    # UK VAT invoices (spec v2.0): "on" prints the VAT tax point on every one; "off" only when it is not the invoice date.
    UK_ALWAYS_SHOW_TAX_POINT: Literal["on", "off"] = "on"
    # Task 12: per-scope overrides for tax/ops_health.py, JSON like {"IN": {"irp_pending_age_minutes": 120}}.
    # Defaults there are provisional (set from a real workload baseline).
    TAX_OPS_THRESHOLD_OVERRIDES: str = ""
    # Phase 7 PR 1: shadow compare (app/modules/tax/shadow_service.py).
    TAX_SHADOW_ENABLED: bool = True
    TAX_SHADOW_INTERVAL_MINUTES: int = 15
    TAX_SHADOW_BATCH_SIZE: int = 200
    # Phase 7 PR 2: approving a rule pack or a staged rate needs a current
    # regression report (app/modules/tax/regression/runner.py).
    TAX_REGRESSION_REQUIRED: bool = True
    # ZB-TAX-ARCH-001 Phase 8 PR 3: publishing needs the version in rule_packs/retention.json.
    TAX_RULE_PACK_RETENTION_REQUIRED: bool = True
    # ZB-TAX-ARCH-001 Phase 8 PR 4: retroactive change analysis.
    TAX_RETRO_ANALYSIS_INTERVAL_MINUTES: int = 5
    TAX_RETRO_BATCH_SIZE: int = 200
    TAX_RETRO_PREVIEW_MAX_AGE_HOURS: int = 24
    TAX_RETRO_PREVIEW_REQUIRED: bool = True   # retroactive rate/pack versions need a current preview
    TAX_RETRO_REMEDIATION_ORGS: str = ""      # empty = preview only (drafts arrive with PR 4b)
    # ZB-TAX-ARCH-001 Phase 8 PR 5: source change detection and review cadence.
    TAX_SOURCE_MONITOR_ENABLED: bool = True
    TAX_SOURCE_MONITOR_INTERVAL_MINUTES: int = 60
    TAX_SOURCE_MONITOR_CONTACT_URL: str = "https://zoikobilling.com/tax-source-monitoring"
    TAX_SOURCE_CADENCE_HIGH_HOURS: int = 24
    TAX_SOURCE_CADENCE_NATIONAL_HOURS: int = 168
    TAX_SOURCE_CADENCE_RESEARCH_DAYS: int = 91
    TAX_SOURCE_FAIL_ALERT_AFTER: int = 3
    TAX_SOURCE_FETCH_TIMEOUT_SECONDS: int = 20
    TAX_SOURCE_MAX_BYTES: int = 5242880
    TAX_RATE_REVERIFY_DAYS: int = 14
    TAX_REGRESSION_MAX_AGE_HOURS: int = 72
    # Phase 7 PR 3: daily anomaly checks (app/modules/tax/anomaly_service.py).
    TAX_ANOMALY_ENABLED: bool = True
    TAX_ANOMALY_INTERVAL_MINUTES: int = 1440
    TAX_ANOMALY_LOOKBACK_DAYS: int = 2
    TAX_ANOMALY_WINDOW_DAYS: int = 1
    TAX_ANOMALY_BASELINE_DAYS: int = 30
    TAX_ANOMALY_MIN_INVOICES: int = 10
    TAX_ANOMALY_ZERO_TAX_SHIFT: float = 0.2
    TAX_ANOMALY_RATE_MIX_SHIFT: float = 0.3
    # Phase 7 PR 4: remediation execution is OFF per organization until the
    # product owner decides; list the organization ids allowed to execute.
    # Previews are always available.
    TAX_REMEDIATION_OVERCOLLECTION_ORGS: str = ""
    TAX_REMEDIATION_DUPLICATES_ORGS: str = ""
    TAX_REMEDIATION_MAX_BATCH: int = 25
    # Phase 5d-F: where platform-account MFA changes are reported (a
    # mailbox the security team watches). Empty: only the user is emailed.
    SECURITY_CONTACT_EMAIL: str = ""

    @model_validator(mode="after")
    def _guard_mfa_bypass(self):
        if self.MFA_STEP_UP_BYPASS and not self.DEBUG:
            raise ValueError(
                "MFA_STEP_UP_BYPASS cannot be enabled while DEBUG is off. "
                "Disabling step-up verification on a production deployment would "
                "leave a single stolen password able to flip platform-wide billing "
                "controls. Set DEBUG=false and MFA_STEP_UP_BYPASS=false for real deployments."
            )
        return self

    # ── Stripe (ported from the old platform's billing module) ─────────
    # Blank/inert by default. Fill these in once real Stripe credentials
    # are available; nothing in this platform requires them to boot.
    STRIPE_SECRET_KEY: str = ""
    STRIPE_PUBLISHABLE_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    # Spec 05 s5: platform-account events and connected-account (Connect) events arrive on SEPARATE destinations
    # with separate signing secrets. STRIPE_WEBHOOK_SECRET signs the platform destination; this signs the Connect
    # destination. Blank = legacy single-secret mode (either kind of event verifies with STRIPE_WEBHOOK_SECRET).
    # Once set, a platform-signed event may not carry an account and a Connect-signed event must carry one.
    STRIPE_WEBHOOK_CONNECT_SECRET: str = ""
    # Signature timestamp tolerance (seconds). Stripe's default is 300; stated here so it is a visible control.
    STRIPE_WEBHOOK_TOLERANCE_SECONDS: int = 300
    # P13: a cleared card payment older than this many days that is in none of the listed payouts is flagged
    # UNSETTLED_PAYMENT. PROVISIONAL: set it from real Stripe settlement timing for the account's country and method.
    STRIPE_SETTLEMENT_GRACE_DAYS: int = 7
    # Replaying a failed / dead-letter / quarantined webhook moves money state: a fresh MFA factor is required.
    WEBHOOK_REPLAY_STEP_UP_REQUIRED: bool = True
    STRIPE_CURRENCY_DEFAULT: str = "usd"
    STRIPE_PAYMENT_METHOD_TYPES: str = "card"
    STRIPE_BILLING_ADDRESS_COLLECTION: str = "auto"
    # Plane 2 — Stripe Connect (tenant-as-merchant).
    # STRIPE_CONNECT_CLIENT_ID is the OAuth client_id for Zoiko's Connect
    # Platform (non-secret; safe to embed in the onboarding URL).
    STRIPE_CONNECT_CLIENT_ID: str = ""
    # Outbound transport hardening (ID-3): bounded automatic retries with
    # SDK-managed idempotency keys for transport-level retries, plus a bounded
    # per-attempt HTTP timeout.
    STRIPE_MAX_NETWORK_RETRIES: int = 2
    STRIPE_TIMEOUT_SECONDS: int = 25
    # OAuth state (CON-2): TTL for the signed, organization-bound state token.
    STRIPE_OAUTH_STATE_TTL_SECONDS: int = 600

    # ── AI Model Gateway (Groq) ────────────────────────────────────────
    GROQ_API_KEY: str = ""
    GROQ_MODEL_DEFAULT: str = "openai/gpt-oss-20b"
    GROQ_MAX_TOKENS: int = 2048
    GROQ_TEMPERATURE: float = 0.1
    AI_MODEL_TIMEOUT_SECONDS: int = 30
    AI_SAFE_MODE: bool = False
    AI_PROVIDER: str = "groq"

    # ── Human handoff (EscalateR0) ─────────────────────────────────────
    # Support-desk webhook that receives a chatbot.escalation_requested POST
    # when the user accepts an offer to speak to a team member. Empty string
    # (the default) disables delivery: the request is still durably recorded
    # and reported to the user as queued for the support team, never as sent.
    AI_ESCALATION_WEBHOOK_URL: str = ""
    AI_ESCALATION_WEBHOOK_TIMEOUT_SECONDS: float = 5.0
    # How long an unanswered "connect you to a team member?" offer stays live.
    # After this the next message is classified normally again, so the
    # conversation can never be latched into escalation mode.
    AI_ESCALATION_TTL_SECONDS: int = 900

    # ── Public marketing-site assistant (auth-free) ──────────────────────
    # Serves the zoikobilling.com floating chat widget. No authentication, so
    # the DB-backed per-IP counter below is the primary abuse gate. Tuned for
    # a human visitor; never loosen for a public endpoint.
    PUBLIC_ASSISTANT_ENABLED: bool = True
    PUBLIC_ASSISTANT_RATE_LIMIT_PER_WINDOW: int = 15
    PUBLIC_ASSISTANT_RATE_WINDOW_SECONDS: int = 120
    PUBLIC_ASSISTANT_MAX_SESSION_MESSAGES: int = 20
    PUBLIC_ASSISTANT_MAX_CONVERSATION_HISTORY: int = 10
    # Anonymous sessions expire after this many seconds of inactivity. Sending
    # after expiry is rejected so expired sessions invalidate correctly (§ A12);
    # the widget then silently starts a fresh conversation.
    PUBLIC_ASSISTANT_MAX_SESSION_AGE_SECONDS: int = 86400

    # ── Public assistant: human-support escalation ──
    # Live chat is offered ONLY when a staffed live support service is actually
    # integrated. Defaults to False so the widget truthfully shows the support
    # request form instead of promising an unstaffed channel.
    PUBLIC_ASSISTANT_LIVE_CHAT_ENABLED: bool = False
    # Optional support-desk webhook that receives a JSON support request. When
    # empty the request is still durably recorded with a genuine reference and
    # reported to the visitor as received, never as "sent to an agent".
    AI_PUBLIC_SUPPORT_WEBHOOK_URL: str = ""
    AI_PUBLIC_SUPPORT_WEBHOOK_TIMEOUT_SECONDS: float = 5.0
    # Origin allowlist for the public assistant endpoints (comma-separated).
    # Empty = allow same-origin / non-browser callers only (defence in depth;
    # the Next.js proxy makes the browser same-origin).
    PUBLIC_ASSISTANT_ALLOWED_ORIGINS: str = ""
    # Require an explicit affirmative transcript-consent flag before any
    # conversation excerpt is stored or forwarded.
    PUBLIC_ASSISTANT_REQUIRE_TRANSCRIPT_CONSENT: bool = True

    # ── AI Model Gateway (Anthropic) ──────────────────────────────────
    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL_DEFAULT: str = "claude-3-5-sonnet-20241022"
    ANTHROPIC_MAX_TOKENS: int = 2048
    ANTHROPIC_TEMPERATURE: float = 0.1

    # ── Redis (distributed cache + rate limiting) ──────────────────────
    # Empty string disables Redis: falls back to in-process cachetools.TTLCache
    # and slowapi MemoryStorage. Works for single-worker dev/test.
    REDIS_URL: str = ""
    REDIS_KEY_PREFIX: str = "zb"
    REDIS_DEFAULT_TTL: int = 60
    REDIS_GATE_TTL: int = 20
    REDIS_CONFIG_TTL: int = 60
    REDIS_ENTITLEMENT_TTL: int = 60
    REDIS_DASHBOARD_TTL: int = 30

    # -- Platform privacy (ZB-SEC-PRIV-001) ------------------------------
    # Minimum record count a per-tenant aggregate cell must reach before the
    # Super Admin API reveals it (smaller non-zero cells are masked).
    PLATFORM_MIN_CELL_SIZE: int = 5

    # ── Public Links Security (FIN-07, AT-15, ZB-SEC-PRIV-001) ───────────
    PUBLIC_INVOICE_LINK_TTL_DAYS: int = 90
    # Old-format public links ("{id}.{hmac}", before v2 links of 15 Oct 2026) are REJECTED unless this holds a valid
    # YYYY-MM-DD date that is today or later; empty or badly written means rejected (UK Part B, B3). Keep it EMPTY:
    # old invoice and quote links share one signature, so turning it on also lets an old quote link for id N open
    # invoice N (possibly another tenant's), and the reverse. When on, old links count as version 1 (revoked
    # documents never open).
    PUBLIC_INVOICE_LEGACY_TOKEN_UNTIL: Optional[str] = None

    # ── Privacy & Audit Detection Settings (AUD-03, GOV-08) ─────────────
    PLATFORM_ACCESS_HOURS_UTC: str = "06-20"
    DETECTION_REPEATED_DENIALS_THRESHOLD: int = 5
    DETECTION_REPEATED_DENIALS_WINDOW_MINUTES: int = 10
    DETECTION_MANY_TENANTS_THRESHOLD: int = 3
    DETECTION_HEAVY_VIEWING_THRESHOLD: int = 30
    DETECTION_DORMANT_DAYS_THRESHOLD: int = 60

    # -- Server concurrency / DB pool (docs/PERFORMANCE_DEPLOYMENT.md) ---
    # Budget: WEB_CONCURRENCY x (DB_POOL_SIZE + DB_MAX_OVERFLOW) (+1 per
    # scheduler leader) must stay below the database connection limit.
    WEB_CONCURRENCY: int = 1
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5
    DB_POOL_TIMEOUT: float = 10.0
    # Seconds to wait for a new database connection before giving up. Without
    # it libpq waits on the OS TCP timeout (~2 minutes on Windows), so an
    # unreachable database stalled startup for minutes and every request for
    # 2+ minutes before its 503. A connect_timeout in the URL takes precedence.
    DB_CONNECT_TIMEOUT: int = 10
    DB_POOL_RECYCLE: int = 1800
    DB_POOL_PRE_PING: bool = True
    DB_POOL_WAIT_WARN_SECONDS: float = 1.0
    # Requests one process handles at once (item 384); the rest wait without a thread or a connection, then get a 503.
    # 0 = from the pool: all its connections but at least 4 (10 -> 6, 15 -> 10).
    DB_REQUEST_SLOTS: int = 0
    DB_REQUEST_QUEUE_SECONDS: float = 15.0
    # The recurring jobs start this long after the app, spread out, so waiting users get the connections first.
    SCHEDULER_START_DELAY_SECONDS: int = 120
    # Multi-worker safety: only one worker process may run the APScheduler.
    # True = elect a leader with a Postgres advisory lock (no-op on SQLite).
    # Set False behind pgbouncer transaction pooling (session locks don't
    # work there) and enable the scheduler on exactly one instance instead.
    SCHEDULER_LEADER_LOCK: bool = True

    # ── Recurring-billing scheduler (ported, OFF by default) ────────────
    # Dunning / recurring-billing / overdue-invoice jobs only start if this
    # is explicitly enabled — see app/core/scheduler.py.
    ENABLE_RECURRING_BILLING_SCHEDULER: bool = False
    # Role alignment (decisions of 15 Dec 2026), see app/core/role_alignment.py. off = today's behaviour; audit = today's
    # behaviour plus a per-tenant count of requests the aligned rule would refuse; enforce = the aligned rule decides.
    ROLE_ALIGNMENT_MODE: Literal["off", "audit", "enforce"] = "off"
    # One mode per action, e.g. {"stripe_connect.manage": "audit"} (JSON in the environment). An action not listed uses
    # ROLE_ALIGNMENT_MODE. Action names are the ones in the Super Admin report.
    ROLE_ALIGNMENT_MODES: dict[str, Literal["off", "audit", "enforce"]] = {}
    # Tenant period close (16 Dec 2026, Part 5): Org Admin requests, Finance Approver approves. off = the feature does
    # nothing and no document is ever refused or redirected; audit = same, plus a count of documents a closed period would
    # have redirected; enforce = closed periods apply. Same as ROLE_ALIGNMENT_MODES['tenant_period_close'] (which wins).
    TENANT_PERIOD_CLOSE: Literal["off", "audit", "enforce"] = "off"
    # Approval limits (16 Dec 2026, Part 6): below an approved amount per currency, credit notes, refunds, write-offs and
    # debit notes need no approval. off = everything needs approval as today; audit = same, plus a count of what would skip it;
    # enforce = approved limits apply.
    APPROVAL_THRESHOLD_MODE: Literal["off", "audit", "enforce"] = "off"
    # UK subscription drafts without a tax date (spec v2.0 section 5, Zoiko policy, pending Tax approval). off = as today: a person
    # types the date. suggest = the invoice page also shows a worked-out date with its reasons; a person still confirms it.
    UK_CONTINUOUS_TAX_POINT: Literal["off", "suggest"] = "off"
    # on = every UK VAT invoice needs the customer's name and address, also one for a private person (spec v2.0 section 7, waiting for
    # Tax). off = as today: business customers, and customers with a VAT number.
    UK_BUYER_ADDRESS_ALL: Literal["off", "on"] = "off"
    # ZoikoSuite outbox: when True an effect is also written to the outbox in the issuing transaction. Default OFF;
    # it never sends anything (the only selectable transport refuses).
    ZOIKOSUITE_OUTBOX_RECORDING: bool = False
    # Tenant move from legacy to governed tax (17 Dec 2026, Part 3): readiness, dry run, request and switch. Default OFF;
    # also switchable per tenant in Super Admin > Rollout controls (that wins over this value).
    TENANT_REGIME_MIGRATION: bool = False
    # India e-invoice form version ("1.1" or "1.2"), read only for a tenant with india_einvoice_inv01_v12 on. 05/2026-CT makes it 1.2
    # from 1 January 2027; NIC's page still says 1.1 (IN-GAP-09). Confirm with NIC or GSTN before live e-invoicing.
    INDIA_EINVOICE_SCHEMA_VERSION: str = "1.2"
    BILLING_AUTO_EXPIRY_ENABLED: bool = False
    RECURRING_BILLING_INTERVAL_MINUTES: int = 60
    OVERDUE_INVOICE_CHECK_INTERVAL_MINUTES: int = 60
    QUOTE_EXPIRY_REMINDER_INTERVAL_MINUTES: int = 1440
    DUNNING_PROCESS_INTERVAL_MINUTES: int = 1440
    ESCALATION_TO_COLLECTIONS_INTERVAL_MINUTES: int = 1440
    PROMISE_TO_PAY_CHECK_INTERVAL_MINUTES: int = 1440
    # N1: Plane-1 (Zoiko's own subscription) failed-payment dunning sweep —
    # independent of the Plane-2 jobs above (see commercial/dunning_service.py).
    COMMERCIAL_DUNNING_INTERVAL_MINUTES: int = 1440
    # ZB-SA-CMD-003 §8/§15 — internal financial-integrity check cadence.
    FINANCIAL_CONSISTENCY_INTERVAL_MINUTES: int = 60
    # REC-01 — ledger reconciliation cadence.
    RECONCILIATION_INTERVAL_MINUTES: int = 1440
    # Scheduled live exchange-rate refresh cadence. The request path never
    # calls the live FX API (see billing/tasks/exchange_rates.py); this job
    # keeps cached rates fresh instead. Conservative by design — FX rates move
    # little within an hour and the platform already treats 24h as acceptable
    # (EXCHANGE_RATE_MAX_AGE_HOURS).
    EXCHANGE_RATE_REFRESH_INTERVAL_MINUTES: int = 60
    # Page-load caching (in-process, cachetools — no Redis in this
    # deployment): headline dashboard KPIs are cached this many seconds so
    # rapid dashboard polls don't rerun the invoice aggregate. 0 disables it.
    # See modules/billing/services/dashboard_service.py.
    DASHBOARD_KPI_CACHE_TTL_SECONDS: int = 30
    # Commercial (Plane 1) recurring invoice generation on subscription
    # renewal — see commercial/tasks/recurring_invoice.py. OFF by default,
    # independent of ENABLE_RECURRING_BILLING_SCHEDULER's Plane-2 jobs.
    ENABLE_COMMERCIAL_RECURRING_INVOICING: bool = False
    COMMERCIAL_RECURRING_INVOICING_INTERVAL_MINUTES: int = 1440
    # ZB-COM-016: renewal reminder emails + automatic Stripe off-session charge.
    # Sends a 7-day advance warning to the org admin and auto-charges the stored
    # Stripe payment method when current_period_end passes.
    # Set to True once PLATFORM_STRIPE_SECRET_KEY is live; safe in test mode too.
    ENABLE_COMMERCIAL_RENEWAL_REMINDER: bool = False
    COMMERCIAL_RENEWAL_REMINDER_INTERVAL_MINUTES: int = 1440  # daily

    # ── Commercial (Plane 1) free-trial enforcement (§B3) ───────────────
    # A self-serve subscription gets a trial_ends_at deadline either from an
    # is_active=True CommercialEvaluationProgram's own duration_days (super
    # admin configured, takes precedence), or — if no such program exists for
    # its plan — from this default, so every new account still starts a
    # trial automatically instead of being left without one. If a granted
    # trial expires unpaid, commercial/tasks/trial_expiry.py acts on it (per
    # the subscription's expiry_action) and require_active_subscription
    # blocks /billing/* access until a super admin reactivates it or the org
    # pays. ON by default. An org always gets a full recovery window
    # (COMMERCIAL_RECOVERY_WINDOW_DAYS) from the moment it enters
    # TRIAL_RECOVERY before it can be suspended (trial_lifecycle.py).
    ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT: bool = True
    COMMERCIAL_TRIAL_EXPIRY_CHECK_INTERVAL_MINUTES: int = 60
    # §5: how often the recovery-window expiry sweep
    # (commercial/tasks/recovery_window_expiry.py) checks for TRIAL_RECOVERY
    # subscriptions past their recovery_ends_at and moves them to SUSPENDED.
    COMMERCIAL_RECOVERY_WINDOW_CHECK_INTERVAL_MINUTES: int = 60
    COMMERCIAL_DEFAULT_TRIAL_DAYS: int = 14
    # §5: length of the read/export-only recovery window after a trial expires
    # unpaid. recovery_ends_at = trial_ends_at + this; trial_expiry.py and
    # recovery_window_expiry.py both read from the subscription's stored value,
    # this constant only drives computation at grant time.
    COMMERCIAL_RECOVERY_WINDOW_DAYS: int = 14

    # Plane-1 scheduled plan-change apply sweep (ZB-COM-ENT-001 Part 3) — a
    # SCHEDULED downgrade's effective_at is applied by this job. OFF by
    # default — nothing applies a scheduled change until enabled.
    ENABLE_SCHEDULED_PLAN_CHANGES: bool = False
    SCHEDULED_PLAN_CHANGE_CHECK_INTERVAL_MINUTES: int = 60

    # ── Commercial (Plane 1) quote discount approval (§B7) ──────────────
    # A quote-level discount at or above this percentage of subtotal requires
    # discount_reason + a discount_approver_id different from the creator
    # before the quote may be sent. PLACEHOLDER business rule pending
    # Finance sign-off — not an approved threshold.
    COMMERCIAL_QUOTE_DISCOUNT_APPROVAL_THRESHOLD_PERCENT: float = 15.0

    # ── Commercial (Plane 1) Stripe — Zoiko's own Stripe account, entirely
    # separate from Plane 2's STRIPE_* settings above (never shared). ──────
    PLATFORM_STRIPE_SECRET_KEY: str = ""
    PLATFORM_STRIPE_PUBLISHABLE_KEY: str = ""
    PLATFORM_STRIPE_WEBHOOK_SECRET: str = ""

    # ── ZB-INV-011: Invoice pre-due reminder (Prompt 4) ──────────────────
    # Number of days before an invoice's due_date to send the reminder email.
    # Per-tenant override is a future enhancement (would require a
    # BillingConfiguration column); this is platform-wide for now.
    INVOICE_REMINDER_LEAD_DAYS: int = 3
    ENABLE_INVOICE_PRE_DUE_REMINDER: bool = True
    INVOICE_REMINDER_INTERVAL_MINUTES: int = 1440  # daily sweep
    # ZB-TAX-ARCH-001 T14: flag expiring/expired registrations, exemption
    # certificates and tax-ID verifications for tenant review.
    TAX_REVIEW_SWEEP_INTERVAL_MINUTES: int = 1440
    TAX_REVIEW_EXPIRY_WINDOW_DAYS: int = 30
    # ZB-TAX-ARCH-001 Phase 3a: a governed tax quote must be committed within
    # this window; an expired quote is refused at issuance (re-quote).
    TAX_QUOTE_TTL_HOURS: int = 24
    # ZB-TAX-ARCH-001 Phase 4a-1: provider issuance (outbox + reconciliation).
    # Defaults are proposals; ops/SRE agree the values before a provider
    # market goes live (launch gate 05).
    TAX_PROVIDER_RECONCILIATION_ENABLED: bool = True      # own job; independent of the billing scheduler
    TAX_PROVIDER_RECONCILIATION_INTERVAL_SECONDS: int = 300
    TAX_PROVIDER_HEARTBEAT_STALE_INTERVALS: int = 3       # older than this many intervals blocks provider issuing
    # Phase 4d-0: "worker" = the dedicated process (systemd unit
    # zoiko-billing-tax-worker) runs reconciliation and the web app schedules
    # nothing; "in_app" = the web app's own scheduler runs it.
    TAX_PROVIDER_RECONCILIATION_MODE: str = "in_app"
    TAX_PROVIDER_GRACE_MINUTES: int = 15                  # retry local finalize, then void (never past quote expiry)
    TAX_PROVIDER_INLINE_TIMEOUT_SECONDS: int = 10
    TAX_PROVIDER_CB_FAILURES: int = 5
    TAX_PROVIDER_CB_WINDOW_SECONDS: int = 60
    TAX_PROVIDER_CB_COOLDOWN_SECONDS: int = 120
    TAX_PROVIDER_DRIFT_WINDOW_HOURS: int = 24
    # What identifies the invoice at the provider: "key_only" (link the number
    # after commit) or "invoice_number". The tax lead decides; see the plan.
    TAX_PROVIDER_DOCUMENT_REFERENCE: str = "key_only"
    # Phase 4a-2: provider credentials. A Fernet key dedicated to provider
    # credentials (never the MFA key); unset = credentials cannot be stored.
    # Production-environment credentials stay refused until the managed
    # secret store exists (4d gate).
    TAX_PROVIDER_ENCRYPTION_KEY: str = ""
    TAX_PROVIDER_PRODUCTION_CREDENTIALS_ALLOWED: bool = False
    # Exemption-certificate evidence uploads (PDF, PNG, JPEG).
    TAX_EVIDENCE_MAX_BYTES: int = 5 * 1024 * 1024
    # Phase 4c: HMAC key for the pseudonymous customer reference sent to a
    # provider (never the customer id, name or email). Stable per deployment;
    # rotating it needs the remapping step in TAX_PHASE4C.md. Unset = no
    # customer reference is sent.
    TAX_PROVIDER_PSEUDONYM_KEY: str = ""
    # Phase 4c: how long a US address resolution stays valid. Older ones (or
    # ones on a superseded resolver dataset) must be resolved again.
    TAX_ADDRESS_RESOLUTION_VALID_DAYS: int = 365
    # Phase 4d-0: where provider credentials live. "gcp" = GCP Secret Manager
    # (required for production credentials); "fernet" = the interim
    # encrypted-table store (refused in production once a PRODUCTION
    # connection exists). Auth to GCP is the VM's service account (ADC).
    TAX_PROVIDER_SECRET_STORE: str = "fernet"
    TAX_SECRET_MANAGER_PROJECT: str = ""
    # Empty = automatic replication; else one region (user-managed).
    TAX_SECRET_MANAGER_REGION: str = ""
    # Optional: load these keys from Secret Manager by version resource name
    # (projects/<p>/secrets/<name>/versions/<n|latest>) instead of the plain
    # setting. Cached in memory for TAX_SECRET_CACHE_TTL_SECONDS.
    TAX_PROVIDER_PSEUDONYM_KEY_SECRET: str = ""
    # Phase 4d: the key being rotated OUT, set only during a rotation so the
    # remapping export can pair old and new customer references. Same rules
    # as the current key (a numbered Secret Manager version in production).
    TAX_PROVIDER_PSEUDONYM_KEY_PREVIOUS: str = ""
    TAX_PROVIDER_PSEUDONYM_KEY_PREVIOUS_SECRET: str = ""
    TAX_PROVIDER_ENCRYPTION_KEY_SECRET: str = ""
    # P0-2: tax identifiers at rest (customer tax IDs, seller registration
    # numbers). A dedicated Fernet key plus a dedicated HMAC key for the
    # lookup hash; required in production (boot refuses without them).
    # *_PREVIOUS is set only while rotating the encryption key.
    TAX_IDENTIFIER_ENCRYPTION_KEY: str = ""
    TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS: str = ""
    TAX_IDENTIFIER_HASH_KEY: str = ""
    # R3-10: set ONLY during a hash-key rotation window: the key the stored lookup hashes were made with. Lookups
    # accept a match on either key; backend/scripts/rehash_tax_identifiers.py re-hashes every row to the current key.
    TAX_IDENTIFIER_HASH_KEY_PREVIOUS: str = ""
    TAX_SECRET_CACHE_TTL_SECONDS: int = 300
    # Disabled (rotated-out) credential versions are destroyed by
    # reconciliation after this many days; re-enabling stays possible until then.
    TAX_SECRET_DISABLED_VERSION_RETENTION_DAYS: int = 30

    # ── ZB-COM-003: Trial-ending-soon warning (Prompt 4) ─────────────────
    # Days before trial_ends_at to fire the proactive warning email.
    TRIAL_WARNING_LEAD_DAYS: int = 3
    ENABLE_TRIAL_WARNING_JOB: bool = True
    COMMERCIAL_TRIAL_WARNING_INTERVAL_MINUTES: int = 1440  # daily sweep

    # ── B1: durable email outbox crash-recovery sweep ───────────────────
    # send_approval_email's async_send=True path writes a QUEUED EmailOutbox
    # row before handing the send to the in-process ThreadPoolExecutor (see
    # email_foundation/models.py + email_service.py). This sweep
    # (email_foundation/recovery.py) finds rows still QUEUED after the grace
    # period below and redelivers them -- so a process crash between "the
    # row was committed" and "the background thread actually ran" never
    # silently drops the email.
    ENABLE_EMAIL_QUEUE_RECOVERY: bool = True
    EMAIL_QUEUE_RECOVERY_INTERVAL_MINUTES: int = 10
    # Periodic SMTP-health evaluation (A3). Deliberately a SEPARATE job from
    # the outbox recovery sweep above, not an append to it: disabling
    # crash-recovery must not silently disable health signal, and the two
    # have different cadences and different JobRunLog summaries.
    ENABLE_EMAIL_SMTP_HEALTH_CHECK: bool = True
    EMAIL_SMTP_HEALTH_INTERVAL_MINUTES: int = 15
    # How long a row must sit in QUEUED before the sweep treats it as stuck
    # rather than "still legitimately in flight in a live thread pool".
    EMAIL_QUEUE_RECOVERY_GRACE_MINUTES: int = 10
    # Bounded retries: a row that has failed this many delivery attempts is
    # left FAILED for a human (via the admin dashboard) instead of being
    # retried by the sweep forever.
    EMAIL_QUEUE_MAX_DELIVERY_ATTEMPTS: int = 5


settings = Settings()


def step_up_required() -> bool:
    """Whether privileged actions must present a fresh MFA code. False while
    MFA step-up is retired (MFA_STEP_UP_ENABLED off) or under the dev bypass.
    Every enforcement point (request schemas, verify_step_up, the status
    endpoint) consults this so they cannot drift apart."""
    return bool(settings.MFA_STEP_UP_ENABLED) and bool(settings.SUPER_ADMIN_MFA_REQUIRED) and not step_up_bypass_active()


def step_up_bypass_active() -> bool:
    """Single source of truth for "is MFA step-up being skipped right now?".

    Lives here, not in mfa_service, because the requirement is enforced in
    THREE separate places: the request schemas (which reject a payload with no
    factor before a handler ever runs) and mfa_service.verify_step_up. Bypassing
    only the service left the schema validators still rejecting the request, so
    the toggle still 422'd. Every enforcement point must consult this one
    function or they will drift apart again.

    Always False unless DEBUG is also on — Settings refuses to construct
    otherwise — so it can never be true in a production deployment.
    """
    return bool(settings.MFA_STEP_UP_BYPASS and settings.DEBUG)
