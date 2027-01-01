"""
database.py
-----------
SQLAlchemy engine/session bootstrap for the standalone Billing Platform.

Uses BILLING_DATABASE_URL (PostgreSQL in every real deployment; SQLite
fallback in development when the URL is empty) — there is no migration
from, or sync with, the main platform's database.

Schema lifecycle differs by dialect:
  - PostgreSQL: owned by Alembic (backend/alembic/,
    docs/DATABASE_MIGRATION_GUIDE.md). This module never creates or alters
    a Postgres schema; see _verify_postgres_schema_is_migrated().
  - SQLite (dev fallback only): still bootstrapped via
    Base.metadata.create_all(), see migrations/create_all/README.md and
    _initialize_sqlite_dev_schema().
"""

import logging
import os
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from sqlalchemy import create_engine, exc, inspect, text  # type: ignore[import]
from sqlalchemy.dialects import postgresql  # type: ignore[import]
from sqlalchemy import exc as sa_exc  # type: ignore[import]
from sqlalchemy.pool import QueuePool  # type: ignore[import]
from sqlalchemy.orm import declarative_base, sessionmaker  # type: ignore[import]

from app.config import settings

logger = logging.getLogger("zoiko_billing")


def _is_development_environment() -> bool:
    env_name = (os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "").strip().lower()
    debug_flag = str(getattr(settings, "DEBUG", False)).strip().lower()
    return env_name == "development" or debug_flag in {"1", "true", "yes", "on"}


def resolve_database_url(raw_url: str | None = None) -> str:
    candidate_url = (raw_url or settings.BILLING_DATABASE_URL or "").strip()
    if not candidate_url:
        if _is_development_environment():
            logger.warning("BILLING_DATABASE_URL is empty. Using development SQLite fallback.")
            fallback_path = Path(__file__).resolve().parent / "data" / "billing_dev.sqlite3"
            fallback_path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{fallback_path.resolve()}"
        raise RuntimeError(
            "BILLING_DATABASE_URL is not configured. SQLite fallback is disabled in production. "
            "Please set BILLING_DATABASE_URL in your .env file."
        )

    parsed = urlparse(candidate_url)
    scheme = parsed.scheme.split("+")[0]
    if scheme in {"postgresql", "postgres"}:
        # Requirements.txt installs psycopg[binary] (psycopg 3). Pin the
        # explicit +psycopg dialect so we don't fall back to psycopg2.
        if "+" in parsed.scheme:
            return candidate_url
        return candidate_url.replace(f"{parsed.scheme}://", f"{parsed.scheme}+psycopg://", 1)
    if candidate_url.startswith("sqlite"):
        return candidate_url
    if _is_development_environment():
        logger.warning("BILLING_DATABASE_URL has unrecognized scheme '%s'. Using development SQLite fallback.", scheme)
        fallback_path = Path(__file__).resolve().parent / "data" / "billing_dev.sqlite3"
        fallback_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{fallback_path.resolve()}"
    raise RuntimeError(
        f"BILLING_DATABASE_URL has unrecognized scheme '{parsed.scheme}'. "
        "Please verify your BILLING_DATABASE_URL configuration."
    )


class TimedQueuePool(QueuePool):
    """QueuePool that logs a rate-limited WARNING when a checkout waited
    longer than DB_POOL_WAIT_WARN_SECONDS (pool saturation signal), and when
    the pool times out entirely."""

    _last_warn = 0.0

    def connect(self):
        start = time.monotonic()
        connect_failed = False
        try:
            return super().connect()
        except sa_exc.TimeoutError:
            self._warn(time.monotonic() - start, exhausted=True)
            raise
        except Exception:
            # Opening a new connection failed (database down / unreachable):
            # the time went to the connect attempt, not to waiting for a free
            # pooled connection, so a "pool saturated, raise DB_POOL_SIZE"
            # warning would point at the wrong fix.
            connect_failed = True
            raise
        finally:
            waited = time.monotonic() - start
            if not connect_failed and waited > settings.DB_POOL_WAIT_WARN_SECONDS:
                self._warn(waited)

    def _warn(self, waited: float, exhausted: bool = False) -> None:
        now = time.monotonic()
        if now - TimedQueuePool._last_warn < 30 and not exhausted:
            return
        TimedQueuePool._last_warn = now
        logger.warning(
            "DB pool %s: checkout waited %.2fs (%s). Consider raising DB_POOL_SIZE/"
            "DB_MAX_OVERFLOW within the connection budget, or reducing per-request queries.",
            "EXHAUSTED" if exhausted else "saturated", waited, self.status(),
        )


def build_pool_kwargs(dialect_name: str, cfg=None) -> dict:
    """Pool kwargs for create_engine. Only applied to PostgreSQL; SQLite
    (tests/dev fallback) gets none, keeping its default pool."""
    if dialect_name != "postgresql":
        return {}
    cfg = cfg or settings
    return {
        "poolclass": TimedQueuePool,
        "pool_size": max(1, int(cfg.DB_POOL_SIZE)),
        "max_overflow": max(0, int(cfg.DB_MAX_OVERFLOW)),
        "pool_timeout": float(cfg.DB_POOL_TIMEOUT),
        "pool_recycle": int(cfg.DB_POOL_RECYCLE),
        "pool_pre_ping": bool(cfg.DB_POOL_PRE_PING),
    }


def pg_connect_args(url: str, cfg=None) -> dict:
    """psycopg connect args: sslmode (default "require", a ?sslmode= in the
    URL wins) and connect_timeout (DB_CONNECT_TIMEOUT unless the URL sets one,
    so an unreachable database fails in seconds, not the OS TCP timeout)."""
    cfg = cfg or settings
    params = parse_qs(urlparse(url).query)
    args = {"sslmode": (params.get("sslmode") or [None])[0] or "require"}
    timeout = int(getattr(cfg, "DB_CONNECT_TIMEOUT", 0) or 0)
    if "connect_timeout" not in params and timeout > 0:
        args["connect_timeout"] = timeout
    return args


resolved_database_url = resolve_database_url()

if resolved_database_url.startswith("sqlite"):
    engine = create_engine(
        resolved_database_url,
        connect_args={"check_same_thread": False},
    )
else:
    # Default to "require" (unchanged production behavior for the common
    # case of a URL with no explicit sslmode, e.g. a bare Neon connection
    # string) but honor an explicit ?sslmode=... query param when present --
    # confirmed by direct testing that the previous hardcoded connect_args
    # value silently overrode a URL's own ?sslmode=disable rather than
    # erroring, which made a plain (no-SSL) Postgres, such as a CI service
    # container, unreachable no matter what the connection string said.
    engine = create_engine(
        resolved_database_url,
        connect_args=pg_connect_args(resolved_database_url),
        **build_pool_kwargs("postgresql"),
    )


SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


def email_session():
    """The session the email pipeline opens for itself (notification sends, platform settings and branding reads when no
    session was passed). Same as SessionLocal(); a separate name only so the test suite can point the email pipeline,
    and nothing else, at a test's own database (tests/conftest.py)."""
    return SessionLocal()


Base = declarative_base()

def _skip_existing_enum_types() -> None:
    """Prevent 'CREATE TYPE already exists' errors from checkfirst=False.

    Native Postgres ENUM columns register their CREATE TYPE DDL as a
    `before_create` event on `Base.metadata` itself (so a type shared by
    several tables is only ever created once). That means the event fires
    for *every* enum type registered anywhere in the metadata whenever
    create_all runs — not just for tables being created in this call — and
    with checkfirst=False it always re-issues CREATE TYPE unconditionally.
    If a leftover type exists from a prior partial run, that blows up with
    DuplicateObject even though the table list itself was filtered down to
    what's actually missing.

    Setting `create_type = False` directly on a plain `sqlalchemy.Enum`
    column has no effect: that DDL event is bound to the dialect-specific
    impl resolved from `column.type.dialect_impl(dialect)`, which
    SQLAlchemy resolves lazily and caches on the dialect keyed by the
    *original* type instance (`dialect._type_memos`). So instead we force
    that resolution now, across the whole metadata, and mutate the cached
    impl in place before create_all runs.
    """
    if engine.dialect.name != "postgresql":
        return
    with engine.connect() as conn:
        existing_type_names = {
            row[0] for row in conn.execute(text("SELECT typname FROM pg_type WHERE typtype = 'e'"))
        }
    for table in Base.metadata.tables.values():
        for column in table.columns:
            col_type = column.type
            if not getattr(col_type, "native_enum", False) or getattr(col_type, "name", None) not in existing_type_names:
                continue
            impl = col_type.dialect_impl(engine.dialect)
            if isinstance(impl, postgresql.ENUM):
                impl.create_type = False


def _add_missing_columns() -> None:
    """Add any columns that SQLAlchemy models define but are missing from the DB.

    After create_all creates missing tables, this introspects every table that
    ALREADY exists and compares its real columns to the model's columns. Any
    column present in the model but absent in the DB is added via
    ALTER TABLE ... ADD COLUMN.  This handles:
      - columns added to models after the initial table creation
      - partial schema drift (e.g. missing catalog_version_id, actor_role)

    Only called from _initialize_sqlite_dev_schema() — the PostgreSQL branch
    is Alembic-managed now (_verify_postgres_schema_is_migrated() never
    calls this) and is kept here only because SQLite's dev-fallback bootstrap
    still needs the same drift repair Base.metadata.create_all() can't do on
    its own (create_all only creates MISSING TABLES; it never adds columns
    to tables that already exist). The PostgreSQL branch below is dead code
    against a real deployment today, left in place rather than deleted in
    case the SQLite fallback path is ever pointed at a scratch Postgres.

    Performance: (PostgreSQL) uses a single information_schema query to fetch
    ALL existing columns across ALL tables in one round-trip (critical for
    remote DBs like Neon where per-table introspection is prohibitively slow).
    (SQLite) reads each table's columns via PRAGMA table_info — SQLite has no
    information_schema, but the local file makes per-table PRAGMAs cheap.
    """
    if engine.dialect.name not in {"postgresql", "sqlite"}:
        return
    added = 0
    with engine.connect() as conn:
        if engine.dialect.name == "postgresql":
            # Single query: every (table, column) pair that currently exists.
            rows = conn.execute(
                text(
                    "SELECT table_name, column_name "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public'"
                )
            ).fetchall()
            existing = {}
            for table_name, col_name in rows:
                existing.setdefault(table_name, set()).add(col_name)
        else:
            # SQLite: no information_schema — enumerate tables from
            # sqlite_master, then read each table's columns via PRAGMA.
            live_table_names = [
                row[0]
                for row in conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'table'")
                ).fetchall()
            ]
            existing = {}
            for table_name in live_table_names:
                rows = conn.execute(text(f'PRAGMA table_info("{table_name}")')).fetchall()
                existing[table_name] = {row[1] for row in rows}

        for table_name, sa_table in Base.metadata.tables.items():
            if table_name not in existing:
                continue  # table doesn't exist yet; create_all will handle it
            db_cols = existing[table_name]
            for column in sa_table.columns:
                if column.name in db_cols:
                    continue
                # Column is in the model but missing from the DB — add it.
                col_type = column.type.compile(dialect=engine.dialect)
                nullable = "NULL" if column.nullable else "NOT NULL"
                ddl = f"ALTER TABLE {table_name} ADD COLUMN {column.name} {col_type} {nullable}"
                if column.server_default is not None:
                    default_sql = column.server_default.arg
                    if hasattr(default_sql, "text"):
                        default_sql = default_sql.text
                    elif isinstance(default_sql, str):
                        # SQLAlchemy treats plain string server defaults as
                        # literal values; preserve that meaning in ALTER DDL.
                        default_sql = "'" + default_sql.replace("'", "''") + "'"
                    ddl += f" DEFAULT {default_sql}"
                logger.info("Adding missing column: %s", ddl)
                conn.execute(text(ddl))
                added += 1
        conn.commit()
    if added:
        logger.info("Added %d missing column(s) to existing tables.", added)


def initialize_database() -> None:
    """Bootstrap (SQLite dev fallback) or verify (PostgreSQL) the schema.

    SQLite (no BILLING_DATABASE_URL set — a throwaway single-developer file,
    never "real" persisted data): unchanged zero-config bootstrap, exactly
    as before create_all + _add_missing_columns. See
    migrations/create_all/README.md.

    PostgreSQL (every "real" deployment — local docker-compose, staging,
    production): schema lifecycle is owned by Alembic, not this function
    (see backend/alembic/, docs/DATABASE_MIGRATION_GUIDE.md). We no longer
    create_all/ALTER a Postgres database implicitly at app startup — that
    silently patched schema drift instead of surfacing it, which is exactly
    what a migration framework exists to prevent. This function now only
    verifies the schema looks migrated and fails loudly with actionable
    guidance if it doesn't (caught by main.py's lifespan the same way a
    connectivity failure already is: the app starts in degraded 503 mode
    until the database is reachable/migrated, rather than crashing outright).
    """
    if engine.dialect.name == "sqlite":
        _initialize_sqlite_dev_schema()
    else:
        _verify_postgres_schema_is_migrated()


def _initialize_sqlite_dev_schema() -> None:
    """Create any tables that don't exist yet (create_all), then add missing columns.

    `create_all`'s default `checkfirst=True` issues one existence-check
    round trip per table (~60+ on this schema); we do a single bulk lookup
    via the inspector instead, then create only what's missing with
    `checkfirst=False` so no further per-table checks happen.

    After create_all, ``_add_missing_columns`` adds any columns that
    SQLAlchemy models define but are absent from the live DB. This handles
    schema drift (e.g. columns added to models after the original table
    creation) without requiring a full migration framework — acceptable
    here because this is always a disposable local SQLite file, not data
    that needs a reviewable, reversible migration history.
    """
    try:
        existing_tables = set(inspect(engine).get_table_names())
        missing_tables = [
            table for table in Base.metadata.tables.values()
            if table.name not in existing_tables
        ]
        if missing_tables:
            _skip_existing_enum_types()
            Base.metadata.create_all(bind=engine, tables=missing_tables, checkfirst=False)
            logger.info("Database tables initialized successfully (%d created).", len(missing_tables))
        else:
            logger.info("Database schema already up to date; skipped create_all.")
        _add_missing_columns()
    except exc.SQLAlchemyError as exc_info:
        logger.error("Database initialization failed: %s", exc_info)
        raise


def _verify_postgres_schema_is_migrated() -> None:
    """Fail fast, with actionable guidance, if Postgres hasn't been Alembic-migrated.

    Deliberately does NOT create or alter any table. A missing
    `alembic_version` table means `alembic upgrade head` (fresh env) or
    `alembic stamp head` (a pre-existing database whose schema already
    matches the baseline — see docs/DATABASE_MIGRATION_GUIDE.md) has never
    been run against this database.
    """
    existing_tables = set(inspect(engine).get_table_names())
    if "alembic_version" not in existing_tables:
        raise RuntimeError(
            "This PostgreSQL database has not been migrated with Alembic "
            "(no 'alembic_version' table found). Run `alembic upgrade head` "
            "(fresh database) or `alembic stamp head` (existing database "
            "whose schema already matches the baseline) from backend/ "
            "before starting the app. See docs/DATABASE_MIGRATION_GUIDE.md. "
            "Never run create_all against a shared/production database."
        )
    model_table_names = {table.name for table in Base.metadata.tables.values()}
    missing = sorted(model_table_names - existing_tables)
    if missing:
        logger.warning(
            "Postgres schema is Alembic-managed but missing %d table(s) the "
            "models define: %s. Run `alembic upgrade head` to apply pending "
            "migrations.",
            len(missing), missing,
        )

    # Column-level drift: create_all only ever created MISSING TABLES and never
    # added COLUMNS to tables that already exist, so a table can be present while
    # a column a running code path needs is absent (e.g. a column added by a later
    # migration). Because the alembic_version table is stamped, a not-yet-applied
    # migration is otherwise invisible at startup — surface it loudly here instead
    # of failing on first use with an opaque ProgrammingError. Warning-only (like
    # the missing-table check) so a benign extra model column never blocks boot.
    # One information_schema round trip (not get_columns per table) keeps this
    # cheap even against a remote pooler.
    missing_columns: dict[str, list[str]] = {}
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema = current_schema()"
                )
            ).fetchall()
        present_by_table: dict[str, set[str]] = {}
        for table_name, column_name in rows:
            present_by_table.setdefault(table_name, set()).add(column_name)
        for table in Base.metadata.tables.values():
            if table.name not in existing_tables:
                continue
            absent = sorted(
                {col.name for col in table.columns}
                - present_by_table.get(table.name, set())
            )
            if absent:
                missing_columns[table.name] = absent
    except exc.SQLAlchemyError:
        logger.warning("Could not introspect columns to verify schema drift; skipping.")
    if missing_columns:
        logger.warning(
            "Postgres schema is Alembic-managed but %d table(s) are missing "
            "column(s) the models define: %s. Run `alembic upgrade head` to apply "
            "pending migrations before relying on the affected features.",
            len(missing_columns), missing_columns,
        )

    if not missing and not missing_columns:
        logger.info(
            "Postgres schema verified: Alembic-managed and up to date (%d tables).",
            len(existing_tables),
        )


# Safety net for the manually-applied migrations in backend/migrations/ (27
# hand-written scripts, superseded-but-still-real for a database that
# predates the Alembic chain) — a small, explicit, hand-maintained list of
# (table, column) pairs that CURRENTLY-RUNNING code paths actively depend
# on. Deliberately not inferred from the ORM models: not every model column
# maps to a manual migration, and an automatic model-vs-DB diff would flag
# every future/optional column too, defeating the "loud but rare" point of
# this check. Add an entry here only when a code path added in this
# codebase's history would misbehave (not just look incomplete) without it.
CRITICAL_COLUMNS: list[tuple[str, str, str, str]] = [
    # (table, column, migration script that introduced it, why current code needs it)
    (
        "reconciliation_runs", "plane",
        "add_reconciliation_run_plane_column.py",
        "REC-01 (super_admin/router.py) filters ReconciliationRun.plane == 'plane2'",
    ),
    (
        "commercial_accounts", "stripe_customer_id",
        "add_commercial_account_stripe_customer_id_column.py",
        "platform_stripe_service.get_or_create_customer reads/writes this column",
    ),
    (
        "platform_invoices", "public_token",
        "add_platform_invoice_public_token_column.py",
        "the public Stripe checkout endpoint (platform_stripe_router.py) routes by public_token",
    ),
    (
        "commercial_subscriptions", "trial_ends_at",
        "add_commercial_subscription_trial_ends_at_column.py",
        "trial-eligibility/recovery-window checks in commercial subscription service",
    ),
    (
        "commercial_subscriptions", "converted_at",
        "add_commercial_subscription_converted_at_column.py",
        "trial_conversion_service stamps converted_at on trial->paid conversion",
    ),
    (
        "platform_audit_logs", "actor_role",
        "add_platform_audit_log_columns.py",
        "PlatformAuditService.log writes actor_role on every platform audit entry",
    ),
    (
        "invoices", "seller_entity_id",
        "alembic/versions/a7c4e1b9d3f0_tax_phase0_seller_entities_precision.py",
        "ZB-TAX-ARCH-001: InvoiceService assigns the issuing seller legal entity on create/finalize",
    ),
    (
        "invoices", "tax_date",
        "alembic/versions/a7c4e1b9d3f0_tax_phase0_seller_entities_precision.py",
        "ZB-TAX-ARCH-001: InvoiceService stamps the tax point date at issuance",
    ),
    (
        "quotations", "seller_entity_id",
        "alembic/versions/c5e2d8a4b7f1_tax_phase2_policy_activation_context.py",
        "ZB-TAX-ARCH-001 Phase 2: QuoteService assigns the issuing seller legal entity on create",
    ),
    (
        "quotations", "tax_context_status",
        "alembic/versions/c5e2d8a4b7f1_tax_phase2_policy_activation_context.py",
        "ZB-TAX-ARCH-001 Phase 2: classification approvals mark open quotes STALE",
    ),
    (
        "quotations", "tax_classification_version",
        "alembic/versions/c5e2d8a4b7f1_tax_phase2_policy_activation_context.py",
        "ZB-TAX-ARCH-001 Phase 2: Quotation model column (classification version a quote was built on)",
    ),
    (
        "invoices", "tax_quote_id",
        "alembic/versions/d7a3f9c2e8b6_tax_phase3a_governed_quotes.py",
        "ZB-TAX-ARCH-001 Phase 3a: the governed issuance gate links the committed tax quote",
    ),
    (
        "tax_quotes", "rounding_mode",
        "alembic/versions/e4b8c1d6f2a9_tax_phase3b_rounding_and_packs.py",
        "ZB-TAX-ARCH-001 Phase 3b: every governed quote records its engine-declared rounding mode",
    ),
    (
        "tax_rule_pack_versions", "rounding_mode",
        "alembic/versions/e4b8c1d6f2a9_tax_phase3b_rounding_and_packs.py",
        "ZB-TAX-ARCH-001 Phase 3b: the rule-pack registry records each pack's declarations",
    ),
    (
        "tax_provider_outbox", "idempotency_key",
        "alembic/versions/f2c7a9e1b4d3_tax_phase4a_provider_outbox.py",
        "ZB-TAX-ARCH-001 Phase 4a-1: provider issuance runs through the transactional outbox",
    ),
    (
        "tax_provider_outbox", "verified_at",
        "alembic/versions/a8d3e6f1c9b2_tax_phase4a_fixes.py",
        "ZB-TAX-ARCH-001 Phase 4a-1 fixes: unverified commits are verified by reconciliation",
    ),
    (
        "tax_quotes", "supply_address",
        "alembic/versions/a8d3e6f1c9b2_tax_phase4a_fixes.py",
        "ZB-TAX-ARCH-001 Phase 4a-1 fixes: the quote records its place-of-supply address",
    ),
    (
        "customer_tax_addresses", "line1",
        "alembic/versions/a8d3e6f1c9b2_tax_phase4a_fixes.py",
        "ZB-TAX-ARCH-001 Phase 4a-1 fixes: street line of the buyer's tax address",
    ),
    (
        "entity_tax_activations", "provider_connection_id",
        "alembic/versions/b5e9d2c7a4f1_tax_phase4a2_connections.py",
        "ZB-TAX-ARCH-001 Phase 4a-2: provider activations reference an approved connection",
    ),
    (
        "tax_quotes", "provider_connection_id",
        "alembic/versions/b5e9d2c7a4f1_tax_phase4a2_connections.py",
        "ZB-TAX-ARCH-001 Phase 4a-2: provider quotes record the connection that computed them",
    ),
    (
        "tax_provider_outbox", "reference_transaction_id",
        "alembic/versions/b5e9d2c7a4f1_tax_phase4a2_connections.py",
        "ZB-TAX-ARCH-001 Phase 4a-2: corrections reference the original provider transaction",
    ),
    (
        "customer_exemption_certificates", "evidence_file_id",
        "alembic/versions/b5e9d2c7a4f1_tax_phase4a2_connections.py",
        "ZB-TAX-ARCH-001 Phase 4a-2: certificate evidence documents",
    ),
    (
        "tax_quotes", "exemption_claims",
        "alembic/versions/c7f3a1d9e5b2_tax_phase4c_us_addresses.py",
        "ZB-TAX-ARCH-001 Phase 4c: exemption certificates claimed on a quote",
    ),
    (
        "tax_address_resolutions", "dataset_version",
        "alembic/versions/d2b8e4f6a1c3_tax_phase4c_supply_staleness_pseudonym.py",
        "ZB-TAX-ARCH-001 Phase 4c: the resolver dataset an address resolution came from",
    ),
    (
        "tax_provider_connections", "credential_store",
        "alembic/versions/e5c1a7b3d9f4_tax_phase4d0_secret_manager.py",
        "ZB-TAX-ARCH-001 Phase 4d-0: which secret store holds a provider credential",
    ),
    (
        "tax_provider_connections", "credential_destroy_through",
        "alembic/versions/f7a2c4e6b8d1_tax_phase4d0_secret_housekeeping.py",
        "ZB-TAX-ARCH-001 Phase 4d-0: revoked credential versions awaiting destruction",
    ),
    (
        "tax_manual_resolution_requests", "resolution_id",
        "alembic/versions/b8e2d4f6a0c3_tax_phase4d_manual_resolution.py",
        "ZB-TAX-ARCH-001 Phase 4d: two-person manual address resolutions",
    ),
    (
        "tax_source_monitors", "next_check_due",
        "alembic/versions/b6e0a4c8d2f9_tax_phase8_source_monitoring.py",
        "ZB-TAX-ARCH-001 Phase 8: source change detection",
    ),
    (
        "tax_quotes", "decision_facts",
        "alembic/versions/a5d9f3b7c1e8_tax_phase8_retro_analysis.py",
        "ZB-TAX-ARCH-001 Phase 8: commit-time facts for retroactive analysis",
    ),
    (
        "tax_retro_results", "inputs_hash",
        "alembic/versions/a5d9f3b7c1e8_tax_phase8_retro_analysis.py",
        "ZB-TAX-ARCH-001 Phase 8: retroactive analysis results",
    ),
    (
        "tax_rule_pack_versions", "code_version",
        "alembic/versions/f4c8e2a6b9d1_tax_phase8_rollback.py",
        "ZB-TAX-ARCH-001 Phase 8: emergency rollback",
    ),
    (
        "tax_rule_pack_versions", "valid_from",
        "alembic/versions/e3b7d9f1a2c4_tax_phase8_scheduled_activation.py",
        "ZB-TAX-ARCH-001 Phase 8: effective-dated rule packs",
    ),
    (
        "tax_market_availability_versions", "activate_at",
        "alembic/versions/e3b7d9f1a2c4_tax_phase8_scheduled_activation.py",
        "ZB-TAX-ARCH-001 Phase 8: scheduled activation",
    ),
    (
        "tax_quotes", "rule_pack_version_id",
        "alembic/versions/d2a6c8e4f1b7_tax_phase8_rule_pack_integrity.py",
        "ZB-TAX-ARCH-001 Phase 8: quote rule-pack provenance",
    ),
    (
        "tax_rule_pack_versions", "code_hash",
        "alembic/versions/d2a6c8e4f1b7_tax_phase8_rule_pack_integrity.py",
        "ZB-TAX-ARCH-001 Phase 8: rule-pack code hash",
    ),
    (
        "tax_remediation_batches", "evidence_sha256",
        "alembic/versions/c1f5d7b9e2a4_tax_phase7_remediation.py",
        "ZB-TAX-ARCH-001 Phase 7: remediation batches",
    ),
    (
        "tax_anomaly_runs", "markets",
        "alembic/versions/b9e4c6a8d3f5_tax_phase7_anomaly_runs.py",
        "ZB-TAX-ARCH-001 Phase 7: anomaly runs",
    ),
    (
        "tax_regression_reports", "baseline_ref",
        "alembic/versions/a8d3b5f7c2e4_tax_phase7_regression_reports.py",
        "ZB-TAX-ARCH-001 Phase 7: regression reports",
    ),
    (
        "tax_shadow_comparisons", "cause",
        "alembic/versions/f7c2a9d4e1b3_tax_phase7_shadow_compare.py",
        "ZB-TAX-ARCH-001 Phase 7: shadow compare",
    ),
    (
        "super_admin_mfa", "reset_requested_by",
        "alembic/versions/e6b1d3f5a7c9_tenant_mfa_reset.py",
        "ZB-TAX-ARCH-001 Phase 5d: two-person tenant MFA reset",
    ),
    (
        "tax_provider_connections", "mode_change_to",
        "alembic/versions/d4a8c2e6f1b9_tax_phase5c_connection_mode_change.py",
        "ZB-TAX-ARCH-001 Phase 5c: governed connection mode change",
    ),
    (
        "entity_tax_registrations", "evidence_file_id",
        "alembic/versions/c9f1e3a5b7d2_tax_phase5b_obligation_evidence.py",
        "ZB-TAX-ARCH-001 Phase 5b: registration and legal-basis evidence documents",
    ),
]


def verify_critical_columns_present(bind=None) -> None:
    """Detect (never repair) a database that's missing a column the
    currently-running code actively depends on, and fail startup loudly.

    This is stricter than _verify_postgres_schema_is_migrated()'s missing
    *table* check just above, which main.py's lifespan swallows into a
    503-degraded start — a DB that hasn't connected/migrated at all yet is
    a tolerated, transient state. A table that exists but is missing a
    column the code touches is not transient: every request touching that
    column will misbehave in a confusing way rather than cleanly 503. So
    this is called from lifespan OUTSIDE the try/except around
    initialize_database(), mirroring the existing BILLING_SECRET_KEY /
    MFA_ENCRYPTION_KEY checks there (logger.critical + raise SystemExit) —
    a stale-schema deploy is worse than a slow-to-connect database.

    Never runs the migration itself (these are explicitly manual/reviewed
    scripts) and never flags a column that isn't on CRITICAL_COLUMNS above,
    so a database that's ahead of this list (newer columns not yet added
    here) can never false-positive.
    """
    try:
        inspector = inspect(bind or engine)
        existing_tables = set(inspector.get_table_names())
    except Exception as exc_info:
        # Can't even connect — the existing "DB unreachable at boot" case,
        # already logged/tolerated by initialize_database()'s own try/except
        # in main.py. Don't duplicate or escalate that here.
        logger.warning("Could not verify critical columns (database unreachable?): %s", exc_info)
        return

    columns_by_table: dict[str, set[str]] = {}
    for table, column, script, reason in CRITICAL_COLUMNS:
        if table not in existing_tables:
            # The table itself doesn't exist -- that's the missing-table
            # case _verify_postgres_schema_is_migrated() already warns
            # about (same root cause: DB never migrated at all). Don't pile
            # a second, more alarming error on top of the same condition.
            continue
        if table not in columns_by_table:
            columns_by_table[table] = {c["name"] for c in inspector.get_columns(table)}
        if column not in columns_by_table[table]:
            logger.critical(
                "CRITICAL: column '%s.%s' is missing from the connected database, but "
                "running code depends on it (%s). Run migration script "
                "backend/migrations/%s (or apply the equivalent schema change) before "
                "starting this application.",
                table, column, reason, script,
            )
            raise SystemExit(
                f"Missing required database column: {table}.{column}. "
                f"Run backend/migrations/{script} — see docs/DATABASE_MIGRATION_GUIDE.md."
            )
    logger.info("Critical-column safety net: all %d tracked column(s) present.", len(CRITICAL_COLUMNS))


# True when the engine's pool verifies a connection at checkout (pool_pre_ping),
# so get_db() need not send its own SELECT 1.
_PING_ON_CHECKOUT = bool(getattr(getattr(engine, "pool", None), "_pre_ping", False))


def get_db():
    """Yield a database session per request.

    Hardened against transient connectivity failures (the documented
    intermittent Neon DNS resolution issue, ISS-012): one short retry rides
    out a blip, and a persistent failure raises ServiceUnavailableException
    (503, retryable) instead of an opaque 500 that looks like a code bug."""
    import time as _time

    from app.core.exceptions import ServiceUnavailableException

    db = None
    for attempt in range(2):
        try:
            db = SessionLocal()
            # Fail fast if the connection itself is down (e.g. DNS), so the
            # retry/503 path triggers here rather than mid-query in a router.
            # With pool_pre_ping on, checking the connection out already pings
            # it (and replaces a dead one), so an extra SELECT 1 would be a
            # second round trip to the database on every request.
            if _PING_ON_CHECKOUT:
                db.connection()
            else:
                db.execute(text("SELECT 1"))
            break
        except exc.OperationalError as err:
            if db is not None:
                db.close()
                db = None
            # Retry once for a quick blip (e.g. a DNS hiccup fails instantly);
            # a connect *timeout* would just wait the whole timeout again.
            if attempt == 0 and "timeout" not in str(getattr(err, "orig", err)).lower():
                _time.sleep(0.5)
                continue
            raise ServiceUnavailableException(
                "Database temporarily unreachable. Please try again shortly."
            )
    try:
        yield db
    finally:
        if db is not None:
            db.close()


def check_connection() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


# ── Model registration ─────────────────────────────────────────────────────
# Imported LAST (after every helper is defined) so that the billing
# sub-package __init__ files — which eagerly import their routers, which in
# turn import get_db/SessionLocal from app.database — never see this module
# in a partially-initialized state. The standalone platform owns exactly
# these modules; nothing from the old platform (hr / employee / comply /
# insights / time / payroll) is imported at runtime.
import app.modules.auth.models  # noqa: F401,E402
import app.modules.organizations.models  # noqa: F401,E402
import app.modules.super_admin.models  # noqa: F401,E402
import app.modules.commercial.models  # noqa: F401,E402
import app.modules.billing.models  # noqa: F401,E402
import app.modules.tax.models  # noqa: F401,E402 — ZB-TAX-ARCH-001 tenant tax domain
import app.modules.tax.registry_models  # noqa: F401,E402 — ZB-TAX-ARCH-001 global reference registry (non-tenant)
import app.modules.tax.policy_models  # noqa: F401,E402 — ZB-TAX-ARCH-001 market availability + tax codes (non-tenant)
import app.modules.tax.quote_models  # noqa: F401,E402 — ZB-TAX-ARCH-001 governed quotes / snapshots (tenant)
import app.modules.tax.provider_models  # noqa: F401,E402 — ZB-TAX-ARCH-001 provider outbox (tenant) + circuits/heartbeats
import app.modules.tax.shadow_models  # noqa: F401,E402
import app.modules.tax.regression_models  # noqa: F401,E402
import app.modules.tax.anomaly_models  # noqa: F401,E402
import app.modules.tax.remediation_models  # noqa: F401,E402 — ZB-TAX-ARCH-001 Phase 7 remediation (tenant) — ZB-TAX-ARCH-001 Phase 7 anomaly runs (aggregate) — ZB-TAX-ARCH-001 Phase 7 regression reports — ZB-TAX-ARCH-001 Phase 7 shadow compare
import app.modules.tax.retro_models  # noqa: F401,E402  Phase 8 PR 4: retroactive analysis
import app.modules.tax.source_monitor_models  # noqa: F401,E402  Phase 8 PR 5: source monitoring
import app.modules.tax.certification_models  # noqa: F401,E402  P0-10: certification register (platform, non-tenant)
import app.modules.super_admin.staff_invite_models  # noqa: F401,E402  Invite Zoiko staff (platform, maker-checker)
import app.modules.super_admin.role_change_models  # noqa: F401,E402  Pending grants of sensitive platform roles (maker-checker)
import app.modules.tax.ops_baseline_models  # noqa: F401,E402  T4: ops baseline samples, accepted thresholds, alert state (platform)
import app.modules.tax.tenant_migration  # noqa: F401,E402  Part 3 (17 Dec 2026): legacy to governed tax migration records (tenant)
import app.modules.zoikosuite.models  # noqa: F401,E402  ZoikoSuite integration records (Billing side only)
import app.modules.tax.operation_models  # noqa: F401,E402  P1-3: persisted finalize operations (tenant)
import app.modules.tax.einvoice_models  # noqa: F401,E402  P1-5: India e-invoice obligations and records (tenant)
import app.modules.billing.debit_note_models  # noqa: F401,E402  P1-6: debit notes and document number series (tenant)
import app.modules.billing.document_snapshot_models  # noqa: F401,E402  item 358: details kept with each issued document (tenant)
import app.modules.tax.uk_tax_point_models  # noqa: F401,E402  spec v2.0 section 5: confirmed UK tax points and their slices (tenant)
import app.modules.billing.accounting_export_models  # noqa: F401,E402  P1-7: accounting export batches and records (tenant)
import app.modules.billing.stripe_reconciliation_models  # noqa: F401,E402  P1-8: Account Links and payout reconciliation (tenant)
import app.modules.tax.verification_models  # noqa: F401,E402  P1-9: authority lookup attempts (tenant rows, counts only to Super Admin)
import app.modules.tax.source_licence_models  # noqa: F401,E402  P2-1: source licence records (platform, non-tenant)
import app.modules.tax.stripe_tax_comparator  # noqa: F401,E402  P2-6: Stripe Tax comparator results (tenant rows, counts only to Super Admin)
import app.modules.tax.fx_models  # noqa: F401,E402  P1-1: statutory FX policy and rates (platform, non-tenant)
import app.modules.tax.provider_issuance  # noqa: F401,E402 — registers the locked-draft guard (issuing via provider)
import app.modules.chatbot.models  # noqa: F401,E402 — 28-table AI assistant schema
import app.modules.notifications.models  # noqa: F401,E402 — ZB-* email pipeline foundation
import app.services.email_foundation.models  # noqa: F401,E402 — Email System Foundation Infrastructure

