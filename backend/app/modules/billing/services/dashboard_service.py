import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import func, case, and_
from sqlalchemy.orm import Session

from app.config import settings

from app.modules.billing.repositories.customer import CustomerRepository, customer_counts
from app.modules.billing.repositories.invoice import Invoice, InvoiceRepository
from app.modules.billing.repositories.payment import Payment, PaymentRepository
from app.modules.billing.repositories.subscription import SubscriptionRepository
from app.modules.billing.services.exchange_rate_service import ExchangeRateService
from app.modules.billing.services.metrics import BillingMetrics, build_currency_rates, conversion_details, rate_case
from app.modules.billing.services.settings_service import BillingConfigurationService
# MONTH_NAMES/get_period_dates/period_to_months live in utils/date_utils.py
# (Phase 2: repositories/invoice.py and repositories/payment.py needed these
# too, and were importing them from this service module — a repository
# depending on a service inverts the intended dependency direction). Still
# re-exported here so nothing importing them from this module breaks.
from app.modules.billing.utils.date_utils import (  # noqa: F401
    MONTH_NAMES,
    get_period_dates,
    period_to_months,
    is_daily_granularity,
)

logger = logging.getLogger("zoiko_billing")

# Headline-KPI result cache keyed by the get_kpis arguments, stored in the
# shared cache (Redis when REDIS_URL is set, in-process fallback otherwise —
# see core/cache_service.py). Page-load cache: rapid dashboard polls reuse
# the last computed aggregates instead of re-scanning the org's active
# invoices. TTL is short (DASHBOARD_KPI_CACHE_TTL_SECONDS; 0 disables) so
# headline numbers are never more than a few seconds behind committed data —
# the numbers still come from THIS single source of truth (get_kpis), never
# re-derived elsewhere, so the T05 "surfaces agree" guarantee is only relaxed
# by the bounded staleness window, not by divergence.

_KPI_CACHE_KEY = "dash:kpis:{org}:{period}:{date_from}:{date_to}"
_FULL_DASHBOARD_KEY = "dash:full:{org}:{period}:{date_from}:{date_to}"


class BillingDashboardService:
    def __init__(self, db: Session):
        self.db = db
        self.invoice_repo = InvoiceRepository(db)
        self.payment_repo = PaymentRepository(db)
        self.customer_repo = CustomerRepository(db)
        self.sub_repo = SubscriptionRepository(db)
        self.exchange_svc = ExchangeRateService(db)
        self.config_svc = BillingConfigurationService(db)

    def _get_base_currency(self, organization_id: int) -> str:
        return self.config_svc.get_default_currency(organization_id)

    def _build_currency_rates(self, organization_id: int, base_currency: Optional[str] = None) -> Dict[str, float]:
        """{currency_code: multiplier_to_base}; see metrics.build_currency_rates."""
        return build_currency_rates(self.db, organization_id, base_currency)

    def get_kpis(
        self,
        organization_id: int,
        period: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        currency_rates: Optional[Dict[str, float]] = None,
        use_cache: bool = True,
    ) -> Dict[str, Any]:
        """Single source of truth for the headline financial KPIs.

        Every number comes from metrics.BillingMetrics (the one place the
        definitions live): total_revenue is billed revenue (issued invoices,
        not draft/cancelled, by issue_date), collections is collected revenue
        (cleared payments, by payment_date), outstanding_amount is the open
        invoices' balance_due and overdue_amount is the past-due part of it.
        Every surface that shows these numbers reads them from here or from
        BillingMetrics directly, never re-derived with different filters.
        """
        cache_key = None
        if use_cache and settings.DASHBOARD_KPI_CACHE_TTL_SECONDS > 0:
            cache_key = _KPI_CACHE_KEY.format(
                org=organization_id, period=period, date_from=date_from, date_to=date_to
            )
            from app.core import cache_service

            hit = cache_service.cache_get(cache_key)
            if hit is not None:
                return hit
        today, fiscal = self._org_clock(organization_id)
        month_start = today.replace(day=1)
        period_start, period_end = get_period_dates(period, date_from, date_to, today=today, fiscal=fiscal)
        is_filtered = bool(period or date_from or date_to)

        # currency_rates is expensive (distinct-currency queries plus the
        # cached-rate lookups) -- get_full_dashboard() computes it once and
        # passes it through here instead of paying that cost again.
        if currency_rates is None:
            currency_rates = self._build_currency_rates(organization_id)
        m = BillingMetrics(self.db, organization_id, currency_rates)

        rev_start, rev_end = (period_start, period_end) if is_filtered else (None, None)
        total_revenue = m.billed_revenue(rev_start, rev_end)
        total_invoices = m.billed_count(rev_start, rev_end)
        collected = m.collected_revenue(period_start, period_end)

        # Sum of fully-paid invoices (a status inventory figure, not a
        # revenue definition). Kept for the paid_amount card.
        paid_q = self.db.query(func.coalesce(func.sum(Invoice.total_amount * rate_case(Invoice.currency, currency_rates)), 0)).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
            Invoice.status == "paid",
        )
        if is_filtered:
            paid_q = paid_q.filter(Invoice.issue_date >= period_start, Invoice.issue_date <= period_end)
        from app.modules.billing.services.metrics import base_money
        paid_revenue = base_money(self.db, organization_id)(paid_q.scalar())

        pending_payments = int(self.db.query(func.count(Payment.id)).filter(
            Payment.organization_id == organization_id,
            Payment.is_active == True,
            Payment.status == "pending",
        ).scalar() or 0)

        by_currency = m.by_currency(rev_start, rev_end)
        result = {
            "by_currency": by_currency,
            "conversion": conversion_details(self.db, organization_id, [r["currency"] for r in by_currency]),
            "total_revenue": total_revenue,
            "billed_revenue": total_revenue,
            "collected_revenue": collected,
            "paid_revenue": paid_revenue,
            "paid_amount": paid_revenue,
            "outstanding_amount": m.outstanding(),
            "overdue_amount": m.overdue(),
            "active_customers": customer_counts(self.db, organization_id)["active"],
            "active_subscriptions": self.sub_repo.count(organization_id, active_only=True, status="active"),
            "monthly_revenue": m.billed_revenue(month_start, today),
            "collections": collected,
            "pending_payments": pending_payments,
            "total_invoices": total_invoices,
            "period_start": str(period_start) if is_filtered else None,
            "period_end": str(period_end) if is_filtered else None,
        }
        if use_cache and cache_key is not None and settings.DASHBOARD_KPI_CACHE_TTL_SECONDS > 0:
            from app.core import cache_service

            cache_service.cache_set(
                cache_key, result, ttl=settings.DASHBOARD_KPI_CACHE_TTL_SECONDS
            )
        return result

    def get_monthly_revenue(
        self,
        organization_id: int,
        months: int = 12,
        period: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        currency_rates: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """Revenue Trend: billed revenue per point (same definition as the
        Total Revenue card) plus a `collected` line."""
        start, end, granularity = self._series_window(months, period, date_from, date_to, organization_id, self.db)
        m = BillingMetrics(self.db, organization_id, currency_rates)
        return {"monthly_revenue": m.revenue_series(start, end, granularity)}

    def get_payment_trend(
        self,
        organization_id: int,
        period: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Payment Trend: collected revenue (cleared payments) per point."""
        start, end, granularity = self._series_window(12, period, date_from, date_to, organization_id, self.db)
        m = BillingMetrics(self.db, organization_id)
        return {"payment_trend": m.collected_series(start, end, granularity)}

    @staticmethod
    def _clock_for(db, organization_id: Optional[int]):
        """(today in the organization's timezone, (fiscal year start, fiscal year end)) for report periods."""
        from app.modules.billing.utils.org_time import org_today

        if db is None or organization_id is None:
            return date.today(), ("01-01", None)
        fiscal = ("01-01", None)
        try:
            from app.modules.billing.repositories.settings import BillingConfigurationRepository

            config = BillingConfigurationRepository(db).get_by_organization(organization_id)
            if config is not None:
                fiscal = (config.fiscal_year_start or "01-01", config.fiscal_year_end)
        except Exception:  # noqa: BLE001 - reports never fail over a settings read
            pass
        return org_today(db, organization_id), fiscal

    def _org_clock(self, organization_id: Optional[int]):
        return self._clock_for(self.db, organization_id)

    @staticmethod
    def _series_window(months: int, period: Optional[str], date_from: Optional[str], date_to: Optional[str],
                       organization_id: Optional[int] = None, db=None):
        """(start, end, granularity) for a trend chart. A named period or a
        custom range uses exactly the KPI's period bounds, so the chart sums
        to the card. With no filter the chart shows the last `months`
        calendar months."""
        if period or date_from or date_to:
            today, fiscal = BillingDashboardService._clock_for(db, organization_id)
            start, end = get_period_dates(period, date_from, date_to, today=today, fiscal=fiscal)
            if start == date(1970, 1, 1):
                start = today.replace(day=1)
            return start, end, ("day" if is_daily_granularity(start, end) else "month")
        today, _ = BillingDashboardService._clock_for(db, organization_id)
        first = today.replace(day=1)
        for _ in range(max(months, 1) - 1):
            first = (first - timedelta(days=1)).replace(day=1)
        return first, today, "month"

    def get_aging(self, organization_id: int, currency_rates: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        return BillingMetrics(self.db, organization_id, currency_rates).aging()

    def get_invoice_summary(self, organization_id: int, currency_rates: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        return self.invoice_repo.get_invoice_summary_by_status(organization_id, currency_rates=currency_rates)

    def get_outstanding_by_customer(self, organization_id: int) -> List[Dict[str, Any]]:
        """Per-customer outstanding (metrics.BillingMetrics.outstanding_by_customer).
        Shares the org-wide outstanding filters and conversion, so the
        per-customer values always sum to outstanding_amount."""
        return BillingMetrics(self.db, organization_id).outstanding_by_customer()

    def get_customer_summary(self, organization_id: int) -> Dict[str, Any]:
        base = customer_counts(self.db, organization_id)["active"]
        by_status = self.customer_repo.count_by_status(organization_id)
        return {
            "total_active_customers": base,
            "by_status": by_status,
        }

    def get_subscription_summary(self, organization_id: int) -> Dict[str, Any]:
        base = self.sub_repo.count(organization_id, active_only=True)
        by_status = self.sub_repo.count_by_status(organization_id)
        return {
            "total_active_subscriptions": base,
            "by_status": by_status,
        }

    def get_full_dashboard(
        self,
        organization_id: int,
        period: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.core import cache_service

        cache_key = _FULL_DASHBOARD_KEY.format(
            org=organization_id, period=period, date_from=date_from, date_to=date_to
        )
        hit = cache_service.cache_get(cache_key)
        if hit is not None:
            return hit

        # Computed once and shared with get_kpis/get_monthly_revenue below —
        # see the comment on get_kpis for why this matters (each call is a
        # real cost: 2 DB round trips plus, when the org's cached rates are
        # stale, a live external exchange-rate API request).
        currency_rates = self._build_currency_rates(organization_id)
        kpis = self.get_kpis(organization_id, period=period, date_from=date_from, date_to=date_to, currency_rates=currency_rates)
        inv_summary = self.get_invoice_summary(organization_id, currency_rates=currency_rates)
        monthly = self.get_monthly_revenue(organization_id, period=period, date_from=date_from, date_to=date_to, currency_rates=currency_rates)

        # Customer + subscription summaries in 2 grouped queries (was 4 separate)
        from app.modules.billing.models import BillingCustomer, BillingSubscriptionStatus
        from app.modules.billing.models import Subscription as SubModel

        cust_rows = (
            self.db.query(
                BillingCustomer.status,
                func.count(BillingCustomer.id),
            ).filter(
                BillingCustomer.organization_id == organization_id,
                BillingCustomer.deleted_at.is_(None),
            ).group_by(BillingCustomer.status).all()
        )
        cust_by_status = {row[0]: row[1] for row in cust_rows}
        cust_summary = {
            "total_active_customers": sum(cust_by_status.values()),
            "by_status": cust_by_status,
        }

        sub_rows = (
            self.db.query(
                SubModel.status,
                func.count(SubModel.id),
            ).filter(
                SubModel.organization_id == organization_id,
                SubModel.is_active == True,
            ).group_by(SubModel.status).all()
        )
        sub_by_status = {row[0].value if hasattr(row[0], "value") else str(row[0]): row[1] for row in sub_rows}
        sub_summary = {
            "total_active_subscriptions": sum(sub_by_status.values()),
            "by_status": sub_by_status,
        }

        result = {
            "kpis": kpis,
            "monthly_revenue": monthly,
            "invoice_summary": inv_summary,
            "customer_summary": cust_summary,
            "subscription_summary": sub_summary,
            "total_revenue": kpis.get("total_revenue", 0),
            "outstanding_amount": kpis.get("outstanding_amount", 0),
            "overdue_amount": kpis.get("overdue_amount", 0),
            "total_customers": cust_summary.get("total_active_customers", 0),
            "active_subscriptions": sub_summary.get("total_active_subscriptions", 0),
            "draft_invoices": inv_summary.get("draft_count", 0),
            "unpaid_invoices": inv_summary.get("sent_count", 0),
            "paid_invoices": inv_summary.get("paid_count", 0),
            "overdue_invoices": inv_summary.get("overdue_count", 0),
        }
        cache_service.cache_set(cache_key, result, ttl=settings.REDIS_DASHBOARD_TTL)
        return result
