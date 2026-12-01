"""Existing organizations still on the untouched USD default whose country
uses another currency (e.g. an Indian org showing USD instead of INR).

DRY RUN by default: lists, per organization, what would change and why an
organization is skipped. --apply changes only the organizations listed as
"would change". Optionally scope to one organization with --org.

An organization "would change" only when ALL of these hold:
  - its registered currency and its billing configuration's default / home /
    base currency are all USD (the model default) and nobody ever saved the
    configuration (updated_by is empty): the USD was never chosen;
  - its country maps to a different supported currency;
  - it has no issued invoices, payments, subscriptions or contracts: nothing
    has been billed in USD yet, so switching the base currency rewrites no
    history.
Anything else is listed as "needs review" with the reason and is never
touched by this script.

What --apply sets for a "would change" organization: Organization.currency,
the configuration's default / home / base currency, the default product
currency, and the country's currency in supported_currencies.

    python -m scripts.currency_defaults_backfill                   # dry run, app database
    python -m scripts.currency_defaults_backfill --org 12 --apply
    python -m scripts.currency_defaults_backfill --db sqlite:///local.sqlite3
"""

import argparse
import os
import sys
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def find_candidates(db, organization_id: Optional[int] = None) -> List[Dict[str, Any]]:
    from sqlalchemy import func

    from app.modules.auth.country_currency import get_default_currency_for_country
    from app.modules.billing.models import (
        BillingConfiguration, Contract, CurrencyCode, Invoice, InvoiceStatus, Payment, Subscription,
    )
    from app.modules.organizations.models import Organization

    q = db.query(Organization, BillingConfiguration).outerjoin(
        BillingConfiguration, BillingConfiguration.organization_id == Organization.id)
    if organization_id:
        q = q.filter(Organization.id == organization_id)
    rows: List[Dict[str, Any]] = []
    for org, config in q.order_by(Organization.id).all():
        target = get_default_currency_for_country(org.country)
        if config is None or not target or target == "USD":
            continue
        try:
            CurrencyCode(target)
        except ValueError:
            continue
        cfg_currencies = {getattr(getattr(config, f), "value", getattr(config, f))
                          for f in ("default_currency", "home_currency", "base_currency")}
        on_usd_default = (cfg_currencies == {"USD"} and (org.currency or "USD").upper() == "USD"
                          and (config.default_product_currency or "USD").upper() == "USD")
        if not on_usd_default:
            continue
        issued = db.query(func.count(Invoice.id)).filter(
            Invoice.organization_id == org.id, Invoice.status != InvoiceStatus.DRAFT).scalar() or 0
        payments = db.query(func.count(Payment.id)).filter(Payment.organization_id == org.id).scalar() or 0
        subs = db.query(func.count(Subscription.id)).filter(Subscription.organization_id == org.id).scalar() or 0
        contracts = db.query(func.count(Contract.id)).filter(Contract.organization_id == org.id).scalar() or 0
        reasons = []
        if config.updated_by is not None:
            reasons.append("the configuration was saved by a user (USD may be a choice)")
        if issued or payments or subs or contracts:
            reasons.append(f"already has documents: {issued} issued invoice(s), {payments} payment(s), "
                           f"{subs} subscription(s), {contracts} contract(s)")
        rows.append({
            "organization_id": org.id, "organization": org.organization_name, "country": org.country,
            "from": "USD", "to": target, "action": "needs review" if reasons else "would change",
            "reason": "; ".join(reasons),
        })
    return rows


def apply_change(db, organization_id: int, target: str) -> None:
    from app.modules.billing.models import BillingConfiguration, CurrencyCode
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).one()
    config = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == organization_id).one()
    currency = CurrencyCode(target)
    org.currency = target
    config.default_currency = currency
    config.home_currency = currency
    config.base_currency = currency
    config.default_product_currency = target
    supported = list(config.supported_currencies or [])
    if target not in supported:
        supported.append(target)
    config.supported_currencies = supported
    db.commit()
    try:
        from app.core import cache_service

        cache_service.invalidate_billing_config(organization_id)
    except Exception:  # noqa: BLE001 - the cache just expires on its own
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--org", type=int, help="only this organization id")
    parser.add_argument("--apply", action="store_true", help="change the organizations listed as 'would change'")
    parser.add_argument("--db", help="database URL (default: the app's configured database)")
    args = parser.parse_args()
    if args.db:
        os.environ["BILLING_DATABASE_URL"] = args.db

    from app.database import SessionLocal

    db = SessionLocal()
    try:
        rows = find_candidates(db, args.org)
        print(f"{'APPLYING' if args.apply else 'DRY RUN (nothing is changed; pass --apply)'}: {len(rows)} organization(s) on the untouched USD default")
        for r in rows:
            print(f"  org {r['organization_id']} {r['organization']!r} ({r['country']}): {r['from']} -> {r['to']}: {r['action']}"
                  + (f" -- {r['reason']}" if r["reason"] else ""))
            if args.apply and r["action"] == "would change":
                apply_change(db, r["organization_id"], r["to"])
                print("     applied")
        if not args.apply:
            db.rollback()
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
