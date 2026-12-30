"""A tax number checked by hand (item 245, 30 Dec 2026): somebody looked the number up at HMRC or in ABN Lookup and records what
the page showed, with a screenshot or PDF. This app calls nobody. The record is a change to the registration, so where the
organization has a Finance Approver it waits for them like every other change, and the person who recorded it can't approve it."""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.modules.tax.enums import VerificationStatus
from app.modules.tax.models import EntityTaxRegistration, TaxEvidenceFile

#: country -> (the method kept on the registration, where a person looks the number up)
PLACES = {"GB": ("MANUAL_HMRC", "HMRC: check a UK VAT number"), "AU": ("MANUAL_ABN_LOOKUP", "ABN Lookup")}
METHODS = {method: place for method, place in PLACES.values()}
RESULTS = {"valid": VerificationStatus.VERIFIED, "not_valid": VerificationStatus.NOT_VALID, "review": VerificationStatus.REVIEW_REQUIRED}


def _row(db: Session, organization_id: int, registration_id: int) -> EntityTaxRegistration:
    row = db.query(EntityTaxRegistration).filter(EntityTaxRegistration.id == registration_id,
                                                 EntityTaxRegistration.organization_id == organization_id).first()
    if row is None:
        raise NotFoundException("Registration", registration_id)
    return row


def record(db: Session, organization_id: int, actor, registration_id: int, *, checked_on: date, result: str, name: Optional[str],
           address: Optional[str], content: bytes, media_type: str, filename: Optional[str]) -> EntityTaxRegistration:
    from app.modules.auth.models import User, UserRole
    from app.modules.tax.buyer_evidence_service import store_evidence_file
    from app.modules.tax.tenant_tax_service import TenantTaxService

    row = _row(db, organization_id, registration_id)
    country = (row.jurisdiction.country_code or row.jurisdiction.code or "").split("-")[0]
    if country not in PLACES:
        raise BadRequestException("A check by hand is recorded for UK VAT numbers and Australian ABNs only.")
    if result not in RESULTS:
        raise BadRequestException("Choose what the page showed.")
    if checked_on > datetime.now(timezone.utc).date():
        raise BadRequestException("The day of the check can't be in the future.")
    name, address = (name or "").strip()[:255], (address or "").strip()[:500]
    if result == "valid" and not name:
        raise BadRequestException("Type the name the page showed for this number.")
    if getattr(actor.role, "value", actor.role) == "finance_approver":
        others = db.query(User.id).filter(User.organization_id == organization_id, User.role == UserRole.FINANCE_APPROVER,
                                          User.is_active.is_(True), User.id != actor.id).first()
        if others is None:
            raise ForbiddenException("You are the only Finance Approver, so nobody could approve your record. Ask an Org Admin to "
                                     "record the check; you then approve it.")
    if row.check_state == "pending":
        raise BadRequestException("This registration is waiting for the Finance Approver. Record the check after they decide.")
    stored = store_evidence_file(db, organization_id, actor.id, content=content, media_type=media_type, filename=filename)
    method, place = PLACES[country]
    return TenantTaxService(db).update_registration(
        organization_id, actor.id, registration_id, verification_status=RESULTS[result], verification_method=method,
        verified_at=datetime.combine(checked_on, time(12), tzinfo=timezone.utc),
        verification_response={"source": "recorded by a person", "place": place, "checked_on": checked_on.isoformat(), "result": result, "name": name or None,
                               "address": address or None, "evidence_file_id": stored.id, "filename": stored.filename, "sha256": stored.sha256})


def evidence(db: Session, organization_id: int, registration_id: int) -> TaxEvidenceFile:
    """The screenshot or PDF of the newest check, waiting or approved."""
    row = _row(db, organization_id, registration_id)
    said = (row.pending_changes or {}).get("verification_response") if row.check_state == "pending" else None
    said = said or row.verification_response or {}
    stored = db.query(TaxEvidenceFile).filter(TaxEvidenceFile.id == said.get("evidence_file_id"), TaxEvidenceFile.organization_id == organization_id).first() \
        if isinstance(said, dict) and said.get("evidence_file_id") else None
    if stored is None:
        raise NotFoundException("Number check", registration_id)
    return stored
