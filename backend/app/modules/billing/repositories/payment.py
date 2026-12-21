from datetime import date as date_cls, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import case, func
from sqlalchemy.orm import joinedload

from app.modules.billing.models import (
    BillingCustomer,
    Invoice,
    Payment,
    PaymentAllocation,
    PaymentAttempt,
    PaymentMethod,
)
from app.modules.billing.repositories.base import BaseRepository


class PaymentMethodRepository(BaseRepository[PaymentMethod]):
    def __init__(self, db):
        super().__init__(db, PaymentMethod)

    def list_by_customer(
        self,
        organization_id: int,
        customer_id: int,
        active_only: bool = True,
    ) -> List[PaymentMethod]:
        return self.list_all(organization_id, active_only=active_only, customer_id=customer_id)

    def get_default(self, organization_id: int, customer_id: int) -> Optional[PaymentMethod]:
        return self.get_first(
            organization_id,
            customer_id=customer_id,
            is_default=True,
        )

    def set_default(self, organization_id: int, method_id: int) -> PaymentMethod:
        method = self.get_by_id(method_id, organization_id)
        self.db.query(PaymentMethod).filter(
            PaymentMethod.customer_id == method.customer_id,
            PaymentMethod.organization_id == organization_id,
        ).update({"is_default": False})
        method.is_default = True
        self.db.commit()
        self.db.refresh(method)
        return method

    def list_paginated(
        self,
        organization_id: int,
        page: int = 1,
        per_page: int = 20,
        sort_by: Optional[str] = None,
        sort_order: str = "asc",
        active_only: bool = True,
        search_term: Optional[str] = None,
        customer_id: Optional[int] = None,
        payment_type: Optional[str] = None,
        search_fields: Optional[List[str]] = None,
        **filters: Any,
    ) -> Dict[str, Any]:
        if customer_id:
            filters["customer_id"] = customer_id
        if payment_type:
            filters["payment_type"] = payment_type
        filters.pop("search_fields", None)
        return super().list_paginated(
            organization_id=organization_id,
            page=page,
            per_page=per_page,
            sort_by=sort_by or "created_at",
            sort_order=sort_order or "desc",
            active_only=active_only,
            search_term=search_term,
            search_fields=search_fields or ["card_brand", "bank_name", "gateway"],
            **filters,
        )


class PaymentRepository(BaseRepository[Payment]):
    def __init__(self, db):
        super().__init__(db, Payment)

    @staticmethod
    def _rate_case(column, currency_rates):
        """Build a CASE expression to convert amounts by currency rate.

        currency_rates: {currency_code: multiplier_to_base, ...}
        Returns an expression that can be multiplied with an amount column.

        Uses Decimal for the coefficients so that Numeric(amount) * rate stays
        in Decimal arithmetic — matching dashboard_service. Mixing a raw float
        rate into a Numeric*float product lets binary-float rounding drift by a
        fraction of a paisa across many summed rows, which surfaces as a
        ₹0.01 difference between "Paid Amount" and "Collections".
        """
        if not currency_rates:
            return Decimal("1.0")
        clauses = [
            (column == curr, Decimal(str(rate)))
            for curr, rate in currency_rates.items()
            if rate != 1.0
        ]
        if not clauses:
            return Decimal("1.0")
        return case(*clauses, else_=Decimal("1.0"))

    def get_by_number(self, organization_id: int, number: str) -> Optional[Payment]:
        return self.get_first(organization_id, payment_number=number)

    def get_by_transaction_id(self, organization_id: int, transaction_id: str) -> Optional[Payment]:
        return self.get_first(organization_id, transaction_id=transaction_id)

    def get_by_id_for_update(self, id: int, organization_id: int) -> Payment:
        """Row-level lock for preventing concurrent over-refund/over-allocation.
        Falls back to plain read on SQLite (local dev) where FOR UPDATE is unsupported."""
        query = self.db.query(Payment).filter(Payment.id == id)
        try:
            query = query.with_for_update(nowait=False)
        except NotImplementedError:
            pass  # SQLite does not support row-level locking
        query = self._org_filter(query, organization_id)
        obj = query.first()
        if not obj:
            from app.core.exceptions import NotFoundException
            raise NotFoundException("Payment", id)
        return obj

    def list_by_customer(
        self,
        organization_id: int,
        customer_id: int,
        active_only: bool = True,
    ) -> List[Payment]:
        return self.list_all(organization_id, active_only=active_only, customer_id=customer_id)

    def list_by_status(
        self,
        organization_id: int,
        status: str,
        active_only: bool = True,
    ) -> List[Payment]:
        return self.list_all(organization_id, active_only=active_only, status=status)

    def list_paginated(
        self,
        organization_id: int,
        page: int = 1,
        per_page: int = 20,
        sort_by: Optional[str] = None,
        sort_order: str = "desc",
        active_only: bool = True,
        search_term: Optional[str] = None,
        customer_id: Optional[int] = None,
        status: Optional[str] = None,
        payment_type: Optional[str] = None,
        search_fields: Optional[List[str]] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        subscription_id: Optional[int] = None,
        **filters: Any,
    ) -> Dict[str, Any]:
        if subscription_id:
            # Payments applied to this subscription's invoices.
            filters["extra_conditions"] = [Payment.id.in_(
                self.db.query(PaymentAllocation.payment_id)
                .join(Invoice, Invoice.id == PaymentAllocation.invoice_id)
                .filter(PaymentAllocation.organization_id == organization_id,
                        Invoice.subscription_id == subscription_id)
            )]
        if customer_id:
            filters["customer_id"] = customer_id
        if status:
            filters["status"] = status
        if payment_type:
            filters["payment_type"] = payment_type
        filters.pop("search_fields", None)
        result = super().list_paginated(
            organization_id=organization_id,
            page=page,
            per_page=per_page,
            sort_by=sort_by or "payment_date",
            sort_order=sort_order or "desc",
            active_only=active_only,
            search_term=search_term,
            search_fields=search_fields or ["payment_number", "transaction_id", "notes"],
            date_field="payment_date",
            date_from=date_from,
            date_to=date_to,
            **filters,
        )
        self._load_customers(result["items"])
        return result

    def _load_customers(self, payments: List[Payment]) -> None:
        """Load the customers of these payments in one query, so showing
        each payment's customer_name does not cost a query per row."""
        ids = {p.customer_id for p in payments}
        if not ids:
            return
        customers = self.db.query(BillingCustomer).filter(BillingCustomer.id.in_(ids)).all()
        for payment in payments:
            payment.customer  # read while `customers` keeps them in the session
        del customers

    def get_total_collected(
        self,
        organization_id: int,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        currency_rates: Optional[Dict[str, float]] = None,
    ) -> float:
        rate = self._rate_case(Payment.currency, currency_rates)
        query = self.db.query(
            func.coalesce(func.sum(Payment.amount * rate), 0)
        ).filter(
            Payment.organization_id == organization_id,
            Payment.status == "cleared",
        )
        if date_from:
            date_from = date_cls.fromisoformat(date_from) if isinstance(date_from, str) else date_from
            query = query.filter(Payment.payment_date >= date_from)
        if date_to:
            date_to = date_cls.fromisoformat(date_to) if isinstance(date_to, str) else date_to
            query = query.filter(Payment.payment_date <= date_to)
        from app.modules.billing.services.metrics import base_money
        return base_money(self.db, organization_id)(query.scalar())

    def get_collected_against_overdue_invoices(
        self,
        organization_id: int,
        currency_rates: Optional[Dict[str, float]] = None,
    ) -> float:
        """Real money collected against invoices that had already gone past
        their due date by the time the payment came in -- independent of
        whether a CollectionsCase/DunningCase was ever opened for that
        invoice (QA-36: those cases are opened by a scheduled job or a
        manual escalation, NOT automatically for every overdue invoice, so
        CollectionsCase.amount_collected alone silently reads $0 on any org
        where no case exists yet even though real recovered money exists).

        A cleared payment's PaymentAllocation "counts" here when the
        invoice it was applied to had a due_date on/before the payment
        date -- i.e. the invoice was overdue (fully or partially) at the
        moment that money was collected, regardless of the invoice's
        current status (it may since have become fully PAID) or whether
        any collections workflow ever touched it.
        """
        from app.modules.billing.models import Invoice

        rate = self._rate_case(Payment.currency, currency_rates)
        result = (
            self.db.query(func.coalesce(func.sum(PaymentAllocation.amount * rate), 0))
            .join(Payment, PaymentAllocation.payment_id == Payment.id)
            .join(Invoice, PaymentAllocation.invoice_id == Invoice.id)
            .filter(
                PaymentAllocation.organization_id == organization_id,
                Payment.organization_id == organization_id,
                Invoice.organization_id == organization_id,
                Payment.status == "cleared",
                Payment.is_active == True,
                Invoice.due_date.isnot(None),
                # Paid after the due date: due today is not yet overdue
                # (same boundary as the canonical overdue rule).
                Payment.payment_date > Invoice.due_date,
            )
            .scalar()
        )
        from app.modules.billing.services.metrics import base_money
        return base_money(self.db, organization_id)(result)

    def get_daily_payment_trend(
        self,
        organization_id: int,
        start_date,
        end_date,
        currency_rates: Optional[Dict[str, float]] = None,
    ) -> List:
        """Return daily aggregated cleared payments between start_date and end_date."""
        from datetime import timedelta as td
        rate = self._rate_case(Payment.currency, currency_rates)
        rows = (
            self.db.query(
                Payment.payment_date.label("day"),
                func.coalesce(func.sum(Payment.amount * rate), 0).label("amount"),
                func.count(Payment.id).label("count"),
            )
            .filter(
                Payment.organization_id == organization_id,
                Payment.status == "cleared",
                Payment.payment_date >= start_date,
                Payment.payment_date <= end_date,
            )
            .group_by(Payment.payment_date)
            .order_by(Payment.payment_date)
            .all()
        )
        from app.modules.billing.services.metrics import base_money
        money = base_money(self.db, organization_id)
        lookup = {r.day: (money(r.amount), r.count) for r in rows}
        result = []
        current = start_date
        while current <= end_date:
            amt, cnt = lookup.get(current, (0.0, 0))
            result.append({
                "date": current.strftime("%b %d"),
                "period": current.strftime("%b %d"),
                "amount": amt,
                "count": cnt,
            })
            current += td(days=1)
        return result

    def get_monthly_payment_trend(
        self,
        organization_id: int,
        start_date,
        end_date,
        currency_rates: Optional[Dict[str, float]] = None,
    ) -> List:
        """Return monthly aggregated cleared payments between start_date and end_date."""
        from datetime import timedelta as td
        from sqlalchemy import extract as sa_extract
        rate = self._rate_case(Payment.currency, currency_rates)
        rows = (
            self.db.query(
                sa_extract("year", Payment.payment_date).label("yr"),
                sa_extract("month", Payment.payment_date).label("mo"),
                func.coalesce(func.sum(Payment.amount * rate), 0).label("amount"),
                func.count(Payment.id).label("count"),
            )
            .filter(
                Payment.organization_id == organization_id,
                Payment.status == "cleared",
                Payment.payment_date >= start_date,
                Payment.payment_date <= end_date,
            )
            .group_by("yr", "mo")
            .order_by("yr", "mo")
            .all()
        )
        from app.modules.billing.services.metrics import base_money
        money = base_money(self.db, organization_id)
        lookup = {(int(r.yr), int(r.mo)): (money(r.amount), r.count) for r in rows}
        from app.modules.billing.utils.date_utils import MONTH_NAMES
        result = []
        current = start_date.replace(day=1)
        end_month = end_date.replace(day=1)
        while current <= end_month:
            amt, cnt = lookup.get((current.year, current.month), (0.0, 0))
            result.append({
                "month": MONTH_NAMES[current.month - 1],
                "period": f"{MONTH_NAMES[current.month - 1]} {current.year}",
                "amount": amt,
                "count": cnt,
            })
            if current.month == 12:
                current = current.replace(year=current.year + 1, month=1)
            else:
                current = current.replace(month=current.month + 1)
        return result

    def get_dashboard_stats(self, organization_id: int, currency_rates: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        """Single grouped-aggregate query over the FULL org dataset, mirroring
        RefundRepository.get_dashboard_stats (repositories/credit.py). Backs
        the KPI tiles on both payment-dashboard.jsx ("Cleared Amount" /
        "Average Payment Value") and payment-list.jsx ("Refunded" /
        "Outstanding" / "Avg/Day") — those pages previously derived these
        numbers client-side from only their most-recently fetched page/window
        of payments, so totals silently excluded every older row.

        "Outstanding" here means the sum of PENDING-status payments (payments
        collected but not yet cleared) — a different concept from the main
        billing dashboard's "outstanding_amount" (BillingDashboardRepository /
        dashboard_service.py), which is SUM(Invoice.balance_due): unpaid
        invoice balance. Both are legitimate, differently-scoped metrics; this
        one is intentionally about payment-record status, not invoice status.

        avg_per_day is computed from a second, narrow query scoped to the
        trailing 30 calendar days (today inclusive) of CLEARED payments,
        divided by the fixed 30-day window length -- not by however many of
        those days actually had a payment -- so a quiet day pulls the average
        down instead of being invisible.
        """
        rate = self._rate_case(Payment.currency, currency_rates)

        def _sum_if(condition):
            # Converted to the org's base currency (amounts in different
            # currencies used to be added together as-is).
            return func.coalesce(func.sum(case((condition, Payment.amount * rate), else_=0)), 0)

        def _count_if(condition):
            return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)

        row = self.db.query(
            func.count(Payment.id),
            _sum_if(Payment.status == "cleared"),
            _count_if(Payment.status == "cleared"),
            _sum_if(Payment.status == "refunded"),
            _count_if(Payment.status == "refunded"),
            _sum_if(Payment.status == "pending"),
            _count_if(Payment.status == "pending"),
            _count_if(Payment.status == "failed"),
            _count_if(Payment.status == "processing"),
            _count_if(Payment.status == "cancelled"),
        ).filter(
            Payment.organization_id == organization_id,
            Payment.is_active == True,
        ).one()

        (
            total_count, cleared_amount, cleared_count, refunded_amount, refunded_count,
            outstanding_amount, pending_count, failed_count, processing_count, cancelled_count,
        ) = row

        from app.modules.billing.services.metrics import base_money
        money = base_money(self.db, organization_id)
        cleared_dec = Decimal(str(cleared_amount))
        cleared_amount = money(cleared_amount)
        cleared_count = int(cleared_count)
        avg_payment_value = money(cleared_dec / cleared_count) if cleared_count else 0.0

        window_days = 30
        window_start = date_cls.today() - timedelta(days=window_days - 1)
        cleared_30_dec = Decimal(str(
            self.db.query(func.coalesce(func.sum(Payment.amount * rate), 0)).filter(
                Payment.organization_id == organization_id,
                Payment.is_active == True,
                Payment.status == "cleared",
                Payment.payment_date >= window_start,
            ).scalar() or 0
        ))
        cleared_amount_last_30_days = money(cleared_30_dec)
        avg_per_day = money(cleared_30_dec / window_days)

        return {
            "total_count": int(total_count),
            "cleared_amount": cleared_amount,
            "cleared_count": cleared_count,
            "avg_payment_value": avg_payment_value,
            "refunded_amount": money(refunded_amount),
            "refunded_count": int(refunded_count),
            "outstanding_amount": money(outstanding_amount),
            "pending_count": int(pending_count),
            "failed_count": int(failed_count),
            "processing_count": int(processing_count),
            "cancelled_count": int(cancelled_count),
            "avg_per_day": avg_per_day,
            "avg_per_day_window_days": window_days,
            "cleared_amount_last_30_days": cleared_amount_last_30_days,
        }

    def list_unallocated(
        self, organization_id: int, page: int = 1, per_page: int = 20,
        currency_rates: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """Cleared payments with money not yet allocated to invoices. Each
        item carries its unallocated_amount (amount - allocations), and
        total_unallocated_amount is that remainder over ALL of them, in base
        currency -- the dashboard used to add up the face value of the 50
        most recent instead."""
        from sqlalchemy import select, func as sa_func

        from app.modules.billing.services.metrics import base_money, rate_case
        subq = (
            select(PaymentAllocation.payment_id, sa_func.coalesce(sa_func.sum(PaymentAllocation.amount), 0).label("total_alloc"))
            .group_by(PaymentAllocation.payment_id)
            .subquery()
        )
        query = (
            self.db.query(Payment)
            .outerjoin(subq, Payment.id == subq.c.payment_id)
            .filter(
                Payment.organization_id == organization_id,
                Payment.status == "cleared",
                Payment.is_active == True,
                sa_func.coalesce(subq.c.total_alloc, 0) < Payment.amount,
            )
            .order_by(Payment.created_at.desc())
        )
        remainder = Payment.amount - sa_func.coalesce(subq.c.total_alloc, 0)
        total = query.count()
        total_unallocated = query.with_entities(
            sa_func.coalesce(sa_func.sum(remainder * rate_case(Payment.currency, currency_rates)), 0)
        ).order_by(None).scalar()
        rows = query.with_entities(Payment, remainder).options(joinedload(Payment.customer)).offset((page - 1) * per_page).limit(per_page).all()
        items = []
        for payment, left in rows:
            payment.unallocated_amount = Decimal(str(left))
            items.append(payment)
        pages = max(1, (total + per_page - 1) // per_page)
        return {
            "items": items,
            "total": total,
            "total_unallocated_amount": base_money(self.db, organization_id)(total_unallocated),
            "page": page,
            "per_page": per_page,
            "pages": pages,
        }


class PaymentAllocationRepository(BaseRepository[PaymentAllocation]):
    def __init__(self, db):
        super().__init__(db, PaymentAllocation)

    def list_by_payment(self, organization_id: int, payment_id: int) -> List[PaymentAllocation]:
        query = self.db.query(PaymentAllocation).filter(
            PaymentAllocation.payment_id == payment_id,
        )
        query = self._org_filter(query, organization_id)
        return query.all()

    def list_by_invoice(self, organization_id: int, invoice_id: int) -> List[PaymentAllocation]:
        query = self.db.query(PaymentAllocation).filter(
            PaymentAllocation.invoice_id == invoice_id,
        )
        query = self._org_filter(query, organization_id)
        return query.all()

    def get_total_allocated_to_invoice(self, organization_id: int, invoice_id: int) -> Decimal:
        query = self.db.query(
            func.coalesce(func.sum(PaymentAllocation.amount), 0)
        ).filter(
            PaymentAllocation.invoice_id == invoice_id,
        )
        query = self._org_filter(query, organization_id)
        result = query.scalar()
        return Decimal(str(result))


class PaymentAttemptRepository(BaseRepository[PaymentAttempt]):
    def __init__(self, db):
        super().__init__(db, PaymentAttempt)

    def list_by_payment(self, organization_id: int, payment_id: int) -> List[PaymentAttempt]:
        query = self.db.query(PaymentAttempt).filter(
            PaymentAttempt.payment_id == payment_id,
        )
        query = self._org_filter(query, organization_id)
        return query.order_by(PaymentAttempt.attempt_number.asc()).all()

    def get_latest_attempt(self, organization_id: int, payment_id: int) -> Optional[PaymentAttempt]:
        query = self.db.query(PaymentAttempt).filter(
            PaymentAttempt.payment_id == payment_id,
        )
        query = self._org_filter(query, organization_id)
        return query.order_by(PaymentAttempt.attempt_number.desc()).first()

    def count_failed_attempts(self, organization_id: int, payment_id: int) -> int:
        query = self.db.query(PaymentAttempt).filter(
            PaymentAttempt.payment_id == payment_id,
            PaymentAttempt.status == "failed",
        )
        query = self._org_filter(query, organization_id)
        return query.count()
