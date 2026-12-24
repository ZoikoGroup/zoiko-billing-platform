"""Tax overview "Held invoices" card (24 Dec 2026): GET /api/v1/tax/reports/held-invoices.

Counts the organization's draft, active invoices of a GOVERNED seller with no issuable tax determination yet (no quote that
is VALIDATED or COMMITTED). Read-only, counts only, this organization only, Org Admin and Finance Approver only (like the
other report cards). Runs on PostgreSQL when BILLING_DATABASE_URL points at one.
"""
from datetime import datetime, timezone

import pytest

from app.core.exceptions import ForbiddenException
from app.modules.auth.models import UserRole
from app.modules.billing.models import InvoiceStatus
from app.modules.tax import liability_report as lr
from app.modules.tax.enums import EntityTaxRegime, RemoteCommitState, TaxQuoteStatus
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.quote_models import TaxQuote
from app.modules.tax.router import require_tax_report_role, tenant_held_invoices
from tests.conftest import make_customer, make_invoice, make_organization


@pytest.fixture()
def db_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.config import settings
    from app.database import Base

    url = settings.BILLING_DATABASE_URL or ""
    if url.startswith("postgresql"):
        engine = create_engine(url)
        conn = engine.connect()
        outer = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint", autoflush=False)
        try:
            yield session
        finally:
            session.close()
            outer.rollback()
            conn.close()
            engine.dispose()
    else:
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=engine)
        session = Session(bind=engine, autoflush=False)
        try:
            yield session
        finally:
            session.close()
            engine.dispose()


def _quote(db, org_id, invoice_id, status):
    db.add(TaxQuote(organization_id=org_id, document_type="invoice", document_id=invoice_id, status=status,
                    context_fingerprint="x" * 64, document_hash="y" * 64, request_hash="z" * 64,
                    remote_commit_state=RemoteCommitState.NOT_APPLICABLE, created_at=datetime.now(timezone.utc)))
    db.flush()


@pytest.fixture()
def world(db_session):
    db = db_session
    org = make_organization(db, code="HLD", name="Held Org")
    other = make_organization(db, code="HLX", name="Other Org")
    les = LegalEntityService(db)
    governed = les.ensure_default_entity(org.id)
    governed.tax_regime = EntityTaxRegime.GOVERNED
    other_gov = les.ensure_default_entity(other.id)
    other_gov.tax_regime = EntityTaxRegime.GOVERNED
    db.flush()
    cust = make_customer(db, org.id, code="HC1")
    cust_x = make_customer(db, other.id, code="HC2", email="x@example.com")
    return {"db": db, "org": org, "other": other, "governed": governed, "other_gov": other_gov, "cust": cust, "cust_x": cust_x}


def _inv(w, number, status=InvoiceStatus.DRAFT, org="org", cust="cust", seller="governed"):
    inv = make_invoice(w["db"], w[org].id, w[cust].id, status=status, invoice_number=number)
    inv.seller_entity_id = w[seller].id
    w["db"].flush()
    return inv


def test_counts_only_draft_governed_invoices_with_no_tax_determined(world):
    db, org = world["db"], world["org"].id
    held_a = _inv(world, "H-1")                                       # no quote at all
    held_b = _inv(world, "H-2")
    _quote(db, org, held_b.id, TaxQuoteStatus.QUOTED)                # quoted but not validated: still held
    _quote(db, org, held_b.id, TaxQuoteStatus.STALE)
    ok_v = _inv(world, "OK-V")
    _quote(db, org, ok_v.id, TaxQuoteStatus.VALIDATED)               # determined: not held
    ok_c = _inv(world, "OK-C")
    _quote(db, org, ok_c.id, TaxQuoteStatus.COMMITTED)
    _inv(world, "SENT-1", status=InvoiceStatus.SENT)                  # issued: not held
    gone = _inv(world, "DEL-1")
    gone.is_active = False                                            # deleted draft: not held
    _inv(world, "THEIRS", org="other", cust="cust_x", seller="other_gov")    # another organization
    db.flush()

    out = lr.held_invoices(db, org)
    assert out["total"] == 2
    assert out["by_seller"] == [{"seller_entity_id": world["governed"].id, "seller": world["governed"].legal_name, "count": 2}]
    assert "customer" not in str(out).lower()                         # counts only


def test_a_manual_tax_company_has_no_held_invoices(world):
    world["governed"].tax_regime = EntityTaxRegime.LEGACY_MANUAL
    world["db"].flush()
    _inv(world, "M-1")
    assert lr.held_invoices(world["db"], world["org"].id)["total"] == 0


def test_the_endpoint_is_role_gated_like_the_other_report_cards(world):
    db, org = world["db"], world["org"]
    _inv(world, "H-1")
    from types import SimpleNamespace

    for role in ("org_admin", "finance_approver"):
        user = SimpleNamespace(role=UserRole(role))
        assert require_tax_report_role(current_user=user) is user
        assert tenant_held_invoices(db=db, organization_id=org.id, current_user=user)["total"] == 1
    for role in ("billing_admin", "auditor"):
        with pytest.raises(ForbiddenException):
            require_tax_report_role(current_user=SimpleNamespace(role=UserRole(role)))
