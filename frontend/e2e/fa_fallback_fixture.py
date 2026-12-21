"""
16 Dec 2026 e2e fixture (LOCAL throw-away database only). Run from backend/ with the SAME BILLING_DATABASE_URL as the server:

    python ../frontend/e2e/fa_fallback_fixture.py

Adds three small SYNTHETIC organizations for the no-Finance-Approver journeys (an Org Admin cannot create another Org Admin
through the UI, and a tenant normally keeps its Finance Approver, so these are set up directly in the scratch database):

  fb2  "FA Fallback Two Admins"  : admin-a, admin-b (Org Admins), billing (Billing Admin), no Finance Approver
  fb1  "FA Fallback Sole Admin"  : solo (the only Org Admin), billing, no Finance Approver
  fb3  "FA Fallback Demotion"    : admin (Org Admin), billing, finance (the only Finance Approver)

Every user has the documented local demo password. Refuses a non-local database; idempotent.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from scripts.seed_local_demo import LOCAL_DEMO_PASSWORD, assert_local_database_url, effective_database_url  # noqa: E402

ORGS = {
    "fb2": ("FA Fallback Two Admins", (("admin-a", "ORG_ADMIN"), ("admin-b", "ORG_ADMIN"), ("billing", "BILLING_ADMIN"))),
    "fb1": ("FA Fallback Sole Admin", (("solo", "ORG_ADMIN"), ("billing", "BILLING_ADMIN"))),
    "fb3": ("FA Fallback Demotion", (("admin", "ORG_ADMIN"), ("billing", "BILLING_ADMIN"), ("finance", "FINANCE_APPROVER"))),
}


def main():
    url = assert_local_database_url(effective_database_url())
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.main  # noqa: F401  (all models)
    from app.core.code_generation import generate_organization_code
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole
    from app.modules.billing.models import BillingCustomer
    from app.modules.organizations.models import Organization

    db = sessionmaker(bind=create_engine(url), autoflush=False, expire_on_commit=False)()
    for tag, (name, users) in ORGS.items():
        org = db.query(Organization).filter(Organization.organization_name == name).first()
        if org is None:
            org = Organization(organization_name=name, organization_code=generate_organization_code(name, db), is_active=True,
                               country="United Kingdom", currency="GBP", timezone="Europe/London", legal_name=name)
            db.add(org)
            db.flush()
            try:
                from app.modules.commercial.service import CommercialAccountService

                CommercialAccountService(db).ensure_commercial_account(org.id)
            except Exception:
                pass
        for local, role in users:
            email = f"{local}@{tag}.example.com"
            existing = db.query(User).filter(User.email == email).first()
            if existing is not None:                      # a re-run restores the roles a journey changed (fb3 demotes its FA)
                existing.role, existing.is_active = UserRole[role], True
            else:
                db.add(User(email=email, hashed_password=hash_password(LOCAL_DEMO_PASSWORD), first_name=local.title(),
                            last_name=tag.upper(), role=UserRole[role], organization_id=org.id, is_active=True, is_verified=True))
        if db.query(BillingCustomer).filter(BillingCustomer.organization_id == org.id).first() is None:
            db.add(BillingCustomer(organization_id=org.id, customer_code=f"{tag.upper()}-1", company_name="Synthetic Customer Ltd",
                                   display_name="Synthetic Customer Ltd", currency="GBP", email=f"cust@{tag}.example.com",
                                   billing_country="GB", billing_address="1 Demo Street, London"))
        db.commit()
        print(f"fallback fixture: {tag} -> organization {org.id}")


if __name__ == "__main__":
    main()
