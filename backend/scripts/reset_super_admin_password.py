"""
scripts/reset_super_admin_password.py
-------------------------------------
Resets the password of an existing Zoiko STAFF account (role SUPER_ADMIN) and clears its failed-login counter and lockout.
A customer (tenant) account with the same email is never looked at or changed. The email is compared in lower case. The password
is never printed or logged; an audit event SUPER_ADMIN_PASSWORD_RESET_BY_SERVER_SCRIPT (email and time only) is written.

Usage (server, placeholders):
    set BILLING_SUPER_ADMIN_EMAIL=<owner staff email>
    set BILLING_SUPER_ADMIN_PASSWORD=<new strong password>
    python -m scripts.reset_super_admin_password
"""

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func

MIN_PASSWORD = 8
EVENT = "SUPER_ADMIN_PASSWORD_RESET_BY_SERVER_SCRIPT"


class ResetRefused(Exception):
    """A refusal with a plain message (nothing is changed)."""


def reset_staff_password(db, email: str, password: str):
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    email = (email or "").strip().lower()
    if not email or not password:
        raise ResetRefused("BILLING_SUPER_ADMIN_EMAIL and BILLING_SUPER_ADMIN_PASSWORD are required.")
    if len(password) < MIN_PASSWORD:
        raise ResetRefused(f"BILLING_SUPER_ADMIN_PASSWORD must be at least {MIN_PASSWORD} characters.")
    user = db.query(User).filter(func.lower(User.email) == email, User.role == UserRole.SUPER_ADMIN).first()
    if user is None:
        raise ResetRefused("no Zoiko staff account found with that email (customer accounts are not touched by this script).")
    user.hashed_password = hash_password(password)
    user.failed_login_attempts = 0
    user.login_locked_until = None
    PlatformAuditService(db).log_no_commit(
        actor_id=None, actor_role="server_script", action=PlatformAuditAction.UPDATE, entity_type="User", entity_id=user.id,
        new_values={"email": email, "failed_login_attempts": 0, "login_locked_until": None},
        metadata={"event": EVENT, "email": email, "at": datetime.now(timezone.utc).isoformat(), "actor_account_type": "server_script"})
    db.commit()
    return user


def main() -> None:
    from app.database import SessionLocal

    email = os.environ.get("BILLING_SUPER_ADMIN_EMAIL", "").strip()
    password = os.environ.get("BILLING_SUPER_ADMIN_PASSWORD", "").strip()
    db = SessionLocal()
    try:
        user = reset_staff_password(db, email, password)
        print(f"Password reset for Zoiko staff account {user.email}; failed-login counter and lockout cleared.")
    except ResetRefused as exc:
        db.rollback()
        sys.exit(f"ERROR: {exc}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
