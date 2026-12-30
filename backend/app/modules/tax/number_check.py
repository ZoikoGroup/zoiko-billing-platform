"""A tax number checked by hand (item 245, 30 Dec 2026): somebody looked the number up at HMRC or in ABN Lookup and records what
the page showed, with a screenshot or PDF. This app calls nobody. The record is a change to the registration, so where the
organization has a Finance Approver it waits for them like every other change, and the person who recorded it can't approve it."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timezone
from difflib import SequenceMatcher
from typing import Optional

from sqlalchemy.orm import Session, object_session

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.modules.tax.enums import RegistrationStatus, VerificationStatus
from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity, TaxEvidenceFile

#: country -> (the method kept on the registration, where a person looks the number up)
PLACES = {"GB": ("MANUAL_HMRC", "HMRC: check a UK VAT number"), "AU": ("MANUAL_ABN_LOOKUP", "ABN Lookup")}
METHODS = {method: place for method, place in PLACES.values()}
SHORT = {"GB": "HMRC", "AU": "ABN Lookup"}
RESULTS = {"valid": VerificationStatus.VERIFIED, "not_valid": VerificationStatus.NOT_VALID, "review": VerificationStatus.REVIEW_REQUIRED}


_WORDS = {"limited": "ltd", "proprietary": "pty", "company": "co", "and": "", "street": "st", "road": "rd", "avenue": "ave", "lane": "ln",
          "square": "sq", "suite": "ste", "level": "lvl"}


def _words(text: Optional[str]) -> list:
    """Lower case, no punctuation, one spelling for Ltd, Pty, Street and the like."""
    clean = re.sub(r"[^\w\s]", "", re.sub(r"[-/,&]", " ", (text or "").casefold()))
    return [w for w in (_WORDS.get(w, w) for w in clean.split()) if w]


def _country(row: EntityTaxRegistration) -> str:
    return (row.country_code or (row.jurisdiction.country_code or row.jurisdiction.code if row.jurisdiction else "") or "").split("-")[0]


def _by_hand(said) -> Optional[dict]:
    return said if isinstance(said, dict) and said.get("source") == "recorded by a person" else None


#: A check recorded while a NEW registration waits for approval (item 326) is a request of its own. It lies beside the registration's
#: own change in pending_changes, under this key, and stays there with its outcome: nothing is deleted.
BESIDE = "number_check"


def beside(row: EntityTaxRegistration) -> Optional[dict]:
    """{"state": "waiting" | "approved" | "rejected" | "registration_rejected", "changes", "by", "at", "decided_by", "decided_at", "reason"}"""
    return (row.pending_changes or {}).get(BESIDE)


def own_changes(row: EntityTaxRegistration) -> dict:
    """What waits for the registration itself, without the check beside it."""
    return {k: v for k, v in (row.pending_changes or {}).items() if k != BESIDE}


def with_beside(row: EntityTaxRegistration, changes: Optional[dict]) -> Optional[dict]:
    """The registration's own change replaced; the check beside it stays."""
    kept = beside(row)
    return {**(changes or {}), **({BESIDE: kept} if kept else {})} or None


def waiting_check(row: EntityTaxRegistration) -> Optional[dict]:
    kept = beside(row)
    return kept if kept and kept["state"] == "waiting" else None


def _newest(row: EntityTaxRegistration) -> Optional[dict]:
    """What the newest check showed: the one waiting beside, the one waiting as a change, or the approved one.
    The check of a registration that was turned down counts only until there is a newer one."""
    kept = beside(row) or {}
    aside = _by_hand((kept.get("changes") or {}).get("verification_response"))
    if aside and kept["state"] == "waiting":
        return aside
    return (_by_hand((row.pending_changes or {}).get("verification_response")) or _by_hand(row.verification_response)
            or (aside if kept.get("state") == "registration_rejected" else None))


def _address_differs(country: str, shown: str, entity: SellerLegalEntity) -> bool:
    """HMRC shows the full address; ABN Lookup shows only the state and postcode. Only what the company has recorded is compared."""
    joined = "".join(_words(shown))
    postcode = "".join(_words(entity.postal_code))
    if postcode and postcode not in joined:
        return True
    if country == "AU":
        state = (entity.subdivision_code or "").split("-")[-1].casefold()
        return bool(state) and state not in _words(shown)
    seen = set(_words(shown))
    return any(w not in seen for w in _words(entity.address_line1) + _words(entity.city))


def advice(row: EntityTaxRegistration, entity: Optional[SellerLegalEntity]) -> list:
    """What the Finance Approver should look at before deciding (item 326), in words. It never blocks a decision."""
    country = _country(row)
    if country not in PLACES or entity is None:
        return []
    said = _newest(row)
    if said is None:
        return ["No number check recorded yet"]
    place, name, address, out = SHORT[country], said.get("name"), said.get("address"), []
    if name and _words(name) != _words(entity.legal_name):
        out.append(f"Differs: name. {place} shows \u201c{name}\u201d; the company's legal name is \u201c{entity.legal_name}\u201d.")
    if address and _address_differs(country, address, entity):
        ours = ", ".join(filter(None, (entity.address_line1, entity.address_line2, entity.city, entity.postal_code)))
        out.append(f"Differs: address. {place} shows \u201c{address}\u201d; the company's address is \u201c{ours}\u201d.")
    return out


def name_as_checked(entity: SellerLegalEntity) -> Optional[dict]:
    """Item 327: the name the newest approved check shows, when it is the company's name in another spelling or case.
    A clearly different name is not offered: that is for a person to look into, not to copy."""
    db = object_session(entity)
    if db is None or entity.country_code not in PLACES:
        return None
    checks = [s for s in (_by_hand(r.verification_response) for r in db.query(EntityTaxRegistration).filter(
        EntityTaxRegistration.organization_id == entity.organization_id, EntityTaxRegistration.seller_entity_id == entity.id,
        EntityTaxRegistration.status == RegistrationStatus.ACTIVE).order_by(EntityTaxRegistration.id)
        if _country(r) == entity.country_code) if s and s.get("result") == "valid" and s.get("name")]
    if not checks:
        return None
    said = max(checks, key=lambda s: s.get("checked_on") or "")
    ours, theirs = " ".join(_words(entity.legal_name)), " ".join(_words(said["name"]))
    if said["name"] == entity.legal_name or (ours != theirs and SequenceMatcher(None, ours, theirs).ratio() < 0.8):
        return None
    return {"name": said["name"], "place": SHORT[entity.country_code], "checked_on": said.get("checked_on")}


def use_checked_name(db: Session, organization_id: int, actor_id: int, entity_id: int, *, name: str) -> SellerLegalEntity:
    """One click by an Org Admin. `name` is what the screen offered, so a newer check can't slip in unseen."""
    from app.modules.tax.legal_entity_service import LegalEntityService

    service = LegalEntityService(db)
    offer = name_as_checked(service.get_entity(entity_id, organization_id))
    if offer is None or offer["name"] != name:
        raise BadRequestException("The name offered here has changed. Reload the page and look again.")
    return service.update_entity(entity_id, organization_id, actor_id, legal_name=name,
                                 audit_note=f"The name as {offer['place']} shows it, from the number check of {offer['checked_on']}")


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
    if waiting_check(row) is not None:
        raise BadRequestException("A check of this number is already waiting for the Finance Approver.")
    new_registration = row.status == RegistrationStatus.PENDING
    if new_registration and row.check_state == "rejected":
        raise BadRequestException("This registration was turned down. Record the number again first.")
    if row.check_state == "pending" and not new_registration:
        raise BadRequestException("A change to this registration is waiting for the Finance Approver. Record the check after they decide.")
    stored = store_evidence_file(db, organization_id, actor.id, content=content, media_type=media_type, filename=filename)
    method, place = PLACES[country]
    changes = dict(
        verification_status=RESULTS[result], verification_method=method, verified_at=datetime.combine(checked_on, time(12), tzinfo=timezone.utc),
        verification_response={"source": "recorded by a person", "place": place, "checked_on": checked_on.isoformat(), "result": result, "name": name or None,
                               "address": address or None, "evidence_file_id": stored.id, "filename": stored.filename, "sha256": stored.sha256})
    if row.check_state == "pending":
        return _ask_beside(db, organization_id, actor.id, row, changes)
    return TenantTaxService(db).update_registration(organization_id, actor.id, registration_id, **changes)


def _ask_beside(db: Session, organization_id: int, actor_id: int, row: EntityTaxRegistration, changes: dict) -> EntityTaxRegistration:
    """The registration still waits, so the check becomes a second request for the Finance Approver, with its own decision."""
    from app.modules.billing.models import BillingAuditAction
    from app.modules.tax.tenant_tax_service import TenantTaxService, _plain

    svc = TenantTaxService(db)
    row.pending_changes = {**own_changes(row), BESIDE: {"state": "waiting", "changes": {k: _plain(v) for k, v in changes.items()},
                                                       "by": actor_id, "at": datetime.now(timezone.utc).isoformat()}}
    db.flush()
    said = changes["verification_response"]
    svc._log(organization_id, actor_id, BillingAuditAction.UPDATE, "EntityTaxRegistration", row.id, new_values={
        "held_for_finance_approver": [BESIDE], "number_check": {k: said[k] for k in ("place", "checked_on", "result", "filename", "sha256")}})
    svc._notify_requested(organization_id, actor_id, "Check of a tax number", "EntityTaxNumberCheck", row.id)
    db.commit()
    return row


def decide(db: Session, organization_id: int, approver_id: int, registration_id: int, *, approve: bool, reason: Optional[str],
           confirm_self: bool = False) -> EntityTaxRegistration:
    """The Finance Approver's decision on the check alone; the registration's own request is not touched. Never the person who
    recorded the check, nor the one who recorded the registration."""
    from app.modules.billing.models import BillingAuditAction
    from app.modules.tax.decision_reason import require_decision_reason
    from app.modules.tax.tenant_tax_service import TenantTaxService, _restore

    row, svc = _row(db, organization_id, registration_id), TenantTaxService(db)
    asked = waiting_check(row)
    if asked is None:
        raise BadRequestException("No number check is waiting for a decision.")
    if approver_id in (asked["by"], row.created_by):
        from app.modules.tax.approval_fallback import self_gate

        self_gate(db, organization_id, approver_id, confirm=confirm_self, approve=approve, entity_type="EntityTaxRegistration", entity_id=row.id,
                  refusal="You recorded this check or this registration; a different user must approve or reject it.")
    reason = require_decision_reason(reason, approve)
    if approve:
        for key, value in _restore(asked["changes"]).items():
            setattr(row, key, value)
    outcome = "approved" if approve else "rejected"
    row.pending_changes = {**own_changes(row), BESIDE: {**asked, "state": outcome, "decided_by": approver_id, "reason": reason,
                                                       "decided_at": datetime.now(timezone.utc).isoformat()}}
    db.flush()
    svc._log(organization_id, approver_id, BillingAuditAction.APPROVE if approve else BillingAuditAction.REJECT, "EntityTaxRegistration", row.id,
             new_values={BESIDE: outcome, "number_check_by_role": svc._role_of(approver_id), "reason": reason})
    svc._notify_decided(organization_id, asked["by"], "Check of a tax number", approve, reason, "EntityTaxNumberCheck", row.id)
    db.commit()
    return row


def view_beside(row: EntityTaxRegistration) -> Optional[dict]:
    """The check beside a registration, in the words of a screen, while it is not yet the registration's own check."""
    kept = beside(row)
    said = _by_hand(kept["changes"].get("verification_response")) if kept and kept["state"] != "approved" else None
    return None if said is None else {**{k: said.get(k) for k in ("place", "checked_on", "result", "name", "address", "filename")},
                                      "state": kept["state"], "recorded_by": kept["by"], "recorded_at": kept["at"], "reason": kept.get("reason")}


def evidence(db: Session, organization_id: int, registration_id: int) -> TaxEvidenceFile:
    """The screenshot or PDF of the newest check, waiting or approved."""
    row = _row(db, organization_id, registration_id)
    said = _newest(row) or row.verification_response or {}
    stored = db.query(TaxEvidenceFile).filter(TaxEvidenceFile.id == said.get("evidence_file_id"), TaxEvidenceFile.organization_id == organization_id).first() \
        if isinstance(said, dict) and said.get("evidence_file_id") else None
    if stored is None:
        raise NotFoundException("Number check", registration_id)
    return stored
