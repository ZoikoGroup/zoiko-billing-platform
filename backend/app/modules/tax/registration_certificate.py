"""The certificate of a registration can be replaced with a reason (item 325, 30 Dec 2026). Nothing is deleted or overwritten:
`evidence_file_id` keeps the first file for good (it is write-once in the database too), and each replacement is one audit entry of
the registration that names the old and the new file and says why. The newest entry's file is the current certificate."""
from __future__ import annotations

from typing import List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.tax.decision_reason import DECISION_REASON_MIN
from app.modules.tax.models import EntityTaxRegistration, TaxEvidenceFile

ENTITY = "EntityTaxRegistration"
KEY = "certificate_replaced"


def _row(db: Session, organization_id: int, registration_id: int, lock: bool = False) -> EntityTaxRegistration:
    q = db.query(EntityTaxRegistration).filter(EntityTaxRegistration.id == registration_id,
                                               EntityTaxRegistration.organization_id == organization_id)
    row = (q.with_for_update() if lock else q).first()
    if row is None:
        raise NotFoundException("Registration", registration_id)
    return row


def _files(db: Session, row: EntityTaxRegistration) -> List[tuple]:
    """[(file, audit entry or None)], oldest first. The first file has no replacement entry."""
    from app.modules.billing.models import BillingAuditLog

    if not row.evidence_file_id:
        return []
    entries = [e for e in db.query(BillingAuditLog).filter(
        BillingAuditLog.organization_id == row.organization_id, BillingAuditLog.entity_type == ENTITY,
        BillingAuditLog.entity_id == row.id).order_by(BillingAuditLog.id) if isinstance((e.new_values or {}).get(KEY), dict)]
    ids = [row.evidence_file_id] + [e.new_values[KEY].get("file_id") for e in entries]
    stored = {f.id: f for f in db.query(TaxEvidenceFile).filter(TaxEvidenceFile.organization_id == row.organization_id,
                                                                TaxEvidenceFile.id.in_(ids))}
    return [(stored[i], e) for i, e in zip(ids, [None] + entries) if i in stored]


def current(db: Session, row: EntityTaxRegistration) -> Optional[TaxEvidenceFile]:
    files = _files(db, row)
    return files[-1][0] if files else None


def history(db: Session, row: EntityTaxRegistration) -> List[dict]:
    """Every certificate this registration has had, oldest first; the last one is current."""
    files = _files(db, row)
    return [{"version": n, "filename": f.filename, "sha256": f.sha256, "current": n == len(files),
             "added_by": e.actor_id if e else f.uploaded_by, "added_at": e.timestamp if e else f.created_at,
             "reason": e.new_values[KEY].get("reason") if e else None} for n, (f, e) in enumerate(files, start=1)]


def version_file(db: Session, organization_id: int, registration_id: int, version: int) -> TaxEvidenceFile:
    files = _files(db, _row(db, organization_id, registration_id))
    if not 1 <= version <= len(files):
        raise NotFoundException("Certificate", version)
    return files[version - 1][0]


def replace(db: Session, organization_id: int, actor_id: int, registration_id: int, *, content: bytes, media_type: str,
            filename: Optional[str], reason: Optional[str], expected_sha256: Optional[str] = None) -> EntityTaxRegistration:
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.tax.buyer_evidence_service import store_evidence_file

    row = _row(db, organization_id, registration_id, lock=True)
    old = current(db, row)
    if old is None:
        raise BadRequestException("This registration has no certificate yet. Upload one first.")
    reason = (reason or "").strip()
    if len(reason) < DECISION_REASON_MIN:
        raise BadRequestException(f"Say why the certificate is replaced, in at least {DECISION_REASON_MIN} characters.")
    new = store_evidence_file(db, organization_id, actor_id, content=content, media_type=media_type, filename=filename,
                              expected_sha256=expected_sha256)
    if new.id == old.id:
        raise BadRequestException("This is the same file as the current certificate.")
    BillingAuditService(db).log_no_commit(
        organization_id, actor_id, BillingAuditAction.UPDATE, ENTITY, row.id,
        old_values={KEY: {"file_id": old.id, "filename": old.filename, "sha256": old.sha256}},
        new_values={KEY: {"file_id": new.id, "filename": new.filename, "sha256": new.sha256, "reason": reason[:500]}})
    db.commit()
    return row
