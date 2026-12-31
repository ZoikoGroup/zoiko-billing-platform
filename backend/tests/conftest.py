"""
tests/conftest.py
------------------
Minimal pytest fixtures for backend regression tests.

Every test runs against a fresh, isolated in-memory SQLite database created
via Base.metadata.create_all() for that single test only — never against
BILLING_DATABASE_URL (Neon/Postgres). This is the smallest infrastructure
needed to exercise real PaymentService/InvoiceService code paths without any
risk of touching shared or production tenant data.

Factory helpers here create only the columns each test actually needs;
everything else is left to its model-level default.
"""
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.config import settings as _settings

# Never run against a remote database (see tests/_db_guard.py). Must happen
# before app.database is imported: that is what creates the engine.
from tests._db_guard import require_local_database

require_local_database(_settings.BILLING_DATABASE_URL)

from app.database import Base


def _unset(value) -> bool:                       # empty or an unfilled .env.example placeholder
    value = (value or "").strip()
    return not value or (value.startswith("<") and value.endswith(">"))


if _unset(_settings.TAX_PROVIDER_ENCRYPTION_KEY):
    from cryptography.fernet import Fernet as _Fernet

    _settings.TAX_PROVIDER_ENCRYPTION_KEY = _Fernet.generate_key().decode()   # test-only, per session

if _unset(_settings.TAX_IDENTIFIER_ENCRYPTION_KEY):
    from cryptography.fernet import Fernet as _Fernet2

    _settings.TAX_IDENTIFIER_ENCRYPTION_KEY = _Fernet2.generate_key().decode()   # test-only, per session
if _unset(_settings.TAX_IDENTIFIER_HASH_KEY):
    import secrets as _secrets

    _settings.TAX_IDENTIFIER_HASH_KEY = _secrets.token_urlsafe(32)               # test-only, per session
if _unset(_settings.TAX_PROVIDER_PSEUDONYM_KEY):
    _settings.TAX_PROVIDER_PSEUDONYM_KEY = "test-pseudonym-key-per-session"     # test-only
from app.modules.organizations.models import Organization
from app.modules.billing.models import (
    BillingCustomer,
    BillingPeriod,
    BillingSubscriptionStatus,
    Contract,
    ContractStatus,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    Payment,
    PaymentStatus,
    PaymentType,
    PlanCategory,
    QuoteStatus,
    Quotation,
    QuotationItem,
    Subscription,
    SubscriptionPlan,
    TaxApplicability,
    TaxRate,
    TaxType,
)


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture(autouse=True)
def _background_session_follows_test_db(request, monkeypatch):
    """For every test that uses db_session, the email pipeline's own session (app.database.email_session) opens on that
    test's database, so its send and log rows land next to the test's organisations. Only the email pipeline: patching
    app.database.SessionLocal for every test made other own-session readers (rollout flags, role-alignment counters)
    close sessions on the test's shared in-memory connection, which rolled back the test's flushed rows. The bind is
    resolved here, in the test's own thread (pytest's fixture lookup is not thread-safe, and a lazy lookup from worker
    threads broke the PostgreSQL worker race test). Tests without db_session keep the real session."""
    if "db_session" not in request.fixturenames:
        return
    bind = request.getfixturevalue("db_session").get_bind()
    factory = sessionmaker(bind=bind, autoflush=False, autocommit=False)
    monkeypatch.setattr("app.database.email_session", lambda: factory())


@pytest.fixture()
def background_session_on_test_db(db_session, monkeypatch):
    """The notification pipeline sends in its OWN session (app.database.SessionLocal), like a real background task. Under
    pytest that session would point at BILLING_DATABASE_URL (the CI Postgres), where the test's rows (organisations, send
    rows) do not exist, so every log row it writes fails its foreign key. Point it at the test's own database instead."""
    monkeypatch.setattr("app.database.SessionLocal", sessionmaker(bind=db_session.get_bind(), autoflush=False, autocommit=False))


def count_queries(db):
    """Context manager yielding a {"n": int} counter of SELECT statements
    issued against `db`'s bind while the block runs — the N+1-audit
    regression tool (Task 5). Originally a private helper duplicated in
    test_credit_note_relations_query_count.py; promoted here so every
    query-count regression test shares one implementation.

    Usage:
        with count_queries(db_session) as counter:
            repo.list_paginated(...)
        assert counter["n"] <= 2
    """
    counter = {"n": 0}
    engine = db.get_bind()

    def _before(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().lower().startswith("select"):
            counter["n"] += 1

    event.listen(engine, "before_cursor_execute", _before)

    class _Guard:
        def __enter__(self):
            return counter

        def __exit__(self, *exc):
            event.remove(engine, "before_cursor_execute", _before)
            return False

    return _Guard()


from app.modules.billing.services.exchange_rate_service import ExchangeRateService as _FxService

# The real methods, kept so a test of the HTTP code itself (with httpx faked, no network) can put them back.
_REAL_FX_METHODS = {name: getattr(_FxService, name) for name in ("_fetch_live_rate", "_fetch_all_rates")}


def pytest_configure(config):
    config.addinivalue_line("markers", "real_organization_numbers: test numbers (GB123456789) are refused unless the organization is a test one (item 381).")
    config.addinivalue_line("markers", "first_invoice_email: the test lets the first-invoice email go out (item 376); it is off in every other test.")
    config.addinivalue_line(
        "markers",
        "live_fx: the test may call the live exchange-rate provider (open.er-api.com). No test uses this today.",
    )
    _build_openapi_on_a_big_stack()


def _build_openapi_on_a_big_stack():
    """T3 (22 Dec 2026): the IDOR and route-coverage sweeps call app.openapi(), which builds the schema of every route and
    model recursively. On Windows the main thread has a small native stack (1 MB) and a very large app can overflow it
    ("stack overflow" crash, no Python traceback). The first build now runs on a worker thread with a big stack; FastAPI
    caches the result, so every later call is the plain cached read. Tests only: no product code changes."""
    import threading

    from fastapi import FastAPI

    original = FastAPI.openapi
    if getattr(original, "_big_stack", False):
        return

    def openapi(self):
        if self.openapi_schema is not None:
            return self.openapi_schema
        box = {}

        def run():
            try:
                box["value"] = original(self)
            except BaseException as exc:             # noqa: BLE001 - re-raised on the calling thread
                box["error"] = exc

        previous = threading.stack_size()
        try:
            threading.stack_size(256 * 1024 * 1024)
        except (ValueError, RuntimeError):
            return original(self)                    # this platform refuses a custom size: behave as before
        try:
            worker = threading.Thread(target=run, name="openapi-build")
            worker.start()
            worker.join()
        finally:
            threading.stack_size(previous)
        if "error" in box:
            raise box["error"]
        return box["value"]

    openapi._big_stack = True
    FastAPI.openapi = openapi


@pytest.fixture(scope="session", autouse=True)
def _organizations_may_use_test_numbers():
    """Item 381: the made-up organizations here use the test numbers (GB123456789), so each counts as a test organization.
    For the whole run, because a module fixture builds its organization before any per-test fixture. Gives the real function."""
    from app.core import company_numbers

    real = company_numbers.is_test_organization
    company_numbers.is_test_organization = lambda db, organization_id: True
    yield real
    company_numbers.is_test_organization = real


@pytest.fixture(autouse=True)
def _the_real_number_rule(request, monkeypatch, _organizations_may_use_test_numbers):
    """The rule itself is tested in test_company_numbers_381.py (marker `real_organization_numbers`)."""
    if request.node.get_closest_marker("real_organization_numbers") is not None:
        monkeypatch.setattr("app.core.company_numbers.is_test_organization", _organizations_may_use_test_numbers)


@pytest.fixture(autouse=True)
def _no_first_invoice_email(request, monkeypatch):
    """Item 376: every test organization issues its "first invoice", and tests that read the last email expect their own one.
    test_signup_and_subscription_376_379.py turns it on (marker `first_invoice_email`)."""
    if request.node.get_closest_marker("first_invoice_email") is None:
        monkeypatch.setattr("app.modules.billing.services.first_invoice.tell_once", lambda *a, **k: False)


@pytest.fixture(autouse=True)
def _no_live_fx_calls_in_tests(request, monkeypatch):
    """Backlog BACKLOG-FX-TESTS-MOCK (18 Dec 2026): a test must never reach open.er-api.com. Both methods that make
    the HTTP call raise, so a test that depends on a live rate fails loudly instead of using the network. Give the
    test a saved rate (a BillingConfiguration row) or patch the method with a fake that returns a fixed Decimal.
    A test patches these two methods itself with its own monkeypatch (that wins over this one). A test that really
    needs the provider carries @pytest.mark.live_fx; none does."""
    if request.node.get_closest_marker("live_fx"):
        yield
        return
    from app.modules.billing.services.exchange_rate_service import ExchangeRateService

    def _blocked(*args, **kwargs):
        raise RuntimeError("live FX call in a test")

    monkeypatch.setattr(ExchangeRateService, "_fetch_live_rate", _blocked)
    monkeypatch.setattr(ExchangeRateService, "_fetch_all_rates", _blocked)
    yield


@pytest.fixture()
def fixed_fx_rate(monkeypatch):
    """A test that creates credit notes (or anything else that converts a document currency to the organisation's
    base currency through ExchangeRateService.get_rate) gets a fixed Decimal rate of 1 instead of the live provider.
    Used module-wide with `pytestmark = pytest.mark.usefixtures("fixed_fx_rate")`. The amounts these tests assert are
    tax and rounding behaviour, not the conversion, so a rate of 1 changes none of them. _fetch_all_rates stays blocked.

    A rate of 1 means these tests do NOT prove currency conversion. Conversion stays covered by the FX tests that
    put the real methods back with real_fx_methods (for example test_automatic_live_rate_cache_write_is_audited)
    and by tests/test_exchange_rate_background_refresh.py and test_tax_fx_policy.py."""
    from datetime import datetime, timezone
    from decimal import Decimal

    def _fixed(self, config, from_currency, to_currency):
        return Decimal("1"), "live_api", datetime.now(timezone.utc)

    monkeypatch.setattr(_FxService, "_fetch_live_rate", _fixed)


@pytest.fixture()
def real_fx_methods(monkeypatch):
    """For a test of ExchangeRateService's own HTTP code: it puts the real methods back, so the test MUST fake
    httpx.Client itself (as test_automatic_live_rate_cache_write_is_audited does). It still never reaches the network."""
    for name, real in _REAL_FX_METHODS.items():
        monkeypatch.setattr(_FxService, name, real)


@pytest.fixture(autouse=True)
def _rollout_cache_is_empty_and_never_reads_the_database():
    """Rollout controls (17 Dec 2026): with nothing set the mode comes from the environment and code defaults. The
    in-memory test database has ONE connection, so a rollout read that closes its own session would roll back the
    test's open transaction (production reads on its own connection). Tests of the console invalidate the cache."""
    import time

    from app.core import rollout

    now = time.monotonic()                                      # "read just now, nothing stored": also the last known values (384)
    rollout._cache.update(at=now + 10 ** 9, loaded_at=now, rows={})
    yield
    rollout.invalidate()


@pytest.fixture(autouse=True)
def _regression_gate_off_by_default():
    """ZB-TAX-ARCH-001 Phase 7 PR 2: approving a rule pack or staged rate needs
    a current regression report (TAX_REGRESSION_REQUIRED, on in every
    deployment). Most tests exercise other approval rules, so it is off here;
    tests/test_tax_phase7_regression.py turns it on and proves the gate."""
    from app.config import settings

    original = settings.TAX_REGRESSION_REQUIRED
    settings.TAX_REGRESSION_REQUIRED = False
    yield
    settings.TAX_REGRESSION_REQUIRED = original


@pytest.fixture(autouse=True)
def _retro_preview_gate_off_by_default():
    """ZB-TAX-ARCH-001 Phase 8 PR 4: a rate or pack version covering past dates
    needs a current retroactive analysis preview (TAX_RETRO_PREVIEW_REQUIRED, on
    in every deployment). Fixture worlds publish past-dated rates, so it is off
    here; tests/privacy/test_tax_phase8_retro.py (and the PR 2 retroactive
    test) turn it on and prove the gate."""
    from app.config import settings

    original = settings.TAX_RETRO_PREVIEW_REQUIRED
    settings.TAX_RETRO_PREVIEW_REQUIRED = False
    yield
    settings.TAX_RETRO_PREVIEW_REQUIRED = original


@pytest.fixture(autouse=True)
def _retention_gate_off_by_default():
    """ZB-TAX-ARCH-001 Phase 8 PR 3: publishing a rule pack needs it in
    rule_packs/retention.json (TAX_RULE_PACK_RETENTION_REQUIRED, on in every
    deployment). Test packs aren't listed, so it is off here;
    tests/privacy/test_tax_phase8_rollback.py turns it on and proves the gate."""
    from app.config import settings

    original = settings.TAX_RULE_PACK_RETENTION_REQUIRED
    settings.TAX_RULE_PACK_RETENTION_REQUIRED = False
    yield
    settings.TAX_RULE_PACK_RETENTION_REQUIRED = original


@pytest.fixture(autouse=True)
def _force_step_up_enforced():
    """MFA_STEP_UP_BYPASS is a developer convenience read from .env, so a
    developer who turns it on locally would otherwise silently stop running
    the assertions that prove step-up is enforced — the security tests would
    pass vacuously on exactly the machine most likely to be misconfigured.
    Tests therefore always exercise the enforced path; a test that wants the
    bypass opts in by patching the flag itself."""
    from app.config import settings

    original = settings.MFA_STEP_UP_BYPASS
    settings.MFA_STEP_UP_BYPASS = False
    yield
    settings.MFA_STEP_UP_BYPASS = original


@pytest.fixture(autouse=True)
def _mfa_switches_on():
    """MFA is OFF by default in the product (23 Dec 2026: TENANT_MFA_ENABLED / SUPER_ADMIN_MFA_REQUIRED default false). The MFA,
    step-up and approval tests prove the controls when MFA is ON, so every test starts with both switches on; a test of the
    off-by-default or off mode patches the settings itself (tests/privacy/test_mfa_switches.py)."""
    from app.config import settings

    original = (settings.TENANT_MFA_ENABLED, settings.SUPER_ADMIN_MFA_REQUIRED)
    settings.TENANT_MFA_ENABLED, settings.SUPER_ADMIN_MFA_REQUIRED = True, True
    yield
    settings.TENANT_MFA_ENABLED, settings.SUPER_ADMIN_MFA_REQUIRED = original


@pytest.fixture()
def mfa_step_up_enabled():
    """MFA step-up is retired by default (MFA_STEP_UP_ENABLED=false). Tests
    that prove how the control behaves when it is switched back on opt in
    with this fixture."""
    from app.config import settings

    original = settings.MFA_STEP_UP_ENABLED
    settings.MFA_STEP_UP_ENABLED = True
    yield
    settings.MFA_STEP_UP_ENABLED = original


@pytest.fixture(autouse=True)
def _no_email_domain_lookups(monkeypatch):
    """Saving an organization email looks its domain up in DNS. Tests use made-up
    domains and must not need a network, so every domain has a mail server here;
    tests/test_organization_email_bug39.py supplies its own answers."""
    from types import SimpleNamespace

    from app.core import email_domain

    monkeypatch.setattr(email_domain, "_records", lambda domain, kind: [SimpleNamespace(exchange="mail.test.")])


@pytest.fixture(autouse=True)
def _clear_in_process_caches():
    """Every test gets a fresh in-memory DB (above) with auto-increment ids
    restarting at 1 — so any cache from a previous test would serve stale
    cross-test results under a colliding key. Reset the shared cache service
    (Redis when configured, in-process fallback otherwise) here."""
    from app.core import cache_service

    cache_service.cache_flush()
    yield
    cache_service.cache_flush()


def make_organization(db, code="ORG1", name="Test Org"):
    org = Organization(organization_name=name, organization_code=code)
    db.add(org)
    db.flush()
    return org


def make_org_admin(db, organization_id, email=None):
    """An active org admin for the organization (idempotent). Support access
    requests need one: the org admin is the only approver."""
    from app.modules.auth.models import User, UserRole

    existing = (
        db.query(User)
        .filter(User.organization_id == organization_id, User.role == UserRole.ORG_ADMIN, User.is_active == True)  # noqa: E712
        .first()
    )
    if existing is not None and email is None:
        return existing
    user = User(
        email=email or f"org_admin_{organization_id}@example.com",
        hashed_password="x",
        role=UserRole.ORG_ADMIN,
        organization_id=organization_id,
        first_name="Org",
        last_name="Admin",
        is_active=True,
        is_verified=True,
    )
    db.add(user)
    db.commit()
    return user


def approve_as_org_admin(db, grant, note=None):
    """Approve a pending support access grant the only supported way — as an
    admin of the grant's organization. Returns the (now active) grant."""
    from app.modules.super_admin.privileged_access_service import PrivilegedAccessService

    admin = make_org_admin(db, grant.organization_id)
    return PrivilegedAccessService(db).tenant_approve_grant(admin, grant.organization_id, grant.id, note=note)


def approve_registration(reg):
    """A recorded tax registration waits for the organization's Finance Approver when there is one (item 212). This lets them
    approve it, through the real decision, so a test can start from a registration that is in force. Returns the registration."""
    from sqlalchemy.orm import object_session

    from app.modules.auth.models import User, UserRole
    from app.modules.tax.tenant_tax_service import TenantTaxService

    if reg.check_state != "pending":
        return reg
    db = object_session(reg)
    checker = db.query(User).filter(User.organization_id == reg.organization_id, User.role == UserRole.FINANCE_APPROVER,
                                    User.is_active.is_(True), User.id != reg.created_by).order_by(User.id).first()
    return TenantTaxService(db).decide_registration_check(reg.organization_id, checker.id, reg.id, approve=True,
                                                          reason="checked against the certificate")


@pytest.fixture(autouse=True)
def _india_worlds_start_with_a_registration_in_force(request, monkeypatch):
    """The India suites (owned by the India work, not edited here) record the seller's GSTIN in an organization that has a Finance
    Approver and then test the e-invoice. Since item 212 that registration waits, so it is approved here, through the real decision."""
    module = request.module
    if not (module.__name__.rpartition(".")[2].startswith("test_tax_india") or hasattr(module, "india")):      # "india": their fixture
        return
    from app.modules.tax.tenant_tax_service import TenantTaxService

    record = TenantTaxService.create_registration
    monkeypatch.setattr(TenantTaxService, "create_registration", lambda self, *a, **k: approve_registration(record(self, *a, **k)))


def make_customer(db, organization_id, code="CUST1", currency="USD", email="customer@example.com"):
    customer = BillingCustomer(
        organization_id=organization_id,
        customer_code=code,
        company_name="Test Customer",
        display_name="Test Customer",
        currency=currency,
        email=email,
        billing_address="1 Test Street, Testtown",       # a business customer of a governed UK company needs one (T09)
    )
    db.add(customer)
    db.flush()
    return customer


def make_invoice(
    db, organization_id, customer_id,
    status=InvoiceStatus.SENT, total_amount="100.00", paid_amount="0.00",
    currency="USD", invoice_number=None,
):
    total = total_amount if isinstance(total_amount, str) else str(total_amount)
    paid = paid_amount if isinstance(paid_amount, str) else str(paid_amount)
    invoice = Invoice(
        organization_id=organization_id,
        customer_id=customer_id,
        invoice_number=invoice_number or f"INV-{status.value}-{customer_id}",
        status=status,
        issue_date=date.today(),
        due_date=date.today(),
        total_amount=total,
        paid_amount=paid,
        balance_due=str(float(total) - float(paid)),
        currency=currency,
    )
    db.add(invoice)
    db.flush()





    db.refresh(invoice)
    return invoice


def make_payment(
    db, organization_id, customer_id,
    amount="100.00", status=PaymentStatus.CLEARED, currency="USD",
    payment_number=None, stripe_payment_intent_id=None,
):
    payment = Payment(
        organization_id=organization_id,
        customer_id=customer_id,
        payment_number=payment_number or f"PAY-{customer_id}-{amount}",
        payment_type=PaymentType.MANUAL,
        status=status,
        amount=amount,
        currency=currency,
        stripe_payment_intent_id=stripe_payment_intent_id,
        payment_date=date.today(),
    )
    db.add(payment)
    db.flush()
    return payment


def make_contract(
    db, organization_id, customer_id,
    status=ContractStatus.ACTIVE, contract_number=None, currency="USD",
):
    contract = Contract(
        organization_id=organization_id,
        customer_id=customer_id,
        contract_number=contract_number or f"CON-{organization_id}-{customer_id}-{status.value}",
        contract_name="Test Contract",
        status=status,
        start_date=date.today(),
        currency=currency,
    )
    db.add(contract)
    db.flush()
    return contract


def make_subscription_plan(db, organization_id, code=None):
    plan = SubscriptionPlan(
        organization_id=organization_id,
        plan_code=code or f"PLAN-{organization_id}",
        plan_name="Test Plan",
        category=PlanCategory.SUBSCRIPTION,
        billing_period=BillingPeriod.MONTHLY,
        unit_price="10.00",
    )
    db.add(plan)
    db.flush()
    return plan


# Sentinel so callers can distinguish "omit next_billing_at" (defaults to
# today, the historical behavior) from "explicitly pass next_billing_at=None"
# (a subscription with no scheduled next billing date at all).
_NEXT_BILLING_AT_DEFAULT = object()


def make_subscription(
    db, organization_id, customer_id, plan_id,
    contract_id=None, status=BillingSubscriptionStatus.ACTIVE,
    next_billing_at=_NEXT_BILLING_AT_DEFAULT, subscription_number=None, unit_price="10.00",
    currency="USD", is_active=True, quantity=1, current_term_end=None,
):
    today = date.today()
    resolved_next_billing_at = today if next_billing_at is _NEXT_BILLING_AT_DEFAULT else next_billing_at
    sub = Subscription(
        organization_id=organization_id,
        customer_id=customer_id,
        plan_id=plan_id,
        contract_id=contract_id,
        subscription_number=subscription_number or f"SUB-{organization_id}-{customer_id}-{plan_id}",
        status=status,
        unit_price=unit_price,
        quantity=quantity,
        start_date=today,
        current_term_start=today,
        current_term_end=current_term_end if current_term_end is not None else today + timedelta(days=30),
        next_billing_at=resolved_next_billing_at,
        currency=currency,
        is_active=is_active,
    )
    db.add(sub)
    db.flush()
    return sub


def make_invoice_item(db, organization_id, invoice_id, line_number=1, description="Item", quantity="1", unit_price="100.00", total="100.00", tax_rate_id=None, tax_percentage="0"):
    item = InvoiceItem(
        organization_id=organization_id,
        invoice_id=invoice_id,
        line_number=line_number,
        description=description,
        quantity=quantity,
        unit_price=unit_price,
        total=total,
        tax_percentage=tax_percentage,
        tax_rate_id=tax_rate_id,
    )
    db.add(item)
    db.flush()
    return item


def make_quotation(
    db, organization_id, customer_id,
    status=QuoteStatus.DRAFT, total_amount="100.00", currency="USD", quote_number=None,
):
    quote = Quotation(
        organization_id=organization_id,
        customer_id=customer_id,
        quote_number=quote_number or f"QUO-{status.value}-{customer_id}",
        status=status,
        subtotal=total_amount,
        total_amount=total_amount,
        currency=currency,
    )
    db.add(quote)
    db.flush()
    return quote


def make_quotation_item(db, organization_id, quotation_id, line_number=1, description="Item", quantity="1", unit_price="100.00", total_amount="100.00", tax_rate_id=None, tax_percentage="0"):
    item = QuotationItem(
        organization_id=organization_id,
        quotation_id=quotation_id,
        line_number=line_number,
        description=description,
        quantity=quantity,
        unit_price=unit_price,
        total_amount=total_amount,
        tax_percentage=tax_percentage,
        tax_rate_id=tax_rate_id,
    )
    db.add(item)
    db.flush()
    return item


def make_tax_rate(
    db, organization_id, code, rate="15.00",
    name=None, currency_code=None, country_code=None,
    is_default=False, is_active=True, jurisdiction="Custom",
    tax_type=TaxType.SALES_TAX,
):
    """A custom/pre-existing org tax rate, for tests that need to verify
    the starter-catalogue seed never touches organization-created rates."""
    tax_rate = TaxRate(
        organization_id=organization_id,
        name=name or f"Custom Rate {code}",
        code=code,
        jurisdiction=jurisdiction,
        rate=rate,
        tax_type=tax_type,
        applies_to=TaxApplicability.BOTH,
        country_code=country_code,
        currency_code=currency_code,
        is_default=is_default,
        is_active=is_active,
        effective_from=date.today(),
    )
    db.add(tax_rate)
    db.flush()
    db.refresh(tax_rate)
    return tax_rate
