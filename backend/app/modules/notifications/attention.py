"""Needs attention" summary for the notifications page.

One small response instead of the three list endpoints the page used to
call (GET /invoices/overdue returned every overdue invoice as a full
InvoiceResponse). Counts are exact; only the top rows are returned.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

TOP_N = 5
EXPIRING_WITHIN_DAYS = 30
# Aging buckets that warrant an alert (more than 30 days past due).
ALERT_BUCKETS = ("31_60", "61_90", "91_plus")


def _customer_name(customer) -> str | None:
    if customer is None:
        return None
    return getattr(customer, "display_name", None) or getattr(customer, "company_name", None)


def attention_summary(db: Session, organization_id: int) -> Dict[str, Any]:
    from app.core.aggregate_cache import cached_aggregate
    from app.modules.billing.models import Contract, Invoice, InvoiceStatus
    from app.modules.billing.repositories.sales import ContractRepository
    from app.modules.billing.services.collection_service import CollectionService
    from app.modules.billing.services.settings_service import BillingConfigurationService

    today = date.today()

    overdue_q = db.query(Invoice).filter(
        Invoice.organization_id == organization_id,
        Invoice.is_active == True,  # noqa: E712
        Invoice.status == InvoiceStatus.OVERDUE,
    )
    overdue_count = overdue_q.count()
    by_currency = (
        overdue_q.with_entities(Invoice.currency, func.coalesce(func.sum(Invoice.balance_due), 0))
        .group_by(Invoice.currency)
        .all()
    )
    overdue_rows = (
        overdue_q.options(joinedload(Invoice.customer))
        .order_by(Invoice.due_date.asc().nullslast(), Invoice.id.asc())
        .limit(TOP_N)
        .all()
    )

    repo = ContractRepository(db)
    expiring_q = db.query(Contract).filter(
        Contract.organization_id == organization_id,
        Contract.is_active == True,  # noqa: E712
        *repo.expiring_conditions(EXPIRING_WITHIN_DAYS),
    )
    expiring_count = expiring_q.count()
    expiring_rows = (
        expiring_q.options(joinedload(Contract.customer))
        .order_by(Contract.end_date.asc().nullslast(), Contract.id.asc())
        .limit(TOP_N)
        .all()
    )

    aging = cached_aggregate(
        "collection.get_aging_buckets", organization_id, {},
        lambda: CollectionService(db).get_aging_buckets(organization_id=organization_id),
    )
    aging_alerts = [b for b in (aging or {}).get("buckets", []) if b.get("key") in ALERT_BUCKETS and b.get("count")]

    try:
        base_currency = BillingConfigurationService(db).get_default_currency(organization_id)
    except Exception:  # noqa: BLE001 - a missing config never breaks the page
        base_currency = None

    return {
        "base_currency": base_currency,
        "overdue": {
            "count": overdue_count,
            "totals": [{"currency": c, "amount": float(a or 0)} for c, a in by_currency],
            "items": [
                {
                    "id": inv.id,
                    "invoice_number": inv.invoice_number,
                    "customer_name": _customer_name(inv.customer),
                    "currency": inv.currency,
                    "balance_due": float(inv.balance_due or 0),
                    "due_date": inv.due_date.isoformat() if inv.due_date else None,
                    "days_overdue": (today - inv.due_date).days if inv.due_date else None,
                }
                for inv in overdue_rows
            ],
        },
        "expiring_contracts": {
            "count": expiring_count,
            "within_days": EXPIRING_WITHIN_DAYS,
            "items": [
                {
                    "id": c.id,
                    "contract_number": c.contract_number,
                    "contract_name": c.contract_name,
                    "customer_name": _customer_name(getattr(c, "customer", None)),
                    "end_date": c.end_date.isoformat() if c.end_date else None,
                    "days_left": (c.end_date - today).days if c.end_date else None,
                }
                for c in expiring_rows
            ],
        },
        "aging_alerts": [
            {"key": b["key"], "bucket": b.get("bucket"), "count": b.get("count", 0), "total_amount": b.get("total_amount", 0)}
            for b in aging_alerts
        ],
        "aging_overdue_total": (aging or {}).get("overdue_total"),
    }
