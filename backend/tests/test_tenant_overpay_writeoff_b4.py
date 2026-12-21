"""Next batch (B4) on the TENANT billing paths: the same two questions as for platform invoices.
 1. Overpayment: a tenant payment is recorded in full, allocation is refused above the invoice balance, and the rest stays
    as the payment's unallocated amount (existing /payments/unallocated endpoints). Nothing is lost.
 2. A write-off must not come back: refunding a payment used to recompute balance_due as total - paid (fixed here)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import ZoikoException
from app.modules.billing.models import (
    BillingCustomer, Invoice, InvoiceItem, InvoiceStatus, Payment, PaymentAllocation, PaymentStatus, PaymentType,
)
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.payment_service import PaymentService
from app.modules.organizations.models import Organization


def seed(db, total="100"):
    tag = uuid.uuid4().hex[:8]
    org = Organization(organization_name=f"B4 {tag}", organization_code=f"B4{tag}"[:20])
    db.add(org)
    db.flush()
    cust = BillingCustomer(organization_id=org.id, customer_code=f"C{tag}", company_name="B4", display_name="B4", currency="USD")
    db.add(cust)
    db.flush()
    inv = Invoice(organization_id=org.id, customer_id=cust.id, invoice_number=f"INV-{tag}", status=InvoiceStatus.SENT,
                  total_amount=Decimal(total), balance_due=Decimal(total), paid_amount=Decimal("0"), currency="USD",
                  issue_date=date.today(), due_date=date.today())
    db.add(inv)
    db.flush()
    db.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description="S", quantity=Decimal("1"),
                       unit_price=Decimal(total), total=Decimal(total)))
    db.commit()
    return org, cust, inv


def payment(db, org, cust, amount):
    p = Payment(organization_id=org.id, customer_id=cust.id, payment_number=f"P-{uuid.uuid4().hex[:6]}",
                payment_type=PaymentType.MANUAL, status=PaymentStatus.CLEARED, amount=Decimal(amount), currency="USD",
                payment_date=date.today())
    db.add(p)
    db.commit()
    return p


def row(db, inv):
    db.expire_all()
    i = db.get(Invoice, inv.id)
    return i.status, i.paid_amount, i.balance_due


def test_a_tenant_overpayment_is_kept_in_full_and_allocation_stops_at_the_balance(db_session):
    org, cust, inv = seed(db_session)
    p = payment(db_session, org, cust, "130")
    svc = PaymentService(db_session)
    with pytest.raises(ZoikoException):
        svc.allocate_payment(p.id, org.id, inv.id, Decimal("130"), None)                 # more than the balance: refused
    db_session.rollback()
    svc.allocate_payment(p.id, org.id, inv.id, Decimal("100"), None)
    assert row(db_session, inv)[1:] == (Decimal("100"), Decimal("0"))                    # never below 0
    assert svc.get_unallocated_amount(p.id, org.id) == Decimal("30")                     # the excess is still there, visible


def test_refunding_a_payment_after_a_write_off_does_not_bring_the_write_off_back(db_session):
    org, cust, inv = seed(db_session)
    p = payment(db_session, org, cust, "30")
    svc, isvc = PaymentService(db_session), InvoiceService(db_session)
    svc.allocate_payment(p.id, org.id, inv.id, Decimal("30"), None)
    isvc.record_write_off(inv.id, org.id, Decimal("20"), None)
    assert row(db_session, inv)[1:] == (Decimal("30"), Decimal("50"))
    svc.reverse_allocations_for_refund(org.id, p.id, Decimal("30"), None)
    status, paid, balance = row(db_session, inv)
    assert (paid, balance) == (Decimal("0"), Decimal("80"))        # the old code gave 100: the 20 written off came back
    assert status == InvoiceStatus.REFUNDED


def test_a_partial_refund_reopens_only_the_refunded_amount(db_session):
    org, cust, inv = seed(db_session)
    p = payment(db_session, org, cust, "60")
    svc, isvc = PaymentService(db_session), InvoiceService(db_session)
    svc.allocate_payment(p.id, org.id, inv.id, Decimal("60"), None)
    isvc.record_write_off(inv.id, org.id, Decimal("10"), None)                           # balance 30
    svc.reverse_allocations_for_refund(org.id, p.id, Decimal("20"), None)
    status, paid, balance = row(db_session, inv)
    assert (paid, balance) == (Decimal("40"), Decimal("50")) and status == InvoiceStatus.PARTIALLY_PAID


def test_payment_then_write_off_then_payment_and_write_off_then_refund_on_the_tenant_invoice_path(db_session):
    org, cust, inv = seed(db_session)
    isvc = InvoiceService(db_session)
    isvc.record_payment(inv.id, org.id, Decimal("30"), None)
    isvc.record_write_off(inv.id, org.id, Decimal("20"), None)
    isvc.record_payment(inv.id, org.id, Decimal("30"), None)
    assert row(db_session, inv)[1:] == (Decimal("60"), Decimal("20"))                    # write-off kept
    isvc.record_refund(inv.id, org.id, Decimal("10"), None)
    assert row(db_session, inv)[1:] == (Decimal("50"), Decimal("30"))
    with pytest.raises(ZoikoException):
        isvc.record_payment(inv.id, org.id, Decimal("30.01"), None)                       # above the balance: refused, never below 0
