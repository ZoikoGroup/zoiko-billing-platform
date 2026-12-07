"""
scripts/cleanup_template_rows.py
--------------------------------
Deactivate customers that were created from an import template's
instruction lines (company or display name starting with "#", e.g.
"# Billing Address: Optional." or "# Company Name *: Required...").

Scoped to ONE organization and a DRY RUN unless --apply is given. --apply
deactivates (status=inactive, is_active=False) AND soft-deletes (deleted_at)
the row, so it leaves every customer count -- dashboard Total / Active and
the Avg Revenue per Customer denominator -- like a deleted customer.
Nothing is hard-deleted (clearing deleted_at restores a row), and a customer
with any invoice, quote or payment is reported and skipped, so no billing
history is touched.

Usage:
    python -m scripts.cleanup_template_rows --org-id 12            # dry run, app database
    python -m scripts.cleanup_template_rows --org-id 12 --apply    # deactivate + soft-delete
    python -m scripts.cleanup_template_rows --org-id 12 --db sqlite:///local.sqlite3
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def find_template_rows(db, organization_id: int) -> List[Dict]:
    from app.modules.billing.services.customer_service import CustomerService

    return CustomerService(db).find_template_rows(organization_id)


def cleanup(db, organization_id: int, apply: bool = False) -> Dict:
    from app.modules.billing.services.customer_service import CustomerService

    return CustomerService(db).cleanup_template_rows(organization_id, apply=apply)


def main() -> None:
    parser = argparse.ArgumentParser(description="Deactivate customers created from import-template instruction lines.")
    parser.add_argument("--org-id", type=int, required=True, help="Organization id to clean (required, one org per run)")
    parser.add_argument("--apply", action="store_true", help="Actually deactivate. Without it this is a dry run.")
    parser.add_argument("--db", help="Database URL to use instead of the app's configured database (e.g. a local copy).")
    args = parser.parse_args()
    if args.db:
        os.environ["BILLING_DATABASE_URL"] = args.db  # before the app's engine is created

    from app.database import SessionLocal

    db = SessionLocal()
    try:
        result = cleanup(db, args.org_id, apply=args.apply)
    finally:
        db.close()

    mode = "APPLIED" if result["applied"] else "DRY RUN (no changes made; pass --apply to deactivate)"
    print(f"Organization {args.org_id}: {mode}")
    print(f"Template-row customers found: {len(result['found'])}")
    for row in result["deactivated"]:
        verb = "deactivated + soft-deleted" if result["applied"] else "would deactivate + soft-delete"
        print(f"  {verb}: #{row['id']} {row['code']!s:<14} {row['company_name']!r} (display {row['display_name']!r}, status {row['status']})")
    for row in result["skipped"]:
        print(f"  SKIPPED (has {row['linked_documents']} invoices/quotes/payments): #{row['id']} {row['company_name']!r}")


if __name__ == "__main__":
    main()
