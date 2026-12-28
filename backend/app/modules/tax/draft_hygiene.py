"""Keeping draft tax versions tidy and unambiguous (28 Dec 2026, items 46 to 49).

* Withdrawing a draft nobody submitted. The record and its audit trail stay; only its status changes. Nothing that was
  submitted, approved or published can be withdrawn: those end by a decision.
* What publishing a tax-code set would add, change and remove.
* Why a launch gate's evidence reference is not a reference.
* What already supports a transaction class: the active rule pack and a published tax code.
"""
import re
from typing import Optional

from sqlalchemy.orm import Session, object_session

from app.core.capabilities import has_capability
from app.core.exceptions import ForbiddenException
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from app.modules.tax.enums import MARKET_GATE_LABELS, TRANSACTION_CLASS_LABELS, GateStatus, MarketGate, PlatformVersionStatus

# ── withdraw ───────────────────────────────────────────────────────────


def require_may_withdraw(actor, row) -> None:
    """The person who drafted it, or any Tax Reviewer."""
    if has_capability(actor, "tax_registry.write") or actor.id == row.created_by_user_id:
        return
    raise ForbiddenException("Only the person who drafted this, or a Tax Reviewer, can withdraw it.")


def withdraw(db: Session, audit, *, actor, row, reason: str, entity_type: str, editable, withdrawn, submitted: bool) -> None:
    """One path for all four kinds; the caller checks the reason's length and commits."""
    from app.modules.tax.registry_service import RegistryStateError

    require_may_withdraw(actor, row)
    if row.status not in editable or submitted:
        raise RegistryStateError(f"{entity_type} {row.id} is {row.status.name}; only a draft that was never submitted "
                                 "can be withdrawn.")
    before = row.status.name
    row.status = withdrawn
    db.flush()
    audit.log_no_commit(actor_id=actor.id, actor_role="super_admin", action=PlatformAuditAction.UPDATE,
                        entity_type=entity_type, entity_id=row.id, old_values={"status": before},
                        new_values={"status": withdrawn.name}, reason=reason, metadata={"withdrawn": True})


def withdrawal_of(row, entity_type: str) -> Optional[dict]:
    """Who withdrew it, when and why, from the audit log (staff-only screens): None unless it is withdrawn."""
    db = object_session(row)
    if db is None or row.status.name != "WITHDRAWN":
        return None
    from app.core.people import person_label
    from app.modules.auth.models import User

    entry = next((e for e in db.query(PlatformAuditLog).filter(
        PlatformAuditLog.entity_type == entity_type, PlatformAuditLog.entity_id == row.id,
        ).order_by(PlatformAuditLog.id.desc()) if (e.metadata_ or {}).get("withdrawn")), None)
    if entry is None:
        return None
    return {"by": person_label(db.get(User, entry.actor_id) if entry.actor_id else None, "a removed account"),
            "at": entry.created_at.isoformat() if entry.created_at else None, "reason": entry.reason}


# ── tax-code sets ──────────────────────────────────────────────────────

CODE_CONTENT = ("name", "description", "parent_code", "supply_category", "registry_product_scope")
OPEN_SET_STATUSES = (PlatformVersionStatus.PENDING_REVIEW, PlatformVersionStatus.VALIDATION_FAILED,
                     PlatformVersionStatus.VALIDATED, PlatformVersionStatus.IN_APPROVAL, PlatformVersionStatus.APPROVED)


def open_code_set(db: Session, code: str):
    from app.modules.tax.policy_models import TaxCodeSetVersion

    return db.query(TaxCodeSetVersion).filter(TaxCodeSetVersion.code == code, TaxCodeSetVersion.status.in_(OPEN_SET_STATUSES)
                                              ).order_by(TaxCodeSetVersion.id).first()


def code_set_changes(db: Session, row) -> dict:
    """{published_version, codes, added, changed, removed} against the published set of the same name."""
    from app.modules.tax.policy_service import active_code_set

    published = active_code_set(db, row.code)
    before = {c.code: c for c in published.codes} if published is not None else {}
    after = {c.code: c for c in row.codes}
    return {
        "published_version": published.version if published is not None else None,
        "codes": sorted(after), "added": sorted(set(after) - set(before)), "removed": sorted(set(before) - set(after)),
        "changed": sorted(k for k in set(after) & set(before)
                          if any((getattr(after[k], f) or None) != (getattr(before[k], f) or None) for f in CODE_CONTENT)),
    }


# ── gate evidence ──────────────────────────────────────────────────────

EVIDENCE_MIN = 6


def _words(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def evidence_problem(gate: MarketGate, entry: dict) -> Optional[str]:
    """Why this is not a reference, or None. The gate's own name says nothing, whole or in part ("Legal authority")."""
    ref = str((entry or {}).get("evidence_ref") or "").strip()
    passed = str((entry or {}).get("status") or "").upper() == GateStatus.PASSED.name
    if not ref:
        return f"Gate {gate.name} is PASSED without an evidence reference." if passed else None
    if len(ref) < EVIDENCE_MIN:
        return f"Gate {gate.name}: the evidence reference must be at least {EVIDENCE_MIN} characters."
    if _words(ref) <= _words(MARKET_GATE_LABELS[gate]) | _words(gate.name):
        return (f"Gate {gate.name}: the evidence reference repeats the gate's name. Say where the evidence is, "
                "for example a source, a rule pack or a test report.")
    return None


def evidence_problems(gates: Optional[dict]) -> list:
    return [p for g in MarketGate if (p := evidence_problem(g, (gates or {}).get(g.name) or {}))]


# ── what supports a transaction class ──────────────────────────────────

def class_support(db: Session, *, jurisdiction_id: int, tax_type_id: int, transaction_class) -> dict:
    """Read-only facts for the draft form: which active rule packs cover this class in this market (from the classes the
    published version declares), and whether a published tax code has the matching supply type."""
    from app.core.exceptions import NotFoundException
    from app.modules.tax.policy_models import TaxRulePackVersion
    from app.modules.tax.policy_service import active_code_set
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    where, tax_type = db.get(TaxJurisdiction, jurisdiction_id), db.get(TaxTypeDefinition, tax_type_id)
    if where is None or tax_type is None:
        raise NotFoundException("Market", f"{jurisdiction_id}/{tax_type_id}")
    market = (where.code, tax_type.code)
    packs = [p for p in db.query(TaxRulePackVersion).filter(TaxRulePackVersion.status == PlatformVersionStatus.ACTIVE)
             .order_by(TaxRulePackVersion.id)
             if transaction_class.name in ((p.coverage or {}).get("transaction_classes") or [])
             and any((m.get("jurisdiction_code"), m.get("tax_type")) == market for m in p.markets or [])]
    supply = transaction_class.name.split("_", 1)[1]                    # B2C_DIGITAL -> DIGITAL
    published = active_code_set(db)
    return {
        "transaction_class": transaction_class.name, "label": TRANSACTION_CLASS_LABELS[transaction_class],
        "rule_packs": [{"id": p.id, "code": p.code, "version": p.version, "status": p.status.name} for p in packs],
        "supply_category": supply,
        "has_published_code": bool(published and any(c.supply_category.name == supply for c in published.codes)),
    }
