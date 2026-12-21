"""In-app (bell) notifications for organization users.

notify_org() writes one InAppNotification row per active org_admin /
billing_admin of the organization. It never raises into the business flow
that called it: a notification failure is logged and swallowed, so it can
never block issuing an invoice or recording a payment.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.modules.notifications.models import InAppNotification
from app.modules.notifications.realtime import publish_on_commit

logger = logging.getLogger("zoiko_billing")

RECIPIENT_ROLES = ("org_admin", "billing_admin")

# kinds
INVOICE_ISSUED = "invoice_issued"
INVOICE_SENT = "invoice_sent"
INVOICE_PAID = "invoice_paid"
INVOICE_OVERDUE = "invoice_overdue"
PAYMENT_RECEIVED = "payment_received"
PAYMENT_FAILED = "payment_failed"
SUBSCRIPTION_RENEWED = "subscription_renewed"
SUBSCRIPTION_CANCELLED = "subscription_cancelled"
CUSTOMER_CREATED = "customer_created"
QUOTE_ACCEPTED = "quote_accepted"
EMAIL_FAILED = "email_failed"
# Finance Approver flow (16 Dec 2026): something waits for approval / the maker is told the decision.
APPROVAL_REQUESTED = "approval_requested"
APPROVAL_DECIDED = "approval_decided"
# A move to governed tax was rolled back by the Org Admin before the first governed document (16 Dec 2026).
REGIME_MIGRATION_ROLLED_BACK = "regime_migration_rolled_back"

# A failing mail server would otherwise post one bell row per attempted
# email; one per kind of email per window is enough to say "email is broken".
EMAIL_FAILED_DEDUPE_WINDOW = timedelta(minutes=30)

# Feed categories (the notifications page tabs). "other" is every kind not
# listed in another category, so a new kind is never invisible.
CATEGORIES = {
    "invoices": (INVOICE_ISSUED, INVOICE_SENT, INVOICE_PAID, INVOICE_OVERDUE),
    "payments": (PAYMENT_RECEIVED, PAYMENT_FAILED),
    "subscriptions": (SUBSCRIPTION_RENEWED, SUBSCRIPTION_CANCELLED),
}
_CATEGORISED = tuple(k for kinds in CATEGORIES.values() for k in kinds)


def category_of(kind: str) -> str:
    for name, kinds in CATEGORIES.items():
        if kind in kinds:
            return name
    return "other"


# Retention: read notifications are kept this long; any notification at most MAX.
RETENTION_READ_DAYS = 90
RETENTION_MAX_DAYS = 365

# Billing Configuration -> Notifications switch for each kind. Off: no bell
# notification, and the matching customer email (payment receipt,
# subscription renewed / cancelled) is not sent either -- see
# notification_enabled(). Kinds not listed (quote accepted, email failed)
# always notify.
KIND_FLAGS = {
    INVOICE_ISSUED: "notify_invoice_created",
    INVOICE_SENT: "notify_invoice_sent",
    INVOICE_PAID: "notify_invoice_paid",
    INVOICE_OVERDUE: "notify_invoice_overdue",
    PAYMENT_RECEIVED: "notify_payment_success",
    PAYMENT_FAILED: "notify_payment_failed",
    SUBSCRIPTION_RENEWED: "notify_subscription_renewed",
    SUBSCRIPTION_CANCELLED: "notify_subscription_cancelled",
    CUSTOMER_CREATED: "notify_customer_created",
}


def notification_enabled(db: Session, organization_id: int, kind_or_flag: str) -> bool:
    """Is this notification switched on in Billing Configuration ->
    Notifications? Accepts a kind (invoice_paid) or the flag itself
    (notify_invoice_paid). Unknown kinds are always on."""
    flag = KIND_FLAGS.get(kind_or_flag, kind_or_flag if kind_or_flag.startswith("notify_") else None)
    if not flag or not organization_id:
        return True
    try:
        from app.modules.billing.services.settings_service import BillingConfigurationService

        config = BillingConfigurationService(db).get_configuration(organization_id)
        return getattr(config, flag, True) is not False
    except Exception:  # noqa: BLE001 - a settings read never blocks a notification
        logger.exception("[in_app] could not read %s for org=%s", flag, organization_id)
        return True


def _recipients(db: Session, organization_id: int) -> List[int]:
    from app.modules.auth.models import User, UserRole

    roles = [UserRole(r) for r in RECIPIENT_ROLES]
    rows = (
        db.query(User.id)
        .filter(User.organization_id == organization_id, User.role.in_(roles), User.is_active == True)  # noqa: E712
        .all()
    )
    return [r[0] for r in rows]


def notify_org(
    db: Session,
    organization_id: int,
    kind: str,
    title: str,
    body: Optional[str] = None,
    link: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    independent: bool = False,
) -> int:
    """Create a bell notification for every org admin / billing admin.

    By default the rows join the caller's transaction (inside a savepoint),
    so they commit or roll back with the event they describe. With
    independent=True they are written in a separate session and committed
    immediately -- for failure notices whose caller is about to roll back.
    Returns the number of rows written (0 on any error, or when the kind is
    switched off in Billing Configuration -> Notifications).
    """
    if not notification_enabled(db, organization_id, kind):
        return 0
    if independent:
        from app.database import SessionLocal

        own = SessionLocal()
        try:
            count = notify_org(own, organization_id, kind, title, body, link, entity_type, entity_id)
            own.commit()
            return count
        except Exception:  # noqa: BLE001
            own.rollback()
            logger.exception("[in_app] independent notification failed org=%s kind=%s", organization_id, kind)
            return 0
        finally:
            own.close()

    try:
        with db.begin_nested():
            user_ids = _recipients(db, organization_id)
            for uid in user_ids:
                db.add(InAppNotification(
                    organization_id=organization_id, user_id=uid, kind=kind, title=title[:255],
                    body=body, link=link, entity_type=entity_type, entity_id=entity_id,
                ))
            db.flush()
        if user_ids:
            publish_on_commit(db, organization_id)
        return len(user_ids)
    except Exception:  # noqa: BLE001 - never block the business event
        logger.exception("[in_app] notification failed org=%s kind=%s", organization_id, kind)
        return 0


def notify_recipients(
    db: Session,
    organization_id: int,
    kind: str,
    title: str,
    *,
    roles: Optional[List[str]] = None,
    user_ids: Optional[List[int]] = None,
    exclude_user_ids: Optional[List[int]] = None,
    body: Optional[str] = None,
    link: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
) -> int:
    """Bell notification for chosen recipients of one organization: every active user holding one of `roles`, and/or the
    listed `user_ids` (only if they belong to the organization). Joins the caller's transaction inside a savepoint and
    never raises into the business flow. Returns the number of rows written."""
    try:
        from app.modules.auth.models import User, UserRole

        with db.begin_nested():
            ids = set()
            if roles:
                ids |= {r[0] for r in db.query(User.id).filter(
                    User.organization_id == organization_id, User.role.in_([UserRole(r) for r in roles]),
                    User.is_active == True).all()}  # noqa: E712
            if user_ids:
                ids |= {r[0] for r in db.query(User.id).filter(
                    User.organization_id == organization_id, User.id.in_(list(user_ids)), User.is_active == True).all()}  # noqa: E712
            ids -= set(exclude_user_ids or [])
            for uid in sorted(ids):
                db.add(InAppNotification(organization_id=organization_id, user_id=uid, kind=kind, title=title[:255],
                                         body=body, link=link, entity_type=entity_type, entity_id=entity_id))
            db.flush()
        if ids:
            publish_on_commit(db, organization_id)
        return len(ids)
    except Exception:  # noqa: BLE001 - never block the business event
        logger.exception("[in_app] notification failed org=%s kind=%s", organization_id, kind)
        return 0


def _row(n: InAppNotification) -> Dict[str, Any]:
    return {
        "id": n.id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "link": n.link,
        "entity_type": n.entity_type,
        "entity_id": n.entity_id,
        "read": n.read_at is not None,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


def _own(db: Session, user_id: int, organization_id: int):
    return db.query(InAppNotification).filter(
        InAppNotification.user_id == user_id,
        InAppNotification.organization_id == organization_id,
    )


def _unread_by_category(db: Session, user_id: int, organization_id: int) -> Dict[str, int]:
    """Unread counts per feed category, from one GROUP BY on the unread index."""
    rows = (
        _own(db, user_id, organization_id)
        .filter(InAppNotification.read_at.is_(None))
        .with_entities(InAppNotification.kind, func.count(InAppNotification.id))
        .group_by(InAppNotification.kind)
        .all()
    )
    out = {name: 0 for name in (*CATEGORIES, "other")}
    for kind, n in rows:
        out[category_of(kind)] += int(n)
    return out


def list_for_user(db: Session, user, unread_only: bool = False, limit: int = 30,
                  before_id: Optional[int] = None, category: Optional[str] = None) -> Dict[str, Any]:
    """Newest first. Page with before_id (the last id of the previous page);
    ids grow with time, so the cursor is stable while new rows arrive.
    category narrows to one feed tab (see CATEGORIES). The first page also
    carries unread counts per category for the tab badges."""
    q = _own(db, user.id, user.organization_id)
    by_category = None
    if before_id is None:
        by_category = _unread_by_category(db, user.id, user.organization_id)
        unread = sum(by_category.values())
    else:
        unread = q.filter(InAppNotification.read_at.is_(None)).count()
    if category in CATEGORIES:
        q = q.filter(InAppNotification.kind.in_(CATEGORIES[category]))
    elif category == "other":
        q = q.filter(InAppNotification.kind.notin_(_CATEGORISED))
    if unread_only:
        q = q.filter(InAppNotification.read_at.is_(None))
    if before_id is not None:
        q = q.filter(InAppNotification.id < before_id)
    rows = q.order_by(InAppNotification.id.desc()).limit(limit + 1).all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {
        "items": [_row(n) for n in rows],
        "unread_count": unread,
        "has_more": has_more,
        "next_before_id": rows[-1].id if has_more and rows else None,
        "unread_by_category": by_category,
    }


def stream_state(db: Session, user_id: int, organization_id: int, after_id: Optional[int] = None,
                 limit: int = 20) -> Dict[str, Any]:
    """What a bell stream needs: the unread count, the newest id, and the
    rows newer than after_id (the most recent rows when after_id is None)."""
    q = _own(db, user_id, organization_id)
    # One aggregate round trip answers "anything new / count changed?"; the
    # rows themselves are read only when there are newer ones.
    unread, newest = q.with_entities(
        func.coalesce(func.sum(case((InAppNotification.read_at.is_(None), 1), else_=0)), 0),
        func.max(InAppNotification.id),
    ).one()
    newest = int(newest or 0)
    rows = []
    if newest and (after_id is None or newest > after_id):
        newer = q if after_id is None else q.filter(InAppNotification.id > after_id)
        rows = newer.order_by(InAppNotification.id.desc()).limit(limit).all()
    latest = max(newest, after_id or 0)
    return {"unread_count": int(unread), "latest_id": latest, "items": [_row(n) for n in rows]}


def purge_expired(db: Session, now: Optional[datetime] = None) -> int:
    """Delete read notifications older than RETENTION_READ_DAYS and any older
    than RETENTION_MAX_DAYS, keeping the table (and every bell query) small."""
    now = now or datetime.now(timezone.utc)
    read_cutoff = now - timedelta(days=RETENTION_READ_DAYS)
    max_cutoff = now - timedelta(days=RETENTION_MAX_DAYS)
    deleted = db.query(InAppNotification).filter(
        (InAppNotification.created_at < max_cutoff)
        | (InAppNotification.read_at.isnot(None) & (InAppNotification.created_at < read_cutoff))
    ).delete(synchronize_session=False)
    db.commit()
    return int(deleted or 0)


def unread_count(db: Session, user) -> int:
    return db.query(InAppNotification).filter(
        InAppNotification.user_id == user.id,
        InAppNotification.organization_id == user.organization_id,
        InAppNotification.read_at.is_(None),
    ).count()


def mark_read(db: Session, user, notification_id: Optional[int] = None) -> int:
    """Mark one (or, with no id, all) of the user's notifications read."""
    q = _own(db, user.id, user.organization_id).filter(InAppNotification.read_at.is_(None))
    if notification_id is not None:
        q = q.filter(InAppNotification.id == notification_id)
    count = q.update({InAppNotification.read_at: datetime.now(timezone.utc)}, synchronize_session=False)
    if count:
        # The user's other tabs and devices update their badge too.
        publish_on_commit(db, user.organization_id)
    db.commit()
    return count


def email_delivery_status(db: Session, organization_id: int) -> Dict[str, Any]:
    """Whether outbound email can work for this org, and how the last send went.

    smtp_configured reflects the effective SMTP host (env or the
    PlatformSetting "email" override). With no host every send fails, which
    is otherwise invisible to the org."""
    from app.services.email_foundation.models import CommunicationAuditLog
    from app.services.email_service import _get_smtp_settings

    smtp = _get_smtp_settings(db=db)
    configured = bool((smtp.get("host") or "").strip())

    def _last(*statuses):
        q = db.query(CommunicationAuditLog).filter(CommunicationAuditLog.organization_id == organization_id)
        if statuses:
            q = q.filter(CommunicationAuditLog.status.in_(statuses))
        row = q.order_by(CommunicationAuditLog.sent_at.desc(), CommunicationAuditLog.id.desc()).first()
        if row is None:
            return None
        return {
            "status": row.status,
            # Stored as naive UTC. Without the offset a browser reads it as its
            # own local time (BUG-26: 12:23 PM in India was shown as 6:53 AM).
            "at": f"{row.sent_at.isoformat()}Z" if row.sent_at else None,
            "template_id": row.template_id,
            "event_name": row.event_name,
            "reason": row.error_message or row.suppression_reason,
        }

    return {
        "smtp_configured": configured,
        "from_email": smtp.get("from_email") or None,
        # Not DUPLICATE/QUEUED/SUPERSEDED rows: nothing was sent for those.
        "last_attempt": _last("SENT", "FAILED", "SUPPRESSED"),
        "last_success": _last("SENT"),
        "last_failure": _last("FAILED", "SUPPRESSED"),
    }


def notify_and_commit(db: Session, organization_id: int, kind: str, title: str, body: Optional[str] = None,
                      link: Optional[str] = None, entity_type: Optional[str] = None,
                      entity_id: Optional[int] = None) -> None:
    """notify_org() for a business event that has already been committed:
    writes the rows and commits them. Never raises."""
    try:
        if notify_org(db, organization_id, kind, title, body, link, entity_type, entity_id):
            db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("[in_app] notify_and_commit failed org=%s kind=%s", organization_id, kind)


def notify_payment_received(db: Session, payment) -> None:
    customer = getattr(payment, "customer", None)
    name = (customer.display_name or customer.company_name) if customer else f"customer #{payment.customer_id}"
    amount = f"{float(payment.amount or 0):,.2f}"
    notify_and_commit(
        db, payment.organization_id, PAYMENT_RECEIVED,
        f"Payment {payment.payment_number} received",
        f"{payment.currency} {amount} from {name}.",
        link=f"/billing/payments/{payment.id}", entity_type="payment", entity_id=payment.id,
    )


def notify_email_failed(db: Session, organization_id: Optional[int], template_id: str,
                        event_name: Optional[str], recipient: Optional[str],
                        error: Optional[str] = None) -> int:
    """Bell notice that an email could not be sent.

    Called right after the failed attempt's audit row was committed, so it
    writes and commits on the same session. Deduplicated per kind of email
    for EMAIL_FAILED_DEDUPE_WINDOW: a broken mail server produces one
    notice, not one per email. Never raises."""
    if not organization_id:
        return 0
    label = (event_name or template_id or "email").replace("_", " ").replace(".", " ").strip()
    title = f"Email delivery failed: {label}"[:255]
    try:
        since = datetime.now(timezone.utc) - EMAIL_FAILED_DEDUPE_WINDOW
        recent = db.query(InAppNotification.id).filter(
            InAppNotification.organization_id == organization_id,
            InAppNotification.kind == EMAIL_FAILED,
            InAppNotification.title == title,
            InAppNotification.created_at >= since,
        ).first()
        if recent is not None:
            return 0
        text = (error or "").strip()
        reason = text.splitlines()[0][:200] if text else ""
        body = f"Could not send the {label} email" + (f" to {recipient}" if recipient else "") + "."
        if reason:
            body += f" Reason: {reason}"
        count = notify_org(db, organization_id, EMAIL_FAILED, title, body,
                           link="/billing/settings", entity_type="email")
        if count:
            db.commit()
        return count
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("[in_app] email-failed notification failed org=%s", organization_id)
        return 0
