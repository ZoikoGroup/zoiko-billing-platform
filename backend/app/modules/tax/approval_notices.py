"""In-app notices for the Finance Approver flow (16 Dec 2026): the organization's Finance Approvers hear that something
needs approval; the person who asked hears the decision. Reuses the bell notifications; no email. Never raises."""
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.notifications import in_app

INBOX_LINK = "/billing/approvals"
#: What each request is called in the inbox, so its notice opens that request (item 127). "held" covers the three kept in one table.
_OPENS = {"CreditNote": "credit_note", "Refund": "refund", "WriteOff": "write_off", "ApprovalLimit": "approval_threshold",
          "TenantPeriodClose": "period_close", "FinanceApprovalRequest": "held", "EntityTaxRegistration": "registration",
          "EntityTaxNumberCheck": "number_check",
          "EntityTaxActivation": "activation", "ProductTaxClassification": "product_classification",
          "ProductTaxCodeBatch": "product_tax_codes",
          "TenantRegimeMigration": "regime_migration"}


def approval_requested(db: Session, organization_id: int, maker_id: Optional[int], what: str, *,
                       entity_type: str, entity_id: Optional[int], link: str = INBOX_LINK) -> int:
    """Tell every active Finance Approver of the organization (never the maker) that `what` needs approval."""
    from app.modules.tax.approval_fallback import has_finance_approver

    if link == INBOX_LINK and entity_id and entity_type in _OPENS:
        link = f"{INBOX_LINK}?open={_OPENS[entity_type]}:{entity_id}"
    # Without a Finance Approver the Org Admins decide (another admin than the maker; see approval_fallback).
    roles = ["finance_approver"] if has_finance_approver(db, organization_id) else ["org_admin"]
    return in_app.notify_recipients(
        db, organization_id, in_app.APPROVAL_REQUESTED, f"Needs your approval: {what}", roles=roles,
        exclude_user_ids=[maker_id] if maker_id else None, body="Open Approvals to review and decide.", link=link,
        entity_type=entity_type, entity_id=entity_id)


def person_name(db: Session, user_id: Optional[int]) -> Optional[str]:
    from app.modules.auth.models import User

    u = db.query(User.first_name, User.last_name, User.email).filter(User.id == user_id).first() if user_id else None
    return (f"{u[0] or ''} {u[1] or ''}".strip() or u[2]) if u else None


def approval_decided(db: Session, organization_id: int, maker_id: Optional[int], what: str, approved: bool, *,
                     reason: Optional[str], entity_type: str, entity_id: Optional[int], link: str = INBOX_LINK,
                     decided_by: Optional[int] = None, number: Optional[str] = None, next_step: Optional[str] = None) -> int:
    """Tell the person who asked that `what` was approved or rejected (with the reason for a rejection). With `decided_by` and
    the document `number` the notice names the person, and says what to do next (item 99)."""
    if not maker_id:
        return 0
    verdict = "approved" if approved else "rejected"
    title = f"{what} was {verdict}"
    who = person_name(db, decided_by) if number else None
    if who:
        title = f"{who} {verdict} {number}" + (f": next, {next_step}" if approved and next_step else "")
    body = f"Reason: {reason.strip()}" if (reason or "").strip() and not approved else None
    return in_app.notify_recipients(
        db, organization_id, in_app.APPROVAL_DECIDED, title, user_ids=[maker_id], body=body, link=link,
        entity_type=entity_type, entity_id=entity_id)


def sale_type_decided(db: Session, row, approved: bool, reason: Optional[str]) -> int:
    """Tell the person who asked for a sale type what Zoiko decided, with a link to that company's setup (item 222)."""
    from app.modules.tax.enums import TRANSACTION_CLASS_LABELS
    from app.modules.tax.models import SellerLegalEntity

    e = db.get(SellerLegalEntity, row.seller_entity_id)
    name = (e.display_name or e.legal_name) if e is not None else "your company"
    country = row.jurisdiction.code if row.jurisdiction else ""
    return approval_decided(
        db, row.organization_id, row.proposed_by, f"{name}: {TRANSACTION_CLASS_LABELS[row.transaction_class]}", approved, reason=reason,
        entity_type="EntityTaxActivation", entity_id=row.id,
        link=f"/billing/tax/governance/country-setup?country={country}&entity={row.seller_entity_id}")
