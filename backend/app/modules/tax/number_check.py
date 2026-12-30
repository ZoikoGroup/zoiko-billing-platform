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
    said = _by_hand((row.pending_changes or {}).get("verification_response")) or _by_hand(row.verification_response)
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
    if row.check_state == "pending":
        raise BadRequestException("This registration is waiting for the Finance Approver. Record the check after they decide.")
    stored = store_evidence_file(db, organization_id, actor.id, content=content, media_type=media_type, filename=filename)
    method, place = PLACES[country]
    return TenantTaxService(db).update_registration(
        organization_id, actor.id, registration_id, verification_status=RESULTS[result], verification_method=method,
        verified_at=datetime.combine(checked_on, time(12), tzinfo=timezone.utc),
        verification_response={"source": "recorded by a person", "place": place, "checked_on": checked_on.isoformat(), "result": result, "name": name or None,
                               "address": address or None, "evidence_file_id": stored.id, "filename": stored.filename, "sha256": stored.sha256})


def evidence(db: Session, organization_id: int, registration_id: int) -> TaxEvidenceFile:
    """The screenshot or PDF of the newest check, waiting or approved."""
    row = _row(db, organization_id, registration_id)
    said = (row.pending_changes or {}).get("verification_response") if row.check_state == "pending" else None
    said = said or row.verification_response or {}
    stored = db.query(TaxEvidenceFile).filter(TaxEvidenceFile.id == said.get("evidence_file_id"), TaxEvidenceFile.organization_id == organization_id).first() \
        if isinstance(said, dict) and said.get("evidence_file_id") else None
    if stored is None:
        raise NotFoundException("Number check", registration_id)
    return stored
