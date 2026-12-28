"""tests/test_tax_phase4c_pg.py
----------------------------
ZB-TAX-ARCH-001 Phase 4c guarantees only PostgreSQL provides: address
resolutions are write-once evidence (dataset version included), pseudonym key
records are frozen, a quote's exemption claims are frozen,
and a US quote through resolved districts and a certificate claim runs
against every trigger.

Same contract as the earlier PG modules: runs only with TAX_PG_TEST_URL,
skipped with a reason when unset, an error when TAX_PG_TESTS_REQUIRED is set,
never SQLite. Each test runs in one outer transaction that is rolled back.
"""
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

PG_URL = os.environ.get("TAX_PG_TEST_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not PG_URL, reason="TAX_PG_TEST_URL is not set: PostgreSQL-only Phase 4c tax guarantees not exercised",
)

if os.environ.get("TAX_PG_TESTS_REQUIRED") and not PG_URL:
    raise RuntimeError("TAX_PG_TESTS_REQUIRED is set but TAX_PG_TEST_URL is empty")
if PG_URL and not PG_URL.startswith(("postgresql://", "postgresql+")):
    raise RuntimeError(f"TAX_PG_TEST_URL must be a PostgreSQL URL, got {PG_URL.split(':', 1)[0]!r}")

from app.modules.tax.address_resolver import ADDRESS_RESOLVERS  # noqa: E402
from app.modules.tax.enums import TaxQuoteStatus  # noqa: E402
from app.modules.tax.models import TaxAddressResolution  # noqa: E402
from tests.test_tax_phase4c_us import build_us, buyer, certificate, exempt, quote_for  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    eng = create_engine(PG_URL)
    assert eng.dialect.name == "postgresql"
    yield eng
    eng.dispose()


@pytest.fixture()
def pg(engine):
    connection = engine.connect()
    outer = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


def _rejects(session, sql, params=None):
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            session.execute(text(sql), params or {})


def _accepts(session, sql, params=None):
    with session.begin_nested():
        session.execute(text(sql), params or {})


@pytest.fixture()
def world(pg):
    w = build_us(pg, code=f"P4CPG{id(pg) % 100000}")
    yield w
    ADDRESS_RESOLVERS.clear()


def test_phase4c_table_column_and_triggers_exist(pg):
    tables = set(pg.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")).scalars())
    assert "tax_address_resolutions" in tables
    columns = set(pg.execute(text("SELECT column_name FROM information_schema.columns "
                                  "WHERE table_name = 'tax_quotes'")).scalars())
    assert "exemption_claims" in columns
    triggers = set(pg.execute(text("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")).scalars())
    assert {"trg_tax_address_resolutions_guard", "trg_tax_pseudonym_key_records_guard"} <= triggers
    assert "tax_pseudonym_key_records" in tables


def test_address_resolution_is_write_once(pg, world):
    _, a = buyer(world, "100 First St")
    r = pg.query(TaxAddressResolution).filter(TaxAddressResolution.address_id == a.id).one()
    _rejects(pg, "UPDATE tax_address_resolutions SET jurisdiction_codes = '[]' WHERE id = :id", {"id": r.id})
    _rejects(pg, "UPDATE tax_address_resolutions SET status = 'AMBIGUOUS' WHERE id = :id", {"id": r.id})
    _rejects(pg, "UPDATE tax_address_resolutions SET dataset_version = 'other' WHERE id = :id", {"id": r.id})
    _rejects(pg, "DELETE FROM tax_address_resolutions WHERE id = :id", {"id": r.id})


def test_us_quote_with_districts_and_a_claim_on_postgres(pg, world):
    c, _ = buyer(world, "900 Ninth St")
    _, q = quote_for(world, c)
    assert q.status == TaxQuoteStatus.QUOTED and str(q.tax_amount) == "8.25"
    certificate(world, c)
    world["after"] = exempt
    _, q2 = quote_for(world, c)
    assert q2.status == TaxQuoteStatus.QUOTED and q2.exemption_claims
    pg.flush()
    _rejects(pg, "UPDATE tax_quotes SET exemption_claims = NULL WHERE id = :id", {"id": q2.id})


def test_pseudonym_key_record_is_frozen(pg, world):
    from app.modules.tax.models import TaxPseudonymKeyRecord

    record = pg.query(TaxPseudonymKeyRecord).filter(TaxPseudonymKeyRecord.organization_id == world["org"].id).one()
    _rejects(pg, "UPDATE tax_pseudonym_key_records SET fingerprint = 'x' WHERE id = :id", {"id": record.id})
    _rejects(pg, "DELETE FROM tax_pseudonym_key_records WHERE id = :id", {"id": record.id})


def test_manual_resolution_is_frozen_and_its_evidence_write_once(pg, world):
    from app.modules.tax.address_resolver import ManualResolutionService

    c, a = buyer(world, "5 Split Rd")                                  # AMBIGUOUS
    svc = ManualResolutionService(pg)
    row = svc.propose(world["org"].id, world["maker"].id, c.id, a.id,
                      jurisdiction_codes=["US", "US-CA", "US-CA-LA", "US-CA-LA-D2"], reason="county lookup")
    svc.attach_evidence(world["org"].id, world["maker"].id, row.id,
                        content=b"%PDF-1.7\n1 0 obj << >> endobj\n%%EOF\n", media_type="application/pdf")
    svc.decide(world["org"].id, world["checker"].id, row.id, approve=True, reason="checked against the county map")
    pg.flush()
    triggers = set(pg.execute(text("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")).scalars())
    assert {"trg_tax_manual_resolution_requests_guard",
            "trg_tax_manual_resolution_requests_evidence_write_once"} <= triggers
    _rejects(pg, "UPDATE tax_manual_resolution_requests SET jurisdiction_codes = '[]' WHERE id = :id", {"id": row.id})
    _rejects(pg, "UPDATE tax_manual_resolution_requests SET evidence_file_id = NULL WHERE id = :id", {"id": row.id})
    _rejects(pg, "DELETE FROM tax_manual_resolution_requests WHERE id = :id", {"id": row.id})
    _rejects(pg, "UPDATE tax_address_resolutions SET precision = 'ROOFTOP' WHERE id = :id", {"id": row.resolution_id})


def test_registration_evidence_is_write_once_on_postgres(pg, world):
    from app.modules.tax.models import EntityTaxRegistration
    from app.modules.tax.tenant_tax_service import attach_obligation_evidence

    reg = pg.query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == world["org"].id).first()
    attach_obligation_evidence(pg, world["org"].id, world["maker"].id, "registration", reg.id,
                               content=b"%PDF-1.7\n1 0 obj << >> endobj\n%%EOF\n", media_type="application/pdf")
    pg.flush()
    triggers = set(pg.execute(text("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")).scalars())
    assert {"trg_entity_tax_registrations_evidence_write_once",
            "trg_entity_tax_legal_bases_evidence_write_once"} <= triggers
    _rejects(pg, "UPDATE entity_tax_registrations SET evidence_file_id = NULL WHERE id = :id", {"id": reg.id})


def test_tenant_evidence_bundle_is_sealed_and_audited_on_postgres(pg, world):
    """Phase 5c (gate 06): the export writes its BillingAuditLog row on
    Postgres and the bundle verifies against its own SHA-256."""
    from app.modules.billing.models import BillingAuditLog
    from app.modules.tax.evidence_bundle import tenant_bundle, verify
    from app.modules.tax.models import EntityTaxRegistration
    from app.modules.tax.tenant_tax_service import attach_obligation_evidence

    reg = pg.query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == world["org"].id).first()
    attach_obligation_evidence(pg, world["org"].id, world["maker"].id, "registration", reg.id,
                               content=b"%PDF-1.7\n1 0 obj << >> endobj\n%%EOF\n", media_type="application/pdf")
    pg.flush()
    bundle = tenant_bundle(pg, world["org"].id, world["maker"], "registration", reg.id)
    assert verify(bundle) and bundle["evidence"]
    row = pg.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "EntityTaxRegistration",
                                           BillingAuditLog.entity_id == reg.id,
                                           BillingAuditLog.action == "EXPORT").one()
    assert row.new_values["evidence_bundle_sha256"] == bundle["bundle_sha256"]


def test_connection_mode_changes_only_through_an_approved_change_on_postgres(pg, world):
    """Phase 5c: `mode` left the frozen-field guard for its own trigger. A
    raw UPDATE is refused; the approved two-person change goes through."""
    from app.modules.tax.connection_service import ProviderConnectionService
    from app.modules.tax.provider_contract import ProviderMode

    conn = world["connection"]
    triggers = set(pg.execute(text("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")).scalars())
    assert "trg_tax_provider_connections_mode_guard" in triggers
    _rejects(pg, "UPDATE tax_provider_connections SET mode = 'ESTIMATE_ONLY' WHERE id = :id", {"id": conn.id})
    _rejects(pg, "UPDATE tax_provider_connections SET provider_name = 'other' WHERE id = :id", {"id": conn.id})
    svc = ProviderConnectionService(pg)
    svc.request_mode_change(world["org"].id, world["maker"].id, conn.id, ProviderMode.ESTIMATE_ONLY, "pause")
    _rejects(pg, "UPDATE tax_provider_connections SET mode = 'ESTIMATE_ONLY', mode_changed_by = :u, "
                 "mode_changed_at = now() WHERE id = :id", {"id": conn.id, "u": world["maker"].id})   # the requester
    svc.decide_mode_change(world["org"].id, world["checker"].id, conn.id, approve=True)
    pg.expire_all()
    assert pg.execute(text("SELECT mode FROM tax_provider_connections WHERE id = :id"), {"id": conn.id}).scalar() \
        == "ESTIMATE_ONLY"


def test_shadow_comparisons_are_write_once_on_postgres(pg, world):
    """Phase 7 PR 1: a shadow comparison never changes; the enrolment's key fields are frozen."""
    from datetime import date, datetime, timezone

    from app.modules.tax.enums import TenantApprovalStatus
    from app.modules.tax.shadow_models import TaxShadowComparison, TaxShadowEnrolment

    now = datetime.now(timezone.utc)
    enrolment = TaxShadowEnrolment(organization_id=world["org"].id, seller_entity_id=world["entity"].id,
                                   status=TenantApprovalStatus.APPROVED, reason="pg", proposed_by=world["maker"].id,
                                   approved_by=world["checker"].id, approved_at=now, created_at=now)
    pg.add(enrolment)
    pg.flush()
    from tests.conftest import make_customer, make_invoice

    customer = make_customer(pg, world["org"].id, code="PGSHADOW", email="pg-shadow@buyer.example")
    invoice_id = make_invoice(pg, world["org"].id, customer.id, invoice_number="PG-SHADOW-1").id
    row = TaxShadowComparison(organization_id=world["org"].id, seller_entity_id=world["entity"].id,
                              enrolment_id=enrolment.id, invoice_id=invoice_id, issue_date=date.today(),
                              outcome="MATCH", computed_at=now)
    pg.add(row)
    pg.flush()
    triggers = set(pg.execute(text("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")).scalars())
    assert {"trg_tax_shadow_comparisons_guard", "trg_tax_shadow_enrolments_guard"} <= triggers
    _rejects(pg, "UPDATE tax_shadow_comparisons SET outcome = 'DIFFERENT' WHERE id = :id", {"id": row.id})
    _rejects(pg, "DELETE FROM tax_shadow_comparisons WHERE id = :id", {"id": row.id})
    _rejects(pg, "UPDATE tax_shadow_enrolments SET seller_entity_id = seller_entity_id + 0, reason = 'x' WHERE id = :id",
             {"id": enrolment.id})
    _accepts(pg, "UPDATE tax_shadow_enrolments SET ended_at = now() WHERE id = :id", {"id": enrolment.id})
