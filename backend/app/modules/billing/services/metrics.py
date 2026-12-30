"""Canonical billing metric definitions.

This module is the only place that decides what "revenue", "collected",
"outstanding", "overdue" and "aging" mean. Every dashboard card, chart,
report, KPI endpoint and chatbot answer reads these numbers from here, so
two screens that show the same number can never disagree.

Definitions
-----------
billed_revenue
    SUM(Invoice.total_amount) of active invoices that have been issued,
    i.e. any status except DRAFT (not issued yet) and CANCELLED (void).
    Bucketed by Invoice.issue_date.
collected_revenue
    SUM(Payment.amount) of active CLEARED payments, bucketed by
    Payment.payment_date.
outstanding
    SUM(Invoice.balance_due) of active invoices whose status is SENT,
    OVERDUE or PARTIALLY_PAID.
aging
    The outstanding invoices split by days past due_date:
    Current (not yet due, or due today), 1-30, 31-60, 61-90, 91+.
    The buckets always sum exactly to `outstanding`.
overdue
    The non-Current part of aging: open invoices past their due date,
    whether or not a job has flipped the status flag to OVERDUE yet.

All amounts are converted to the organization's base currency with the
cached exchange rates (never a live API call on a request path).

Customer status never filters these metrics. A customer who was active for
five months and is now inactive keeps that revenue in every historical KPI
and chart: only the invoice / payment rows' own state matters.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from app.modules.billing.utils.currency_utils import money_json, round_money
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, case, extract, func, or_
from sqlalchemy.orm import Session

from app.modules.billing.models import Invoice, InvoiceStatus, Payment, PaymentStatus
from app.modules.billing.utils.date_utils import MONTH_NAMES

# Issued invoices that never count as revenue.
NON_REVENUE_STATUSES = (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED)
# Invoices that still have money owed on them.
OPEN_STATUSES = (InvoiceStatus.SENT, InvoiceStatus.OVERDUE, InvoiceStatus.PARTIALLY_PAID)

# Aging buckets in display order: (key, label, min_days_overdue, max_days_overdue).
AGING_BUCKETS = (
    ("current", "Current", None, 0),
    ("1_30", "1-30 days", 1, 30),
    ("31_60", "31-60 days", 31, 60),
    ("61_90", "61-90 days", 61, 90),
    ("91_plus", "91+ days", 91, None),
)


# ── Clauses (shared by the per-currency chatbot adapter too) ──────────────


def billed_invoice_clause():
    """Invoices that count as billed revenue."""
    return and_(Invoice.is_active == True, Invoice.status.notin_(NON_REVENUE_STATUSES))  # noqa: E712


def open_invoice_clause():
    """Invoices that make up the outstanding balance."""
    return and_(Invoice.is_active == True, Invoice.status.in_(OPEN_STATUSES))  # noqa: E712


def cleared_payment_clause():
    """Payments that count as collected revenue."""
    return and_(Payment.is_active == True, Payment.status == PaymentStatus.CLEARED)  # noqa: E712


def overdue_invoice_clause(today: Optional[date] = None):
    """Open invoices past their due date. Due today is not overdue."""
    today = today or date.today()
    return and_(open_invoice_clause(), Invoice.due_date.isnot(None), Invoice.due_date < today)


def rate_case(column, currency_rates: Optional[Dict[str, float]]):
    """CASE expression that converts an amount column to the base currency.

    Decimal coefficients keep Numeric * rate in Decimal arithmetic, so many
    summed rows never drift by a fraction of a paisa.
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


def build_currency_rates(db: Session, organization_id: int, base_currency: Optional[str] = None) -> Dict[str, float]:
    """{currency_code: multiplier_to_base} for every currency the org uses.

    Reads only cached (or legacy) rates. Refreshing stale rates is the
    scheduled exchange-rate job's work; a slow rate API must never add
    latency to a dashboard request. A missing rate falls back to 1.0.
    """
    from app.modules.billing.services.exchange_rate_service import ExchangeRateService
    from app.modules.billing.services.settings_service import BillingConfigurationService

    base = base_currency or BillingConfigurationService(db).get_default_currency(organization_id)
    currencies = set()
    for model in (Invoice, Payment):
        rows = (
            db.query(model.currency)
            .filter(model.organization_id == organization_id, model.is_active == True)  # noqa: E712
            .distinct()
            .all()
        )
        currencies.update(r[0] for r in rows if r[0])

    exchange = ExchangeRateService(db)
    config = exchange.repo.get_currency_view(organization_id)
    rates: Dict[str, float] = {}
    for curr in sorted(currencies):
        if curr == base:
            rates[curr] = 1.0
            continue
        try:
            rate, _, _ = exchange._get_cached_rate(config, curr, base)
            if rate is None:
                rate, _, _ = exchange._get_legacy_rate(config, curr, base)
            rates[curr] = float(rate) if rate is not None else 1.0
        except Exception:
            rates[curr] = 1.0
    return rates


def conversion_details(db: Session, organization_id: int, currencies: List[str]) -> Dict[str, Any]:
    """Item 267: the base currency and, for each other currency, the saved rate converted totals use and its date. `rate` None =
    no rate is saved, so converted totals count that currency 1 to 1 and the screen has to say so."""
    from app.modules.billing.services.exchange_rate_service import ExchangeRateService
    from app.modules.billing.services.settings_service import BillingConfigurationService

    base = BillingConfigurationService(db).get_default_currency(organization_id)
    exchange = ExchangeRateService(db)
    config = exchange.repo.get_currency_view(organization_id)
    rates = []
    for currency in currencies:
        if not currency or currency == base:
            continue
        rate = saved = None
        try:
            rate, _, saved = exchange._get_cached_rate(config, currency, base)
            if rate is None:
                rate, _, saved = exchange._get_legacy_rate(config, currency, base)
        except Exception:  # noqa: BLE001 - the dashboard still shows its per-currency figures
            rate = None
        rates.append({"currency": currency, "rate": float(rate) if rate is not None else None,
                      "date": saved.date().isoformat() if rate is not None and saved is not None else None})
    return {"base": base, "rates": rates}


def base_money(db: Session, organization_id: int):
    """R2-15: returns f(value) -> JSON number quantized (Decimal, half-up) to the org base currency's minor units.
    For analytics queries that sum amounts converted with the cached rates: the SQL sum is exact, the rate
    product can carry extra digits, and this is the single place they are cut to the currency's decimals."""
    base = None
    try:
        from app.modules.billing.services.settings_service import BillingConfigurationService
        base = BillingConfigurationService(db).get_default_currency(organization_id)
    except Exception:  # noqa: BLE001
        base = None
    return lambda value: money_json(Decimal(str(value or 0)), base)


def _month_iter(start: date, end: date):
    current = start.replace(day=1)
    last = end.replace(day=1)
    while current <= last:
        yield current
        current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)


def monthly_totals(db: Session, date_col, amount_expr, filters, months: int = 12,
                   today: Optional[date] = None, currency: Optional[str] = None) -> List[Dict[str, Any]]:
    """[{month: "YYYY-MM", count, total_amount}] for the last `months`
    calendar months up to today, oldest first, empty months included.
    Grouped with EXTRACT (works on Postgres and SQLite, unlike date_trunc);
    amount_expr should already carry the base-currency rate_case."""
    today = today or date.today()
    end = today.replace(day=1)
    start = end
    for _ in range(max(months, 1) - 1):
        start = (start - timedelta(days=1)).replace(day=1)
    yr = extract("year", date_col).label("yr")
    mo = extract("month", date_col).label("mo")
    rows = (
        db.query(yr, mo, func.coalesce(func.sum(amount_expr), 0), func.count())
        .filter(*filters, date_col >= start)
        .group_by(yr, mo).all()
    )
    found = {(int(r[0]), int(r[1])): (Decimal(str(r[2])), int(r[3])) for r in rows if r[0] is not None}
    points = []
    for month in _month_iter(start, today):
        total, count = found.get((month.year, month.month), (Decimal("0"), 0))
        points.append({"month": f"{month.year}-{month.month:02d}", "count": count,
                       "total_amount": money_json(total, currency)})
    return points


class BillingMetrics:
    """Canonical metrics for one organization.

    currency_rates may be passed in when the caller already built them (the
    dashboard builds them once per request); otherwise they are built lazily
    on first use.
    """

    def __init__(self, db: Session, organization_id: int, currency_rates: Optional[Dict[str, float]] = None):
        self.db = db
        self.organization_id = organization_id
        self._rates = currency_rates

    @property
    def currency_rates(self) -> Dict[str, float]:
        if self._rates is None:
            self._rates = build_currency_rates(self.db, self.organization_id)
        return self._rates

    # ── helpers ──────────────────────────────────────────────────────────

    @property
    def base_currency(self) -> Optional[str]:
        """The org's base currency: every figure here is converted to it, so it sets the decimals (R2-15)."""
        if not hasattr(self, "_base"):
            try:
                from app.modules.billing.services.settings_service import BillingConfigurationService
                self._base = BillingConfigurationService(self.db).get_default_currency(self.organization_id)
            except Exception:  # noqa: BLE001  (no config yet: 2 decimals, the old behaviour)
                self._base = None
        return self._base

    def _m(self, value) -> float:
        """Decimal-quantized number at the base currency's minor units (no binary float noise)."""
        return money_json(Decimal(str(value or 0)), self.base_currency)

    def _inv_rate(self):
        return rate_case(Invoice.currency, self.currency_rates)

    def _pmt_rate(self):
        return rate_case(Payment.currency, self.currency_rates)

    def _invoice_filters(self, clause, customer_id=None, start=None, end=None, date_col=None):
        filters = [Invoice.organization_id == self.organization_id, clause]
        if customer_id is not None:
            filters.append(Invoice.customer_id == customer_id)
        col = date_col if date_col is not None else Invoice.issue_date
        if start is not None:
            filters.append(col >= start)
        if end is not None:
            filters.append(col <= end)
        return filters

    def _payment_filters(self, customer_id=None, start=None, end=None):
        filters = [Payment.organization_id == self.organization_id, cleared_payment_clause()]
        if customer_id is not None:
            filters.append(Payment.customer_id == customer_id)
        if start is not None:
            filters.append(Payment.payment_date >= start)
        if end is not None:
            filters.append(Payment.payment_date <= end)
        return filters

    # ── totals ───────────────────────────────────────────────────────────

    def billed_revenue(self, start: Optional[date] = None, end: Optional[date] = None, customer_id: Optional[int] = None) -> float:
        value = self.db.query(func.coalesce(func.sum(Invoice.total_amount * self._inv_rate()), 0)).filter(
            *self._invoice_filters(billed_invoice_clause(), customer_id, start, end)
        ).scalar()
        return self._m(value)

    def billed_count(self, start: Optional[date] = None, end: Optional[date] = None, customer_id: Optional[int] = None) -> int:
        return int(self.db.query(func.count(Invoice.id)).filter(
            *self._invoice_filters(billed_invoice_clause(), customer_id, start, end)
        ).scalar() or 0)

    def collected_revenue(self, start: Optional[date] = None, end: Optional[date] = None, customer_id: Optional[int] = None) -> float:
        value = self.db.query(func.coalesce(func.sum(Payment.amount * self._pmt_rate()), 0)).filter(
            *self._payment_filters(customer_id, start, end)
        ).scalar()
        return self._m(value)

    def outstanding(self, customer_id: Optional[int] = None) -> float:
        value = self.db.query(func.coalesce(func.sum(Invoice.balance_due * self._inv_rate()), 0)).filter(
            *self._invoice_filters(open_invoice_clause(), customer_id)
        ).scalar()
        return self._m(value)

    def overdue(self, customer_id: Optional[int] = None) -> float:
        value = self.db.query(func.coalesce(func.sum(Invoice.balance_due * self._inv_rate()), 0)).filter(
            *self._invoice_filters(overdue_invoice_clause(), customer_id)
        ).scalar()
        return self._m(value)

    def overdue_count(self, customer_id: Optional[int] = None) -> int:
        return int(self.db.query(func.count(Invoice.id)).filter(
            *self._invoice_filters(overdue_invoice_clause(), customer_id)
        ).scalar() or 0)

    def by_currency(self, start: Optional[date] = None, end: Optional[date] = None) -> List[Dict[str, Any]]:
        """Item 267: billed revenue, outstanding and overdue in each invoice currency, never converted. The same rows as
        billed_revenue(), outstanding() and overdue(), so converting each figure and adding them gives those totals."""
        out: Dict[str, Dict[str, Any]] = {}

        def add(key, column, *filters):
            for currency, amount in self.db.query(Invoice.currency, func.coalesce(func.sum(column), 0)).filter(*filters).group_by(Invoice.currency):
                row = out.setdefault(currency or "", {"currency": currency or None, "revenue": 0, "outstanding": 0, "overdue": 0})
                row[key] = money_json(Decimal(str(amount or 0)), currency)

        add("revenue", Invoice.total_amount, *self._invoice_filters(billed_invoice_clause(), None, start, end))
        add("outstanding", Invoice.balance_due, *self._invoice_filters(open_invoice_clause(), None))
        add("overdue", Invoice.balance_due, *self._invoice_filters(overdue_invoice_clause(), None))
        return sorted(out.values(), key=lambda r: r["currency"] or "")

    # ── per customer ─────────────────────────────────────────────────────

    def outstanding_by_customer(self) -> List[Dict[str, Any]]:
        rate = self._inv_rate()
        rows = self.db.query(
            Invoice.customer_id,
            func.coalesce(func.sum(Invoice.balance_due * rate), 0),
        ).filter(
            *self._invoice_filters(open_invoice_clause()),
            Invoice.balance_due > 0,
        ).group_by(Invoice.customer_id).all()
        return [{"customer_id": r[0], "outstanding": self._m(r[1])} for r in rows]

    def history_by_customer(
        self, start: Optional[date] = None, end: Optional[date] = None, search: Optional[str] = None,
        today: Optional[date] = None,
    ) -> List[Dict[str, Any]]:
        """One row per customer with any invoice or payment: the Billing
        History "folders". Amounts are in the base currency and use the same
        rules as the dashboard (billed = not draft/cancelled, outstanding =
        open balance, collected = cleared payments). Inactive customers keep
        their history. Dates filter invoices by issue date and payments by
        payment date. Most recent activity first."""
        from app.modules.billing.models import BillingCustomer

        today = today or date.today()
        inv_rate, pmt_rate = self._inv_rate(), self._pmt_rate()
        inv_filters = [Invoice.organization_id == self.organization_id, Invoice.is_active == True]  # noqa: E712
        if start is not None:
            inv_filters.append(Invoice.issue_date >= start)
        if end is not None:
            inv_filters.append(Invoice.issue_date <= end)
        inv_rows = (
            self.db.query(
                Invoice.customer_id,
                func.count(Invoice.id),
                func.coalesce(func.sum(case((billed_invoice_clause(), Invoice.total_amount * inv_rate), else_=0)), 0),
                func.coalesce(func.sum(case((open_invoice_clause(), Invoice.balance_due * inv_rate), else_=0)), 0),
                func.coalesce(func.sum(case((overdue_invoice_clause(today), 1), else_=0)), 0),
                func.max(Invoice.issue_date),
            )
            .filter(*inv_filters)
            .group_by(Invoice.customer_id)
            .all()
        )
        pmt_filters = [Payment.organization_id == self.organization_id, Payment.is_active == True]  # noqa: E712
        if start is not None:
            pmt_filters.append(Payment.payment_date >= start)
        if end is not None:
            pmt_filters.append(Payment.payment_date <= end)
        pmt_rows = (
            self.db.query(
                Payment.customer_id,
                func.count(Payment.id),
                func.coalesce(func.sum(case((cleared_payment_clause(), Payment.amount * pmt_rate), else_=0)), 0),
                func.max(Payment.payment_date),
            )
            .filter(*pmt_filters)
            .group_by(Payment.customer_id)
            .all()
        )

        folders: Dict[int, Dict[str, Any]] = {}

        def folder(cid):
            return folders.setdefault(cid, {
                "customer_id": cid, "invoice_count": 0, "billed": 0.0, "outstanding": 0.0, "overdue_count": 0,
                "payment_count": 0, "collected": 0.0, "last_activity": None,
            })

        def later(a, b):
            a = a.date() if hasattr(a, "date") and callable(a.date) else a
            b = b.date() if hasattr(b, "date") and callable(b.date) else b
            return max(x for x in (a, b) if x is not None) if (a or b) else None

        for cid, count, billed, outstanding, overdue, last in inv_rows:
            if cid is None:
                continue
            f = folder(cid)
            f.update(invoice_count=int(count), billed=float(billed), outstanding=float(outstanding), overdue_count=int(overdue))
            f["last_activity"] = later(f["last_activity"], last)
        for cid, count, collected, last in pmt_rows:
            if cid is None:
                continue
            f = folder(cid)
            f.update(payment_count=int(count), collected=float(collected))
            f["last_activity"] = later(f["last_activity"], last)

        if not folders:
            return []
        customers = {
            c.id: c for c in self.db.query(BillingCustomer).filter(
                BillingCustomer.organization_id == self.organization_id, BillingCustomer.id.in_(list(folders)),
            )
        }
        needle = (search or "").strip().lower()
        out = []
        for cid, f in folders.items():
            c = customers.get(cid)
            display = (c.display_name or "").strip() if c else ""
            company = (c.company_name or "").strip() if c else ""
            name = display if display and not display.startswith("#") else (company or display or f"Customer #{cid}")
            row = {
                **f,
                "name": name,
                "company_name": company if company and company != name else None,
                "customer_code": c.customer_code if c else None,
                "email": c.email if c else None,
                "status": getattr(getattr(c, "status", None), "value", getattr(c, "status", None)),
                "billed": round(f["billed"], 2),
                "outstanding": round(f["outstanding"], 2),
                "collected": round(f["collected"], 2),
                "last_activity": f["last_activity"].isoformat() if f["last_activity"] else None,
            }
            if needle and not any(needle in str(v).lower() for v in (name, company, row["customer_code"], row["email"]) if v):
                continue
            out.append(row)
        out.sort(key=lambda r: (r["last_activity"] or "", r["billed"]), reverse=True)
        return out

    def billed_by_customer(
        self, start: Optional[date] = None, end: Optional[date] = None, limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Billed revenue per customer, highest first, with display names.

        Joins customers without filtering on their status, so an inactive
        customer's history still appears."""
        from app.modules.billing.models import BillingCustomer

        total = func.coalesce(func.sum(Invoice.total_amount * self._inv_rate()), 0)
        query = (
            self.db.query(
                Invoice.customer_id,
                BillingCustomer.display_name,
                BillingCustomer.company_name,
                BillingCustomer.status,
                total,
                func.count(Invoice.id),
            )
            .join(BillingCustomer, BillingCustomer.id == Invoice.customer_id)
            .filter(*self._invoice_filters(billed_invoice_clause(), None, start, end))
            .group_by(Invoice.customer_id, BillingCustomer.display_name, BillingCustomer.company_name, BillingCustomer.status)
            .order_by(total.desc())
        )
        if limit:
            query = query.limit(limit)
        return [
            {
                "customer_id": cid,
                "customer_name": display or company or f"Customer #{cid}",
                "customer_status": getattr(status, "value", status),
                "revenue": self._m(amount),
                "invoice_count": count,
            }
            for cid, display, company, status, amount, count in query.all()
        ]

    # ── time series ──────────────────────────────────────────────────────

    def revenue_series(self, start: date, end: date, granularity: str = "month") -> List[Dict[str, Any]]:
        """Billed and collected revenue per day or month in [start, end].

        Each point carries `revenue` (billed, the same definition as the
        Total Revenue card) and `collected` (cleared payments), so the sum of
        `revenue` over the range equals billed_revenue(start, end).
        """
        billed = self._grouped(Invoice.issue_date, Invoice.total_amount * self._inv_rate(),
                               self._invoice_filters(billed_invoice_clause(), None, start, end), granularity)
        collected = self._grouped(Payment.payment_date, Payment.amount * self._pmt_rate(),
                                  self._payment_filters(None, start, end), granularity)
        points = []
        for key, labels in self._buckets(start, end, granularity):
            points.append({
                **labels,
                "revenue": billed.get(key, (0.0, 0))[0],
                "collected": collected.get(key, (0.0, 0))[0],
            })
        return points

    def collected_series(self, start: date, end: date, granularity: str = "month") -> List[Dict[str, Any]]:
        """Cleared payments per day or month: {amount, count} per point."""
        collected = self._grouped(Payment.payment_date, Payment.amount * self._pmt_rate(),
                                  self._payment_filters(None, start, end), granularity)
        points = []
        for key, labels in self._buckets(start, end, granularity):
            amount, count = collected.get(key, (0.0, 0))
            points.append({**labels, "amount": amount, "count": count})
        return points

    def _grouped(self, date_col, amount_expr, filters, granularity):
        if granularity == "day":
            rows = (
                self.db.query(date_col.label("d"), func.coalesce(func.sum(amount_expr), 0), func.count())
                .filter(*filters).group_by(date_col).all()
            )
            return {r[0]: (self._m(r[1]), int(r[2])) for r in rows}
        yr = extract("year", date_col).label("yr")
        mo = extract("month", date_col).label("mo")
        rows = (
            self.db.query(yr, mo, func.coalesce(func.sum(amount_expr), 0), func.count())
            .filter(*filters).group_by(yr, mo).all()
        )
        return {(int(r[0]), int(r[1])): (self._m(r[2]), int(r[3])) for r in rows}

    @staticmethod
    def _buckets(start: date, end: date, granularity: str):
        if granularity == "day":
            current = start
            while current <= end:
                label = current.strftime("%b %d")
                yield current, {"key": current.isoformat(), "date": label, "period": label}
                current += timedelta(days=1)
            return
        for month in _month_iter(start, end):
            name = MONTH_NAMES[month.month - 1]
            yield (month.year, month.month), {
                "key": f"{month.year}-{month.month:02d}",
                "month": name,
                "year": month.year,
                "period": f"{name} {month.year}",
            }

    def billed_by_product(
        self, start: Optional[date] = None, end: Optional[date] = None, limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Billed revenue per product: invoice line totals (tax included)
        on billed invoices in the window, highest first, with the number of
        invoice lines and units. Lines without a product are not included."""
        from app.modules.billing.models import InvoiceItem, Product

        revenue = func.coalesce(func.sum(InvoiceItem.total * self._inv_rate()), 0)
        query = (
            self.db.query(
                InvoiceItem.product_id, Product.name, Product.code, Product.is_active,
                revenue, func.count(InvoiceItem.id), func.coalesce(func.sum(InvoiceItem.quantity), 0),
            )
            .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
            .join(Product, Product.id == InvoiceItem.product_id)
            .filter(*self._invoice_filters(billed_invoice_clause(), None, start, end))
            .group_by(InvoiceItem.product_id, Product.name, Product.code, Product.is_active)
            .order_by(revenue.desc())
        )
        if limit:
            query = query.limit(limit)
        return [
            {"product_id": pid, "product_name": name, "code": code, "is_active": bool(active),
             "revenue": self._m(rev), "line_count": int(lines), "quantity": float(qty)}
            for pid, name, code, active, rev, lines, qty in query.all()
        ]

    # ── tax ──────────────────────────────────────────────────────────────

    def billed_tax(self, start: Optional[date] = None, end: Optional[date] = None) -> float:
        """Tax invoiced: SUM(Invoice.tax_amount) on billed invoices by
        issue_date, converted -- the same invoices as billed revenue, so
        cancelled / draft invoices never count. (Tax actually remitted is
        not tracked; screens label this "Tax invoiced".)"""
        value = self.db.query(func.coalesce(func.sum(Invoice.tax_amount * self._inv_rate()), 0)).filter(
            *self._invoice_filters(billed_invoice_clause(), None, start, end)
        ).scalar()
        return self._m(value)

    def billed_tax_breakdown(self, start: Optional[date] = None, end: Optional[date] = None) -> Dict[str, Any]:
        """billed_tax split by tax type (from the per-invoice Tax snapshot
        rows), with any tax not covered by a snapshot reported as
        "unclassified" so the parts always sum to billed_tax."""
        from app.modules.billing.models import Tax

        total = self.billed_tax(start, end)
        rows = (
            self.db.query(Tax.tax_type, func.coalesce(func.sum(Tax.tax_amount * self._inv_rate()), 0))
            .join(Invoice, Invoice.id == Tax.invoice_id)
            .filter(Tax.is_active == True, *self._invoice_filters(billed_invoice_clause(), None, start, end))  # noqa: E712
            .group_by(Tax.tax_type)
            .all()
        )
        by_dec = {getattr(t, "value", t) or "unclassified": round_money(Decimal(str(v)), self.base_currency) for t, v in rows}
        remainder = round_money(Decimal(str(total)) - sum(by_dec.values(), Decimal("0")), self.base_currency)
        if remainder != 0:
            by_dec["unclassified"] = by_dec.get("unclassified", Decimal("0")) + remainder
        by_type = {k: money_json(v, self.base_currency) for k, v in by_dec.items()}
        taxed_invoices = int(self.db.query(func.count(Invoice.id)).filter(
            *self._invoice_filters(billed_invoice_clause(), None, start, end), Invoice.tax_amount > 0,
        ).scalar() or 0)
        return {"total_tax": total, "breakdown_by_type": by_type, "taxed_invoices": taxed_invoices}

    def tax_series(self, start: date, end: date, granularity: str = "month") -> List[Dict[str, Any]]:
        grouped = self._grouped(Invoice.issue_date, Invoice.tax_amount * self._inv_rate(),
                                self._invoice_filters(billed_invoice_clause(), None, start, end), granularity)
        return [{**labels, "tax": grouped.get(key, (0.0, 0))[0]} for key, labels in self._buckets(start, end, granularity)]

    # ── profitability ────────────────────────────────────────────────────

    def profitability_by_customer(self, start: Optional[date] = None, end: Optional[date] = None) -> List[Dict[str, Any]]:
        """Per-customer profitability over billed invoices in the window.

        revenue      billed revenue (canonical definition, tax included)
        net_revenue  revenue excluding tax (total_amount - tax_amount)
        cost         sum of line quantity x the product's cost_price, for
                     lines whose product has a cost_price > 0
        costed_revenue  net line revenue of those costed lines
        gross_profit costed_revenue - cost
        margin_pct   gross_profit / costed_revenue * 100, or None when the
                     customer has no costed lines (no cost data: shown as
                     "no cost data", never as a made-up margin)
        cost_coverage_pct  share of net_revenue that has cost data
        Customer status never filters this, so inactive customers' history
        is included.
        """
        from app.modules.billing.models import BillingCustomer, InvoiceItem, Product

        rate = self._inv_rate()
        filters = self._invoice_filters(billed_invoice_clause(), None, start, end)
        head = (
            self.db.query(
                Invoice.customer_id,
                func.coalesce(func.sum(Invoice.total_amount * rate), 0),
                func.coalesce(func.sum((Invoice.total_amount - func.coalesce(Invoice.tax_amount, 0)) * rate), 0),
                func.count(Invoice.id),
            )
            .filter(*filters)
            .group_by(Invoice.customer_id)
            .all()
        )
        line_net = (InvoiceItem.total - func.coalesce(InvoiceItem.tax_amount, 0)) * rate
        costed = (
            self.db.query(
                Invoice.customer_id,
                func.coalesce(func.sum(InvoiceItem.quantity * Product.cost_price * rate), 0),
                func.coalesce(func.sum(line_net), 0),
            )
            .join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
            .join(Product, Product.id == InvoiceItem.product_id)
            .filter(*filters, Product.cost_price > 0)
            .group_by(Invoice.customer_id)
            .all()
        )
        cost_map = {cid: (round_money(Decimal(str(cost)), self.base_currency), round_money(Decimal(str(rev)), self.base_currency)) for cid, cost, rev in costed}
        names = {
            cid: (display or company or f"Customer #{cid}", getattr(status, "value", status))
            for cid, display, company, status in self.db.query(
                BillingCustomer.id, BillingCustomer.display_name, BillingCustomer.company_name, BillingCustomer.status,
            ).filter(BillingCustomer.organization_id == self.organization_id,
                     BillingCustomer.id.in_([r[0] for r in head] or [0])).all()
        }
        rows = []
        for cid, revenue, net_revenue, count in head:
            revenue = round_money(Decimal(str(revenue)), self.base_currency)
            net_revenue = round_money(Decimal(str(net_revenue)), self.base_currency)
            cost, costed_revenue = cost_map.get(cid, (Decimal("0"), Decimal("0")))
            has_cost = costed_revenue > 0
            gross_profit = costed_revenue - cost if has_cost else None
            name, status = names.get(cid, (f"Customer #{cid}", None))
            rows.append({
                "customer_id": cid,
                "customer_name": name,
                "customer_status": status,
                "invoice_count": int(count),
                "revenue": float(revenue),
                "net_revenue": float(net_revenue),
                "cost": float(cost) if has_cost else None,
                "costed_revenue": float(costed_revenue),
                "gross_profit": float(gross_profit) if has_cost else None,
                "margin_pct": round(float(gross_profit / costed_revenue * 100), 2) if has_cost else None,
                "cost_coverage_pct": round(float(costed_revenue / net_revenue * 100), 1) if net_revenue > 0 else 0.0,
            })
        rows.sort(key=lambda r: r["revenue"], reverse=True)
        return rows

    # ── aging ────────────────────────────────────────────────────────────

    def aging(self, customer_id: Optional[int] = None) -> Dict[str, Any]:
        """Outstanding split into Current / 1-30 / 31-60 / 61-90 / 91+ days
        past due. The buckets sum exactly to outstanding(customer_id).

        Bucketing compares due_date with literal dates, so the SQL is
        portable across Postgres and SQLite.
        """
        today = date.today()
        bucket_expr = case(
            (or_(Invoice.due_date.is_(None), Invoice.due_date >= today), "current"),
            (Invoice.due_date >= today - timedelta(days=30), "1_30"),
            (Invoice.due_date >= today - timedelta(days=60), "31_60"),
            (Invoice.due_date >= today - timedelta(days=90), "61_90"),
            else_="91_plus",
        ).label("bucket")
        rows = (
            self.db.query(
                bucket_expr,
                func.count(Invoice.id),
                func.coalesce(func.sum(Invoice.balance_due * self._inv_rate()), 0),
            )
            .filter(*self._invoice_filters(open_invoice_clause(), customer_id))
            .group_by(bucket_expr)
            .all()
        )
        found = {bucket: (int(count), Decimal(str(total))) for bucket, count, total in rows}

        total_outstanding = sum((t for _, t in found.values()), Decimal("0"))
        result: Dict[str, Any] = {}
        buckets = []
        for key, label, _, _ in AGING_BUCKETS:
            count, total = found.get(key, (0, Decimal("0")))
            amount = self._m(total)
            result[key] = {"count": count, "total": amount}
            buckets.append({
                "key": key,
                "bucket": label,
                "name": label,
                "count": count,
                "amount": amount,
                "total_amount": amount,
                "percentage": round(float(total / total_outstanding * 100), 2) if total_outstanding else 0.0,
            })
        result["buckets"] = buckets
        result["total_outstanding"] = self._m(total_outstanding)
        result["overdue_total"] = self._m(total_outstanding - found.get("current", (0, Decimal("0")))[1])
        return result

