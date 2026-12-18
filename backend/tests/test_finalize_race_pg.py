"""tests/test_finalize_race_pg.py
Part 3 on a real PostgreSQL: two concurrent finalizes of one invoice issue ONE document (real threads, separate sessions,
the throwaway CI database). Three races: same Idempotency-Key, no key, different keys.
Commits to a throwaway database, so it runs only with TAX_PG_TEST_URL plus TAX_PG_RACE_COMMITS=1 (never locally)."""
import os
import threading
import uuid
from decimal import Decimal
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

PG_URL = os.environ.get("TAX_PG_TEST_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not (PG_URL and os.environ.get("TAX_PG_RACE_COMMITS") == "1"),
    reason="needs TAX_PG_TEST_URL and TAX_PG_RACE_COMMITS=1 (commits to a throwaway PostgreSQL database)",
)

from app.core.exceptions import ZoikoException  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingAuditLog, BillingCustomer, Invoice, InvoiceItem, InvoiceStatus, InvoiceStatusHistory,
)
from app.modules.billing.routers.invoice_router import commit_invoice  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    from app.database import Base

    eng = create_engine(PG_URL, pool_size=8)
    assert eng.dialect.name == "postgresql"
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _seed(engine):
    """One organization with one DRAFT invoice (legacy manual-tax path), committed. Returns (org_id, invoice_id)."""
    from app.modules.organizations.models import Organization
    from app.modules.super_admin.kill_switch_service import TENANT_INVOICE_FINALIZATION, BillingKillSwitchService

    tag = uuid.uuid4().hex[:8]
    with Session(engine) as s:
        org = Organization(organization_name=f"Finalize Race {tag}", organization_code=f"FR{tag}"[:20])
        s.add(org)
        s.flush()
        cust = BillingCustomer(organization_id=org.id, customer_code=f"C{tag}", company_name="Race Co",
                               display_name="Race Co", currency="USD")
        s.add(cust)
        s.flush()
        inv = Invoice(organization_id=org.id, customer_id=cust.id, invoice_number=f"INV-{tag}", status=InvoiceStatus.DRAFT,
                      total_amount=Decimal("100"), balance_due=Decimal("100"), paid_amount=Decimal("0"), currency="USD",
                      issue_date=date.today(), due_date=date.today())
        s.add(inv)
        s.flush()
        s.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description="Service",
                          quantity=Decimal("1"), unit_price=Decimal("100"), total=Decimal("100")))
        BillingKillSwitchService(s).require_enabled(TENANT_INVOICE_FINALIZATION)      # seeds its rows once
        s.commit()
        return org.id, inv.id


def _race(engine, org_id, invoice_id, keys):
    user = SimpleNamespace(id=None, organization_id=org_id)
    gate = threading.Barrier(len(keys), timeout=30)
    out = [None] * len(keys)

    def run(i):
        with Session(engine) as db:
            try:
                gate.wait()
                commit_invoice(db, invoice_id, user, None, via="billing", idempotency_key=keys[i])
                out[i] = ("ok",)
            except ZoikoException as exc:
                out[i] = ("refused", exc.status_code, exc.error_code)
            except Exception as exc:                                              # noqa: BLE001
                out[i] = ("error", repr(exc))

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(keys))]
    [t.start() for t in threads]
    [t.join(90) for t in threads]
    return out


def _issued(engine, org_id, invoice_id):
    with Session(engine) as s:
        return (s.get(Invoice, invoice_id).status == InvoiceStatus.SENT,
                s.query(InvoiceStatusHistory).filter(InvoiceStatusHistory.invoice_id == invoice_id,
                                                     InvoiceStatusHistory.to_status == InvoiceStatus.SENT).count(),
                s.query(BillingAuditLog).filter(BillingAuditLog.organization_id == org_id,
                                                BillingAuditLog.entity_type == "InvoiceFinalizeKey",
                                                BillingAuditLog.entity_id == invoice_id).count())


def test_same_key_two_concurrent_finalizes_issue_one_document_and_both_answer_it(engine):
    org_id, inv_id = _seed(engine)
    out = _race(engine, org_id, inv_id, ["pg-race-key", "pg-race-key"])
    assert [o[0] for o in out] == ["ok", "ok"], out
    assert _issued(engine, org_id, inv_id) == (True, 1, 1)


def test_no_key_two_concurrent_finalizes_issue_one_document(engine):
    org_id, inv_id = _seed(engine)
    out = _race(engine, org_id, inv_id, [None, None])
    assert sorted(o[0] for o in out) == ["ok", "refused"], out
    assert _issued(engine, org_id, inv_id)[:2] == (True, 1)


def test_different_keys_two_concurrent_finalizes_issue_one_document(engine):
    org_id, inv_id = _seed(engine)
    out = _race(engine, org_id, inv_id, ["pg-key-a", "pg-key-b"])
    assert sorted(o[0] for o in out) == ["ok", "refused"], out
    assert _issued(engine, org_id, inv_id)[:2] == (True, 1)
