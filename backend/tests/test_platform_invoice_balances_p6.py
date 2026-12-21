"""Next batch (B1): platform (commercial) invoice balances change with one atomic UPDATE, as the tenant billing paths
do since Part 6. A stale read can no longer overwrite another request's change or overdraw a balance.
(SQLite unit tests; the real-PostgreSQL races are in test_platform_balances_race_pg.py.)"""
from decimal import Decimal

import pytest
from sqlalchemy import update
from sqlalchemy.orm.attributes import set_committed_value

from app.modules.commercial.enums import PlatformInvoiceStatus, PlatformPaymentStatus
from app.modules.commercial.models import CommercialAccount, PlatformInvoice, PlatformPaymentAllocation
from app.modules.commercial.platform_invoice_service import PlatformInvoiceService, PlatformInvoiceStateChanged
from app.modules.commercial.platform_payment_service import PlatformPaymentService


def issued_invoice(db, total="100.00"):
    account = CommercialAccount(organization_id=1, status="active")
    db.add(account)
    db.flush()
    svc = PlatformInvoiceService(db)
    inv = svc.create_draft(account_id=account.id, actor_id=1)
    svc.add_item(invoice_id=inv.id, actor_id=1, line_number=1, description="Plan", quantity=Decimal("1"),
                 unit_price=Decimal(total))
    svc.finalize(invoice_id=inv.id, actor_id=2)
    db.commit()
    return account, inv.id


def another_request_changes(db, invoice_id, **values):
    """What a concurrent request already COMMITTED, while this session keeps the stale object it read earlier."""
    stale = db.get(PlatformInvoice, invoice_id)
    before = {k: getattr(stale, k) for k in values}
    db.execute(update(PlatformInvoice.__table__).where(PlatformInvoice.__table__.c.id == invoice_id).values(**values))
    db.commit()
    stale = db.get(PlatformInvoice, invoice_id)
    for k, v in before.items():
        set_committed_value(stale, k, v)
    db.info.setdefault("keep", []).append(stale)          # the identity map is weak: keep the stale object alive


def row(db, invoice_id):
    db.expire_all()
    r = db.get(PlatformInvoice, invoice_id)
    return r.status, r.paid_amount, r.balance_due


def test_a_payment_is_a_relative_change_and_keeps_another_requests_payment(db_session):
    _, iid = issued_invoice(db_session)
    svc = PlatformInvoiceService(db_session)
    svc._get_invoice(iid)                                                   # this request read paid 0 / balance 100
    another_request_changes(db_session, iid, paid_amount=Decimal("30"), balance_due=Decimal("70"),
                            status=PlatformInvoiceStatus.PARTIALLY_PAID)
    svc.record_payment(invoice_id=iid, amount=Decimal("20"), actor_id=1)
    assert row(db_session, iid) == (PlatformInvoiceStatus.PARTIALLY_PAID, Decimal("50"), Decimal("50"))


def test_payments_to_the_full_total_mark_paid_and_an_excess_stays_as_unallocated_credit(db_session):
    _, iid = issued_invoice(db_session)
    svc = PlatformInvoiceService(db_session)
    svc.record_payment(invoice_id=iid, amount=Decimal("60"), actor_id=1)
    svc.record_payment(invoice_id=iid, amount=Decimal("60"), actor_id=1)       # only 40 fits; 20 stays on the payment
    status, paid, balance = row(db_session, iid)
    assert (status, paid, balance) == (PlatformInvoiceStatus.PAID, Decimal("100"), Decimal("0"))


def test_a_payment_on_an_invoice_voided_meanwhile_is_refused_and_writes_nothing(db_session):
    _, iid = issued_invoice(db_session)
    svc = PlatformInvoiceService(db_session)
    svc._get_invoice(iid)
    another_request_changes(db_session, iid, status=PlatformInvoiceStatus.VOIDED)
    with pytest.raises(PlatformInvoiceStateChanged):
        svc.record_payment(invoice_id=iid, amount=Decimal("10"), actor_id=1)
    assert row(db_session, iid) == (PlatformInvoiceStatus.VOIDED, Decimal("0"), Decimal("100"))


def test_a_refund_is_relative_to_the_paid_amount_now(db_session):
    _, iid = issued_invoice(db_session)
    svc = PlatformInvoiceService(db_session)
    svc.record_payment(invoice_id=iid, amount=Decimal("70"), actor_id=1)
    svc._get_invoice(iid)
    another_request_changes(db_session, iid, paid_amount=Decimal("60"), balance_due=Decimal("40"))   # a 10 refund landed
    svc.record_refund(invoice_id=iid, amount=Decimal("10"), actor_id=1)
    assert row(db_session, iid)[1:] == (Decimal("50"), Decimal("50"))


def test_a_write_off_is_relative_to_the_balance_now(db_session):
    _, iid = issued_invoice(db_session)
    svc = PlatformInvoiceService(db_session)
    svc._get_invoice(iid)
    another_request_changes(db_session, iid, balance_due=Decimal("40"))
    svc.record_write_off(invoice_id=iid, amount=Decimal("10"), actor_id=1)
    assert row(db_session, iid)[2] == Decimal("30")
    db_session.commit()
    with pytest.raises(PlatformInvoiceStateChanged):                              # more than the balance: refused, never below 0
        svc.record_write_off(invoice_id=iid, amount=Decimal("500"), actor_id=1)
    db_session.rollback()
    svc.record_write_off(invoice_id=iid, amount=Decimal("30"), actor_id=1)        # the whole balance closes it
    status, _, balance = row(db_session, iid)
    assert balance == Decimal("0") and status == PlatformInvoiceStatus.CREDITED


def test_an_allocation_larger_than_the_balance_now_is_refused_and_leaves_no_allocation_row(db_session):
    account, iid = issued_invoice(db_session)
    pay = PlatformPaymentService(db_session)
    payment = pay.record(account_id=account.id, actor_id=1, amount=Decimal("500"), payment_method="manual")
    db_session.commit()
    PlatformInvoiceService(db_session)._get_invoice(iid)                          # stale: balance 100
    another_request_changes(db_session, iid, paid_amount=Decimal("60"), balance_due=Decimal("40"),
                            status=PlatformInvoiceStatus.PARTIALLY_PAID)
    with pytest.raises(ValueError):
        pay.allocate(payment_id=payment.id, invoice_id=iid, amount=Decimal("60"), actor_id=1)
    assert row(db_session, iid)[1:] == (Decimal("60"), Decimal("40"))
    assert db_session.query(PlatformPaymentAllocation).filter_by(platform_invoice_id=iid).count() == 0


def test_two_allocations_that_each_fit_the_balance_alone_cannot_both_apply(db_session):
    account, iid = issued_invoice(db_session)
    pay = PlatformPaymentService(db_session)
    p1 = pay.record(account_id=account.id, actor_id=1, amount=Decimal("500"), payment_method="manual")
    p2 = pay.record(account_id=account.id, actor_id=1, amount=Decimal("500"), payment_method="manual")
    db_session.commit()
    pay.allocate(payment_id=p1.id, invoice_id=iid, amount=Decimal("60"), actor_id=1)
    db_session.commit()
    from sqlalchemy.orm.attributes import set_committed_value as scv
    scv(db_session.get(PlatformInvoice, iid), "balance_due", Decimal("100"))          # the second request's stale read
    with pytest.raises(ValueError):
        pay.allocate(payment_id=p2.id, invoice_id=iid, amount=Decimal("60"), actor_id=1)
    db_session.rollback()
    assert row(db_session, iid)[1:] == (Decimal("60"), Decimal("40"))


def test_deallocate_reverses_relative_to_the_values_now(db_session):
    account, iid = issued_invoice(db_session)
    pay = PlatformPaymentService(db_session)
    p = pay.record(account_id=account.id, actor_id=1, amount=Decimal("500"), payment_method="manual")
    db_session.commit()
    pay.allocate(payment_id=p.id, invoice_id=iid, amount=Decimal("60"), actor_id=1)
    db_session.commit()
    pay.deallocate(payment_id=p.id, invoice_id=iid, actor_id=1)
    status, paid, balance = row(db_session, iid)          # (status is left as it was: pre-existing behaviour)
    assert (paid, balance) == (Decimal("0"), Decimal("100"))
