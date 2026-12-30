"""Super Admin > Rollout controls (17 Dec 2026, Part 1).

GET  /api/super-admin/rollout                          rollout.read   modes, overrides, counts, pending changes
PUT  /api/super-admin/rollout/flags/{key}              rollout.manage set a mode (global, or one tenant); reason + MFA
POST /api/super-admin/rollout/flags/{key}/back-to-audit  rollout.manage emergency: back to audit now, no second person
GET  /api/super-admin/rollout/changes                  rollout.read   changes waiting for a second administrator
POST /api/super-admin/rollout/changes/{id}/confirm     rollout.manage a DIFFERENT platform administrator confirms (MFA)
POST /api/super-admin/rollout/changes/{id}/reject      rollout.manage
POST /api/super-admin/rollout/changes/{id}/withdraw    rollout.manage the requester withdraws

Counts only; no document data. Changes take effect without a restart (cached for a few seconds)."""
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core import rollout
from app.core.capabilities import require_capability
from app.core.exceptions import BadRequestException, ConflictException
from app.database import get_db

router = APIRouter(prefix="/api/super-admin/rollout", tags=["Super Admin"])


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FlagSet(_Strict):
    mode: str = Field(..., min_length=2, max_length=10)                 # off | audit | enforce | on | inherit
    organization_id: Optional[int] = Field(None, ge=1)                   # absent = global
    organization_ids: Optional[List[int]] = Field(None, min_length=1, max_length=50)   # several at once, each its own change
    reason: str = Field(..., min_length=5, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class BackToAudit(_Strict):
    organization_id: Optional[int] = Field(None, ge=1)
    reason: str = Field(..., min_length=5, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class Decision(_Strict):
    reason: Optional[str] = Field(None, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


def _step_up(db, user, data):
    from app.modules.tax.registry_router import require_tax_step_up
    from app.modules.tax.registry_schemas import StepUpRequest

    return lambda: require_tax_step_up(db, user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))


@router.get("", summary="Every flag: mode, source, tenant overrides, would-refuse counts, pending changes")
def get_console(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db), user=Depends(require_capability("rollout.read"))):
    out = rollout.console(db, days)
    db.commit()                                     # the registry rows written by ensure_registry
    out["can_manage"] = _can_manage(user)
    out["me"] = user.id
    out["second_admins"] = rollout.second_admins(db, user.id)
    return out


def _can_manage(user) -> bool:
    from app.core.capabilities import has_capability

    return has_capability(user, "rollout.manage")


@router.put("/flags/{key}", summary="Set a flag's mode globally or for one tenant (reason + MFA; enforce needs a second administrator)")
def set_flag(key: str, data: FlagSet, db: Session = Depends(get_db), user=Depends(require_capability("rollout.manage"))):
    if data.organization_ids:
        if data.organization_id is not None:
            raise BadRequestException("Give one organization or a list, not both.")
        return _set_for_several(db, user, key, data)
    return rollout.request_change(db, user, key, data.organization_id, data.mode, data.reason, before_change=_step_up(db, user, data))


def _set_for_several(db: Session, user, key: str, data: FlagSet) -> dict:
    """Item 233, "Turn on for…": one reason and one MFA code, but one change per organization, each audited and confirmed on
    its own exactly as if it had been asked for alone. One that can't be changed does not stop the others."""
    ids = list(dict.fromkeys(data.organization_ids))
    for oid in ids:
        rollout._check_scope(db, key, data.mode.strip().lower(), oid)
    rollout._clean_reason(data.reason)
    _step_up(db, user, data)()
    items = []
    for oid in ids:
        try:
            items.append({"organization_id": oid, **rollout.request_change(db, user, key, oid, data.mode, data.reason)})
        except (BadRequestException, ConflictException) as exc:
            db.rollback()
            items.append({"organization_id": oid, "state": "unchanged", "message": exc.message})
    states = {i["state"] for i in items}
    return {"state": next((s for s in ("pending_confirmation", "applied") if s in states), "unchanged"), "items": items}


@router.post("/flags/{key}/back-to-audit", summary="Emergency: back to audit now, with no second person")
def back_to_audit(key: str, data: BackToAudit, db: Session = Depends(get_db), user=Depends(require_capability("rollout.manage"))):
    return rollout.back_to_audit(db, user, key, data.organization_id, data.reason, before_change=_step_up(db, user, data))


@router.get("/changes", summary="Changes to enforce waiting for a second administrator")
def list_changes(db: Session = Depends(get_db), user=Depends(require_capability("rollout.read"))):
    rows = db.query(rollout.RolloutChange).order_by(rollout.RolloutChange.id.desc()).limit(100).all()
    names = rollout._people(db, rows)
    return {"items": [rollout.view_change(c, *names) for c in rows]}


class DeclineAsk(_Strict):
    reason: str = Field(..., min_length=5, max_length=2000)


@router.post("/asks/{change_id}/decline", summary="Turn down an organization's request to open a feature (it sees the reason)")
def decline_ask(change_id: int, data: DeclineAsk, db: Session = Depends(get_db),
                user=Depends(require_capability("rollout.manage"))):
    return rollout.decline_ask(db, user, change_id, data.reason)


@router.post("/changes/{change_id}/confirm", summary="A different platform administrator confirms a move to enforce")
def confirm(change_id: int, data: Decision, db: Session = Depends(get_db), user=Depends(require_capability("rollout.manage"))):
    return rollout.confirm_change(db, user, change_id, approve=True, reason=data.reason, before_change=_step_up(db, user, data))


@router.post("/changes/{change_id}/reject", summary="Reject a move to enforce")
def reject(change_id: int, data: Decision, db: Session = Depends(get_db), user=Depends(require_capability("rollout.manage"))):
    return rollout.confirm_change(db, user, change_id, approve=False, reason=data.reason)


@router.post("/changes/{change_id}/withdraw", summary="The requester withdraws a waiting request")
def withdraw(change_id: int, db: Session = Depends(get_db), user=Depends(require_capability("rollout.manage"))):
    return rollout.withdraw_change(db, user, change_id)
