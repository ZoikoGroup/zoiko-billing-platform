"""
app/modules/tax/verification_runner.py
--------------------------------------
Runs an authority lookup (verification_services) for one buyer tax ID of the caller's organization,
records an attempt row (service, outcome, time: no number) and, when the authority gave a conclusion,
records it on the tax ID. UNAVAILABLE changes nothing on the tax ID (an earlier result stays as it was),
so an outage can never produce or erase a verification. Also the counts-only view for Super Admin.
"""
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.modules.tax import verification_services as vs
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.enums import VerificationStatus
from app.modules.tax.models import CustomerTaxId
from app.modules.tax.verification_models import VerificationAttempt  # noqa: F401  (model lives in verification_models: import-cycle safe)


def verify_tax_id(db: Session, organization_id: int, actor_id: int, tax_id_id: int) -> Dict:
    row = (db.query(CustomerTaxId).filter(CustomerTaxId.id == tax_id_id,
                                          CustomerTaxId.organization_id == organization_id).first())
    if row is None:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("Customer tax ID not found")
    service = vs.service_for(row.id_type, row.country_code)
    if service is None:
        raise BadRequestException("No authority lookup is available for this kind of tax ID.")
    result = vs.verify(service, row.value_raw, country=row.country_code)
    db.add(VerificationAttempt(organization_id=organization_id, service=service, outcome=result.status.name,
                               code=result.code, created_at=datetime.now(timezone.utc)))
    if result.status != VerificationStatus.UNAVAILABLE:
        BuyerEvidenceService(db).record_verification(
            organization_id, actor_id, tax_id_id, status=result.status, method=service.upper(), response=result.response())
    db.commit()
    return {"service": service, "status": result.status.name, "code": result.code, "recorded": result.status != VerificationStatus.UNAVAILABLE}


def service_status(db: Session, days: int = 30) -> Dict:
    """Super Admin view: per service the on/off state and outcome counts. No organization, number or name."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = (db.query(VerificationAttempt.service, VerificationAttempt.outcome, func.count(VerificationAttempt.id))
            .filter(VerificationAttempt.created_at >= since).group_by(VerificationAttempt.service, VerificationAttempt.outcome).all())
    counts: Dict[str, Dict[str, int]] = {s: {} for s in vs.SERVICES}
    for service, outcome, n in rows:
        counts.setdefault(service, {})[outcome] = n
    return {"window_days": days, "services": [
        {"service": s, "enabled": vs.is_enabled(s), "transport_configured": vs.is_configured(s),
         "attempts": sum(counts[s].values()), "by_outcome": counts[s]} for s in vs.SERVICES]}
