"""Several markets of one country decided on one screen (item 223, 29 Dec 2026): one reason and one MFA step-up, but every
version goes through MarketAvailabilityService on its own, with its own maker/checker check, approval record and audit entry.
One that is refused doesn't stop the others."""
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.modules.tax.policy_service import MarketAvailabilityService

LIMIT = 20
_DONE = {"approve": "approved", "reject": "rejected", "publish": "published"}


def decide(db: Session, user, ids: list, action: str, reason: str, before_change=None) -> dict:
    from app.modules.tax.approvals_inbox import _availability_title

    if action not in _DONE:
        raise BadRequestException("Choose approve, reject or publish.")
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise BadRequestException("Tick at least one market first.")
    if len(ids) > LIMIT:
        raise BadRequestException(f"Decide at most {LIMIT} markets at a time.")
    svc = MarketAvailabilityService(db)
    rows = [svc.get(i) for i in ids]
    if len({(r.jurisdiction_id, r.tax_type_id) for r in rows}) > 1:
        raise BadRequestException("Decide the markets of one country and tax at a time.")
    titles = {r.id: _availability_title(r) for r in rows}
    if before_change is not None:
        before_change()
    results = []
    for i in ids:
        item = {"id": i, "label": titles[i]}
        try:
            getattr(svc, action)(actor_id=user.id, version_id=i, reason=reason)
            db.commit()
            results.append({**item, "result": _DONE[action]})
        except Exception as exc:                                       # noqa: BLE001 - the other markets still go ahead
            db.rollback()
            results.append({**item, "result": "error",
                            "message": getattr(exc, "message", None) or getattr(exc, "detail", None) or str(exc)})
    return {"items": results}

