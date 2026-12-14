"""
scripts/seed_ux_review.py
-------------------------
LOCAL-ONLY synthetic world for the UX review (14 Dec). REFUSES to run unless the database is local (same check as
seed_local_demo.py). Synthetic names only: no real person, address or tax number.

Runs, in order, and is idempotent:
  1. scripts.seed_local_demo.run_seed     (organization, two seller entities GB/IN, tenant + platform users, customers,
                                           invoices incl. one issued, a credit note, pending proposals, cert modes);
  2. frontend/e2e/governed_fixture.py     (GB entity GOVERNED, a quoted draft invoice, and DEMO-NOFACT-0001 which is held
                                           for a missing fact and shows in Exceptions / Failed calculations);
  3. extras added here: a UK B2C customer, a tenant read-only user (AUDITOR), two products, an open review item, an India
     SEZ authorisation record, an accounting export run.

Usage (from backend/, venv active):  BILLING_DATABASE_URL=sqlite:///./ux_review.sqlite3 python -m scripts.seed_ux_review
"""
import runpy
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.seed_local_demo import (  # noqa: E402
    DEMO_DOMAIN, LOCAL_DEMO_PASSWORD, ORG_NAME, assert_local_database_url, effective_database_url, run_seed,
)

EXTRA_USER = ("tenant-auditor", "Tara", "Tenant", "AUDITOR")


def main() -> None:
    url = assert_local_database_url(effective_database_url())          # refuses before anything is written
    run_seed(url)
    runpy.run_path(str(Path(__file__).resolve().parents[2] / "frontend" / "e2e" / "governed_fixture.py"), run_name="__main__")

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.main  # noqa: F401  (all models)
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole
    from app.modules.billing.models import BillingCustomer, Product, ProductType
    from app.modules.organizations.models import Organization
    from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
    from app.modules.tax.enums import AddressRole, ReviewItemKind, ReviewItemStatus
    from app.modules.tax.models import IndiaSupplyEvidence, TaxReviewItem

    db = sessionmaker(bind=create_engine(url), autoflush=False, expire_on_commit=False)()
    org = db.query(Organization).filter(Organization.organization_name == ORG_NAME).one()
    oid = org.id
    maker = db.query(User).filter(User.email == f"org-admin@{DEMO_DOMAIN}").one()
    done = []

    local, first, last, role = EXTRA_USER
    email = f"{local}@{DEMO_DOMAIN}"
    if not db.query(User).filter(User.email == email).first():
        db.add(User(email=email, hashed_password=hash_password(LOCAL_DEMO_PASSWORD), first_name=first, last_name=last,
                    role=UserRole[role], organization_id=oid, is_active=True, is_verified=True))
        done.append(f"user {email}")

    if not db.query(BillingCustomer).filter(BillingCustomer.organization_id == oid, BillingCustomer.customer_code == "DEMO-GB-B2C").first():
        c = BillingCustomer(organization_id=oid, customer_code="DEMO-GB-B2C", company_name="Sam Sample", display_name="Sam Sample (consumer)",
                            currency="GBP", email=f"demo-gb-b2c@{DEMO_DOMAIN}", billing_country="GB", billing_address="2 Sample Road, Leeds")
        db.add(c)
        db.flush()
        db.commit()
        BuyerEvidenceService(db).record_address(oid, maker.id, c.id, role=AddressRole.BILLING, country_code="GB",
                                                subdivision_code="ENG", postal_code="LS1 1AA", city="Leeds", line1="2 Sample Road")
        done.append("customer DEMO-GB-B2C (UK consumer)")

    for code, name in (("DEMO-SVC", "Consulting hour"), ("DEMO-SAAS", "Software subscription")):
        if not db.query(Product).filter(Product.organization_id == oid, Product.code == code).first():
            db.add(Product(organization_id=oid, name=name, code=code, product_type=ProductType.SERVICE, currency="GBP", default_price=100))
            done.append(f"product {code}")

    in_cust = db.query(BillingCustomer).filter(BillingCustomer.organization_id == oid, BillingCustomer.customer_code == "DEMO-IN").first()
    if in_cust and not db.query(IndiaSupplyEvidence).filter(IndiaSupplyEvidence.organization_id == oid, IndiaSupplyEvidence.kind == "SEZ_AUTHORISATION").first():
        db.add(IndiaSupplyEvidence(organization_id=oid, kind="SEZ_AUTHORISATION", customer_id=in_cust.id, reference="SYNTHETIC-SEZ-0001",
                                   valid_from=date.today() - timedelta(days=30), created_by=maker.id, created_at=datetime.now(timezone.utc)))
        done.append("India SEZ authorisation (synthetic)")

    if not db.query(TaxReviewItem).filter(TaxReviewItem.organization_id == oid).first():
        reg = db.execute(__import__("sqlalchemy").text("select id from entity_tax_registrations where organization_id=:o limit 1"), {"o": oid}).first()
        if reg:
            db.add(TaxReviewItem(organization_id=oid, kind=ReviewItemKind.REGISTRATION_EXPIRING, subject_type="registration", subject_id=reg[0],
                                 due_date=date.today() + timedelta(days=20), detail="Synthetic: registration expires soon",
                                 status=ReviewItemStatus.OPEN, owner_role="billing_admin", created_at=datetime.now(timezone.utc)))
            done.append("open review item")
    db.commit()

    try:
        from app.modules.billing.services.accounting_export_service import AccountingExportService
        res = AccountingExportService(db).run(oid, maker.id, "file_json", date.today() - timedelta(days=90), date.today())
        done.append(f"accounting export run ({str(res)[:60]})")
    except Exception as exc:                                             # an export run is a nice-to-have in the world
        done.append(f"accounting export NOT seeded: {type(exc).__name__}: {str(exc)[:80]}")
    print("UX review extras:", "; ".join(done) or "already present")


if __name__ == "__main__":
    main()
