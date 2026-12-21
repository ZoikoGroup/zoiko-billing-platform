"""Next batch (B4): platform invoices never lose money or resurrect a write-off.
 1. A payment larger than the balance is recorded IN FULL; only up to the balance is allocated; the excess stays on the
    payment as unallocated credit (listed in the admin payments list) and can be allocated to another invoice later.
 2. The balance is total - allocated payments - applied credits - write-offs: a payment, refund or deallocation changes
    it by that amount only, so a write-off is never brought back."""
from decimal import Decimal

import pytest

from app.modules.commercial.enums import PlatformInvoiceStatus
from app.modules.commercial.models import CommercialAccount, PlatformInvoice, PlatformPayment, PlatformPaymentAllocation
from app.modules.commercial.platform_invoice_service import (
    PlatformInvoiceService, PlatformInvoiceStateChanged, implied_written_off,
)
from app.modules.commercial.platform_payment_service import PlatformPaymentService


def invoice(db, account, total="100.00"):
    svc = PlatformInvoiceService(db)
    inv = svc.create_draft(account_id=account.id, actor_id=1)
    svc.add_item(invoice_id=inv.id, actor_id=1, line_number=1, description="Plan", quantity=Decimal("1"), unit_price=Decimal(total))
    svc.finalize(invoice_id=inv.id, actor_id=2)
    db.commit()
    return inv.id


@pytest.fixture()
def acct(db_session):
    a = CommercialAccount(organization_id=1, status="active")
    db_session.add(a)
    db_session.commit()
    return a


def state(db, iid):
    db.expire_all()
    i = db.get(PlatformInvoice, iid)
    return i.status, i.paid_amount, i.balance_due


def unallocated(db, payment_id):
    db.expire_all()
    p = db.get(PlatformPayment, payment_id)
    allocated = sum(a.amount for a in db.query(PlatformPaymentAllocation).filter_by(platform_payment_id=payment_id))
    return p.amount - allocated


# -- 1. overpayment ---------------------------------------------------------------

def test_an_overpayment_allocates_up_to_the_balance_and_keeps_the_rest_as_credit(db_session, acct):
    iid = invoice(db_session, acct)
    PlatformInvoiceService(db_session).record_payment(invoice_id=iid, amount=Decimal("130"), actor_id=1)
    db_session.commit()
    assert state(db_session, iid) == (PlatformInvoiceStatus.PAID, Decimal("100"), Decimal("0"))
    pay = db_session.query(PlatformPayment).one()
    assert pay.amount == Decimal("130") and unallocated(db_session, pay.id) == Decimal("30")      # nothing lost


def test_the_excess_can_be_allocated_to_another_invoice_later_and_not_beyond_it(db_session, acct):
    first, second = invoice(db_session, acct), invoice(db_session, acct, "50.00")
    PlatformInvoiceService(db_session).record_payment(invoice_id=first, amount=Decimal("130"), actor_id=1)
    db_session.commit()
    pay = db_session.query(PlatformPayment).one()
    pay_svc = PlatformPaymentService(db_session)
    with pytest.raises(ValueError):                                         # more than what is left on the payment
        pay_svc.allocate(payment_id=pay.id, invoice_id=second, amount=Decimal("31"), actor_id=1)
    db_session.rollback()
    pay_svc.allocate(payment_id=pay.id, invoice_id=second, amount=Decimal("30"), actor_id=1)
    db_session.commit()
    assert state(db_session, second) == (PlatformInvoiceStatus.PARTIALLY_PAID, Decimal("30"), Decimal("20"))
    assert unallocated(db_session, pay.id) == Decimal("0")


def test_a_payment_on_an_already_paid_invoice_is_kept_whole_as_credit(db_session, acct):
    iid = invoice(db_session, acct)
    svc = PlatformInvoiceService(db_session)
    svc.record_payment(invoice_id=iid, amount=Decimal("100"), actor_id=1)
    svc.record_payment(invoice_id=iid, amount=Decimal("25"), actor_id=1)
    db_session.commit()
    assert state(db_session, iid) == (PlatformInvoiceStatus.PAID, Decimal("100"), Decimal("0"))
    assert sorted(unallocated(db_session, p.id) for p in db_session.query(PlatformPayment)) == [Decimal("0"), Decimal("25")]


def test_the_balance_never_goes_below_zero_by_any_path(db_session, acct):
    iid = invoice(db_session, acct)
    pay = PlatformPaymentService(db_session)
    p = pay.record(account_id=acct.id, actor_id=1, amount=Decimal("500"), payment_method="manual")
    db_session.commit()
    with pytest.raises(ValueError):
        pay.allocate(payment_id=p.id, invoice_id=iid, amount=Decimal("100.01"), actor_id=1)
    db_session.rollback()
    with pytest.raises(PlatformInvoiceStateChanged):
        PlatformInvoiceService(db_session).record_write_off(invoice_id=iid, amount=Decimal("100.01"), actor_id=1)
    db_session.rollback()
    assert state(db_session, iid)[2] == Decimal("100")


def test_the_admin_payments_list_shows_the_unallocated_amount(db_session, acct):
    from app.modules.commercial.commercial_billing_router import _payment_out

    iid = invoice(db_session, acct)
    PlatformInvoiceService(db_session).record_payment(invoice_id=iid, amount=Decimal("130"), actor_id=1)
    db_session.commit()
    rows = _payment_out(db_session, db_session.query(PlatformPayment).all())
    assert [(r["amount"], r["unallocated_amount"]) for r in rows] == [(Decimal("130.00"), Decimal("30.00"))]


# -- 2. write-offs are preserved ---------------------------------------------------

def test_payment_then_write_off_then_payment_never_brings_the_write_off_back(db_session, acct):
    iid = invoice(db_session, acct)
    svc = PlatformInvoiceService(db_session)
    svc.record_payment(invoice_id=iid, amount=Decimal("30"), actor_id=1)
    svc.record_write_off(invoice_id=iid, amount=Decimal("20"), actor_id=1)
    db_session.commit()
    assert state(db_session, iid)[1:] == (Decimal("30"), Decimal("50"))
    svc.record_payment(invoice_id=iid, amount=Decimal("30"), actor_id=1)
    db_session.commit()
    status, paid, balance = state(db_session, iid)
    assert (paid, balance) == (Decimal("60"), Decimal("20"))           # the old code gave 40: the 20 came back
    assert status == PlatformInvoiceStatus.PARTIALLY_PAID
    assert implied_written_off(db_session.get(PlatformInvoice, iid)) == Decimal("20")
    svc.record_payment(invoice_id=iid, amount=Decimal("20"), actor_id=1)
    db_session.commit()
    assert state(db_session, iid) == (PlatformInvoiceStatus.PAID, Decimal("80"), Decimal("0"))


def test_write_off_then_refund_keeps_the_write_off(db_session, acct):
    iid = invoice(db_session, acct)
    svc = PlatformInvoiceService(db_session)
    svc.record_payment(invoice_id=iid, amount=Decimal("30"), actor_id=1)
    svc.record_write_off(invoice_id=iid, amount=Decimal("20"), actor_id=1)
    svc.record_refund(invoice_id=iid, amount=Decimal("10"), actor_id=1)
    db_session.commit()
    status, paid, balance = state(db_session, iid)
    assert (paid, balance) == (Decimal("20"), Decimal("60"))            # the old code gave 80
    assert implied_written_off(db_session.get(PlatformInvoice, iid)) == Decimal("20")


def test_a_refund_cannot_exceed_what_was_paid(db_session, acct):
    iid = invoice(db_session, acct)
    svc = PlatformInvoiceService(db_session)
    svc.record_payment(invoice_id=iid, amount=Decimal("30"), actor_id=1)
    db_session.commit()
    with pytest.raises(PlatformInvoiceStateChanged):
        svc.record_refund(invoice_id=iid, amount=Decimal("30.01"), actor_id=1)
    db_session.rollback()
    assert state(db_session, iid)[1:] == (Decimal("30"), Decimal("70"))


def test_a_partial_write_off_lowers_only_the_balance_and_keeps_the_invoice_open(db_session, acct):
    iid = invoice(db_session, acct)
    PlatformInvoiceService(db_session).record_write_off(invoice_id=iid, amount=Decimal("40"), actor_id=1)
    db_session.commit()
    status, paid, balance = state(db_session, iid)
    assert (paid, balance) == (Decimal("0"), Decimal("60")) and status != PlatformInvoiceStatus.CREDITED


def test_deallocating_returns_exactly_the_allocated_amount_and_keeps_a_write_off(db_session, acct):
    iid = invoice(db_session, acct)
    svc, pay = PlatformInvoiceService(db_session), PlatformPaymentService(db_session)
    svc.record_write_off(invoice_id=iid, amount=Decimal("20"), actor_id=1)
    p = pay.record(account_id=acct.id, actor_id=1, amount=Decimal("50"), payment_method="manual")
    db_session.commit()
    pay.allocate(payment_id=p.id, invoice_id=iid, amount=Decimal("50"), actor_id=1)
    db_session.commit()
    assert state(db_session, iid)[1:] == (Decimal("50"), Decimal("30"))
    pay.deallocate(payment_id=p.id, invoice_id=iid, actor_id=1)
    db_session.commit()
    assert state(db_session, iid)[1:] == (Decimal("0"), Decimal("80"))  # total 100 - write-off 20, not 100
