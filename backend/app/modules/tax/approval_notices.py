"""In-app notices for the Finance Approver flow (16 Dec 2026): the organization's Finance Approvers hear that something
needs approval; the person who asked hears the decision. Reuses the bell notifications; no email. Never raises."""
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.notifications import in_app

INBOX_LINK = "/billing/approvals"


def approval_requested(db: Session, organization_id: int, maker_id: Optional[int], what: str, *,
                       entity_type: str, entity_id: Optional[int], link: str = INBOX_LINK) -> int:
    """Tell every active Finance Approver of the organization (never the maker) that `what` needs approval."""
    from app.modules.tax.approval_fallback import has_finance_approver

    # Without a Finance Approver the Org Admins decide (another admin than the maker; see approval_fallback).
    roles = ["finance_approver"] if has_finance_approver(db, organization_id) else ["org_admin"]
    return in_app.notify_recipients(
        db, organization_id, in_app.APPROVAL_REQUESTED, f"Needs your approval: {what}", roles=roles,
        exclude_user_ids=[maker_id] if maker_id else None, body="Open Approvals to review and decide.", link=link,
        entity_type=entity_type, entity_id=entity_id)


def approval_decided(db: Session, organization_id: int, maker_id: Optional[int], what: str, approved: bool, *,
                     reason: Optional[str], entity_type: str, entity_id: Optional[int], link: str = INBOX_LINK) -> int:
    """Tell the person who asked that `what` was approved or rejected (with the reason for a rejection)."""
    if not maker_id:
        return 0
    verdict = "approved" if approved else "rejected"
    body = f"Reason: {reason.strip()}" if (reason or "").strip() and not approved else None
    return in_app.notify_recipients(
        db, organization_id, in_app.APPROVAL_DECIDED, f"{what} was {verdict}", user_ids=[maker_id], body=body, link=link,
        entity_type=entity_type, entity_id=entity_id)
