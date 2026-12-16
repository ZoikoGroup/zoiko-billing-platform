"""Read-only view of what is stuck on the way to ZoikoSuite (Exceptions screen). Counts, reasons, owner and links only;
the envelope is never returned. Tenant scoped on every query."""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.modules.zoikosuite.models import ZoikoSuiteEffect, ZoikoSuiteException, ZoikoSuiteOutbox

STUCK_STATES = ("BLOCKED", "REJECTED", "UNKNOWN", "CONFLICT")
# state or kind -> (severity, owner, what it means in plain words, what to do)
GUIDE = {
    "CONFLICT": ("high", "Finance Approver", "The same document now has different figures from the ones already recorded. It is held and never reposted by itself.",
                 "A person decides. It needs a new financial revision; it cannot be redriven."),
    "BLOCKED": ("medium", "Org Admin", "Delivery was refused before sending (for example no active binding, or the connection is not configured).",
                "Fix the cause, then redrive it."),
    "REJECTED": ("high", "Org Admin", "ZoikoSuite refused this document.", "Read the reason, correct it in Billing if needed, then redrive it."),
    "LEGACY_RECEIPT": ("low", "Finance Approver", "The old accounting export marked this document as sent. ZoikoSuite has not confirmed it, so it is held and never resent by itself.",
                       "Compare it with what ZoikoSuite shows, then resolve it. Nothing is sent."),
    "UNKNOWN": ("medium", "Zoiko support", "It is not known whether ZoikoSuite received this. The worker asks again before anything is resent.",
                "Wait for the status check; nothing is resent until it answers."),
}
_LINK = {"invoice": "/billing/invoices/{id}", "credit_note": "/billing/credit-notes/{id}", "debit_note": "/billing/invoices/{invoice}",
         "payment": "/billing/payments/{id}"}


def _link(eff: Optional[ZoikoSuiteEffect]) -> Optional[str]:
    if eff is None or eff.source_type not in _LINK:
        return None
    invoice = (eff.payload or {}).get("fields", {}).get("invoice_id")
    if eff.source_type == "debit_note" and not invoice:
        return None
    return _LINK[eff.source_type].format(id=eff.source_id, invoice=invoice)


def queue(db: Session, organization_id: int, limit: int = 200) -> dict:
    effects = {e.effect_id: e for e in db.query(ZoikoSuiteEffect).filter(ZoikoSuiteEffect.organization_id == organization_id).all()}
    items = []
    for x in (db.query(ZoikoSuiteException).filter(ZoikoSuiteException.organization_id == organization_id,
                                                   ZoikoSuiteException.status == "OPEN").order_by(ZoikoSuiteException.id.desc()).limit(limit)):
        sev, owner, meaning, todo = GUIDE.get(x.kind, ("medium", "Org Admin", "Needs a person to look at it.", "Open the document and decide."))
        eff = effects.get(x.effect_id)
        items.append({"id": x.id, "source": "exception", "kind": x.kind, "state": x.kind, "severity": sev, "owner": owner,
                      "reason": meaning, "what_to_do": todo, "effect_kind": eff.effect_kind if eff else None, "link": _link(eff),
                      "reason_code": (x.detail or {}).get("code"), "created_at": x.created_at.isoformat() if x.created_at else None,
                      "redrivable": x.kind != "CONFLICT" and bool((x.detail or {}).get("outbox_id"))})
    linked = {(x.get("effect_id")) for x in []}
    for r in (db.query(ZoikoSuiteOutbox).filter(ZoikoSuiteOutbox.organization_id == organization_id,
                                                ZoikoSuiteOutbox.state.in_(STUCK_STATES)).order_by(ZoikoSuiteOutbox.id.desc()).limit(limit)):
        sev, owner, meaning, todo = GUIDE[r.state]
        eff = effects.get(r.effect_id)
        items.append({"id": r.id, "source": "outbox", "kind": r.state, "state": r.state, "severity": sev, "owner": owner,
                      "reason": meaning, "what_to_do": todo, "effect_kind": eff.effect_kind if eff else None, "link": _link(eff),
                      "reason_code": r.last_error_code, "attempts": r.attempts, "created_at": r.created_at.isoformat() if r.created_at else None,
                      "redrivable": False})            # a redrive starts from the exception row, which carries the audit trail
    order = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda i: (order.get(i["severity"], 3), i["created_at"] or ""), reverse=False)
    return {"items": items[:limit], "counts": {s: sum(1 for i in items if i["state"] == s) for s in STUCK_STATES},
            "note": "Read only. ZoikoSuite is not connected; nothing here has been sent."}
