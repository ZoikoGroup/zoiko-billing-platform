"""Next batch (B5): platform_invoices.written_off_amount (migration f7c2a9e4b6d1, chained on e8a1c3d5f7b9).
The column is raised by a write-off in the same UPDATE that lowers the balance; reconciliation checks
balance_due = total - paid - written_off and still flags a real mismatch; the migration backfills and is reversible."""
import importlib.util
import pathlib
from decimal import Decimal

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.modules.commercial.models import CommercialAccount, PlatformInvoice, PlatformPayment
from app.modules.commercial.platform_invoice_service import PlatformInvoiceService, implied_written_off
from app.modules.commercial.platform_payment_service import PlatformPaymentService
from app.modules.commercial.platform_reconciliation_service import PlatformReconciliationService
from tests.test_platform_overpay_writeoff_b4 import invoice, state  # noqa: F401  (helpers)

MIGRATION = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions" / "f7c2a9e4b6d1_platform_invoice_written_off_amount.py"


@pytest.fixture()
def acct(db_session):
    a = CommercialAccount(organization_id=1, status="active")
    db_session.add(a)
    db_session.commit()
    return a


def written(db, iid):
    db.expire_all()
    return db.get(PlatformInvoice, iid).written_off_amount


def balance_exceptions(db):
    return [e for e in PlatformReconciliationService(db)._check_invoice_balances()]


def test_a_new_invoice_has_nothing_written_off(db_session, acct):
    iid = invoice(db_session, acct)
    assert written(db_session, iid) == Decimal("0")


def test_a_partial_write_off_raises_the_column_and_lowers_the_balance(db_session, acct):
    iid = invoice(db_session, acct)
    PlatformInvoiceService(db_session).record_write_off(invoice_id=iid, amount=Decimal("30"), actor_id=1)
    db_session.commit()
    assert written(db_session, iid) == Decimal("30")
    assert state(db_session, iid)[1:] == (Decimal("0"), Decimal("70"))
    PlatformInvoiceService(db_session).record_write_off(invoice_id=iid, amount=Decimal("20"), actor_id=1)
    db_session.commit()
    assert written(db_session, iid) == Decimal("50") and state(db_session, iid)[2] == Decimal("50")


def test_payment_then_write_off_then_payment_keeps_the_column_and_the_arithmetic(db_session, acct):
    iid = invoice(db_session, acct)
    svc = PlatformInvoiceService(db_session)
    svc.record_payment(invoice_id=iid, amount=Decimal("40"), actor_id=1)
    svc.record_write_off(invoice_id=iid, amount=Decimal("25"), actor_id=1)
    svc.record_payment(invoice_id=iid, amount=Decimal("10"), actor_id=1)
    db_session.commit()
    _, paid, bal = state(db_session, iid)
    assert (paid, bal, written(db_session, iid)) == (Decimal("50"), Decimal("25"), Decimal("25"))
    assert implied_written_off(db_session.get(PlatformInvoice, iid)) == Decimal("25")


def test_a_write_off_larger_than_the_balance_is_refused_and_the_column_stays(db_session, acct):
    iid = invoice(db_session, acct)
    with pytest.raises(ValueError):
        PlatformInvoiceService(db_session).record_write_off(invoice_id=iid, amount=Decimal("101"), actor_id=1)
    db_session.rollback()
    assert written(db_session, iid) == Decimal("0")


def test_reconciliation_passes_for_a_written_off_invoice(db_session, acct):
    iid = invoice(db_session, acct)
    svc = PlatformInvoiceService(db_session)
    svc.record_payment(invoice_id=iid, amount=Decimal("30"), actor_id=1)
    svc.record_write_off(invoice_id=iid, amount=Decimal("20"), actor_id=1)
    db_session.commit()
    assert balance_exceptions(db_session) == []


def test_reconciliation_still_catches_a_real_mismatch(db_session, acct):
    iid = invoice(db_session, acct)
    PlatformInvoiceService(db_session).record_write_off(invoice_id=iid, amount=Decimal("20"), actor_id=1)
    db_session.commit()
    db_session.query(PlatformInvoice).filter_by(id=iid).update({"balance_due": Decimal("65")})   # not explained by any write-off
    db_session.commit()
    found = balance_exceptions(db_session)
    assert len(found) == 1 and found[0].entity_id == iid
    assert found[0].detail["expected_balance_due"] == "80.00" or Decimal(found[0].detail["expected_balance_due"]) == Decimal("80")


def test_an_unrecorded_write_off_is_a_mismatch_not_silently_accepted(db_session, acct):
    """Balance lowered without the column (the old behaviour) is now flagged: that is what the column is for."""
    iid = invoice(db_session, acct)
    db_session.query(PlatformInvoice).filter_by(id=iid).update({"balance_due": Decimal("60")})
    db_session.commit()
    assert [e.entity_id for e in balance_exceptions(db_session)] == [iid]


# -- migration ---------------------------------------------------------------------

def _load():
    spec = importlib.util.spec_from_file_location("mig_f7c2a9e4b6d1", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _old_table(engine):
    md = sa.MetaData()
    t = sa.Table("platform_invoices", md, sa.Column("id", sa.Integer, primary_key=True),
                 sa.Column("total_amount", sa.Numeric(14, 2), nullable=False),
                 sa.Column("paid_amount", sa.Numeric(14, 2), nullable=False),
                 sa.Column("balance_due", sa.Numeric(14, 2), nullable=False))
    md.create_all(engine)
    return t


def test_the_migration_adds_the_column_backfills_and_the_downgrade_drops_only_it():
    engine = sa.create_engine("sqlite:///:memory:")
    t = _old_table(engine)
    mig = _load()
    assert mig.down_revision == "e8a1c3d5f7b9" and mig.revision == "f7c2a9e4b6d1"
    with engine.begin() as conn:
        conn.execute(t.insert(), [
            {"id": 1, "total_amount": 100, "paid_amount": 0, "balance_due": 100},      # nothing written off
            {"id": 2, "total_amount": 100, "paid_amount": 30, "balance_due": 50},      # 20 written off
            {"id": 3, "total_amount": 100, "paid_amount": 100, "balance_due": 0},      # fully paid
            {"id": 4, "total_amount": 100, "paid_amount": 0, "balance_due": 0},        # fully written off
            {"id": 5, "total_amount": 100, "paid_amount": 0, "balance_due": 120},      # odd data: never negative
        ])
        with Operations.context(MigrationContext.configure(conn)):
            mig.upgrade()
            mig.upgrade()                                                              # idempotent, same result
            cols = {c["name"]: c for c in sa.inspect(conn).get_columns("platform_invoices")}
            assert "written_off_amount" in cols and cols["written_off_amount"]["nullable"] is False
            got = dict(conn.execute(sa.text("SELECT id, written_off_amount FROM platform_invoices")).fetchall())
            assert {k: Decimal(str(v)) for k, v in got.items()} == {1: 0, 2: 20, 3: 0, 4: 100, 5: 0}
            mig.downgrade()
            mig.downgrade()                                                            # safe to repeat
            assert {c["name"] for c in sa.inspect(conn).get_columns("platform_invoices")} == {"id", "total_amount", "paid_amount", "balance_due"}
            assert conn.execute(sa.text("SELECT count(*) FROM platform_invoices")).scalar() == 5
