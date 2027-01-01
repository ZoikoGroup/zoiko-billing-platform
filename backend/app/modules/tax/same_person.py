"""Item 391: whoever asked for or approved step 1 in the organization can't also decide step 2 for Zoiko.

One person may hold a staff login and an organization login. They count as one person when it is the same account, when the
emails lead to the same mailbox (upper and lower case, a +tag, and the dots of a Gmail address don't matter), or when a login
showed that one password opens both accounts (LoginChoiceToken). Applies to a company's move to automatic tax and to its sale
types, in every organization, test organizations included.

The refusal names no account. Zoiko's own audit log keeps every refused attempt; the organization's log does not."""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import ForbiddenException

SAME = "Someone who requested or approved step 1 can't confirm step 2"
GONE = "An account that requested or approved step 1 no longer exists, so it can't be compared with yours. The organization has to ask again."
NOT_YOU = {SAME: "someone who requested or approved step 1 can't decide step 2", GONE: "an account of step 1 no longer exists"}
ACTIVATION, MOVE = "activation", "regime_migration"
GMAIL = ("gmail.com", "googlemail.com")


def mailbox(email: Optional[str]) -> Optional[str]:
    """The mailbox an address leads to: one form for all its spellings."""
    local, at, domain = (email or "").strip().lower().rpartition("@")
    if not at or not local:
        return None
    local = local.split("+", 1)[0] or local
    if domain in GMAIL:
        local, domain = local.replace(".", ""), GMAIL[0]
    return f"{local}@{domain}"


def same(db: Session, a, b) -> bool:
    """Are these two accounts one person?"""
    from app.modules.auth.models import LoginChoiceToken as T

    if a is None or b is None:
        return False
    if a.id == b.id:
        return True
    if mailbox(a.email) is not None and mailbox(a.email) == mailbox(b.email):
        return True
    return db.query(T.id).filter(((T.staff_user_id == a.id) & (T.tenant_user_id == b.id))
                                 | ((T.staff_user_id == b.id) & (T.tenant_user_id == a.id))).first() is not None


def _step_one(kind: str, row) -> list:
    """The ids of who asked and who approved in the organization. None in the list: it must have been somebody, but isn't known."""
    if kind == MOVE:
        return [row.requested_by] + ([] if row.status == "REQUESTED" else [row.approver_id])
    return [row.proposed_by] + ([row.tenant_checked_by] if row.tenant_check_state == "approved" else [])


def problem(db: Session, kind: str, row, user) -> Optional[str]:
    """Why this person may not decide step 2, or None. Read-only."""
    from app.modules.auth.models import User

    if kind not in (ACTIVATION, MOVE):
        return None
    people = [db.get(User, uid) if uid else None for uid in _step_one(kind, row)]
    if any(same(db, user, p) for p in people):
        return SAME
    return GONE if None in people else None


def record_refusal(db: Session, kind: str, row, user, approve: bool, why: str) -> None:
    """Committed on its own, because the refusal that follows rolls back. Only in Zoiko's log."""
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=user.id, action=PlatformAuditAction.TENANT_TAX_DECISION,
        entity_type="tax_activation" if kind == ACTIVATION else "tax_regime_migration", entity_id=row.id,
        organization_id=row.organization_id,
        metadata={"approve": approve, "refused": "same_person" if why == SAME else "account_missing"},
        actor_role=user.platform_role.value if user.platform_role else None, reason=why)
    db.commit()


def refuse(db: Session, kind: str, row, user, approve: bool) -> None:
    """Stops the decision, and keeps the attempt."""
    why = problem(db, kind, row, user)
    if why is not None:
        record_refusal(db, kind, row, user, approve, why)
        raise ForbiddenException(why)


def steps(db: Session, done: list, *, names: bool) -> list:
    """Who did each step: [(step, user id, role text)] as rows. `names` only for Zoiko's reviewers; the organization gets roles."""
    from app.core.people import person_label
    from app.modules.auth.models import User

    out, before = [], []
    for step, uid, role in done:
        user = db.get(User, uid) if uid else None
        row = {"step": step, "by": role}
        if names:
            row["person"] = person_label(user, "account no longer exists") if uid else None
            row["same_person_as"] = next((s for s, u in before if same(db, user, u)), None)
        out.append(row)
        before.append((step, user))
    return out
