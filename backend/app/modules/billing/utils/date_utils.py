from datetime import date, timedelta
from typing import Optional, Tuple

MONTH_NAMES = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def _parse_iso_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _mmdd(value: Optional[str], default: Tuple[int, int]) -> Tuple[int, int]:
    try:
        month, day = (int(x) for x in str(value).split("-"))
        date(2001, month, day)
        return month, day
    except Exception:  # noqa: BLE001
        return default


def fiscal_year_bounds(today: date, fiscal_start: Optional[str] = "01-01", fiscal_end: Optional[str] = None) -> Tuple[date, date]:
    """(first day, last day) of the fiscal year that contains `today`.

    Billing Configuration -> Fiscal Year Start / Fiscal Year End (MM-DD). The year starts on the start date;
    it ends on the configured end date, which falls in the following calendar year when the year does not
    begin on 1 January (start 04-01, end 03-31)."""
    sm, sd = _mmdd(fiscal_start, (1, 1))
    prev = date(2024, sm, sd) - timedelta(days=1)                 # the day before the start: the natural end
    em, ed = _mmdd(fiscal_end, (prev.month, prev.day))
    start_year = today.year if (today.month, today.day) >= (sm, sd) else today.year - 1
    start = date(start_year, sm, min(sd, 28 if (sm == 2) else 31))
    end_year = start_year if (em, ed) >= (sm, sd) else start_year + 1
    last_day = [31, 29 if end_year % 4 == 0 and (end_year % 100 or end_year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][em - 1]
    return start, date(end_year, em, min(ed, last_day))


def get_period_dates(
    period: Optional[str],
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    today: Optional[date] = None,
    fiscal: Optional[Tuple[Optional[str], Optional[str]]] = None,
) -> Tuple[date, date]:
    """Convert a period string (or an explicit custom range) to (start_date, end_date).

    date_from/date_to (ISO "YYYY-MM-DD") take precedence over `period` whenever
    either is supplied — this is what backs the dashboard's "Custom Date Range"
    filter. Malformed or missing values on either side fall back to the
    all-time bound (1970-01-01 / today) rather than raising, since this feeds
    read-only reporting queries.

    TODAY   = today only
    WEEK    = current calendar week (Monday → today)
    MONTH   = current calendar month (1st → today)
    QUARTER = current calendar quarter (Q1/Q2/Q3/Q4 start → today)
    YEAR    = current calendar year (Jan 1 → today)
    None    = all-time (1970-01-01 → today) — no filtering
    """
    today = today or date.today()      # the organization's today when the caller passes it (Timezone setting)

    if date_from or date_to:
        start = _parse_iso_date(date_from) or date(1970, 1, 1)
        end = _parse_iso_date(date_to) or today
        if start > end:
            start, end = end, start
        return start, end

    if period == "today":
        start = today
    elif period == "week":
        start = today - timedelta(days=today.weekday())
    elif period == "month":
        start = today.replace(day=1)
    elif period == "quarter":
        quarter_month = ((today.month - 1) // 3) * 3 + 1
        start = today.replace(month=quarter_month, day=1)
    elif period == "year":
        start = today.replace(month=1, day=1)
    elif period == "fiscal_year":
        # Fiscal year to date (Billing Configuration -> Fiscal Year Start / End).
        start = fiscal_year_bounds(today, *(fiscal or ("01-01", None)))[0]
    elif period == "last_fiscal_year":
        # The whole previous fiscal year: it starts on the Fiscal Year Start and ends on the Fiscal Year End.
        this_start = fiscal_year_bounds(today, *(fiscal or ("01-01", None)))[0]
        return fiscal_year_bounds(this_start - timedelta(days=1), *(fiscal or ("01-01", None)))
    else:
        start = date(1970, 1, 1)
    return start, today


def period_to_months(period: Optional[str]) -> int:
    """Return the number of months for revenue bulk queries based on period."""
    mapping = {"today": 1, "week": 1, "month": 1, "quarter": 3, "year": 12, "fiscal_year": 12, "last_fiscal_year": 12}
    return mapping.get(period, 12)


def is_daily_granularity(start: date, end: date) -> bool:
    """Whether a (start, end) range is narrow enough to chart day-by-day
    rather than month-by-month — used for both period-based and custom-range
    revenue/payment trends so the two code paths stay consistent."""
    return (end - start).days <= 31


def days_overdue(due_date: Optional[date], as_of: Optional[date] = None) -> int:
    """Days between a due date and today (or an explicit as_of date), floored
    at 0 (an invoice due today or in the future is not overdue). Centralizes
    what was previously the same `(date.today() - due_date).days` expression
    duplicated across DunningService, CollectionService, and the overdue-
    invoice/dunning-process scheduler tasks."""
    if not due_date:
        return 0
    reference = as_of or date.today()
    return max((reference - due_date).days, 0)
