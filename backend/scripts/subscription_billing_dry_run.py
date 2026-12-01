"""Dry run of the recurring billing job: what its next run would do.

Lists every subscription the scheduler would pick up right now (same
selection as tasks/recurring_billing.py: active, next_billing_at due in the
org's timezone, contract not cancelled/terminated) and, for each, what it
would do -- invoice / cancel at period end / expire / needs approval -- with
the billing date, the period it would bill and the estimated amount.

The job bills at most ONE billing period that has already ended
(MAX_AUTO_BACKDATED_PERIODS); a subscription further behind shows
"needs_approval" and is skipped until an admin generates it manually.

READ-ONLY: nothing is written. On Postgres the session runs in a READ ONLY
transaction and is always rolled back.

    python -m scripts.subscription_billing_dry_run                   # app database (.env)
    python -m scripts.subscription_billing_dry_run --db sqlite:///x.sqlite3
    python -m scripts.subscription_billing_dry_run --org 12 --csv out.csv
"""

import argparse
import csv
import sys
from collections import Counter
from datetime import date
from typing import Any, Dict, List, Optional

COLUMNS = [
    "organization_id", "subscription_id", "subscription_number", "customer_id", "customer",
    "plan", "billing_period", "action", "billing_date", "period_start", "period_end",
    "backdated_periods", "currency", "subtotal", "tax", "total", "invoice_number",
]


def build_rows(db, organization_id: Optional[int] = None, today: Optional[date] = None) -> List[Dict[str, Any]]:
    from app.modules.billing.services.subscription_service import SubscriptionService
    from app.modules.billing.tasks.recurring_billing import (
        MAX_AUTO_BACKDATED_PERIODS, _iter_due_subscription_batches, _load_org_timezones,
    )

    svc = SubscriptionService(db)
    rows: List[Dict[str, Any]] = []
    for batch in _iter_due_subscription_batches(db, _load_org_timezones(db)):
        for sub in batch:
            if organization_id and sub.organization_id != organization_id:
                continue
            p = svc.billing_preview(sub, today=today, max_backdated_periods=MAX_AUTO_BACKDATED_PERIODS)
            customer = getattr(sub, "customer", None)
            plan = sub.plan
            rows.append({
                "organization_id": sub.organization_id,
                "subscription_id": sub.id,
                "subscription_number": sub.subscription_number,
                "customer_id": sub.customer_id,
                "customer": (getattr(customer, "display_name", None) or getattr(customer, "company_name", None) or ""),
                "plan": plan.plan_name if plan else "",
                "billing_period": getattr(getattr(plan, "billing_period", None), "value", ""),
                "action": p["action"],
                "billing_date": p["billing_date"],
                "period_start": p["period_start"],
                "period_end": p["period_end"],
                "backdated_periods": p["backdated_periods"],
                "currency": p["currency"],
                "subtotal": p["subtotal"],
                "tax": p["tax"],
                "total": p["total"],
                "invoice_number": (f"SUB-{sub.subscription_number}-{p['billing_date'].strftime('%Y%m%d')}"
                                   if p["action"] == "invoice" else ""),
            })
    return rows


def not_scheduled_count(db, organization_id: Optional[int] = None) -> int:
    """Active subscriptions with no next_billing_at: the job never bills them."""
    from app.modules.billing.models import BillingSubscriptionStatus, Subscription

    q = db.query(Subscription).filter(
        Subscription.is_active == True,  # noqa: E712
        Subscription.status == BillingSubscriptionStatus.ACTIVE,
        Subscription.next_billing_at.is_(None),
    )
    if organization_id:
        q = q.filter(Subscription.organization_id == organization_id)
    return q.count()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", help="database URL (default: the app's configured database)")
    parser.add_argument("--org", type=int, help="only this organization id")
    parser.add_argument("--csv", help="also write the rows to this CSV file")
    args = parser.parse_args()

    if args.db:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        db = sessionmaker(bind=create_engine(args.db))()
    else:
        from app.database import SessionLocal

        db = SessionLocal()
    try:
        if db.bind.dialect.name == "postgresql":
            from sqlalchemy import text

            db.execute(text("SET TRANSACTION READ ONLY"))
        rows = build_rows(db, args.org)
        unscheduled = not_scheduled_count(db, args.org)
    finally:
        db.rollback()
        db.close()

    print(" | ".join(COLUMNS))
    for r in rows:
        print(" | ".join(str(r[c]) for c in COLUMNS))
    counts = Counter(r["action"] for r in rows)
    totals = Counter()
    for r in rows:
        if r["action"] == "invoice":
            totals[r["currency"]] += r["total"]
    print()
    print(f"Due subscriptions: {len(rows)}  " + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print("Would invoice: " + (", ".join(f"{cur} {amt}" for cur, amt in sorted(totals.items())) or "nothing"))
    print(f"Active subscriptions with no next billing date (never billed by the job): {unscheduled}")
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        print(f"Wrote {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
