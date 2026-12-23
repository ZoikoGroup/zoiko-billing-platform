"""
Post-release (PR #202) e2e fixture. LOCAL throw-away database only. Run from backend/ with the SAME BILLING_DATABASE_URL
as the server, after seed_local_demo.py and fa_fallback_fixture.py:

    python ../frontend/e2e/post_release_fixture.py

Adds SYNTHETIC data only (documented local demo password):
  platform-admin-b / platform-admin-c   Platform Administrators (with the seeded platform-admin they are admins A, B, C)
  legacy-admin                          an existing Super Admin (Auditor) with NO MFA (is_verified False), no invite row
  pr202-in  "PR202 India Org"  : admin@pr202-in.example.com   (country India  -> dd/mm/yyyy)
  pr202-us  "PR202 US Org"     : admin@pr202-us.example.com   (country United States -> mm/dd/yyyy), one incomplete entity "NA"
Refuses a non-local database; idempotent.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from scripts.seed_local_demo import LOCAL_DEMO_PASSWORD, assert_local_database_url, effective_database_url  # noqa: E402

ORGS = {"pr202-in": ("PR202 India Org", "India", "INR", "Asia/Kolkata"),
        "pr202-us": ("PR202 US Org", "United States", "USD", "America/New_York")}


def main():
    url = assert_local_database_url(effective_database_url())
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.main  # noqa: F401
    from app.core.code_generation import generate_organization_code
    from app.core.security import hash_password
    from app.modules.auth.models import PlatformRole, User, UserRole
    from app.modules.organizations.models import Organization

    db = sessionmaker(bind=create_engine(url), autoflush=False, expire_on_commit=False)()
    for local, first, role, verified in (("platform-admin-b", "Bea", PlatformRole.PLATFORM_ADMINISTRATOR, True),
                                         ("platform-admin-c", "Cy", PlatformRole.PLATFORM_ADMINISTRATOR, True),
                                         ("legacy-admin", "Lee", PlatformRole.AUDITOR, False)):
        email = f"{local}@zoikolocal.com"
        if db.query(User).filter(User.email == email).first() is None:
            db.add(User(email=email, hashed_password=hash_password(LOCAL_DEMO_PASSWORD), first_name=first, last_name="Local",
                        role=UserRole.SUPER_ADMIN, platform_role=role, organization_id=None, is_active=True, is_verified=verified))
    for tag, (name, country, currency, tz) in ORGS.items():
        org = db.query(Organization).filter(Organization.organization_name == name).first()
        if org is None:
            org = Organization(organization_name=name, organization_code=generate_organization_code(name, db), is_active=True,
                               country=country, currency=currency, timezone=tz, legal_name=name)
            db.add(org)
            db.flush()
            try:
                from app.modules.commercial.service import CommercialAccountService

                CommercialAccountService(db).ensure_commercial_account(org.id)
            except Exception:
                pass
        email = f"admin@{tag}.example.com"
        if db.query(User).filter(User.email == email).first() is None:
            db.add(User(email=email, hashed_password=hash_password(LOCAL_DEMO_PASSWORD), first_name="Admin", last_name=tag.upper(),
                        role=UserRole.ORG_ADMIN, organization_id=org.id, is_active=True, is_verified=True))
        db.commit()
        if tag == "pr202-us":                      # an entity typed past the form with a placeholder name and no real country
            from app.modules.tax.models import SellerLegalEntity

            if db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == org.id, SellerLegalEntity.entity_code == "NA1").first() is None:
                db.add(SellerLegalEntity(organization_id=org.id, entity_code="NA1", legal_name="NA", display_name="NA", country_code="NA",
                                         timezone="UTC", is_default=True, is_active=True, created_by=1))
                db.commit()
        print(f"post-release fixture: {tag} -> organization {org.id}")
    # One email, two accounts (22 Dec 2026): a customer Org Admin and a Zoiko staff Auditor with DIFFERENT passwords.
    dual = "dual@zoikolocal.com"
    org = db.query(Organization).filter(Organization.organization_name == ORGS["pr202-in"][0]).first()
    if db.query(User).filter(User.email == dual).count() == 0:
        db.add(User(email=dual, hashed_password=hash_password(LOCAL_DEMO_PASSWORD), first_name="Dual", last_name="Tenant",
                    role=UserRole.ORG_ADMIN, organization_id=org.id, is_active=True, is_verified=True))
        db.add(User(email=dual, hashed_password=hash_password("Staff#Dual2026x"), first_name="Dual", last_name="Staff",
                    role=UserRole.SUPER_ADMIN, platform_role=PlatformRole.AUDITOR, organization_id=None, is_active=True, is_verified=True))
    # One email, two accounts with the SAME password (23 Dec 2026): sign-in asks "Continue as Zoiko staff / Continue as Customer".
    same = "same@zoikolocal.com"
    if db.query(User).filter(User.email == same).count() == 0:
        db.add(User(email=same, hashed_password=hash_password(LOCAL_DEMO_PASSWORD), first_name="Same", last_name="Tenant",
                    role=UserRole.ORG_ADMIN, organization_id=org.id, is_active=True, is_verified=True))
        db.add(User(email=same, hashed_password=hash_password(LOCAL_DEMO_PASSWORD), first_name="Same", last_name="Staff",
                    role=UserRole.SUPER_ADMIN, platform_role=PlatformRole.AUDITOR, organization_id=None, is_active=True, is_verified=True))
    db.commit()


if __name__ == "__main__":
    main()
