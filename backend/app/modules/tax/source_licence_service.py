"""
app/modules/tax/source_licence_service.py
-----------------------------------------
Source licence records and the revocation / expiry freeze (P2-1, P2-2; ARCH-001 T16).

Protective changes (suspend, revoke) are one audited person: a freeze must be fast. Unfreezing
(reinstate) needs a different person from the one who froze it. Nothing here touches a published
rate, a rule-pack row or a committed tax snapshot: the freeze works at use time through
source_dependency_status (a frozen source makes its dependent packs unusable, so new
determinations fail closed to NOT_DETERMINED). Snapshots already committed are never read
through the licence.
"""
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import PlatformAuditAction
from app.modules.tax.registry_service import MakerCheckerError, RegistryStateError
from app.modules.tax.source_licence_models import (
    TaxSourceLicence, TaxSourceLicenceEvent, _aware, effective_status,
)

logger = logging.getLogger("zoiko_billing.tax.source_licence")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def view_licence(lic: TaxSourceLicence, now: Optional[datetime] = None) -> dict:
    return {"id": lic.id, "handoff_ref": lic.handoff_ref, "licensor": lic.licensor, "terms_url": lic.terms_url,
            "attribution_text": lic.attribution_text, "expires_at": lic.expires_at, "status": lic.status,
            "effective_status": effective_status(lic, now), "status_reason": lic.status_reason,
            "status_changed_at": lic.status_changed_at, "created_at": lic.created_at}


def licence_for(db: Session, handoff_ref: str) -> Optional[TaxSourceLicence]:
    return db.query(TaxSourceLicence).filter(
        TaxSourceLicence.handoff_ref == (handoff_ref or "").strip().upper()).first()


def licence_problem(db: Session, handoff_ref: str, now: Optional[datetime] = None) -> Optional[str]:
    """Why a source may not be used, or None. No record = no restriction recorded (legacy sources);
    parsers need a record (see require_active_licence)."""
    lic = licence_for(db, handoff_ref)
    if lic is None:
        return None
    status = effective_status(lic, now)
    return None if status == "ACTIVE" else f"source licence {status}"


def require_active_licence(db: Session, handoff_ref: str, now: Optional[datetime] = None) -> Optional[str]:
    """Stricter: a record must exist and be ACTIVE (checked before a parser stages anything)."""
    lic = licence_for(db, handoff_ref)
    if lic is None:
        return "no source licence recorded"
    status = effective_status(lic, now)
    return None if status == "ACTIVE" else f"source licence {status}"


class SourceLicenceService:
    def __init__(self, db: Session, now=None):
        self.db = db
        self.now = now or _now
        self.audit = PlatformAuditService(db)

    def _log(self, actor_id, lic: TaxSourceLicence, **meta):
        self.audit.log_no_commit(actor_id=actor_id, actor_role="super_admin", action=PlatformAuditAction.UPDATE,
                                 entity_type="TaxSourceLicence", entity_id=lic.id,
                                 metadata={"handoff_ref": lic.handoff_ref, **meta})

    def _event(self, lic, action, from_status, actor_id, reason):
        self.db.add(TaxSourceLicenceEvent(licence_id=lic.id, action=action, from_status=from_status,
                                          to_status=lic.status, reason=reason, actor_id=actor_id,
                                          created_at=self.now()))
        self.db.flush()

    def get(self, licence_id: int) -> TaxSourceLicence:
        lic = self.db.get(TaxSourceLicence, licence_id)
        if lic is None:
            raise NotFoundException("Source licence", licence_id)
        return lic

    def register(self, *, actor_id: int, handoff_ref: str, licensor: str, terms_url: str, attribution_text: str,
                 expires_at: Optional[datetime] = None) -> TaxSourceLicence:
        from app.modules.tax.registry_models import TaxLegalSourceRevision

        ref = (handoff_ref or "").strip().upper()
        if not ref:
            raise BadRequestException("A source reference is required.")
        if not (licensor or "").strip() or not (attribution_text or "").strip():
            raise BadRequestException("Licensor and attribution text are required.")
        if not (terms_url or "").strip().lower().startswith("https://"):
            raise BadRequestException("The licence terms URL must be https://.")
        if self.db.query(TaxLegalSourceRevision.id).filter(TaxLegalSourceRevision.handoff_ref == ref).first() is None:
            raise BadRequestException(f"Source {ref} is not in the source register.")
        if licence_for(self.db, ref) is not None:
            raise RegistryStateError(f"Source {ref} already has a licence record; change its status instead.")
        now = self.now()
        lic = TaxSourceLicence(handoff_ref=ref, licensor=licensor.strip(), terms_url=terms_url.strip(),
                               attribution_text=attribution_text.strip(), expires_at=expires_at, status="ACTIVE",
                               created_by=actor_id, created_at=now, status_changed_by=actor_id, status_changed_at=now)
        self.db.add(lic)
        self.db.flush()
        self._event(lic, "REGISTERED", None, actor_id, None)
        self._log(actor_id, lic, licence="registered", licensor=lic.licensor)
        return lic

    def _freeze(self, actor_id: int, licence_id: int, to_status: str, reason: str) -> TaxSourceLicence:
        lic = self.get(licence_id)
        if not (reason or "").strip():
            raise BadRequestException("A reason is required.")
        if lic.status == to_status:
            raise RegistryStateError(f"The licence is already {to_status}.")
        if lic.status == "REVOKED":
            raise RegistryStateError("A revoked licence stays revoked until a second person reinstates it.")
        old, lic.status = lic.status, to_status
        lic.status_reason, lic.status_changed_by, lic.status_changed_at = reason.strip(), actor_id, self.now()
        lic.updated_at = self.now()
        self.db.flush()
        self._event(lic, to_status, old, actor_id, reason.strip())
        self._log(actor_id, lic, licence=to_status.lower(), reason=reason.strip())
        return lic

    def suspend(self, *, actor_id: int, licence_id: int, reason: str) -> TaxSourceLicence:
        return self._freeze(actor_id, licence_id, "SUSPENDED", reason)

    def revoke(self, *, actor_id: int, licence_id: int, reason: str) -> TaxSourceLicence:
        return self._freeze(actor_id, licence_id, "REVOKED", reason)

    def reinstate(self, *, actor_id: int, licence_id: int, reason: str,
                  expires_at: Optional[datetime] = None) -> TaxSourceLicence:
        lic = self.get(licence_id)
        if lic.status not in ("SUSPENDED", "REVOKED", "EXPIRED"):
            raise RegistryStateError(f"The licence is {lic.status}; only a suspended, revoked or expired one is reinstated.")
        if not (reason or "").strip():
            raise BadRequestException("A reason is required.")
        if lic.status in ("SUSPENDED", "REVOKED") and actor_id == lic.status_changed_by:
            raise MakerCheckerError("You froze this licence; a different person reinstates it.")
        new_expiry = expires_at if expires_at is not None else lic.expires_at
        if new_expiry is not None and _aware(new_expiry) <= self.now():
            raise BadRequestException("Give an expiry date in the future: the current one has passed.")
        old, lic.status = lic.status, "ACTIVE"
        lic.expires_at = new_expiry
        lic.status_reason, lic.status_changed_by, lic.status_changed_at = reason.strip(), actor_id, self.now()
        lic.updated_at = self.now()
        self.db.flush()
        self._event(lic, "REINSTATED", old, actor_id, reason.strip())
        self._log(actor_id, lic, licence="reinstated", reason=reason.strip())
        return lic

    def sweep_expired(self) -> int:
        """Record the expiry of every ACTIVE licence past its date (status EXPIRED, audited). The freeze
        does not depend on this: effective_status already reads EXPIRED."""
        n = 0
        for lic in self.db.query(TaxSourceLicence).filter(TaxSourceLicence.status == "ACTIVE",
                                                          TaxSourceLicence.expires_at.isnot(None)).all():
            if effective_status(lic, self.now()) == "EXPIRED":
                lic.status, lic.status_reason = "EXPIRED", "licence expiry date reached"
                lic.status_changed_by, lic.status_changed_at = None, self.now()
                self.db.flush()
                self._event(lic, "EXPIRED", "ACTIVE", None, lic.status_reason)
                self._log(None, lic, licence="expired")
                n += 1
        return n


def frozen_impact(db: Session, now: Optional[datetime] = None) -> dict:
    """Which published packs and markets are frozen because of a licence (platform metadata only)."""
    from app.modules.tax.engines import rule_pack_class
    from app.modules.tax.enums import PlatformVersionStatus
    from app.modules.tax.policy_models import TaxRulePackVersion, code_version_of

    frozen_refs = {lic.handoff_ref for lic in db.query(TaxSourceLicence) if effective_status(lic, now) != "ACTIVE"}
    packs, markets = [], set()
    if frozen_refs:
        for row in db.query(TaxRulePackVersion).filter(TaxRulePackVersion.status == PlatformVersionStatus.ACTIVE):
            cls = rule_pack_class(row.code, code_version_of(row))
            hit = sorted(frozen_refs & set(getattr(cls, "source_refs", ()) or ()))
            if hit:
                packs.append({"code": row.code, "version": row.version, "sources": hit})
                for m in row.markets or []:
                    markets.add((m.get("jurisdiction_code"), m.get("tax_type")))
    return {"frozen_sources": sorted(frozen_refs), "frozen_packs": packs,
            "frozen_markets": [{"jurisdiction_code": j, "tax_type": t} for j, t in sorted(markets, key=str)]}


def licence_summary(db: Session, now: Optional[datetime] = None) -> dict:
    now = now or _now()
    rows = db.query(TaxSourceLicence).order_by(TaxSourceLicence.handoff_ref).all()
    counts = {}
    for lic in rows:
        s = effective_status(lic, now)
        counts[s] = counts.get(s, 0) + 1
    return {"counts": counts, "items": [view_licence(r, now) for r in rows], "impact": frozen_impact(db, now)}
