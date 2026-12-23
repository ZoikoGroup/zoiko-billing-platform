"""
scripts/seed_super_admin.py
---------------------------
Creates a Zoiko STAFF account (role SUPER_ADMIN, Platform Administrator). Super Admin accounts can NEVER be created through
/auth/register. Zoiko staff have a separate identity from customer accounts (PR #203): only an existing STAFF account with the
same email blocks this script; a customer (tenant) account with the same email is left exactly as it is.

Needs SETUP_KEY in the environment. The email must be on a domain listed in PLATFORM_STAFF_EMAIL_DOMAINS. It is stored in lower case.
The password is never printed or logged. An audit event SUPER_ADMIN_CREATED_BY_SERVER_SCRIPT (email and time only) is written.

Usage (server, placeholders):
    set SETUP_KEY=<setup key>
    set BILLING_SUPER_ADMIN_EMAIL=<owner staff email>
    set BILLING_SUPER_ADMIN_PASSWORD=<strong password>
    python -m scripts.seed_super_admin
"""

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func

MIN_PASSWORD = 8
EVENT = "SUPER_ADMIN_CREATED_BY_SERVER_SCRIPT"


class SeedRefused(Exception):
    """A refusal with a plain message (the script exits with it; nothing is changed)."""


def create_staff_account(db, email: str, password: str, first_name: str = "Platform", last_name: str = "Admin"):
    from app.core.security import hash_password
    from app.modules.auth.models import PlatformRole, User, UserRole
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction
    from app.modules.super_admin.staff_invite_service import allowed_domains

    email = (email or "").strip().lower()
    if not email or not password:
        raise SeedRefused("BILLING_SUPER_ADMIN_EMAIL and BILLING_SUPER_ADMIN_PASSWORD are required.")
    if len(password) < MIN_PASSWORD:
        raise SeedRefused(f"BILLING_SUPER_ADMIN_PASSWORD must be at least {MIN_PASSWORD} characters.")
    domain = email.rpartition("@")[2]
    domains = allowed_domains()
    if "@" not in email or domain not in domains:
        raise SeedRefused("The email's domain is not in PLATFORM_STAFF_EMAIL_DOMAINS"
                          + ("" if domains else " (the setting is empty)") + ". Nothing was created.")
    # Only a STAFF account counts. A tenant account with the same email is neither blocked by nor touched by this script.
    if db.query(User.id).filter(func.lower(User.email) == email, User.role == UserRole.SUPER_ADMIN).first():
        raise SeedRefused("A Zoiko staff account with this email already exists: use the reset script "
                          "(python -m scripts.reset_super_admin_password).")
    user = User(email=email, hashed_password=hash_password(password), role=UserRole.SUPER_ADMIN,
                platform_role=PlatformRole.PLATFORM_ADMINISTRATOR, organization_id=None, first_name=first_name, last_name=last_name,
                phone="", is_active=True, is_verified=True)
    db.add(user)
    db.flush()
    PlatformAuditService(db).log_no_commit(
        actor_id=None, actor_role="server_script", action=PlatformAuditAction.CREATE, entity_type="User", entity_id=user.id,
        new_values={"email": email, "role": "super_admin", "platform_role": "platform_administrator"},
        metadata={"event": EVENT, "email": email, "at": datetime.now(timezone.utc).isoformat(), "actor_account_type": "server_script"})
    db.commit()
    return user


def main() -> None:
    if not os.environ.get("SETUP_KEY", "").strip():
        sys.exit("ERROR: SETUP_KEY environment variable is required to seed a Super Admin.")
    from app.database import SessionLocal, initialize_database

    email = os.environ.get("BILLING_SUPER_ADMIN_EMAIL", "").strip()
    password = os.environ.get("BILLING_SUPER_ADMIN_PASSWORD", "").strip()
    initialize_database()
    db = SessionLocal()
    try:
        user = create_staff_account(db, email, password, os.environ.get("BILLING_SUPER_ADMIN_FIRST_NAME", "Platform").strip(),
                                    os.environ.get("BILLING_SUPER_ADMIN_LAST_NAME", "Admin").strip())
        print(f"Zoiko staff account created: {user.email} (role=super_admin, Platform Administrator, no organization).")
    except SeedRefused as exc:
        db.rollback()
        sys.exit(f"ERROR: {exc}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
