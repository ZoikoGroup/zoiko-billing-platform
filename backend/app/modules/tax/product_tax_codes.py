"""Tax codes for many products at once (item 247, 30 Dec 2026).

`suggest` reads the product type, the name and the "Sold by" company's country and offers a published code only when one fits.
Telecom products get no suggestion: they need their own tax treatment. A person reviews and sends the choices; the Finance
Approver sees them as one request and decides once. Each product still has its own proposal and its own recorded decision, made
by the same service as always, so nobody can approve what they asked for."""
from __future__ import annotations

import re
from typing import List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictException, ForbiddenException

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


def propose(db: Session, organization_id: int, actor_id: int, items: List[dict], reason: str = "Chosen on the Products page") -> dict:
    """One request for the Finance Approver from the accepted rows (an own proposal per product, sent as one batch)."""
    from app.modules.tax import country_setup

    country_setup._limit(items)
    many = len(items) > 1
    done = country_setup.bulk_propose_products(db, organization_id, actor_id, items, reason=reason, notify=not many)
    created = [r["proposal_id"] for r in done["items"] if r["result"] == "created"]
    batch_id = None
    if many and created:
        batch_id = send_batch(db, organization_id, actor_id, created, reason)
        db.commit()
    return {**done, "batch_id": batch_id, "sent": len(created)}


def send_batch(db: Session, organization_id: int, actor_id: int, proposals: List[int], reason: str) -> Optional[int]:
    """These proposals as one request, with one notice to the Finance Approver. The caller commits."""
    from app.modules.billing.models import BillingAuditAction, BillingAuditLog
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.tax.approval_notices import approval_requested

    if not proposals:
        return None
    BillingAuditService(db).log_no_commit(organization_id, actor_id, BillingAuditAction.CREATE, BATCH, None,
                                          new_values={"proposals": proposals, "reason": reason})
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


def decide(db: Session, organization_id: int, actor_id: int, batch_id: int, *, approve: bool, reason: Optional[str]) -> dict:
    """One decision for the whole request. Every product goes through the ordinary decision, which refuses its own maker."""
    from app.modules.tax.classification_service import ClassificationService
    from app.modules.tax.decision_reason import require_decision_reason
    from app.modules.tax.enums import TenantApprovalStatus
    from app.modules.tax.models import ProductTaxClassification as PTC

    waiting = {c.id: c for c in db.query(PTC).filter(PTC.organization_id == organization_id, PTC.status == TenantApprovalStatus.PROPOSED)}
    rows = next((r for e, r in batches(db, organization_id, waiting) if e.id == batch_id), None)
    if rows is None:
        raise ConflictException("Someone has already decided this, or it was withdrawn. Refresh the list.", error_code="APPROVAL_NOT_WAITING")
    if any(c.proposed_by == actor_id for c in rows):
        raise ForbiddenException("You proposed these tax codes; a different user must approve or reject them.")
    reason = require_decision_reason(reason, approve)
    svc, problems, done = ClassificationService(db), [], 0
    for i in [c.id for c in rows]:
        try:
            svc.decide(organization_id, actor_id, i, approve=approve, reason=reason)
            done += 1
        except Exception as exc:
            db.rollback()
            problems.append(getattr(exc, "message", None) or getattr(exc, "detail", None) or str(exc))
    if problems:
        raise ConflictException(f"{done} of {len(rows)} products were decided. The others still wait: {'; '.join(sorted(set(map(str, problems))))}")
    return {"decided": done}
