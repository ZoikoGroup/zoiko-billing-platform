"""One Zoiko decision per country setup (items 223 and 231, 29 Dec 2026).

A company asks for four sale types and for the move to automatic tax. They are five records and stay five records, each
with its own checks, reason, approver and audit entries. This only shows them together and decides the ticked ones with one
reason and one MFA step-up. The bundle itself is worked out on every read; nothing about it is stored.

Nothing is loosened: every part goes through the service that owns it (tenant_approvals.decide, tenant_migration.confirm), so
separation is checked part by part, the organization's Finance Approver step comes first where there is one, and the move is
confirmed only when its readiness holds at that moment. Sale types are decided before the move, because the move needs them."""
from __future__ import annotations

from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.modules.tax import same_person, tenant_approvals as ta
from app.modules.tax import tenant_migration as tm
from app.modules.tax.decision_reason import require_decision_reason
from app.modules.tax.enums import TRANSACTION_CLASS_LABELS, TaxOperatingMode, TenantApprovalStatus
from app.modules.tax.models import EntityTaxActivation as Act, SellerLegalEntity

ACTIVATION, MOVE = "activation", "regime_migration"
WAITS_FA = "Waiting for the organization's Finance Approver first."


def _held(db: Session, row: Act) -> bool:
    from app.core.role_alignment import tenant_has_finance_approver

    return row.tenant_check_state in ("pending", "rejected") and tenant_has_finance_approver(db, row.organization_id)


def _block(db: Session, kind: str, row, user) -> Optional[str]:
    """Why this person may not decide this part now, or None: the owning service's own rules, asked before trying."""
    if kind == ACTIVATION:
        if row.status != TenantApprovalStatus.PROPOSED:
            return "Already decided, or withdrawn."
        return WAITS_FA if _held(db, row) else ta.decision_block(db, ACTIVATION, row, user)
    if row.status == "REQUESTED":
        return WAITS_FA
    if row.status != "APPROVED":
        return "Already decided, or withdrawn."
    return ta.move_conflict(db, row, user)                              # item 236


def _day(d) -> str:
    return f"{d.day} {d:%b %Y}"


def _label(kind: str, row) -> str:
    if kind == MOVE:
        return f"Move to automatic tax from {_day(row.effective_date)}"
    return TRANSACTION_CLASS_LABELS[row.transaction_class]


def _groups(db: Session) -> dict:
    """{company id: [(kind, row), …]}: sale types on Zoiko's own rules that wait for a decision, and an open move."""
    out: dict = {}
    for a in db.query(Act).filter(Act.status == TenantApprovalStatus.PROPOSED,
                                  Act.mode == TaxOperatingMode.NATIVE_RULEPACK_APPROVED).order_by(Act.id):
        out.setdefault(a.seller_entity_id, []).append((ACTIVATION, a))
    M = tm.TenantRegimeMigration
    for m in db.query(M).filter(M.status.in_(("REQUESTED", "APPROVED"))).order_by(M.id):
        if tm.enabled(m.organization_id):
            out.setdefault(m.seller_entity_id, []).append((MOVE, m))
    return out


def _checklist(db: Session, entity, move) -> list:
    """The readiness checklist as it is now: labels and states only, no names or numbers of the organization's records."""
    ready = tm.readiness(db, entity.organization_id, entity.id, move.effective_date if move is not None else None)
    waiting = bool(ready["sale_types_waiting"])
    return [{"key": i["key"], "label": i["label"],
             "status": "waiting" if i["key"] == "activation_approved" and waiting else i["status"],
             "count": i["count"] if i["status"] != "ok" else 0} for i in ready["items"]]


def _view(db: Session, entity, parts: list, user, approvers: list) -> dict:
    org = ta._org_name(db, entity.organization_id)
    move = next((r for k, r in parts if k == MOVE), None)
    acts = [r for k, r in parts if k == ACTIVATION]
    tax = acts[0].tax_type.code if acts and acts[0].tax_type else {"AU": "GST"}.get(entity.country_code, "VAT")
    said = [f"{len(acts)} sale type{'' if len(acts) == 1 else 's'}"] if acts else []
    if move is not None:
        said.append(f"move to automatic {tax} from {_day(move.effective_date)}")
    rows = []
    for kind, row in parts:
        why = _block(db, kind, row, user)
        able = [u for u in approvers if _block(db, kind, row, u) is None]
        rows.append({
            "key": f"{kind}:{row.id}", "kind": kind, "id": row.id, "label": _label(kind, row),
            "effective_from": (row.effective_from if kind == ACTIVATION else row.effective_date).isoformat(),
            "can_decide": why is None, "reason_if_not": why, "waits_for_organization": why == WAITS_FA,
            "who_can_decide": [u.email for u in able],
            "problems": ta.TenantTaxService(db).approval_problems(row) if kind == ACTIVATION else []})
    asked = [r.created_at if k == ACTIVATION else r.requested_at for k, r in parts]
    first = min((d for d in asked if d is not None), key=lambda d: d.replace(tzinfo=None), default=None)
    asker = parts[0][1].proposed_by if parts[0][0] == ACTIVATION else parts[0][1].requested_by
    reg = next((a.registration for a in acts if a.registration_id), None)
    return {
        "id": entity.id, "organization_name": org, "seller_entity": ta._entity_view(entity), "country_code": entity.country_code,
        "title": f"{entity.display_name or entity.legal_name}: {' + '.join(said)}", "parts": rows,
        "proposed_by_label": ta.proposer_label(db, asker, org), "proposed_at": first.isoformat() if first else None,
        "registration": ta._registration_view(reg), "checklist": _checklist(db, entity, move),
        "dry_run": (move.readiness or {}).get("dry_run") if move is not None else None,
        "move_reason": move.reason if move is not None else None,
        "move_chain": tm.chain(db, move, names=True) if move is not None else [],
        "can_decide": any(r["can_decide"] for r in rows),
        "note": "Approving the move before its sale types are approved is refused, so untick the move if you untick every sale type."
        if move is not None and acts else None}


def bundles(db: Session, user) -> list:
    """Companies with at least two parts waiting (a single request keeps its own card). Oldest first."""
    approvers = ta.active_approvers(db)
    out = []
    for entity_id, parts in _groups(db).items():
        entity = db.get(SellerLegalEntity, entity_id)
        if entity is not None and len(parts) > 1:
            out.append(_view(db, entity, parts, user, approvers))
    return sorted(out, key=lambda b: (b["proposed_at"] or "", b["id"]))


def _load(db: Session, entity_id: int, wanted: list) -> list:
    out = []
    for w in wanted:
        kind = w.get("kind")
        if kind not in (ACTIVATION, MOVE):
            raise NotFoundException("Request", w.get("id"))
        row = db.get(Act if kind == ACTIVATION else tm.TenantRegimeMigration, w.get("id"))
        if row is None or row.seller_entity_id != entity_id:         # one screen, one company: never another company's request
            raise NotFoundException("Request", w.get("id"))
        out.append((kind, row))
    return out


def decide(db: Session, user, entity_id: int, wanted: list, *, approve: bool, reason: Optional[str],
           before_change: Optional[Callable[[], None]] = None) -> dict:
    """Decides the ticked parts of one company, one by one. Each has its own result, so one refusal doesn't stop the rest;
    what is not ticked, or is refused, keeps waiting."""
    seen = list(dict.fromkeys((w.get("kind"), w.get("id")) for w in wanted))
    if not seen:
        raise BadRequestException("Tick at least one request first.")
    parts = _load(db, entity_id, [{"kind": k, "id": i} for k, i in seen])
    reason = require_decision_reason(reason, approve)
    blocked = {f"{k}:{r.id}": _block(db, k, r, user) for k, r in parts}
    for k, r in parts:
        if blocked[f"{k}:{r.id}"] in same_person.NOT_YOU:              # item 391: a refused attempt is kept in Zoiko's log
            same_person.record_refusal(db, k, r, user, approve, blocked[f"{k}:{r.id}"])
    if all(blocked.values()):
        why = next(iter(blocked.values()))
        raise (ConflictException if why.startswith("Already") else ForbiddenException)(why)
    if before_change is not None:
        before_change()                                                # one MFA step-up for the whole screen; it commits
    order = [(k, r.id, _label(k, r)) for k, r in sorted(parts, key=lambda p: (p[0] == MOVE, p[1].id))]
    results = []
    for kind, row_id, label in order:
        key = f"{kind}:{row_id}"
        if blocked[key]:
            results.append({"key": key, "label": label, "result": "refused", "message": blocked[key]})
            continue
        try:
            if kind == ACTIVATION:
                ta.decide(db, user, ACTIVATION, row_id, approve=approve, reason=reason)
            else:
                tm.confirm(db, user, row_id, approve_it=approve, reason=reason)
            results.append({"key": key, "label": label, "result": "approved" if approve else "rejected"})
        except Exception as exc:                                       # noqa: BLE001 - the other parts still go ahead
            db.rollback()
            results.append({"key": key, "label": label, "result": "error",
                            "message": getattr(exc, "message", None) or getattr(exc, "detail", None) or str(exc)})
    return {"items": results}
