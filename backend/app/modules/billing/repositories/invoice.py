from app.core.time_utils import utc_now_naive
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func, case, extract, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import joinedload

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.billing.models import (
    CommunicationEventStatus,
    Invoice,
    InvoiceCommunication,
    InvoiceItem,
    InvoiceStatus,
    InvoiceStatusHistory,
)
from app.modules.billing.repositories.base import BaseRepository

logger = logging.getLogger("zoiko_billing")


class InvoiceRepository(BaseRepository[Invoice]):
    def __init__(self, db):
        super().__init__(db, Invoice)

    def update(self, id: int, organization_id: int, **data: Any) -> Invoice:
        obj = self.get_by_id(id, organization_id)
        if obj.status != InvoiceStatus.DRAFT:
            raise BadRequestException("Only draft invoices can be edited")
        return super().update(id, organization_id, **data)

    def get_by_id_for_update(self, id: int, organization_id: int) -> Invoice:
        """Row-level lock for preventing concurrent over-refund of an invoice.
        Falls back to plain read on SQLite (local dev) where FOR UPDATE is unsupported."""
        query = self.db.query(Invoice).filter(Invoice.id == id)
        try:
            query = query.with_for_update(nowait=False)
        except NotImplementedError:
            pass  # SQLite does not support row-level locking
        query = self._org_filter(query, organization_id)
        obj = query.first()
        if not obj:
            from app.core.exceptions import NotFoundException
            raise NotFoundException("Invoice", id)
        return obj

    @staticmethod
    def _rate_case(column, currency_rates):
        """Build a CASE expression to convert amounts by currency rate.
        
        currency_rates: {currency_code: multiplier_to_base, ...}
        Returns an expression that can be multiplied with an amount column.
        """
        if not currency_rates:
            return 1
        clauses = [(column == curr, rate) for curr, rate in currency_rates.items() if rate != 1.0]
        if not clauses:
            return 1
        return case(*clauses, else_=1.0)

    def get_invoice_summary_by_status(self, organization_id: int, currency_rates: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        rate = self._rate_case(Invoice.currency, currency_rates)
        rows = self.db.query(
            Invoice.status,
            func.count(Invoice.id),
            func.coalesce(func.sum(Invoice.total_amount * rate), 0),
        ).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
        ).group_by(Invoice.status).all()

        from app.modules.billing.services.metrics import base_money
        money = base_money(self.db, organization_id)
        total_count = 0
        total_amount = Decimal("0")
        counts = {}
        for status, count, amount in rows:
            total_count += count
            total_amount += Decimal(str(amount))
            counts[status.value if hasattr(status, "value") else str(status)] = {"count": count, "amount": money(amount)}
        total_amount = money(total_amount)

        paid = counts.get("paid", {"count": 0, "amount": 0.0})
        overdue = counts.get("overdue", {"count": 0, "amount": 0.0})

        return {
            "total_invoices": total_count,
            "total_amount": total_amount,
            "paid_count": paid["count"],
            "paid_amount": paid["amount"],
            "overdue_count": overdue["count"],
            "overdue_amount": overdue["amount"],
            "sent_count": counts.get("sent", {"count": 0})["count"],
            "draft_count": counts.get("draft", {"count": 0})["count"],
        }

    def get_by_number(self, organization_id: int, number: str) -> Optional[Invoice]:
        return self.get_first(organization_id, invoice_number=number)

    def list_by_customer(
        self,
        organization_id: int,
        customer_id: int,
        active_only: bool = True,
    ) -> List[Invoice]:
        return self.list_all(organization_id, active_only=active_only, customer_id=customer_id)

    def list_by_status(
        self,
        organization_id: int,
        status: str,
        active_only: bool = True,
    ) -> List[Invoice]:
        return self.list_all(organization_id, active_only=active_only, status=status)

    def list_overdue(self, organization_id: int) -> List[Invoice]:
        return self.list_effectively_overdue(organization_id)

    @staticmethod
    def effectively_overdue_clause():
        """SQL condition for "this invoice is overdue" -- the business
        definition every overdue read path shares (see
        list_effectively_overdue): open (SENT/OVERDUE/PARTIALLY_PAID) and
        past its due date, whether or not the OVERDUE status flag has been
        set yet. An invoice due today is not yet overdue."""
        return and_(
            Invoice.status.in_([InvoiceStatus.SENT, InvoiceStatus.OVERDUE, InvoiceStatus.PARTIALLY_PAID]),
            Invoice.due_date.isnot(None),
            Invoice.due_date < date.today(),
        )

    @classmethod
    def overdue_filter_clause(cls):
        """What "overdue" means in a list/status FILTER: flagged OVERDUE (even
        if marked manually before its due date) OR open and past due. A strict
        superset of the old `status == "overdue"` filter, so no invoice that
        filter returned can disappear from it."""
        return or_(Invoice.status == InvoiceStatus.OVERDUE, cls.effectively_overdue_clause())

    def list_effectively_overdue(self, organization_id: int, with_customer: bool = False) -> List[Invoice]:
        """Invoices that are functionally overdue by due_date, regardless of
        whether the OVERDUE status flag has actually been set on the row yet.

        The OVERDUE status transition only happens via
        tasks/overdue_invoices.py's scheduled job (ENABLE_RECURRING_BILLING_
        SCHEDULER, off by default) or the manual /invoices/process-overdue
        trigger — nothing else ever flips SENT/PARTIALLY_PAID -> OVERDUE. A
        read path that filtered strictly on `status == OVERDUE` (the
        pre-existing behavior of this method, and of get_collections_queue /
        DunningService.process_dunning) would silently show nothing for a
        real, materially overdue invoice whenever neither of those has run
        yet -- this is the single source of truth every "which invoices are
        overdue" read path should use instead, matching the due-date-based
        condition get_aging_buckets() already used (the one read path that
        was never affected by this gap).
        """
        from sqlalchemy.orm import joinedload

        query = self.db.query(Invoice).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
            self.effectively_overdue_clause(),
        )
        if with_customer:
            query = query.options(joinedload(Invoice.customer))
        return query.all()

    def list_due_between(
        self,
        organization_id: int,
        start_date: str,
        end_date: str,
    ) -> List[Invoice]:
        # The /invoices/due-between endpoint serializes these through
        # InvoiceResponse, whose customer_* fields are model properties that
        # lazy-load Invoice.customer per row. Eager-load to avoid N+1.
        from sqlalchemy.orm import joinedload
        return self.db.query(Invoice).options(joinedload(Invoice.customer)).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
            Invoice.due_date >= self._as_date(start_date, "start_date"),
            Invoice.due_date <= self._as_date(end_date, "end_date"),
        ).all()

    def get_overdue_by_customer(
        self, organization_id: int, currency_rates: Optional[Dict[str, float]] = None, limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Top-N customers by overdue balance — a single grouped aggregate
        rather than loading every overdue invoice into Python and summing
        per-customer there (the shape CollectionService.get_aging_buckets/
        get_collections_queue currently use)."""
        from app.modules.billing.models import BillingCustomer
        from app.modules.billing.services.metrics import base_money, overdue_invoice_clause

        money = base_money(self.db, organization_id)
        rate = self._rate_case(Invoice.currency, currency_rates)
        rows = (
            self.db.query(
                Invoice.customer_id,
                BillingCustomer.company_name,
                BillingCustomer.display_name,
                func.coalesce(func.sum(Invoice.balance_due * rate), 0),
                func.count(Invoice.id),
                func.min(Invoice.due_date),
            )
            .join(BillingCustomer, BillingCustomer.id == Invoice.customer_id)
            .filter(
                Invoice.organization_id == organization_id,
                # Past due only (canonical overdue rule) -- this used to sum
                # every open invoice, including ones not yet due.
                overdue_invoice_clause(),
            )
            .group_by(Invoice.customer_id, BillingCustomer.company_name, BillingCustomer.display_name)
            .order_by(func.coalesce(func.sum(Invoice.balance_due * rate), 0).desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "customer_id": customer_id,
                "customer_name": display_name or company_name,
                "total_overdue": money(total),
                "invoice_count": count,
                "oldest_due_date": oldest_due.isoformat() if oldest_due else None,
            }
            for customer_id, company_name, display_name, total, count, oldest_due in rows
        ]

    def list_overdue_with_customer(self, organization_id: int) -> List[Invoice]:
        """Effectively-overdue invoices (see list_effectively_overdue) with
        the customer relationship eager-loaded — the collections queue reads
        inv.customer per row, so a plain query would trigger an N+1 query
        for every invoice."""
        return self.list_effectively_overdue(organization_id, with_customer=True)

    def get_outstanding_total(self, organization_id: int, currency_rates: Optional[Dict[str, float]] = None) -> float:
        from app.modules.billing.services.metrics import BillingMetrics
        return BillingMetrics(self.db, organization_id, currency_rates).outstanding()

    def mark_sent(self, id: int, organization_id: int) -> Invoice:
        inv = self.get_by_id(id, organization_id)
        inv.status = InvoiceStatus.SENT
        inv.sent_at = utc_now_naive()
        self.db.commit()
        self.db.refresh(inv)
        return inv

    def mark_paid(self, id: int, organization_id: int, amount: Decimal) -> Invoice:
        inv = self.get_by_id(id, organization_id)
        inv.paid_amount = amount
        inv.balance_due = inv.total_amount - amount
        inv.status = InvoiceStatus.PAID if inv.balance_due <= 0 else InvoiceStatus.PARTIALLY_PAID
        inv.paid_at = utc_now_naive()
        self.db.commit()
        self.db.refresh(inv)
        return inv

    def get_dashboard_stats(self, organization_id: int, period: Optional[str] = None, currency_rates: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        """Invoicing reports headline row, on the canonical definitions
        (services/metrics.py): total_amount is billed revenue in the period,
        paid_amount is collected revenue in the period, overdue_amount is the
        current past-due balance."""
        from app.modules.billing.services.metrics import BillingMetrics
        from app.modules.billing.utils.date_utils import get_period_dates

        metrics = BillingMetrics(self.db, organization_id, currency_rates)
        from app.modules.billing.utils.org_time import org_today

        start, end = get_period_dates(period, today=org_today(self.db, organization_id)) if period else (None, None)
        return {
            "total_invoices": metrics.billed_count(start, end),
            "total_amount": metrics.billed_revenue(start, end),
            "paid_amount": metrics.collected_revenue(start, end),
            "overdue_amount": metrics.overdue(),
        }

    def get_enterprise_dashboard_stats(
        self,
        organization_id: int,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        currency_rates: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        rate = self._rate_case(Invoice.currency, currency_rates)
        # Parse the query-string dates before they reach SQL, like every other
        # issue_date filter in this repository: under psycopg 3 a raw str is
        # bound as text and Postgres rejects `date >= text`, so the dashboard's
        # default 30-day range made this endpoint return HTTP 500.
        issue_from = self._parse_date_boundary(date_from, "date_from").date() if date_from else None
        issue_to = self._parse_date_boundary(date_to, "date_to").date() if date_to else None
        # Revenue figures use the canonical definitions (services/metrics.py)
        # so this card row agrees with the overview dashboard: billed revenue
        # by issue_date, collected = cleared payments by payment_date,
        # outstanding = a snapshot of open balances (not windowed).
        from app.modules.billing.services.metrics import BillingMetrics, billed_invoice_clause

        metrics = BillingMetrics(self.db, organization_id, currency_rates)
        rate = metrics._inv_rate()
        base_filters = [Invoice.organization_id == organization_id, billed_invoice_clause()]
        if issue_from:
            base_filters.append(Invoice.issue_date >= issue_from)
        if issue_to:
            base_filters.append(Invoice.issue_date <= issue_to)

        total_invoices, total_amount, total_tax = self.db.query(
            func.count(Invoice.id),
            func.coalesce(func.sum(Invoice.total_amount * rate), 0),
            func.coalesce(func.sum(Invoice.tax_amount * rate), 0),
        ).filter(*base_filters).one()
        from app.modules.billing.services.metrics import base_money
        money = base_money(self.db, organization_id)
        total_amount = money(total_amount)
        total_tax = money(total_tax)
        paid_amount = metrics.collected_revenue(issue_from, issue_to)
        outstanding_amount = metrics.outstanding()
        today = date.today()
        this_month_revenue = metrics.billed_revenue(today.replace(day=1), today)

        # Deliberately NOT filtered by date_from/date_to: this is a snapshot
        # of how many invoices are CURRENTLY in each status (an inventory
        # count), not a "created within this period" metric. Terminal
        # statuses (cancelled/refunded/written_off/partially_paid) are
        # reached long after issue_date, so windowing this by issue_date
        # silently zeroed them out under the default 30-day dashboard
        # range even when real matching invoices existed.
        status_rows = self.db.query(
            Invoice.status,
            func.count(Invoice.id),
        ).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
        ).group_by(Invoice.status).all()
        status_counts = {row[0].value if hasattr(row[0], "value") else str(row[0]): row[1] for row in status_rows}
        # Overdue is a current-state figure: count AND amount are a snapshot
        # (not windowed by issue_date) using the shared overdue rule (flagged
        # OVERDUE, or open and past due -- the flag alone depends on an
        # off-by-default scheduler), so both equal what /invoices?status=overdue
        # lists. Windowing only the amount showed "1 invoice overdue — ₹0.00"
        # for an invoice issued before the selected range.
        overdue_count, overdue_amount = self.db.query(
            func.count(Invoice.id),
            func.coalesce(func.sum(Invoice.balance_due * rate), 0),
        ).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
            self.overdue_filter_clause(),
        ).one()
        overdue_count = overdue_count or 0
        overdue_amount = money(overdue_amount)

        avg_days_query = self.db.query(
            func.avg(
                func.extract("epoch", Invoice.paid_at - Invoice.issue_date) / 86400
            )
        ).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
            Invoice.status == "paid",
            Invoice.paid_at.isnot(None),
            Invoice.issue_date.isnot(None),
        )
        if issue_from:
            avg_days_query = avg_days_query.filter(Invoice.issue_date >= issue_from)
        if issue_to:
            avg_days_query = avg_days_query.filter(Invoice.issue_date <= issue_to)
        avg_days = float(avg_days_query.scalar() or 0)

        collection_rate = (paid_amount / total_amount * 100) if total_amount > 0 else 0

        return {
            "total_invoices": total_invoices,
            "status_counts": status_counts,
            "overdue_count": overdue_count,
            "total_amount": total_amount,
            "outstanding_amount": outstanding_amount,
            "collected_amount": paid_amount,
            "this_month_revenue": this_month_revenue,
            "average_payment_days": round(avg_days, 1),
            "collection_rate": round(min(100, collection_rate), 1),
            "total_tax_collected": total_tax,
            "overdue_amount": overdue_amount,
        }

    def _trend_window(self, months: int):
        from app.modules.billing.services.dashboard_service import BillingDashboardService
        start, end, _ = BillingDashboardService._series_window(months, None, None, None)
        return start, end

    def get_invoice_trend(self, organization_id: int, months: int = 12, currency_rates: Optional[Dict[str, float]] = None) -> List[Dict[str, Any]]:
        """Invoices issued per calendar month: count and billed total
        (canonical billed definition, by issue_date). Was every status incl.
        drafts by created_at, with months stepped by 30 days (a month could
        repeat and another go missing)."""
        from app.modules.billing.services.metrics import BillingMetrics, billed_invoice_clause

        m = BillingMetrics(self.db, organization_id, currency_rates)
        start, end = self._trend_window(months)
        grouped = m._grouped(Invoice.issue_date, Invoice.total_amount * m._inv_rate(),
                             m._invoice_filters(billed_invoice_clause(), None, start, end), "month")
        return [
            {"month": labels["period"], "key": labels["key"], "count": grouped.get(key, (0.0, 0))[1],
             "total": grouped.get(key, (0.0, 0))[0]}
            for key, labels in m._buckets(start, end, "month")
        ]

    def get_payment_collection_trend(self, organization_id: int, months: int = 12) -> List[Dict[str, Any]]:
        """Collection rate per month = collected (cleared payments) / billed
        in that month, both canonical and converted. Was a count of paid
        invoices by paid_at over a count of all invoices (drafts included)
        by created_at."""
        from app.modules.billing.services.metrics import BillingMetrics

        start, end = self._trend_window(months)
        results = []
        for p in BillingMetrics(self.db, organization_id).revenue_series(start, end, "month"):
            billed, collected = p["revenue"], p["collected"]
            results.append({
                "month": p["period"], "key": p["key"],
                "rate": round(min(collected / billed * 100, 100.0), 1) if billed > 0 else 0.0,
                "total": billed, "paid": collected,
            })
        return results

    def get_status_distribution(self, organization_id: int) -> List[Dict[str, Any]]:
        from app.modules.billing.services.metrics import base_money
        money = base_money(self.db, organization_id)
        results = self.db.query(
            Invoice.status,
            func.count(Invoice.id),
            func.coalesce(func.sum(Invoice.total_amount), 0),
        ).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
        ).group_by(Invoice.status).all()

        colors = {
            "draft": "#6b7280",
            "sent": "#3b82f6",
            "paid": "#10b981",
            "overdue": "#ef4444",
            "cancelled": "#f59e0b",
            "partially_paid": "#8b5cf6",
            "refunded": "#ec4899",
        }
        return [
            {"name": status.value.replace("_", " ").title(), "value": count, "amount": money(amount), "color": colors.get(status.value, "#6b7280")}
            for status, count, amount in results
        ]

    def get_recent_activity(self, organization_id: int, limit: int = 10) -> List[Dict[str, Any]]:
        history = self.db.query(InvoiceStatusHistory).options(joinedload(InvoiceStatusHistory.invoice)).filter(
            InvoiceStatusHistory.organization_id == organization_id,
        ).order_by(InvoiceStatusHistory.created_at.desc()).limit(limit).all()

        return [
            {
                "id": h.id,
                "invoice_id": h.invoice_id,
                "invoice_number": h.invoice.invoice_number if h.invoice else None,
                "from_status": h.from_status,
                "to_status": h.to_status,
                "changed_by": h.changed_by,
                "reason": h.reason,
                "created_at": h.created_at.isoformat() if h.created_at else None,
                "action": f"Status changed from {getattr(h.from_status, 'value', h.from_status) or 'new'} to {getattr(h.to_status, 'value', h.to_status)}",
            }
            for h in history
        ]

    def bulk_delete(self, ids: List[int], organization_id: int) -> int:
        # Resolve the requested ids within this organization first (silently
        # excludes ids that don't exist or belong to another org, same as the
        # delete query below always has) and validate status BEFORE any
        # mutation. If any resolved invoice is not DRAFT, reject the whole
        # batch — a bulk operation must never delete some invoices while
        # discovering a protected one partway through.
        invoices = self.get_by_ids(ids, organization_id)
        non_draft = [inv for inv in invoices if inv.status != InvoiceStatus.DRAFT]
        if non_draft:
            raise BadRequestException("Only draft invoices can be deleted.")

        query = self.db.query(Invoice).filter(
            Invoice.id.in_(ids),
            Invoice.organization_id == organization_id,
        )
        try:
            deleted = query.delete(synchronize_session="fetch")
            self.db.commit()
        except IntegrityError as exc:
            # Debit notes and tax records hold their invoice (ON DELETE RESTRICT).
            self.db.rollback()
            raise ConflictException(
                "Nothing was deleted: at least one of these drafts has debit notes or tax records linked to it."
            ) from exc
        return deleted

    def _build_filtered_query(self, organization_id: int, active_only: bool = True, **filters: Any):
        query = self.db.query(Invoice)
        query = self._org_filter(query, organization_id)
        query = self._active_filter(query, active_only)
        if self._has_deleted_at:
            query = query.filter(Invoice.deleted_at.is_(None))
        for field, value in filters.items():
            if value is not None:
                query = self._apply_filter(query, field, value)
        return query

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
        invoice_type: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        currency: Optional[str] = None,
        min_amount: Optional[float] = None,
        max_amount: Optional[float] = None,
        payment_status: Optional[str] = None,
        is_overdue: Optional[bool] = None,
        owner_id: Optional[int] = None,
        **filters: Any,
    ) -> Dict[str, Any]:
        per_page = min(max(per_page, 1), 200)
        page = max(page, 1)
        if customer_id:
            filters["customer_id"] = customer_id
        # "overdue" in a status filter means the shared due-date definition
        # (effectively_overdue_clause), not just rows whose OVERDUE flag the
        # (off-by-default) scheduler has set -- otherwise every dashboard
        # "Overdue" link (counted by due date) opens a list missing most of
        # those invoices. Other statuses in a comma list still match exactly.
        overdue_requested = False
        exact_statuses: List[str] = []
        if status:
            parts = [p.strip() for p in str(status).split(",") if p.strip()]
            overdue_requested = any(p.lower() == "overdue" for p in parts)
            exact_statuses = [p for p in parts if p.lower() != "overdue"]
            if not overdue_requested:
                filters["status"] = status
        if invoice_type:
            filters["invoice_type"] = invoice_type
        if "contract_id" in filters and filters["contract_id"] is None:
            filters.pop("contract_id")
        if "subscription_id" in filters and filters["subscription_id"] is None:
            filters.pop("subscription_id")
        base_query = self._build_filtered_query(
            organization_id, active_only, **filters
        )
        base_query = base_query.options(joinedload(Invoice.customer))
        if overdue_requested:
            if exact_statuses:
                base_query = base_query.filter(or_(Invoice.status.in_(exact_statuses), self.overdue_filter_clause()))
            else:
                base_query = base_query.filter(self.overdue_filter_clause())
        if search_term:
            base_query = base_query.filter(
                or_(
                    Invoice.invoice_number.ilike(f"%{search_term}%"),
                    Invoice.po_number.ilike(f"%{search_term}%"),
                )
            )
        if date_from:
            base_query = base_query.filter(Invoice.issue_date >= self._parse_date_boundary(date_from, "date_from").date())
        if date_to:
            base_query = base_query.filter(Invoice.issue_date <= self._parse_date_boundary(date_to, "date_to").date())
        if currency:
            base_query = base_query.filter(Invoice.currency == currency)
        if min_amount is not None:
            base_query = base_query.filter(Invoice.total_amount >= min_amount)
        if max_amount is not None:
            base_query = base_query.filter(Invoice.total_amount <= max_amount)
        if is_overdue:
            base_query = base_query.filter(self.overdue_filter_clause())
        if owner_id:
            base_query = base_query.filter(Invoice.created_by == owner_id)
        total = base_query.count()
        if sort_by and hasattr(Invoice, sort_by):
            from sqlalchemy import asc as sa_asc, desc as sa_desc
            order_fn = sa_asc if sort_order == "asc" else sa_desc
            base_query = base_query.order_by(order_fn(getattr(Invoice, sort_by)))
        items = base_query.offset((page - 1) * per_page).limit(per_page).all()
        return {
            "total": total,
            "page": page,
            "per_page": per_page,
            "pages": (total + per_page - 1) // per_page if total else 0,
            "items": items,
        }


class InvoiceItemRepository(BaseRepository[InvoiceItem]):
    def __init__(self, db):
        super().__init__(db, InvoiceItem)

    def list_by_invoice(self, organization_id: int, invoice_id: int) -> List[InvoiceItem]:
        query = self.db.query(InvoiceItem).filter(
            InvoiceItem.invoice_id == invoice_id,
        )
        query = self._org_filter(query, organization_id)
        return query.order_by(InvoiceItem.line_number).all()

    def bulk_create_for_invoice(
        self,
        organization_id: int,
        invoice_id: int,
        items: List[Dict[str, Any]],
    ) -> List[InvoiceItem]:
        objs = [InvoiceItem(organization_id=organization_id, invoice_id=invoice_id, **item) for item in items]
        self.db.add_all(objs)
        self.db.commit()
        for obj in objs:
            self.db.refresh(obj)
        return objs

    def delete_by_invoice(self, organization_id: int, invoice_id: int, commit: bool = True) -> int:
        """commit=False leaves the delete inside the caller's transaction (used
        by bulk_set_items so a failed replace never leaves the invoice empty)."""
        query = self.db.query(InvoiceItem).filter(
            InvoiceItem.invoice_id == invoice_id,
        )
        query = self._org_filter(query, organization_id)
        deleted = query.delete(synchronize_session="fetch")
        if commit:
            self.db.commit()
        else:
            self.db.flush()
        return deleted


class InvoiceStatusHistoryRepository(BaseRepository[InvoiceStatusHistory]):
    def __init__(self, db):
        super().__init__(db, InvoiceStatusHistory)

    def list_by_invoice(self, organization_id: int, invoice_id: int) -> List[InvoiceStatusHistory]:
        query = self.db.query(InvoiceStatusHistory).filter(
            InvoiceStatusHistory.invoice_id == invoice_id,
        )
        query = self._org_filter(query, organization_id)
        return query.order_by(InvoiceStatusHistory.created_at.desc()).all()

    def log_status_change(
        self,
        organization_id: int,
        invoice_id: int,
        from_status: Optional[str],
        to_status: str,
        changed_by: Optional[int] = None,
        reason: Optional[str] = None,
    ) -> InvoiceStatusHistory:
        entry = InvoiceStatusHistory(
            organization_id=organization_id,
            invoice_id=invoice_id,
            from_status=from_status,
            to_status=to_status,
            changed_by=changed_by,
            reason=reason,
        )
        self.db.add(entry)
        self.db.commit()
        self.db.refresh(entry)
        return entry


class InvoiceCommunicationRepository(BaseRepository[InvoiceCommunication]):
    def __init__(self, db):
        super().__init__(db, InvoiceCommunication)

    def list_by_invoice(self, organization_id: int, invoice_id: int) -> List[InvoiceCommunication]:
        query = self.db.query(InvoiceCommunication).filter(
            InvoiceCommunication.invoice_id == invoice_id,
        )
        query = self._org_filter(query, organization_id)
        return query.order_by(InvoiceCommunication.created_at.desc()).all()

    def record_event(
        self,
        organization_id: int,
        invoice_id: int,
        event_type: str,
        status: str = CommunicationEventStatus.SENT,
        recipient: Optional[str] = None,
        subject: Optional[str] = None,
        body_preview: Optional[str] = None,
        event_metadata: Optional[Dict[str, Any]] = None,
        created_by: Optional[int] = None,
    ) -> InvoiceCommunication:
        entry = InvoiceCommunication(
            organization_id=organization_id,
            invoice_id=invoice_id,
            event_type=event_type,
            status=status,
            recipient=recipient,
            subject=subject,
            body_preview=body_preview,
            event_metadata=event_metadata,
            created_by=created_by,
        )
        self.db.add(entry)
        self.db.commit()
        self.db.refresh(entry)
        return entry

    def list_by_invoice_safe(self, organization_id: int, invoice_id: int) -> List[InvoiceCommunication]:
        """Best-effort read. Communication history is a secondary feature and
        must never break invoice/timeline rendering if it can't be loaded."""
        try:
            return self.list_by_invoice(organization_id, invoice_id)
        except SQLAlchemyError as e:
            logger.warning("Could not load communication history for invoice %d: %s", invoice_id, e)
            self.db.rollback()
            return []

    def record_event_safe(self, *args: Any, **kwargs: Any) -> Optional[InvoiceCommunication]:
        """Best-effort write. Logging a communication event must never fail
        the operation (e.g. sending an email) that triggered it."""
        try:
            return self.record_event(*args, **kwargs)
        except SQLAlchemyError as e:
            invoice_id = kwargs.get("invoice_id", args[1] if len(args) > 1 else None)
            logger.warning("Could not record communication event for invoice %s: %s", invoice_id, e)
            self.db.rollback()
            return None
