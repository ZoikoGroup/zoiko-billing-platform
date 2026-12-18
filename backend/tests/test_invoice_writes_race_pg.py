"""tests/test_invoice_writes_race_pg.py
Part 6 on a real PostgreSQL: concurrent writes to one invoice never leave it inconsistent (real threads, separate
sessions, the throwaway CI database). Four races: void vs finalize, edit vs finalize, two credit notes on one
balance, a payment and a credit note at once. Commits to a throwaway database, so it runs only with TAX_PG_TEST_URL
plus TAX_PG_RACE_COMMITS=1 (never locally)."""
import os
import threading
import uuid
from datetime import date
from decimal import Decimal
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
    BillingCustomer, CreditNote, CreditNoteStatus, CreditNoteType, Invoice, InvoiceItem, InvoiceStatus,
    InvoiceStatusHistory,
)
from app.modules.billing.routers.invoice_router import commit_invoice  # noqa: E402
from app.modules.billing.services.credit_note_service import CreditNoteService  # noqa: E402
from app.modules.billing.services.invoice_service import InvoiceService  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    from app.database import Base

    eng = create_engine(PG_URL, pool_size=8)
    assert eng.dialect.name == "postgresql"
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _seed(engine, status=InvoiceStatus.DRAFT, credit_notes=0):
    from app.modules.organizations.models import Organization
    from app.modules.super_admin.kill_switch_service import TENANT_INVOICE_FINALIZATION, BillingKillSwitchService

    tag = uuid.uuid4().hex[:8]
    with Session(engine) as s:
        org = Organization(organization_name=f"Writes Race {tag}", organization_code=f"WR{tag}"[:20])
        s.add(org)
        s.flush()
        cust = BillingCustomer(organization_id=org.id, customer_code=f"C{tag}", company_name="Race Co",
                               display_name="Race Co", currency="USD")
        s.add(cust)
        s.flush()
        inv = Invoice(organization_id=org.id, customer_id=cust.id, invoice_number=f"INV-{tag}", status=status,
                      total_amount=Decimal("100"), balance_due=Decimal("100"), paid_amount=Decimal("0"), currency="USD",
                      issue_date=date.today(), due_date=date.today())
        s.add(inv)
        s.flush()
        s.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description="Service",
                          quantity=Decimal("1"), unit_price=Decimal("100"), total=Decimal("100")))
        notes = []
        for i in range(credit_notes):
            cn = CreditNote(organization_id=org.id, customer_id=cust.id, invoice_id=inv.id,
                            credit_note_number=f"CN-{tag}-{i}", credit_note_type=CreditNoteType.ADJUSTMENT,
                            status=CreditNoteStatus.ISSUED, total_amount=Decimal("60"), remaining_amount=Decimal("60"),
                            currency="USD", issue_date=date.today())
            s.add(cn)
            notes.append(cn)
        BillingKillSwitchService(s).require_enabled(TENANT_INVOICE_FINALIZATION)
        s.commit()
        return org.id, inv.id, [n.id for n in notes]


def _race(engine, jobs):
    """Run every job(db) at the same moment in its own session/thread. Returns ('ok',) / ('refused', status, code)."""
    gate = threading.Barrier(len(jobs), timeout=30)
    out = [None] * len(jobs)

    def run(i):
        with Session(engine) as db:
            try:
                gate.wait()
                jobs[i](db)
                out[i] = ("ok",)
            except ZoikoException as exc:
                out[i] = ("refused", exc.status_code, getattr(exc, "error_code", None))
            except Exception as exc:                                              # noqa: BLE001
                out[i] = ("error", repr(exc))

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(jobs))]
    [t.start() for t in threads]
    [t.join(90) for t in threads]
    return out


def _row(engine, inv_id):
    with Session(engine) as s:
        inv = s.get(Invoice, inv_id)
        return inv.status, inv.balance_due, inv.paid_amount


def _no_deadlock(out):
    assert not [o for o in out if o and o[0] == "error"], out
    assert None not in out, out


def test_void_vs_finalize_exactly_one_wins_and_an_issued_invoice_is_never_voided_by_a_stale_read(engine):
    org_id, inv_id, _ = _seed(engine)
    user = SimpleNamespace(id=None, organization_id=org_id)
    out = _race(engine, [
        lambda db: commit_invoice(db, inv_id, user, None, via="billing"),
        lambda db: InvoiceService(db).void_invoice(inv_id, org_id, "race", None),
    ])
    _no_deadlock(out)
    status = _row(engine, inv_id)[0]
    with Session(engine) as s:
        issued = s.query(InvoiceStatusHistory).filter(InvoiceStatusHistory.invoice_id == inv_id,
                                                      InvoiceStatusHistory.to_status == InvoiceStatus.SENT).count()
    if out[0][0] == "ok" and out[1][0] == "ok":
        # finalize first, then a void of the ISSUED invoice (the allowed flow): it ended cancelled after one issue
        assert status == InvoiceStatus.CANCELLED and issued == 1, out
    elif out[0][0] == "ok":
        assert out[1][1] in (400, 409) and status == InvoiceStatus.SENT and issued == 1, out
    else:
        assert out[0][1] in (400, 409) and status == InvoiceStatus.CANCELLED and issued == 0, out


def test_edit_vs_finalize_the_edit_never_lands_on_an_issued_invoice(engine):
    org_id, inv_id, _ = _seed(engine)
    user = SimpleNamespace(id=None, organization_id=org_id)
    out = _race(engine, [
        lambda db: commit_invoice(db, inv_id, user, None, via="billing"),
        lambda db: InvoiceService(db).add_item(inv_id, org_id, description="late line", quantity=Decimal("1"),
                                               unit_price=Decimal("5")),
    ])
    _no_deadlock(out)
    with Session(engine) as s:
        late = s.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv_id, InvoiceItem.description == "late line").count()
        status = s.get(Invoice, inv_id).status
    assert out[0][0] == "ok" or out[0][1] in (400, 409), out
    if out[1][0] == "ok":          # the edit won the lock first: it is part of what was issued
        assert late == 1
    else:                          # the edit lost: refused cleanly, nothing written
        assert out[1][1] in (400, 409) and late == 0 and status == InvoiceStatus.SENT, out


def test_two_concurrent_credit_notes_on_one_balance_exactly_one_applies(engine):
    org_id, inv_id, notes = _seed(engine, status=InvoiceStatus.SENT, credit_notes=2)
    out = _race(engine, [lambda db, n=n: CreditNoteService(db).apply_to_invoice(n, org_id, inv_id, Decimal("60"), None)
                         for n in notes])
    _no_deadlock(out)
    assert sorted(o[0] for o in out) == ["ok", "refused"], out
    status, balance, paid = _row(engine, inv_id)
    assert (balance, paid) == (Decimal("40"), Decimal("60")), (status, balance, paid)
    with Session(engine) as s:
        left = sorted(s.get(CreditNote, n).remaining_amount for n in notes)
    assert left == [Decimal("0"), Decimal("60")], left


def test_a_payment_and_a_credit_note_at_once_never_overdraw_the_invoice(engine):
    org_id, inv_id, notes = _seed(engine, status=InvoiceStatus.SENT, credit_notes=1)
    out = _race(engine, [
        lambda db: InvoiceService(db).record_payment(inv_id, org_id, Decimal("60"), None),
        lambda db: CreditNoteService(db).apply_to_invoice(notes[0], org_id, inv_id, Decimal("60"), None),
    ])
    _no_deadlock(out)
    assert sorted(o[0] for o in out) == ["ok", "refused"], out
    status, balance, paid = _row(engine, inv_id)
    assert (balance, paid) == (Decimal("40"), Decimal("60")) and balance >= 0, (status, balance, paid)
