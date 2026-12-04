"""R3-9: the local demo seed refuses non-local databases and seeds idempotently on a temporary SQLite file."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.billing.debit_note_models import DebitNote, DebitNoteTaxLine
from app.modules.billing.models import BillingCustomer, CreditNote, Invoice, InvoiceItem, Payment
from app.modules.super_admin.models import PlatformSetting
from app.modules.tax.certification_models import ReleaseGate, TaxReleaseSignatoryGate
from app.modules.tax.models import (
    CustomerTaxAddress, CustomerTaxId, EntityTaxActivation, EntityTaxLegalBasis, TaxRegimeChange,
)
from scripts import seed_local_demo as demo


@pytest.fixture()
def tmp_sqlite_url(tmp_path):
    return f"sqlite:///{(tmp_path / 'local_demo.sqlite3').as_posix()}"


@pytest.mark.parametrize("url", [
    "postgresql://u:p@db.example.com:5432/billing",
    "postgresql+psycopg://u:p@10.0.0.5/billing",
    "postgresql://u:p@prod-db.internal/billing",
    "postgresql://u:p@localhost.evil.com/billing",
    "postgresql://u:p@127.0.0.1.evil.com/billing",
    "mysql://u:p@localhost/billing",
    "", "   ", None,
])
def test_refuses_non_local_database_urls_before_creating_an_engine(url, monkeypatch):
    import sqlalchemy

    def boom(*a, **kw):
        raise AssertionError("an engine must not be created for a non-local database")
    monkeypatch.setattr(sqlalchemy, "create_engine", boom)
    monkeypatch.setattr(demo, "effective_database_url", lambda: url or "")
    with pytest.raises(demo.NotLocalDatabase, match="not local"):
        demo.run_seed(url if url is not None else None)


@pytest.mark.parametrize("url", [
    "sqlite:///./x.sqlite3", "sqlite:///:memory:", "postgresql://u:p@localhost:5433/demo",
    "postgresql+psycopg://u:p@127.0.0.1/demo", "postgresql://u:p@[::1]/demo",
])
def test_accepts_local_database_urls(url):
    assert demo.is_local_database_url(url) is True


def test_the_effective_url_comes_from_the_environment_first(monkeypatch):
    monkeypatch.setenv("BILLING_DATABASE_URL", "postgresql://u:p@db.example.com/billing")
    assert demo.effective_database_url().startswith("postgresql://u:p@db.example.com")
    with pytest.raises(demo.NotLocalDatabase):
        demo.run_seed()                                    # no url given: the environment's one is checked


def test_seeds_a_temp_sqlite_file_and_is_idempotent(tmp_sqlite_url):
    first = demo.run_seed(tmp_sqlite_url)
    assert first["created"] and first["emails"]
    again = demo.run_seed(tmp_sqlite_url)
    assert again["created"] == [] and again["organization_id"] == first["organization_id"]

    engine = create_engine(tmp_sqlite_url)
    db = sessionmaker(bind=engine)()
    try:
        org = first["organization_id"]
        # users: one local Super Admin per platform role, on a valid (not .test) domain
        staff = {u.platform_role: u for u in db.query(User).filter(User.role == UserRole.SUPER_ADMIN)}
        for role in (PlatformRole.TAX_REVIEWER, PlatformRole.TAX_PUBLISHER, PlatformRole.TENANT_TAX_APPROVER,
                     PlatformRole.RELEASE_SIGNATORY, PlatformRole.AUDITOR, PlatformRole.RELIABILITY_OPERATOR):
            assert role in staff and staff[role].organization_id is None
        assert all(u.email.endswith("@zoikolocal.com") and not u.email.endswith(".test") for u in db.query(User))
        assert db.query(User).filter(User.role == UserRole.ORG_ADMIN, User.organization_id == org).count() == 1
        gates = {g.gate for g in db.query(TaxReleaseSignatoryGate).filter(
            TaxReleaseSignatoryGate.user_id == staff[PlatformRole.RELEASE_SIGNATORY].id)}
        assert gates == set(ReleaseGate)
        # customers with tax data
        assert db.query(BillingCustomer).filter_by(organization_id=org).count() == 3
        assert db.query(CustomerTaxAddress).filter_by(organization_id=org).count() == 3
        assert db.query(CustomerTaxId).filter_by(organization_id=org).count() == 2
        # documents: GBP / INR / KWD invoices, a payment, a credit note, a debit note with its tax line
        currencies = {i.currency: i for i in db.query(Invoice).filter_by(organization_id=org)}
        assert set(currencies) == {"GBP", "INR", "KWD"} and str(currencies["KWD"].total_amount) == "123.456"
        assert db.query(Payment).filter_by(organization_id=org).count() == 1
        assert db.query(CreditNote).filter_by(organization_id=org).count() == 1
        assert db.query(DebitNote).filter_by(organization_id=org).count() == 1
        assert db.query(DebitNoteTaxLine).filter_by(organization_id=org).count() == 1
        # pending tenant proposals of each kind
        for model in (EntityTaxActivation, EntityTaxLegalBasis, TaxRegimeChange):
            rows = db.query(model).filter_by(organization_id=org).all()
            assert len(rows) == 1 and rows[0].status.name == "PROPOSED"
        # six enforcement settings: audit, with E_INVOICE enforce
        modes = {s.key: s.value for s in db.query(PlatformSetting).filter(PlatformSetting.key.like("tax_cert_enforce_%"))}
        assert modes == {"tax_cert_enforce_payments": "audit", "tax_cert_enforce_tax_native": "audit",
                         "tax_cert_enforce_tax_provider": "audit", "tax_cert_enforce_tenant_managed": "audit",
                         "tax_cert_enforce_e_invoice": "enforce", "tax_cert_enforce_reporting": "audit"}
    finally:
        db.close()
        engine.dispose()


def test_the_seeded_accounts_can_log_in_with_the_documented_local_password(db_session):
    from app.core.security import verify_password

    demo.seed(db_session)
    user = db_session.query(User).filter(User.email == "tax-reviewer@zoikolocal.com").one()
    assert verify_password(demo.LOCAL_DEMO_PASSWORD, user.hashed_password)


def test_the_seeded_gbp_quote_has_a_rounding_mode_so_governed_credit_and_debit_notes_are_not_refused(tmp_sqlite_url):
    """R3 follow-up 3: DEMO-GBP-0001's committed quote records half_up, and a database seeded before the fix is
    repaired on the next run (nothing else is touched)."""
    from app.modules.tax.enums import RoundingMode
    from app.modules.tax.governed_credit_service import GovernedCreditService
    from app.modules.tax.governed_debit_service import GovernedDebitService
    from app.modules.tax.quote_models import TaxQuote
    from app.core.exceptions import BadRequestException

    first = demo.run_seed(tmp_sqlite_url)
    org = first["organization_id"]
    engine = create_engine(tmp_sqlite_url)
    db = sessionmaker(bind=engine)()
    try:
        inv = db.query(Invoice).filter_by(organization_id=org, invoice_number="DEMO-GBP-0001").one()
        quote = db.get(TaxQuote, inv.tax_quote_id)
        assert quote.rounding_mode == RoundingMode.HALF_UP
        item = db.query(InvoiceItem).filter_by(invoice_id=inv.id).first()
        # a credit plan is computed (it used to stop at "does not record a rounding mode")
        GovernedCreditService(db)._plan(org, inv.id, [{"invoice_item_id": item.id, "fraction": 1}])
        # an old seed (no rounding mode): both services refuse, and the next seed run repairs it
        db.execute(TaxQuote.__table__.update().where(TaxQuote.id == quote.id).values(rounding_mode=None))
        db.commit()
        db.expire_all()
        for call in (lambda: GovernedCreditService(db)._plan(org, inv.id, [{"invoice_item_id": item.id, "fraction": 1}]),
                     lambda: GovernedDebitService(db)._plan(org, inv.id, [{"invoice_item_id": item.id, "net_amount": "10.00"}])):
            try:
                call()
                raise AssertionError("expected a refusal about rounding")
            except BadRequestException as exc:
                assert "rounding" in exc.message.lower()
    finally:
        db.close()
    again = demo.run_seed(tmp_sqlite_url)
    assert again["created"] == ["rounding mode on the DEMO-GBP-0001 tax quote"]
    db = sessionmaker(bind=engine)()
    try:
        inv = db.query(Invoice).filter_by(organization_id=org, invoice_number="DEMO-GBP-0001").one()
        assert db.get(TaxQuote, inv.tax_quote_id).rounding_mode == RoundingMode.HALF_UP
        assert demo.run_seed(tmp_sqlite_url)["created"] == []
    finally:
        db.close()
        engine.dispose()
