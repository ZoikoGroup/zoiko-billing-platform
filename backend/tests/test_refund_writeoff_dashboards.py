"""Refund and write-off dashboards: values in the org's base currency, and
monthly trends of money actually refunded / written off (completed_at /
executed_at), not every row by created_at."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from app.modules.billing.models import (
    Refund, RefundStatus, RefundType, WriteOff, WriteOffStatus, WriteOffType,
)
from app.modules.billing.repositories.credit import RefundRepository
from app.modules.billing.repositories.write_off import WriteOffRepository
from tests.conftest import make_customer, make_organization

NOW = datetime.utcnow()
RATES = {"USD": 1.0, "EUR": 2.0}  # 1 EUR = 2 base units, to make conversion visible
THIS_MONTH = f"{date.today().year}-{date.today().month:02d}"


def _refund(db, org, cust, n, amount, currency, status, completed_at=None):
    db.add(Refund(organization_id=org, customer_id=cust, refund_number=n, refund_type=RefundType.FULL,
                  status=status, amount=Decimal(amount), currency=currency, completed_at=completed_at))


def _write_off(db, org, cust, n, amount, currency, status, executed_at=None):
    db.add(WriteOff(organization_id=org, customer_id=cust, write_off_number=n, write_off_type=list(WriteOffType)[0],
                    status=status, amount=Decimal(amount), currency=currency, executed_at=executed_at))


def test_refund_stats_and_trend(db_session):
    org = make_organization(db_session, code="RFDASH")
    cust = make_customer(db_session, org.id)
    _refund(db_session, org.id, cust.id, "R1", "100", "USD", RefundStatus.COMPLETED, NOW)
    _refund(db_session, org.id, cust.id, "R2", "50", "EUR", RefundStatus.COMPLETED, NOW)
    _refund(db_session, org.id, cust.id, "R3", "999", "USD", RefundStatus.CANCELLED)
    _refund(db_session, org.id, cust.id, "R4", "40", "USD", RefundStatus.COMPLETED, NOW - timedelta(days=500))
    db_session.commit()

    repo = RefundRepository(db_session)
    stats = repo.get_dashboard_stats(org.id, currency_rates=RATES)
    assert stats["completed_value"] == 240.0  # 100 + 50 EUR x 2 + 40

    trend = repo.get_monthly_trend(org.id, 12, currency_rates=RATES)
    assert len(trend) == 12 and trend[-1]["month"] == THIS_MONTH
    assert trend[-1] == {"month": THIS_MONTH, "count": 2, "total_amount": 200.0}  # cancelled one excluded
    assert sum(p["count"] for p in trend) == 2  # the 500-day-old refund is outside the window


def test_write_off_stats_and_trend(db_session):
    org = make_organization(db_session, code="WODASH")
    cust = make_customer(db_session, org.id)
    _write_off(db_session, org.id, cust.id, "W1", "300", "USD", WriteOffStatus.EXECUTED, NOW)
    _write_off(db_session, org.id, cust.id, "W2", "10", "EUR", WriteOffStatus.EXECUTED, NOW)
    _write_off(db_session, org.id, cust.id, "W3", "500", "USD", WriteOffStatus.DRAFT)
    db_session.commit()

    repo = WriteOffRepository(db_session)
    stats = repo.get_dashboard_stats(org.id, currency_rates=RATES)
    assert stats["executed_value"] == 320.0
    assert stats["outstanding_value"] == 500.0
    trend = repo.get_monthly_trend(org.id, 6, currency_rates=RATES)
    assert len(trend) == 6
    assert trend[-1] == {"month": THIS_MONTH, "count": 2, "total_amount": 320.0}  # draft excluded


def test_unallocated_total_is_the_remainder_of_every_payment(db_session):
    from app.modules.billing.models import InvoiceStatus
    from app.modules.billing.repositories.payment import PaymentRepository
    from app.modules.billing.services.payment_service import PaymentService
    from tests.conftest import make_invoice

    org = make_organization(db_session, code="UNALLOC")
    cust = make_customer(db_session, org.id)
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="1000.00",
                       invoice_number="INV-UA")
    svc = PaymentService(db_session)
    p1 = svc.record_payment(org.id, cust.id, "UA-1", Decimal("600.00"), date.today(), 1, currency="USD")
    svc.record_payment(org.id, cust.id, "UA-2", Decimal("100.00"), date.today(), 1, currency="USD")
    svc.allocate_payment(p1.id, org.id, inv.id, Decimal("450.00"), 1)

    result = PaymentRepository(db_session).list_unallocated(org.id, per_page=1, currency_rates={"USD": 1.0})
    assert result["total"] == 2
    assert result["total_unallocated_amount"] == 250.0  # 150 left on UA-1 + 100 on UA-2, not 700 face value
    assert len(result["items"]) == 1  # the total is not limited to the page
    left = {"UA-1": Decimal("150.00"), "UA-2": Decimal("100.00")}
    assert result["items"][0].unallocated_amount == left[result["items"][0].payment_number]


def test_payment_lists_return_the_customer_name(db_session):
    from app.modules.billing.repositories.payment import PaymentRepository
    from app.modules.billing.schemas import PaymentResponse, UnallocatedPaymentItem
    from app.modules.billing.services.payment_service import PaymentService

    org = make_organization(db_session, code="PAYNAME")
    cust = make_customer(db_session, org.id)
    cust.display_name = "Northwind Traders"
    db_session.commit()
    PaymentService(db_session).record_payment(org.id, cust.id, "PN-1", Decimal("10.00"), date.today(), 1, currency="USD")

    repo = PaymentRepository(db_session)
    listed = repo.list_paginated(org.id)["items"][0]
    unallocated = repo.list_unallocated(org.id)["items"][0]
    assert PaymentResponse.model_validate(listed).customer_name == "Northwind Traders"
    assert UnallocatedPaymentItem.model_validate(unallocated).customer_name == "Northwind Traders"
