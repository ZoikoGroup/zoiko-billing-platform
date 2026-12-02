"""The organization's clock: its Timezone (Billing Configuration -> General) decides what "today" is for
document dates, overdue checks, report periods and the System Health timestamp.

One source: the configuration's timezone is mirrored into Organization.timezone on save (the scheduler
reads that one), so the two cannot disagree. A missing or unknown timezone falls back to UTC, which is
what every organization used before the setting was applied.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional
from zoneinfo import ZoneInfo


def get_zone(name: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo((name or "UTC").strip() or "UTC")
    except Exception:  # noqa: BLE001 - unknown name: UTC, never an error in a billing path
        return ZoneInfo("UTC")


def is_valid_timezone(name: Optional[str]) -> bool:
    try:
        ZoneInfo((name or "").strip())
        return True
    except Exception:  # noqa: BLE001
        return False


def org_timezone_name(db, organization_id: Optional[int]) -> str:
    """The organization's timezone name (the billing configuration first, then the organization record)."""
    if organization_id is None:
        return "UTC"
    try:
        from app.modules.billing.models import BillingConfiguration

        name = db.query(BillingConfiguration.timezone).filter(BillingConfiguration.organization_id == organization_id).scalar()
        if not name:
            from app.modules.organizations.models import Organization

            name = db.query(Organization.timezone).filter(Organization.id == organization_id).scalar()
        return name or "UTC"
    except Exception:  # noqa: BLE001
        return "UTC"


def org_now(db, organization_id: Optional[int]) -> datetime:
    """Current wall-clock time in the organization's timezone (timezone-aware)."""
    return datetime.now(get_zone(org_timezone_name(db, organization_id)))


def org_today(db, organization_id: Optional[int]) -> date:
    return org_now(db, organization_id).date()
