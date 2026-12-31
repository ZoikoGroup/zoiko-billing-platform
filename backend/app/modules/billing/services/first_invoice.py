"""The one email that congratulates an organization on its first issued invoice (ZB-ONB-011, item 376, 31 Dec 2026)."""
import logging

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.modules.billing.models import Invoice, InvoiceStatus

logger = logging.getLogger("zoiko_billing.first_invoice")
NOT_ISSUED = (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED)


def tell_once(db: Session, invoice_id: int, organization_id: int) -> bool:
    """Call it after the commit that issued the invoice. At most one email for an organization, whatever happens to its invoices
    later. An error never reaches the caller: the invoice is issued already."""
    try:
        return _tell(db, invoice_id, organization_id)
    except Exception:  # noqa: BLE001 - see above
        db.rollback()
        logger.warning("The first-invoice email of organization %s was not sent.", organization_id, exc_info=True)
        return False


def _tell(db: Session, invoice_id: int, organization_id: int) -> bool:
    from app.modules.auth.models import User, UserRole
    from app.modules.notifications.models import CommunicationSendStatus as S
    from app.modules.notifications.service import reserve_send
    from app.modules.organizations.models import Organization
    from app.services.email_service import send_first_invoice_milestone_email

    mine = db.query(Invoice).filter(Invoice.organization_id == organization_id)
    if mine.filter(Invoice.id == invoice_id, Invoice.status.notin_(NOT_ISSUED)).first() is None:
        return False
    # An invoice that was issued and voided later has its sent date, so it still was the first one.
    if mine.filter(Invoice.id != invoice_id, or_(Invoice.sent_at.isnot(None), Invoice.status.notin_(NOT_ISSUED))).first() is not None:
        return False
    admin = (db.query(User).filter(User.organization_id == organization_id, User.role == UserRole.ORG_ADMIN, User.is_active.is_(True))
             .order_by(User.id).first())
    org = db.get(Organization, organization_id)
    if admin is None or not admin.email or org is None:
        return False
    # The unique key makes it once, also when two invoices are issued in the same second.
    row, proceed = reserve_send(db, dedupe_key=f"first_invoice:{organization_id}", event_name="onboarding.first_invoice_issued",
                                entity_type="Organization", entity_id=organization_id, template_id="ZB-ONB-011",
                                organization_id=organization_id, recipient_email=admin.email.strip().lower())
    db.commit()
    if not proceed:
        return False
    sent = send_first_invoice_milestone_email(email=admin.email, recipient_first_name=admin.first_name or "there",
                                              organization_name=org.organization_name, organization_id=organization_id, db=db)
    row.status = S.SENT if sent else S.FAILED
    db.commit()
    return bool(sent)
