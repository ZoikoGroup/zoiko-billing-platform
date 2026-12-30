"""Retiring a legal source nobody captured evidence for, and comparing a captured file's SHA-256 (29 Dec 2026, items 148
and 150).

A source row is immutable apart from its one evidence capture (registry_models), so neither writes to the row and neither
needs a new column: both are entries in the platform audit log, read back from there, the same way a withdrawn draft
says who withdrew it. Neither approves anything, and maker is still not checker.
"""
import re
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.people import person_label
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from app.modules.tax.enums import EvidenceStatus
from app.modules.tax.registry_models import TaxLegalSourceRevision, TaxSourceArtifact

ENTITY = "TaxLegalSourceRevision"
RETIRE_REASON_MIN = 10


def _lock(db: Session, revision_id: int) -> TaxLegalSourceRevision:
    """The row, locked: an evidence capture and a retirement of the same source can't both go through."""
    row = (db.query(TaxLegalSourceRevision).filter(TaxLegalSourceRevision.id == revision_id)
           .populate_existing().with_for_update().first())
    if row is None:
        raise NotFoundException("Legal source revision", revision_id)
    return row


def _entries(db: Session, ids: Iterable[int], flag: str) -> dict:
    """The newest audit entry carrying `flag`, per source."""
    ids = list(ids)
    if not ids:
        return {}
    rows = db.query(PlatformAuditLog).filter(
        PlatformAuditLog.entity_type == ENTITY, PlatformAuditLog.entity_id.in_(ids),
        PlatformAuditLog.action == PlatformAuditAction.UPDATE).order_by(PlatformAuditLog.id)
    return {e.entity_id: e for e in rows if (e.metadata_ or {}).get(flag)}


def is_retired(db: Session, revision_id: int) -> bool:
    return revision_id in _entries(db, [revision_id], "source_retired")


def retired_ids(db: Session, ids: Iterable[int]) -> set:
    return set(_entries(db, ids, "source_retired"))


def revision_in_use(db: Session, handoff_ref: str) -> tuple:
    """(the revision a reference stands for, whether the reference is registered at all): item 184.

    The newest captured one: a newer row without evidence, such as a duplicate that was retired, neither replaces it nor
    counts as evidence. A captured revision with its usage rights denied does count, since that is how a source is withdrawn.
    Without a captured one, the newest that isn't retired. (A captured revision can't be retired, see `retire`.)"""
    rows = db.query(TaxLegalSourceRevision).filter(TaxLegalSourceRevision.handoff_ref == handoff_ref).order_by(
        TaxLegalSourceRevision.id.desc()).all()
    captured = next((r for r in rows if r.evidence_status == EvidenceStatus.CAPTURED), None)
    if captured is not None or not rows:
        return captured, bool(rows)
    gone = retired_ids(db, [r.id for r in rows])
    return next((r for r in rows if r.id not in gone), None), True


def fallback_note(db: Session, handoff_ref: str, source=None) -> Optional[str]:
    """Item 230: "Using AU-10 rev 20; rev 21 has no captured evidence yet", or None. Display only: which revision counts is
    decided by `revision_in_use`, and this changes nothing about it."""
    source = source or revision_in_use(db, handoff_ref)[0]
    if source is None or source.evidence_status != EvidenceStatus.CAPTURED:
        return None
    newer = [r.id for r in db.query(TaxLegalSourceRevision.id).filter(
        TaxLegalSourceRevision.handoff_ref == handoff_ref, TaxLegalSourceRevision.id > source.id).order_by(TaxLegalSourceRevision.id)]
    gone = retired_ids(db, newer) if newer else set()
    left = [i for i in newer if i not in gone]
    return f"Using {handoff_ref} rev {source.id}; rev {left[-1]} has no captured evidence yet" if left else None


def _log(db: Session, actor_id: int, revision_id: int, *, new: dict, metadata: dict, reason: Optional[str] = None) -> None:
    PlatformAuditService(db).log_no_commit(
        actor_id=actor_id, actor_role="super_admin", action=PlatformAuditAction.UPDATE, entity_type=ENTITY,
        entity_id=revision_id, new_values=new, reason=reason, metadata=metadata)


def retire(db: Session, *, actor_id: int, revision_id: int, reason: Optional[str]) -> TaxLegalSourceRevision:
    """Only while no evidence was captured. The row stays; it leaves the pickers and is greyed out in the register."""
    from app.modules.tax.registry_service import RegistryStateError

    why = (reason or "").strip()
    if len(why) < RETIRE_REASON_MIN:
        raise BadRequestException(f"A reason of at least {RETIRE_REASON_MIN} characters is required to retire a source.")
    row = _lock(db, revision_id)
    if row.evidence_status == EvidenceStatus.CAPTURED:
        raise RegistryStateError("This source has captured evidence, so it can't be retired. To withdraw it, register a new "
                                 "revision and capture it with redistribution Denied.")
    if is_retired(db, row.id):
        raise RegistryStateError("This source is already retired.")
    _log(db, actor_id, row.id, new={"retired": True, "handoff_ref": row.handoff_ref}, reason=why,
         metadata={"source_retired": True})
    return row


def lock_for_evidence(db: Session, revision_id: int) -> None:
    """Called before an evidence capture: refuses a retired source."""
    from app.modules.tax.registry_service import RegistryStateError

    _lock(db, revision_id)
    if is_retired(db, revision_id):
        raise RegistryStateError("This source is retired, so evidence can't be captured for it. Register it again instead.")


def compare_sha256(db: Session, *, actor_id: int, revision_id: int, expected: str) -> dict:
    """Does the captured file have the SHA-256 the checker expects? Recorded either way; nothing else changes."""
    row = db.get(TaxLegalSourceRevision, revision_id)
    if row is None:
        raise NotFoundException("Legal source revision", revision_id)
    if row.evidence_status != EvidenceStatus.CAPTURED or not row.sha256:
        raise BadRequestException("This source has no captured evidence to compare yet.")
    value = re.sub(r"\s+", "", expected or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise BadRequestException("A SHA-256 is 64 characters long and uses only 0-9 and a-f. Copy the whole value and try again.")
    matches = value == row.sha256.lower()
    _log(db, actor_id, row.id, new={"expected_sha256": value, "captured_sha256": row.sha256, "matches": matches},
         metadata={"sha256_compared": True, "matches": matches})
    return {"matches": matches}


def source_extras(db: Session, revisions: Iterable[TaxLegalSourceRevision]) -> dict:
    """Per source id: the retirement (or None), the last SHA-256 comparison (or None) and the captured file's name."""
    from app.modules.auth.models import User

    revisions = list(revisions)
    ids = [r.id for r in revisions]
    retired, compared = _entries(db, ids, "source_retired"), _entries(db, ids, "sha256_compared")
    hashes = {r.sha256 for r in revisions if r.sha256}
    names = dict(db.query(TaxSourceArtifact.sha256, TaxSourceArtifact.original_filename)
                 .filter(TaxSourceArtifact.sha256.in_(hashes))) if hashes else {}
    actors = {e.actor_id for e in [*retired.values(), *compared.values()] if e.actor_id}
    people = {u.id: u for u in db.query(User).filter(User.id.in_(actors))} if actors else {}

    def who(e):
        return {"by": person_label(people.get(e.actor_id), "a removed account"),
                "at": e.created_at.isoformat() if e.created_at else None}

    return {r.id: {
        "retirement": {**who(retired[r.id]), "reason": retired[r.id].reason} if r.id in retired else None,
        "sha256_check": {**who(compared[r.id]), "matches": bool(compared[r.id].metadata_["matches"])} if r.id in compared else None,
        "artifact_filename": names.get(r.sha256),
    } for r in revisions}
