"""Organization Admin dashboard: period charts, KPIs and a recent-activity feed.

Everything is the caller's own organization and comes from real records:
  * revenue / payment series and period KPIs: services/metrics.py (the same
    canonical definitions as the billing overview and reports);
  * invoice status mix: invoices issued in the period, grouped by status;
  * customer growth: customers created per bucket;
  * activity: the organization's audit trail (BillingAuditLog), newest first.
Nothing here is sampled or invented; an empty period returns empty series.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException

MAX_RANGE_DAYS = 800
# Audit entity -> (label, model attribute holding its human number/name, detail route)
_ENTITIES = {
    "BillingCustomer": ("Customer", ("display_name", "company_name"), "/billing/customers/{id}"),
    "Invoice": ("Invoice", ("invoice_number",), "/billing/invoices/{id}"),
    "Payment": ("Payment", ("payment_number",), "/billing/payments/{id}"),
    "Subscription": ("Subscription", ("subscription_number",), "/billing/subscriptions/{id}"),
    "Quotation": ("Quotation", ("quote_number",), "/billing/quotations/{id}"),
    "Contract": ("Contract", ("contract_number",), "/billing/contracts/{id}"),
    "Refund": ("Refund", ("refund_number",), None),
    "CreditNote": ("Credit note", ("credit_note_number",), None),
    "WriteOff": ("Write-off", ("write_off_number",), None),
}
_ACTIONS = {
    "create": "created", "send": "sent", "pay": "paid", "refund": "refunded", "approve": "approved",
    "cancel": "cancelled", "void": "voided", "write_off": "written off", "reject": "rejected", "reverse": "reversed",
}


def parse_range(date_from: Optional[str], date_to: Optional[str]) -> tuple[date, date]:
    """Inclusive [start, end]; default is the last 30 days. Rejects bad or huge ranges."""
    today = date.today()
    try:
        end = date.fromisoformat(str(date_to)[:10]) if date_to else today
        start = date.fromisoformat(str(date_from)[:10]) if date_from else end - timedelta(days=29)
    except ValueError:
        raise BadRequestException("date_from and date_to must be YYYY-MM-DD.")
    if start > end:
        raise BadRequestException("date_from must be on or before date_to.")
    if (end - start).days > MAX_RANGE_DAYS:
        raise BadRequestException(f"Choose a range of at most {MAX_RANGE_DAYS} days.")
    return start, end


def _granularity(start: date, end: date) -> str:
    return "day" if (end - start).days <= 62 else "month"


def _status_mix(db: Session, org_id: int, start: date, end: date) -> List[Dict[str, Any]]:
    from app.modules.billing.models import Invoice

    rows = (
        db.query(Invoice.status, func.count(Invoice.id))
        .filter(Invoice.organization_id == org_id, Invoice.is_active == True,  # noqa: E712
                Invoice.deleted_at.is_(None), Invoice.issue_date >= start, Invoice.issue_date <= end)
        .group_by(Invoice.status).all()
    )
    return sorted(
        ({"status": getattr(s, "value", s), "count": int(n)} for s, n in rows if n),
        key=lambda r: -r["count"],
    )


def _customer_growth(db: Session, org_id: int, start: date, end: date, granularity: str) -> List[Dict[str, Any]]:
    from app.modules.billing.models import BillingCustomer
    from app.modules.billing.services.metrics import BillingMetrics

    lo = datetime.combine(start, datetime.min.time())
    hi = datetime.combine(end + timedelta(days=1), datetime.min.time())
    created = [
        c for (c,) in db.query(BillingCustomer.created_at)
        .filter(BillingCustomer.organization_id == org_id, BillingCustomer.deleted_at.is_(None),
                BillingCustomer.created_at >= lo, BillingCustomer.created_at < hi).all() if c
    ]
    counts: Dict[Any, int] = {}
    for c in created:
        key = c.date() if granularity == "day" else (c.year, c.month)
        counts[key] = counts.get(key, 0) + 1
    total_before = (
        db.query(func.count(BillingCustomer.id))
        .filter(BillingCustomer.organization_id == org_id, BillingCustomer.deleted_at.is_(None),
                BillingCustomer.created_at < lo).scalar()
    ) or 0
    running = int(total_before)
    points = []
    for key, labels in BillingMetrics._buckets(start, end, granularity):
        added = counts.get(key, 0)
        running += added
        points.append({"key": labels["key"], "period": labels["period"], "new_customers": added, "total_customers": running})
    return points


def _activity(db: Session, org_id: int, limit: int = 15) -> List[Dict[str, Any]]:
    from app.modules.auth.models import User
    from app.modules.billing.models import BillingAuditAction, BillingAuditLog
    import app.modules.billing.models as m

    actions = [a for a in BillingAuditAction if a.value in _ACTIONS]
    logs = (
        db.query(BillingAuditLog)
        .filter(BillingAuditLog.organization_id == org_id, BillingAuditLog.entity_type.in_(list(_ENTITIES)),
                BillingAuditLog.action.in_(actions))
        .order_by(BillingAuditLog.timestamp.desc(), BillingAuditLog.id.desc()).limit(limit).all()
    )
    by_type: Dict[str, set] = {}
    for log in logs:
        if log.entity_id:
            by_type.setdefault(log.entity_type, set()).add(log.entity_id)
    names: Dict[tuple, str] = {}
    for etype, ids in by_type.items():
        model = getattr(m, etype, None)
        if model is None:
            continue
        for row in db.query(model).filter(model.id.in_(ids), model.organization_id == org_id).all():
            label = next((str(getattr(row, a)) for a in _ENTITIES[etype][1] if getattr(row, a, None)), None)
            if label:
                names[(etype, row.id)] = label
    actor_ids = {l.actor_id for l in logs if l.actor_id}
    actors = {}
    if actor_ids:
        for u in db.query(User).filter(User.id.in_(actor_ids), User.organization_id == org_id).all():
            actors[u.id] = " ".join(p for p in (u.first_name, u.last_name) if p) or u.email
    out = []
    for log in logs:
        label, _, route = _ENTITIES[log.entity_type]
        action = getattr(log.action, "value", log.action)
        name = names.get((log.entity_type, log.entity_id))
        ts = log.timestamp
        if ts is not None and ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        out.append({
            "id": log.id, "entity_type": log.entity_type, "entity_id": log.entity_id, "action": action,
            "title": f"{label} {name} {_ACTIONS[action]}" if name else f"{label} {_ACTIONS[action]}",
            "actor": actors.get(log.actor_id), "at": ts.isoformat() if ts else None,
            "href": route.format(id=log.entity_id) if route and log.entity_id and name else None,
        })
    return out


def build_insights(db: Session, org_id: int, date_from: Optional[str], date_to: Optional[str]) -> Dict[str, Any]:
    from app.modules.billing.services.metrics import BillingMetrics
    from app.modules.billing.services.settings_service import BillingConfigurationService

    start, end = parse_range(date_from, date_to)
    granularity = _granularity(start, end)
    metrics = BillingMetrics(db, org_id)
    revenue = metrics.revenue_series(start, end, granularity)
    collected = metrics.collected_series(start, end, granularity)
    billed_total = metrics.billed_revenue(start, end)
    collected_total = metrics.collected_revenue(start, end)
    return {
        "range": {"date_from": start.isoformat(), "date_to": end.isoformat(), "granularity": granularity},
        "currency": BillingConfigurationService(db).get_default_currency(org_id),
        "kpis": {
            "billed": billed_total, "collected": collected_total, "invoices_issued": metrics.billed_count(start, end),
            # Snapshots (not period figures): what is owed right now.
            "outstanding": metrics.outstanding(), "overdue_count": metrics.overdue_count(),
        },
        "revenue_series": revenue,
        "payment_series": [{"key": p["key"], "period": p["period"], "amount": p["amount"], "count": p["count"]} for p in collected],
        "invoice_status": _status_mix(db, org_id, start, end),
        "customer_growth": _customer_growth(db, org_id, start, end, granularity),
        "activity": _activity(db, org_id),
    }
