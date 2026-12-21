"""Part 6 (next release): invoice writes are conditional at WRITE time. A stale read can no longer void an issued invoice,
edit a finalized one or overdraw a balance: each answers 409 INVOICE_STATE_CHANGED and writes nothing.
(SQLite unit tests; the real-PostgreSQL races are in test_invoice_writes_race_pg.py.)"""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import update

from app.core.exceptions import ZoikoException
from app.modules.billing.models import (
    BillingCustomer, CreditNote, CreditNoteStatus, CreditNoteType, Invoice, InvoiceItem, InvoiceStatus,
)
from app.modules.billing.services.credit_note_service import CreditNoteService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.organizations.models import Organization


def seed(db, status=InvoiceStatus.DRAFT, total="100", balance=None, paid="0"):
    tag = uuid.uuid4().hex[:8]
    org = Organization(organization_name=f"P6 {tag}", organization_code=f"P6{tag}"[:20])
    db.add(org)
    db.flush()
    cust = BillingCustomer(organization_id=org.id, customer_code=f"C{tag}", company_name="P6", display_name="P6", currency="USD")
    db.add(cust)
    db.flush()
    inv = Invoice(organization_id=org.id, customer_id=cust.id, invoice_number=f"INV-{tag}", status=status,
                  total_amount=Decimal(total), balance_due=Decimal(balance or total), paid_amount=Decimal(paid),
                  currency="USD", issue_date=date.today(), due_date=date.today())
    db.add(inv)
    db.flush()
    db.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description="S", quantity=Decimal("1"),
                       unit_price=Decimal(total), total=Decimal(total)))
    db.commit()
    return org, cust, inv


def another_request_changes(db, inv, **values):
    """What a concurrent request already COMMITTED, while this session keeps the stale object it read earlier."""
    from sqlalchemy.orm.attributes import set_committed_value

    stale = db.query(Invoice).filter(Invoice.id == inv.id).one()
    before = {k: getattr(stale, k) for k in values}
    db.execute(update(Invoice.__table__).where(Invoice.__table__.c.id == inv.id).values(**values))
    db.commit()
    stale = db.query(Invoice).filter(Invoice.id == inv.id).one()
    for k, v in before.items():                                   # this request still holds what it read
        set_committed_value(stale, k, v)


def _409(excinfo):
    assert excinfo.value.status_code == 409 and excinfo.value.error_code == "INVOICE_STATE_CHANGED"


def _db_row(db, inv):
    db.expire_all()
    row = db.query(Invoice).filter(Invoice.id == inv.id).one()
    return row.status, row.balance_due, row.paid_amount


# -- (a) void / cancel ----------------------------------------------------------

@pytest.mark.parametrize("method", ["void_invoice", "cancel_invoice"])
def test_a_stale_draft_read_cannot_void_an_invoice_another_request_issued(db_session, method):
    org, _, inv = seed(db_session)
    svc = InvoiceService(db_session)
    svc.repo.get_by_id(inv.id, org.id)                        # this request read DRAFT
    another_request_changes(db_session, inv, status=InvoiceStatus.SENT)     # another request issued it
    with pytest.raises(ZoikoException) as e:
        getattr(svc, method)(inv.id, org.id, "mistake", None)
    _409(e)
    assert _db_row(db_session, inv)[0] == InvoiceStatus.SENT


def test_void_still_works_from_the_status_it_read(db_session):
    org, _, inv = seed(db_session, status=InvoiceStatus.SENT)
    InvoiceService(db_session).void_invoice(inv.id, org.id, "duplicate", None)
    assert _db_row(db_session, inv)[0] == InvoiceStatus.CANCELLED


def test_finalize_losing_to_a_void_answers_state_changed(db_session):
    org, _, inv = seed(db_session)
    svc = InvoiceService(db_session)
    svc.repo.get_by_id(inv.id, org.id)
    another_request_changes(db_session, inv, status=InvoiceStatus.CANCELLED)
    with pytest.raises(ZoikoException) as e:
        svc._claim_issue(db_session.get(Invoice, inv.id))
    _409(e)


# -- (b) edit / recalculate -----------------------------------------------------

@pytest.mark.parametrize("name", ["update", "add_item", "recalculate"])
def test_edits_need_a_draft_at_write_time(db_session, name):
    org, _, inv = seed(db_session)
    svc = InvoiceService(db_session)
    svc.repo.get_by_id(inv.id, org.id)
    another_request_changes(db_session, inv, status=InvoiceStatus.SENT)
    calls = {
        "update": lambda: svc.update_invoice(inv.id, org.id, None, notes="late edit"),
        "add_item": lambda: svc.add_item(inv.id, org.id, description="x", quantity=Decimal("1"), unit_price=Decimal("5")),
        "recalculate": lambda: svc.recalculate_invoice(inv.id, org.id),
    }
    with pytest.raises(ZoikoException) as e:
        calls[name]()
    _409(e)
    db_session.expire_all()
    assert db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).count() == 1
    assert db_session.get(Invoice, inv.id).notes != "late edit"


def test_a_draft_still_edits(db_session):
    org, _, inv = seed(db_session)
    InvoiceService(db_session).update_invoice(inv.id, org.id, None, notes="fine")
    assert db_session.get(Invoice, inv.id).notes == "fine"


# -- (c) balances ---------------------------------------------------------------

def test_payment_on_a_stale_balance_cannot_overdraw(db_session):
    org, _, inv = seed(db_session, status=InvoiceStatus.SENT)
    svc = InvoiceService(db_session)
    svc.repo.get_by_id(inv.id, org.id)                        # sees balance 100
    another_request_changes(db_session, inv, balance_due=Decimal("40"), paid_amount=Decimal("60"))
    with pytest.raises(ZoikoException) as e:
        svc.record_payment(inv.id, org.id, Decimal("60"), None)
    _409(e)
    assert _db_row(db_session, inv)[1:] == (Decimal("40"), Decimal("60"))


def test_payment_applies_as_a_relative_change_and_never_goes_negative(db_session):
    org, _, inv = seed(db_session, status=InvoiceStatus.SENT)
    svc = InvoiceService(db_session)
    svc.record_payment(inv.id, org.id, Decimal("60"), None)
    assert _db_row(db_session, inv) == (InvoiceStatus.PARTIALLY_PAID, Decimal("40"), Decimal("60"))
    with pytest.raises(ZoikoException):
        svc.record_payment(inv.id, org.id, Decimal("60"), None)
    svc.record_payment(inv.id, org.id, Decimal("40"), None)
    assert _db_row(db_session, inv) == (InvoiceStatus.PAID, Decimal("0"), Decimal("100"))


def test_a_payment_after_another_request_changed_the_balance_keeps_that_change(db_session):
    """The old code wrote back balance - amount from its own stale read, erasing the other request's change."""
    org, _, inv = seed(db_session, status=InvoiceStatus.SENT)
    svc = InvoiceService(db_session)
    svc.repo.get_by_id(inv.id, org.id)
    another_request_changes(db_session, inv, balance_due=Decimal("70"), paid_amount=Decimal("30"))     # a 30 payment landed
    svc.record_payment(inv.id, org.id, Decimal("20"), None)
    assert _db_row(db_session, inv)[1:] == (Decimal("50"), Decimal("50"))


def test_write_off_and_refund_are_conditional_too(db_session):
    org, _, inv = seed(db_session, status=InvoiceStatus.SENT)
    svc = InvoiceService(db_session)
    svc.repo.get_by_id(inv.id, org.id)
    another_request_changes(db_session, inv, balance_due=Decimal("10"))
    with pytest.raises(ZoikoException) as e:
        svc.record_write_off(inv.id, org.id, Decimal("50"), None)
    _409(e)
    with pytest.raises(ZoikoException):
        svc.record_refund(inv.id, org.id, Decimal("5"), None)         # nothing was paid
    assert _db_row(db_session, inv)[1:] == (Decimal("10"), Decimal("0"))


def test_two_credit_notes_cannot_both_spend_the_same_balance(db_session):
    org, cust, inv = seed(db_session, status=InvoiceStatus.SENT)
    notes = []
    for i in range(2):
        cn = CreditNote(organization_id=org.id, customer_id=cust.id, invoice_id=inv.id, credit_note_number=f"CN-{i}-{uuid.uuid4().hex[:6]}",
                        credit_note_type=CreditNoteType.ADJUSTMENT, status=CreditNoteStatus.ISSUED,
                        total_amount=Decimal("60"), remaining_amount=Decimal("60"), currency="USD", issue_date=date.today())
        db_session.add(cn)
        notes.append(cn)
    db_session.commit()
    svc = CreditNoteService(db_session)
    svc.apply_to_invoice(notes[0].id, org.id, inv.id, Decimal("60"), None)
    # the second request pre-checked against a 100 balance; the atomic update refuses 60 on the real 40
    from sqlalchemy.orm.attributes import set_committed_value

    set_committed_value(db_session.get(Invoice, inv.id), "balance_due", Decimal("100"))
    with pytest.raises(ZoikoException) as e:
        svc.apply_to_invoice(notes[1].id, org.id, inv.id, Decimal("60"), None)
    assert e.value.status_code in (400, 409)      # 400 by the pre-check on a fresh read, 409 from the atomic update
    status, balance, paid = _db_row(db_session, inv)
    assert (balance, paid) == (Decimal("40"), Decimal("60"))
    db_session.expire_all()
    assert db_session.get(CreditNote, notes[1].id).remaining_amount == Decimal("60")
