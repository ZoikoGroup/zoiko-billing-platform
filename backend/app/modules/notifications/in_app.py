"""In-app (bell) notifications for organization users.

notify_org() writes one InAppNotification row per active org_admin /
billing_admin of the organization. It never raises into the business flow
that called it: a notification failure is logged and swallowed, so it can
never block issuing an invoice or recording a payment.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.modules.notifications.models import InAppNotification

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
        return len(user_ids)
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


def list_for_user(db: Session, user, unread_only: bool = False, limit: int = 30) -> Dict[str, Any]:
    q = db.query(InAppNotification).filter(
        InAppNotification.user_id == user.id,
        InAppNotification.organization_id == user.organization_id,
    )
    unread = q.filter(InAppNotification.read_at.is_(None)).count()
    if unread_only:
        q = q.filter(InAppNotification.read_at.is_(None))
    items = q.order_by(InAppNotification.created_at.desc(), InAppNotification.id.desc()).limit(limit).all()
    return {"items": [_row(n) for n in items], "unread_count": unread}


def unread_count(db: Session, user) -> int:
    return db.query(InAppNotification).filter(
        InAppNotification.user_id == user.id,
        InAppNotification.organization_id == user.organization_id,
        InAppNotification.read_at.is_(None),
    ).count()


def mark_read(db: Session, user, notification_id: Optional[int] = None) -> int:
    """Mark one (or, with no id, all) of the user's notifications read."""
    q = db.query(InAppNotification).filter(
        InAppNotification.user_id == user.id,
        InAppNotification.organization_id == user.organization_id,
        InAppNotification.read_at.is_(None),
    )
    if notification_id is not None:
        q = q.filter(InAppNotification.id == notification_id)
    now = datetime.now(timezone.utc)
    count = 0
    for n in q.all():
        n.read_at = now
        count += 1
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
            "at": row.sent_at.isoformat() if row.sent_at else None,
            "template_id": row.template_id,
            "event_name": row.event_name,
            "reason": row.error_message or row.suppression_reason,
        }

    return {
        "smtp_configured": configured,
        "from_email": smtp.get("from_email") or None,
        "last_attempt": _last(),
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
