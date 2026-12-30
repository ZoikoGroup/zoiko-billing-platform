"""Pause rehearsal for one test organization (item 246, 30 Dec 2026).

Practises Pause and Resume without touching the real switch: no market version is created, changed or published. The hold
exists only for the named organization and country, is read where a real pause is read (`TenantTaxService.effective_state`),
and only ever refuses more. The organization must be classified as an internal, demo, sandbox or QA one.

Two people, like the real thing: one asks, another carries it out, both ways. The app itself works out the tax of a draft
invoice of that organization to check that it is refused while paused and works again afterwards. Every step is an entry in
the platform audit log (no table of its own); together they are the drill log. A rehearsal nobody finishes ends by itself."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException

ENTITY = "TaxPauseDrill"
HOLD = timedelta(hours=4)
WORDS = "Tax is paused here for a rehearsal. It starts again when the rehearsal is resumed."
#: step -> (what the log calls it, who may do it, the steps it may follow)
STEPS = {
    "pause_requested": ("Pause asked for", "tax_registry.write", (None,)),
    "pause_approved": ("Paused for the test organization", "tax_registry.approve", ("pause_requested",)),
    "checked_refused": ("New invoices are refused", None, ("pause_approved",)),
    "resume_requested": ("Resume asked for", "tax_registry.write", ("checked_refused",)),
    "resume_approved": ("Resumed", "tax_registry.approve", ("resume_requested",)),
    "checked_working": ("New invoices work again", None, ("resume_approved",)),
}
HOLDING = ("pause_approved", "checked_refused", "resume_requested")
STOPPED = "stopped"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value):
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def _test_classes() -> tuple:
    from app.modules.commercial.enums import BillingClassification as C

    return C.INTERNAL, C.DEMO, C.SANDBOX, C.QA_AUTOMATION


def _logs(db: Session, organization_id: Optional[int] = None) -> list:
    from app.modules.super_admin.models import PlatformAuditLog as L

    q = db.query(L).filter(L.entity_type == ENTITY)
    if organization_id is not None:
        q = q.filter(L.organization_id == organization_id)
    return q.order_by(L.id).all()


def _drills(db: Session, organization_id: Optional[int] = None) -> list:
    """Each rehearsal as its entries, oldest first."""
    out: dict = {}
    for e in _logs(db, organization_id):
        out.setdefault((e.metadata_ or {}).get("drill") or e.id, []).append(e)
    return list(out.values())


def _state(entries: list) -> str:
    last = entries[-1].metadata_["step"]
    if last in (STOPPED, "checked_working"):
        return "stopped" if last == STOPPED else "done"
    paused = next((e for e in entries if e.metadata_["step"] == "pause_approved"), None)
    if paused is not None and last in HOLDING and _now() - _aware(paused.created_at) > HOLD:
        return "expired"
    if paused is None and _now() - _aware(entries[0].created_at) > timedelta(days=1):
        return "expired"
    return "open"


def holds(db: Session, organization_id: int, country: Optional[str]) -> bool:
    """Whether this organization's tax in this country is paused by a rehearsal right now. Anything but a test organization
    answers no without looking further."""
    from app.modules.organizations.models import Organization

    org = db.get(Organization, organization_id) if organization_id else None
    if org is None or org.billing_classification not in _test_classes() or not country:
        return False
    return any(_state(d) == "open" and d[-1].metadata_["step"] in HOLDING and d[0].metadata_["country"] == country.upper()
               for d in _drills(db, organization_id))


def _organization(db: Session, organization_id: int, lock: bool = False):
    from app.modules.organizations.models import Organization

    q = db.query(Organization).filter(Organization.id == organization_id)
    org = (q.with_for_update().populate_existing() if lock else q).first()
    if org is None:
        raise NotFoundException("Organization", organization_id)
    if org.billing_classification not in _test_classes():
        raise ForbiddenException("The rehearsal is only for a test organization (classified as internal, demo, sandbox or QA). "
                                 "This one is a customer's.")
    return org


def _draft(db: Session, organization_id: int, country: str):
    """The newest governed draft invoice of this organization's company in the country."""
    from app.modules.billing.models import Invoice, InvoiceStatus
    from app.modules.tax.enums import EntityTaxRegime
    from app.modules.tax.models import SellerLegalEntity as E

    return (db.query(Invoice).join(E, E.id == Invoice.seller_entity_id)
            .filter(Invoice.organization_id == organization_id, Invoice.status == InvoiceStatus.DRAFT, E.country_code == country,
                    E.tax_regime == EntityTaxRegime.GOVERNED, Invoice.tax_date.isnot(None)).order_by(Invoice.id.desc()).first())


def _works(db: Session, invoice) -> tuple:
    """(whether the tax of this draft can be worked out now, the server's answer). Nothing is stored."""
    from app.modules.tax.context_builder import TaxContextBuilder
    from app.modules.tax.determination_service import _Refusal
    from app.modules.tax.estimate import _Estimator

    service, org, id_ = _Estimator(db), invoice.organization_id, invoice.id
    builder = TaxContextBuilder(db)
    doc, items = builder._document(org, "invoice", id_)
    context = builder.build(org, "invoice", id_, now=service.now())
    try:
        service._determine(SimpleNamespace(), org, doc, items, context)
    except _Refusal as refusal:
        return False, refusal.reason
    return True, f"tax {service.figures[0]['tax_amount']} {doc.currency}"


def _view(db: Session, entries: list, viewer=None) -> dict:
    from app.core.people import person_label
    from app.modules.auth.models import User
    from app.modules.organizations.models import Organization

    first, last = entries[0], entries[-1]
    org = db.get(Organization, first.organization_id)
    state = _state(entries)
    nxt = next((s for s, (_, _, after) in STEPS.items() if last.metadata_["step"] in after), None) if state == "open" else None
    out = {"id": first.id, "organization_id": first.organization_id, "country": first.metadata_["country"], "state": state,
           "organization": (org.display_name or org.organization_name) if org is not None else "a removed organization",
           "log": [{"step": e.metadata_["step"], "label": STEPS[e.metadata_["step"]][0] if e.metadata_["step"] in STEPS else "Stopped",
                    "by": person_label(db.get(User, e.actor_id) if e.actor_id else None, "a removed account"), "by_id": e.actor_id,
                    "at": _aware(e.created_at).isoformat(), "reason": e.reason, "result": (e.new_values or {}).get("result")} for e in entries],
           "next": nxt, "next_label": STEPS[nxt][0] if nxt else None}
    if viewer is not None:
        problem = _may_not(entries, nxt, viewer) if nxt else None
        out.update(can_do_next=bool(nxt) and problem is None, reason_if_not=problem)
    return out


def _may_not(entries: list, step: str, actor) -> Optional[str]:
    from app.core.capabilities import has_capability

    need = STEPS[step][1]
    if need is None:
        ok = has_capability(actor, "tax_registry.write") or has_capability(actor, "tax_registry.approve")
        return None if ok else "A Tax Reviewer or a Tax Publisher does this."
    if not has_capability(actor, need):
        return f"A {'Tax Publisher' if need.endswith('approve') else 'Tax Reviewer'} does this."
    if need.endswith("approve") and entries[-1].actor_id == actor.id:
        return "You asked for this, so a different person must carry it out."
    return None


def overview(db: Session, viewer, country: str) -> dict:
    """The rehearsals of a country and the test organizations that can be chosen."""
    from app.modules.organizations.models import Organization as O
    from app.modules.tax.enums import EntityTaxRegime
    from app.modules.tax.models import SellerLegalEntity as E

    country = _country(country)
    mine = [d for d in _drills(db) if d[0].metadata_["country"] == country]
    orgs = db.query(O).join(E, E.organization_id == O.id).filter(O.billing_classification.in_(_test_classes()), E.country_code == country,
                                                                 E.tax_regime == EntityTaxRegime.GOVERNED).distinct().order_by(O.id).all()
    return {"country": country, "items": [_view(db, d, viewer) for d in reversed(mine[-10:])],
            "organizations": [{"id": o.id, "name": o.display_name or o.organization_name} for o in orgs],
            "notice": "Only the chosen test organization is paused. The real switch and every other organization stay as they are."}


def _country(country: str) -> str:
    country = (country or "").strip().upper()
    return {"UK": "GB"}.get(country, country)


def _log(db: Session, actor, org_id: int, *, step: str, country: str, drill: Optional[int], reason=None, result=None) -> None:
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction as A

    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role="super_admin", action=A.CREATE if drill is None else A.UPDATE, entity_type=ENTITY, entity_id=drill,
        organization_id=org_id, reason=reason, new_values={"step": step, "result": result}, metadata={"step": step, "country": country, "drill": drill})


def start(db: Session, actor, country: str, organization_id: int, reason: str) -> dict:
    country = _country(country)
    problem = _may_not([], "pause_requested", actor)
    if problem:
        raise ForbiddenException(problem)
    reason = _reason(reason)
    org = _organization(db, organization_id, lock=True)
    if any(_state(d) == "open" for d in _drills(db, org.id)):
        raise ConflictException("A rehearsal is already open for this organization. Finish it or stop it first.")
    draft = _draft(db, org.id, country)
    if draft is None:
        raise BadRequestException("Create a draft invoice on automatic tax in the test organization first: the rehearsal checks it.")
    works, answer = _works(db, draft)
    if not works:
        raise BadRequestException(f"The tax of its newest draft invoice can't be worked out, so a pause would prove nothing: {answer}")
    _log(db, actor, org.id, step="pause_requested", country=country, drill=None, reason=reason, result=f"Before: draft invoice {draft.id} works, {answer}")
    db.commit()
    return _view(db, _drills(db, org.id)[-1], actor)


def _reason(reason: Optional[str]) -> str:
    text = (reason or "").strip()
    if len(text) < 10:
        raise BadRequestException("Give a reason of at least 10 characters.")
    return text


def _open(db: Session, drill_id: int, lock: bool = True) -> list:
    from app.modules.super_admin.models import PlatformAuditLog as L

    first = db.get(L, drill_id)
    if first is None or first.entity_type != ENTITY or (first.metadata_ or {}).get("step") != "pause_requested":
        raise NotFoundException("Rehearsal", drill_id)
    _organization(db, first.organization_id, lock=lock)
    return next(d for d in _drills(db, first.organization_id) if d[0].id == drill_id)


def advance(db: Session, actor, drill_id: int, step: str, reason: Optional[str] = None, before_change=None) -> dict:
    """The next step, and only that one."""
    if step not in STEPS:
        raise BadRequestException("Unknown step.")
    entries = _open(db, drill_id)
    first, last = entries[0], entries[-1]
    if _state(entries) != "open" or last.metadata_["step"] not in STEPS[step][2]:
        raise ConflictException("This rehearsal is at another step. Reload the page.")
    problem = _may_not(entries, step, actor)
    if problem:
        raise ForbiddenException(problem)
    org_id, country, result = first.organization_id, first.metadata_["country"], None
    if STEPS[step][1] is not None:
        reason = _reason(reason)
        if before_change is not None:
            before_change()
    else:
        draft = _draft(db, org_id, country)
        if draft is None:
            raise BadRequestException("The test organization has no draft invoice on automatic tax any more. Create one and check again.")
        works, answer = _works(db, draft)
        if works != (step == "checked_working"):
            raise BadRequestException(f"Not as expected: draft invoice {draft.id} "
                                      f"{'still works' if works else 'is still refused'} ({answer}). Stop the rehearsal and find out why.")
        result = f"Draft invoice {draft.id}: {'works, ' if works else 'refused, '}{answer}"
    _log(db, actor, org_id, step=step, country=country, drill=first.id, reason=reason, result=result)
    db.commit()
    return _view(db, _open(db, drill_id, lock=False), actor)


def stop(db: Session, actor, drill_id: int, reason: str) -> dict:
    """Ends a rehearsal early. Its hold ends with it; the log keeps every step."""
    from app.core.capabilities import has_capability

    if not (has_capability(actor, "tax_registry.write") or has_capability(actor, "tax_registry.approve")):
        raise ForbiddenException("A Tax Reviewer or a Tax Publisher does this.")
    entries = _open(db, drill_id)
    if _state(entries) != "open":
        raise ConflictException("This rehearsal is already over.")
    _log(db, actor, entries[0].organization_id, step=STOPPED, country=entries[0].metadata_["country"], drill=drill_id, reason=_reason(reason))
    db.commit()
    return _view(db, _open(db, drill_id, lock=False), actor)


def latest_done(db: Session, country: str) -> Optional[dict]:
    done = [d for d in _drills(db) if d[0].metadata_["country"] == _country(country) and _state(d) == "done"]
    return _view(db, done[-1]) if done else None
