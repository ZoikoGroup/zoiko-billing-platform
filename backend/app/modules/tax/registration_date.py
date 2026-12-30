"""The registration's start date compared with its certificate by a person (item 340, 30 Dec 2026). An audit entry and nothing else: it
names the date and the certificate that were compared, so it stops counting by itself when either of them changes."""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.modules.tax.models import EntityTaxRegistration

ENTITY = "RegistrationDateCheck"


def confirmed_at(db: Session, row: EntityTaxRegistration):
    """When somebody confirmed the date as it is now against the certificate as it is now, or None."""
    from app.modules.billing.models import BillingAuditLog
    from app.modules.tax.registration_certificate import current

    file = current(db, row)
    if file is None:
        return None
    for entry in db.query(BillingAuditLog).filter(BillingAuditLog.organization_id == row.organization_id, BillingAuditLog.entity_type == ENTITY,
                                                  BillingAuditLog.entity_id == row.id).order_by(BillingAuditLog.id.desc()):
        said = entry.new_values or {}
        if said.get("valid_from") == row.valid_from.isoformat() and said.get("certificate_sha256") == file.sha256:
            return entry.timestamp
    return None


def same_as_check_day(row: EntityTaxRegistration) -> Optional[str]:
    """The day of the number check when the registration starts on that very day: most likely the wrong date (item 324)."""
    from app.modules.tax.number_check import newest

    on = (newest(row) or {}).get("checked_on")
    return on if on and on == row.valid_from.isoformat() else None


def confirm(db: Session, organization_id: int, actor_id: int, registration_id: int) -> EntityTaxRegistration:
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.tax.registration_certificate import _row, current

    row = _row(db, organization_id, registration_id)
    file = current(db, row)
    if file is None:
        raise BadRequestException("Upload the certificate first, then compare the date with it.")
    if confirmed_at(db, row) is None:
        BillingAuditService(db).log_no_commit(organization_id, actor_id, BillingAuditAction.UPDATE, ENTITY, row.id,
                                              new_values={"valid_from": row.valid_from.isoformat(), "certificate_sha256": file.sha256})
        db.commit()
    return row
