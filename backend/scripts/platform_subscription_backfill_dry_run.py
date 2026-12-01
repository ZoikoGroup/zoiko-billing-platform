"""Dry run: ACTIVE platform (Zoiko-to-organization) subscriptions that have no
billing period dates, and what repairing each would do.

An ACTIVE CommercialSubscription created by a Super Admin before activation
stamped period dates has no current_period_start / current_period_end, so the
renewal job never picks it up and no platform invoice was ever raised (e.g. an
org shown as "Professional $149/month, Active" with no dates, invoices or
payments).

For each one this lists: organization, plan, price, created date, the period a
backfill would stamp and what it would invoice. NEVER retroactive: the period
starts NOW and runs one billing interval, with one invoice for that period at
most (none when a non-voided invoice already exists, or when the plan has no
resolvable price). Anything older than the current period is not invoiced
without a human decision.

READ-ONLY: writes nothing (a READ ONLY transaction on Postgres, always rolled
back). The repair itself is the Super Admin action
POST /super-admin/commercial-subscriptions/{id}/backfill-billing
(mode "invoice" or "complimentary" with a reason).

    python -m scripts.platform_subscription_backfill_dry_run                  # app database (.env)
    python -m scripts.platform_subscription_backfill_dry_run --db sqlite:///x.sqlite3
    python -m scripts.platform_subscription_backfill_dry_run --org 12 --csv out.csv
"""

import argparse
import csv
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional

COLUMNS = [
    "organization_id", "organization", "subscription_id", "status", "plan", "price", "currency", "interval",
    "created", "complimentary", "existing_invoices", "would_stamp_start", "would_stamp_end", "would_invoice",
]


def build_rows(db, organization_id: Optional[int] = None, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    from app.modules.commercial.enums import CommercialSubscriptionStatus, PlatformInvoiceStatus
    from app.modules.commercial.models import CommercialAccount, CommercialSubscription, PlatformInvoice
    from app.modules.commercial.service import CommercialSubscriptionService
    from app.modules.organizations.models import Organization
    from sqlalchemy import or_

    now = now or datetime.utcnow()
    svc = CommercialSubscriptionService(db)
    q = (
        db.query(CommercialSubscription, CommercialAccount.organization_id)
        .join(CommercialAccount, CommercialAccount.id == CommercialSubscription.commercial_account_id)
        .filter(
            CommercialSubscription.status.in_([CommercialSubscriptionStatus.ACTIVE,
                                               CommercialSubscriptionStatus.SCHEDULED_CHANGE]),
            or_(CommercialSubscription.current_period_start.is_(None),
                CommercialSubscription.current_period_end.is_(None)),
        )
        .order_by(CommercialSubscription.id)
    )
    if organization_id:
        q = q.filter(CommercialAccount.organization_id == organization_id)
    rows: List[Dict[str, Any]] = []
    for sub, org_id in q.all():
        org = db.query(Organization).filter(Organization.id == org_id).first()
        priced = svc.resolve_price(sub)
        price, currency, interval = priced if priced is not None else (None, None, None)
        months = svc.billing_months(sub)
        existing = db.query(PlatformInvoice.id).filter(
            PlatformInvoice.commercial_subscription_id == sub.id,
            PlatformInvoice.status != PlatformInvoiceStatus.VOIDED,
        ).count()
        start = sub.current_period_start or now
        end = svc._add_months(start, months)
        if sub.is_complimentary:
            action = "nothing (complimentary: period only)"
        elif price is None:
            action = "nothing (no resolvable price: period only)"
        elif existing:
            action = f"nothing ({existing} invoice(s) already exist: period only)"
        else:
            action = f"1 invoice of {price} {currency or ''} for {start:%Y-%m-%d} to {end:%Y-%m-%d}".replace("  ", " ")
        rows.append({
            "organization_id": org_id,
            "organization": getattr(org, "organization_name", "") if org else "",
            "subscription_id": sub.id,
            "status": getattr(sub.status, "value", sub.status),
            "plan": sub.plan.plan_name if sub.plan else "",
            "price": price,
            "currency": currency,
            "interval": getattr(interval, "value", interval),
            "created": sub.created_at.date() if sub.created_at else None,
            "complimentary": bool(sub.is_complimentary),
            "existing_invoices": existing,
            "would_stamp_start": start,
            "would_stamp_end": end,
            "would_invoice": action,
        })
    return rows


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
    finally:
        db.rollback()
        db.close()

    print(" | ".join(COLUMNS))
    for r in rows:
        print(" | ".join(str(r[c]) for c in COLUMNS))
    invoicing = [r for r in rows if r["would_invoice"].startswith("1 invoice")]
    print()
    print(f"Active platform subscriptions with no period dates: {len(rows)}; would be invoiced (one period each): {len(invoicing)}")
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        print(f"Wrote {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
