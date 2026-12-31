"""Tax codes for many products at once (item 247, 30 Dec 2026).

`suggest` reads the product type, the name and the "Sold by" company's country and offers a published code only when one fits.
Telecom products get no suggestion: they need their own tax treatment. A person reviews and sends the choices; the Finance
Approver sees them as one request and decides once. Each product still has its own proposal and its own recorded decision, made
by the same service as always, so nobody can approve what they asked for."""
from __future__ import annotations

import logging
import re
from typing import List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException, ZoikoException

logger = logging.getLogger(__name__)

BATCH = "ProductTaxCodeBatch"
OWN_TREATMENT = "Needs its own tax treatment"
_TELECOM = re.compile(r"\b(mobiles?|broadband|voip|e?sims?|data|equipment|telecoms?|telecommunications?|telephon\w*|phones?|handsets?|routers?|"
                      r"roaming|fibre|fiber|internet|sms)\b", re.IGNORECASE)


def telecom_word(product) -> Optional[str]:
    found = _TELECOM.search(" ".join(filter(None, (product.name, product.description))))
    return found[0] if found else None


def suggest(db: Session, organization_id: int, product_ids: List[int]) -> dict:
    from app.modules.billing.models import Product
    from app.modules.tax import country_setup
    from app.modules.tax.enums import TenantApprovalStatus as S
    from app.modules.tax.geo_reference import country_name
    from app.modules.tax.models import ProductTaxClassification as PTC, SellerLegalEntity as E

    country_setup._limit(product_ids)
    codes = country_setup.published_tax_codes(db)
    companies = {e.id: e for e in db.query(E).filter(E.organization_id == organization_id)}
    default = next((e for e in companies.values() if e.is_default), None)
    live = {}
    for c in db.query(PTC).filter(PTC.organization_id == organization_id, PTC.product_id.in_(product_ids),
                                  PTC.status.in_((S.PROPOSED, S.APPROVED))).order_by(PTC.id):
        if c.status == S.PROPOSED or c.product_id not in live:
            live[c.product_id] = c
    out = []
    for p in db.query(Product).filter(Product.organization_id == organization_id, Product.id.in_(product_ids),
                                      Product.deleted_at.is_(None)).order_by(Product.name, Product.id):
        company = companies.get(p.sold_by_entity_id) or default
        country = company.country_code if company is not None else None
        row = {"product_id": p.id, "name": p.name, "code": p.code, "company": (company.display_name or company.legal_name) if company else None,
               "country": country, "state": "none", "suggested_code": None, "note": None}
        word = telecom_word(p)
        if p.id in live:
            waiting = live[p.id].status == S.PROPOSED
            row.update(state="waiting" if waiting else "approved", current_code=live[p.id].tax_code.code,
                       note="Waiting for the Finance Approver." if waiting else "Already has an approved tax code.")
        elif word:
            row.update(state="own_treatment", note=f'{OWN_TREATMENT}: "{word}" looks like a telecom product. Ask your tax adviser.')
        elif country not in country_setup.COUNTRIES:
            row["note"] = (f"No tax codes are suggested for {country_name(country)} yet." if country else
                           "The company that sells this has no country yet, so nothing is suggested.")
        elif country_setup.COUNTRIES[country].get("needs_sac"):
            row["note"] = "A product sold from India also needs a service code (SAC). Choose both in Set up a country, step 5."
        else:
            found = country_setup.suggested_code(p, codes)
            if found:
                row.update(state="suggested", suggested_code=found, note=f"Suggested because of {found['why']}.")
            else:
                row["note"] = "No single code fits its name and type. Choose one."
        out.append(row)
    return {"items": out, "codes": codes}


def propose(db: Session, organization_id: int, actor_id: int, items: List[dict], reason: str = "Chosen on the Products page",
            seller_entity_id: Optional[int] = None) -> dict:
    """One request for the Finance Approver from the accepted rows (an own proposal per product, sent as one batch)."""
    from app.modules.tax import country_setup

    country_setup._limit(items)
    if seller_entity_id is not None:
        _company(db, organization_id, seller_entity_id)               # another organization's company reads as one that never existed
    many = len(items) > 1
    done = country_setup.bulk_propose_products(db, organization_id, actor_id, items, reason=reason, notify=not many)
    created = [r["proposal_id"] for r in done["items"] if r["result"] == "created"]
    batch_id = None
    if many and created:
        batch_id = send_batch(db, organization_id, actor_id, created, reason, seller_entity_id)
        db.commit()
    return {**done, "batch_id": batch_id, "sent": len(created)}


def _company(db: Session, organization_id: int, entity_id: int):
    from app.modules.tax.models import SellerLegalEntity

    row = db.query(SellerLegalEntity).filter(SellerLegalEntity.id == entity_id, SellerLegalEntity.organization_id == organization_id).first()
    if row is None:
        raise NotFoundException("Company", entity_id)
    return row


def company_of(db: Session, organization_id: int, entry):
    """The company a request was sent for in Set up a country (item 388); None for one sent from the Products page."""
    entity_id = (entry.new_values or {}).get("seller_entity_id")
    try:
        return _company(db, organization_id, entity_id) if entity_id else None
    except NotFoundException:
        return None


def send_batch(db: Session, organization_id: int, actor_id: int, proposals: List[int], reason: str,
               seller_entity_id: Optional[int] = None) -> Optional[int]:
    """These proposals as one request, with one notice to the Finance Approver. The caller commits."""
    from app.modules.billing.models import BillingAuditAction, BillingAuditLog
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.tax.approval_notices import approval_requested

    if not proposals:
        return None
    BillingAuditService(db).log_no_commit(organization_id, actor_id, BillingAuditAction.CREATE, BATCH, None,
                                          new_values={"proposals": proposals, "reason": reason,
                                                      **({"seller_entity_id": seller_entity_id} if seller_entity_id else {})})
    db.flush()
    batch_id = db.query(BillingAuditLog.id).filter(BillingAuditLog.organization_id == organization_id, BillingAuditLog.entity_type == BATCH
                                                   ).order_by(BillingAuditLog.id.desc()).limit(1).scalar()
    approval_requested(db, organization_id, actor_id, f"Tax codes for {len(proposals)} product{'' if len(proposals) == 1 else 's'}",
                       entity_type=BATCH, entity_id=batch_id)
    return batch_id


def batches(db: Session, organization_id: int, waiting: dict) -> list:
    """[(entry, [proposals of it that still wait])] for the inbox. `waiting` is {proposal id: row}."""
    from app.modules.billing.models import BillingAuditLog

    if not waiting:
        return []
    out = []
    for e in db.query(BillingAuditLog).filter(BillingAuditLog.organization_id == organization_id,
                                              BillingAuditLog.entity_type == BATCH).order_by(BillingAuditLog.id):
        rows = [waiting[i] for i in (e.new_values or {}).get("proposals", []) if i in waiting]
        if rows:
            out.append((e, rows))
    return out


def decide(db: Session, organization_id: int, actor_id: int, batch_id: int, *, approve: bool, reason: Optional[str],
           lines: Optional[List[int]] = None) -> dict:
    """One decision for the whole request, or for the chosen lines only (item 389); the others keep waiting. Every product goes
    through the ordinary decision, which refuses its own maker and writes that product's own audit record. A line that can't be
    decided fails alone and says why: {"decided": n, "failed": [{"line", "product", "message"}], "waiting": n}."""
    from app.modules.billing.models import Product
    from app.modules.tax.classification_service import ClassificationService
    from app.modules.tax.decision_reason import require_decision_reason
    from app.modules.tax.enums import TenantApprovalStatus
    from app.modules.tax.models import ProductTaxClassification as PTC

    waiting = {c.id: c for c in db.query(PTC).filter(PTC.organization_id == organization_id, PTC.status == TenantApprovalStatus.PROPOSED)}
    rows = next((r for e, r in batches(db, organization_id, waiting) if e.id == batch_id), None)
    if rows is None:
        raise ConflictException("Someone has already decided this, or it was withdrawn. Refresh the list.", error_code="APPROVAL_NOT_WAITING")
    if lines is not None and not lines:
        raise BadRequestException("Choose at least one product.")
    makers = {c.id: c.proposed_by for c in rows}
    chosen = list(makers) if lines is None else list(dict.fromkeys(lines))
    if all(makers.get(i) == actor_id for i in chosen):
        raise ForbiddenException("You proposed these tax codes; a different user must approve or reject them.")
    reason = require_decision_reason(reason, approve)
    names = dict(db.query(PTC.id, Product.name).join(Product, Product.id == PTC.product_id).filter(PTC.id.in_(list(makers))))
    svc, failed, done = ClassificationService(db), [], 0
    for i in chosen:
        if i not in makers:                                    # decided in the meantime, or never part of this request
            failed.append({"line": i, "product": None, "message": "This product is no longer waiting in this request."})
            continue
        try:
            svc.decide(organization_id, actor_id, i, approve=approve, reason=reason)
            done += 1
        except Exception as exc:
            db.rollback()
            known = isinstance(exc, ZoikoException)
            if not known:
                logger.exception("Tax code line %s of request %s could not be decided", i, batch_id)
            failed.append({"line": i, "product": names.get(i), "message": str(exc.message if known else "This product could not be decided. Try again.")})
    if not done:
        raise ConflictException("Nothing was decided. " + " ".join(sorted({f["message"] for f in failed})), error_code="APPROVAL_LINES_FAILED",
                                extra={"failed": failed})
    return {"decided": done, "failed": failed, "waiting": len(makers) - done}
