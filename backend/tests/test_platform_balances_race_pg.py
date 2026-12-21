"""tests/test_platform_balances_race_pg.py
Next batch (B1) on a real PostgreSQL: concurrent payments, allocations and write-offs on one PLATFORM (commercial)
invoice never lose an update or overdraw it (real threads, separate sessions, the throwaway CI database).
Commits to a throwaway database, so it runs only with TAX_PG_TEST_URL plus TAX_PG_RACE_COMMITS=1 (never locally)."""
import os
import threading
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

PG_URL = os.environ.get("TAX_PG_TEST_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not (PG_URL and os.environ.get("TAX_PG_RACE_COMMITS") == "1"),
    reason="needs TAX_PG_TEST_URL and TAX_PG_RACE_COMMITS=1 (commits to a throwaway PostgreSQL database)",
)

from app.modules.commercial.models import CommercialAccount, PlatformInvoice, PlatformPayment, PlatformPaymentAllocation  # noqa: E402
from app.modules.commercial.platform_invoice_service import PlatformInvoiceService  # noqa: E402
from app.modules.commercial.platform_payment_service import PlatformPaymentService  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    from app.database import Base

    eng = create_engine(PG_URL, pool_size=8)
    assert eng.dialect.name == "postgresql"
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


ACTOR = {"id": None}        # a real user row: created_by and similar columns have foreign keys on PostgreSQL


def _seed(engine, payments=0):
    from app.modules.auth.models import User, UserRole
    from app.modules.organizations.models import Organization

    tag = uuid.uuid4().hex[:8]
    with Session(engine) as s:
        actor = User(email=f"race-{tag}@example.test", hashed_password="x", role=UserRole.ORG_ADMIN,
                     first_name="Race", last_name="Actor", is_active=True)
        s.add(actor)
        s.flush()
        ACTOR["id"] = actor.id
        org = Organization(organization_name=f"Platform Race {tag}", organization_code=f"PR{tag}"[:20])
        s.add(org)
        s.flush()
        account = CommercialAccount(organization_id=org.id, status="active")
        s.add(account)
        s.flush()
        inv_svc = PlatformInvoiceService(s)
        inv = inv_svc.create_draft(account_id=account.id, actor_id=ACTOR["id"])
        inv_svc.add_item(invoice_id=inv.id, actor_id=ACTOR["id"], line_number=1, description="Plan", quantity=Decimal("1"),
                         unit_price=Decimal("100.00"))
        inv_svc.finalize(invoice_id=inv.id, actor_id=ACTOR["id"])
        ids = []
        for _ in range(payments):
            p = PlatformPaymentService(s).record(account_id=account.id, actor_id=ACTOR["id"], amount=Decimal("500"),
                                                 payment_method="manual")
            ids.append(p.id)
        s.commit()
        return inv.id, ids


def _race(engine, jobs):
    gate = threading.Barrier(len(jobs), timeout=30)
    out = [None] * len(jobs)

    def run(i):
        with Session(engine) as db:
            try:
                gate.wait()
                jobs[i](db)
                db.commit()
                out[i] = ("ok",)
            except ValueError as exc:
                db.rollback()
                out[i] = ("refused", str(exc)[:80])
            except Exception as exc:                                              # noqa: BLE001
                out[i] = ("error", repr(exc))

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(jobs))]
    [t.start() for t in threads]
    [t.join(90) for t in threads]
    return out


def _row(engine, invoice_id):
    with Session(engine) as s:
        inv = s.get(PlatformInvoice, invoice_id)
        return inv.paid_amount, inv.balance_due


def _no_error(out):
    assert not [o for o in out if o and o[0] == "error"], out
    assert None not in out, out


def test_two_concurrent_payments_both_count(engine):
    inv_id, _ = _seed(engine)
    out = _race(engine, [lambda db: PlatformInvoiceService(db).record_payment(invoice_id=inv_id, amount=Decimal("30"), actor_id=ACTOR["id"])
                         for _ in range(2)])
    _no_error(out)
    assert [o[0] for o in out] == ["ok", "ok"], out
    assert _row(engine, inv_id) == (Decimal("60"), Decimal("40"))


def test_two_concurrent_allocations_that_do_not_both_fit_exactly_one_applies(engine):
    inv_id, pays = _seed(engine, payments=2)
    out = _race(engine, [lambda db, p=p: PlatformPaymentService(db).allocate(payment_id=p, invoice_id=inv_id,
                                                                            amount=Decimal("60"), actor_id=ACTOR["id"])
                         for p in pays])
    _no_error(out)
    assert sorted(o[0] for o in out) == ["ok", "refused"], out
    assert _row(engine, inv_id) == (Decimal("60"), Decimal("40"))
    with Session(engine) as s:
        assert s.query(PlatformPaymentAllocation).filter_by(platform_invoice_id=inv_id).count() == 1


def test_two_concurrent_write_offs_both_count(engine):
    inv_id, _ = _seed(engine)
    out = _race(engine, [lambda db: PlatformInvoiceService(db).record_write_off(invoice_id=inv_id, amount=Decimal("30"), actor_id=ACTOR["id"])
                         for _ in range(2)])
    _no_error(out)
    assert [o[0] for o in out] == ["ok", "ok"], out
    assert _row(engine, inv_id)[1] == Decimal("40")


def test_two_concurrent_overpayments_allocate_to_the_balance_and_keep_the_rest(engine):
    inv_id, _ = _seed(engine)
    out = _race(engine, [lambda db: PlatformInvoiceService(db).record_payment(invoice_id=inv_id, amount=Decimal("80"), actor_id=ACTOR["id"])
                         for _ in range(2)])
    _no_error(out)
    assert [o[0] for o in out] == ["ok", "ok"], out
    assert _row(engine, inv_id) == (Decimal("100"), Decimal("0"))                     # never below 0, never above the total
    with Session(engine) as s:
        from sqlalchemy import func
        paid_in = s.query(func.sum(PlatformPayment.amount)).filter(PlatformPayment.commercial_account_id == s.get(PlatformInvoice, inv_id).commercial_account_id).scalar()
        allocated = s.query(func.sum(PlatformPaymentAllocation.amount)).filter_by(platform_invoice_id=inv_id).scalar()
    assert (paid_in, allocated) == (Decimal("160"), Decimal("100"))                   # 60 kept as unallocated credit, none lost


def test_a_payment_and_a_write_off_at_once_both_count_in_either_order(engine):
    inv_id, _ = _seed(engine)
    out = _race(engine, [
        lambda db: PlatformInvoiceService(db).record_payment(invoice_id=inv_id, amount=Decimal("30"), actor_id=ACTOR["id"]),
        lambda db: PlatformInvoiceService(db).record_write_off(invoice_id=inv_id, amount=Decimal("20"), actor_id=ACTOR["id"]),
    ])
    _no_error(out)
    assert [o[0] for o in out] == ["ok", "ok"], out
    assert _row(engine, inv_id) == (Decimal("30"), Decimal("50"))                     # 100 - 30 paid - 20 written off
