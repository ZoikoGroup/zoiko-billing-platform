"""Legacy manual tax -> governed tax for one seller entity (pilot enabler, 16-17 Dec 2026, Part 3).

Behind the rollout flag ``tenant_regime_migration`` (off by default; per tenant). Uses the existing regime screen and
GOVERNED regime: this module adds the readiness checklist, a dry run that saves nothing, a three-step approval with an
effective date, and a rollback window. It never edits an issued document and never changes an issued tax figure.

Flow: Org Admin requests (readiness must have no blocker) -> Finance Approver approves (or, with no Finance Approver, another
Org Admin, or a sole Org Admin after confirming) -> Zoiko's tenant tax approver confirms (MFA) -> on the effective date the
entity becomes GOVERNED. Drafts are re-quoted when finalized (the governed gate needs a quote); renewals after the date use
governed tax because they issue through the same gate. Rollback: before any governed document is issued, an Org Admin can
undo it; afterwards it is a documented manual process (never edit issued documents).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Optional

from sqlalchemy import Column, Date, DateTime, Index, Integer, JSON, String, Text, text
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.database import Base
from app.modules.tax.decision_reason import require_decision_reason
from app.modules.tax.enums import EntityTaxRegime


# Resolved on first use: importing billing models here (this module is imported by app.database) makes an import cycle.
class _AuditActionProxy:
    def __getattr__(self, name):
        from app.modules.billing.models import BillingAuditAction as _A

        return getattr(_A, name)


BillingAuditAction = _AuditActionProxy()


def BillingAuditService(db):  # noqa: N802 - keeps the call sites unchanged
    from app.modules.billing.services.audit_service import BillingAuditService as _S

    return _S(db)

FLAG = "tenant_regime_migration"
OPEN = ("REQUESTED", "APPROVED", "CONFIRMED")
MANUAL_PROCESS = ("Governed documents have already been issued for this seller, so it cannot be switched back here. "
                  "Never edit an issued document. Follow the manual process in LEGACY_TAX_PHASE_OUT.md: stop issuing from "
                  "the seller, correct with credit and debit notes, then ask Zoiko to propose the regime change back.")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TenantRegimeMigration(Base):
    __tablename__ = "tenant_regime_migrations"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, nullable=False, index=True)
    seller_entity_id = Column(Integer, nullable=False, index=True)
    status = Column(String(20), nullable=False, index=True)         # REQUESTED APPROVED CONFIRMED APPLIED REJECTED ROLLED_BACK CANCELLED
    effective_date = Column(Date, nullable=False)
    reason = Column(Text, nullable=False)
    readiness = Column(JSON, nullable=True)                         # snapshot at request
    requested_by = Column(Integer, nullable=False)
    requested_at = Column(DateTime(timezone=True), nullable=False)
    approver_id = Column(Integer, nullable=True)
    approval_route = Column(String(30), nullable=True)               # finance_approver | org_admin_fallback | single_user_self
    approved_at = Column(DateTime(timezone=True), nullable=True)
    confirmed_by = Column(Integer, nullable=True)                    # platform user (Zoiko's tenant tax approver)
    confirmed_at = Column(DateTime(timezone=True), nullable=True)
    applied_at = Column(DateTime(timezone=True), nullable=True)
    rolled_back_by = Column(Integer, nullable=True)
    rolled_back_at = Column(DateTime(timezone=True), nullable=True)
    decision_reason = Column(Text, nullable=True)

    __table_args__ = (
        Index("uq_tenant_regime_migration_one_open", "seller_entity_id", unique=True,
              sqlite_where=text("status IN ('REQUESTED','APPROVED','CONFIRMED')"),
              postgresql_where=text("status IN ('REQUESTED','APPROVED','CONFIRMED')")),
    )


def enabled(organization_id: int) -> bool:
    from app.core import rollout

    return rollout.is_on(FLAG, organization_id, getattr(settings, "TENANT_REGIME_MIGRATION", False))


def require_enabled(organization_id: int) -> None:
    if not enabled(organization_id):
        raise ForbiddenException("Moving a seller to governed tax is not switched on for your organization yet.")


def _entity(db: Session, organization_id: int, entity_id: int):
    from app.modules.tax.models import SellerLegalEntity

    e = db.query(SellerLegalEntity).filter(SellerLegalEntity.id == entity_id, SellerLegalEntity.organization_id == organization_id).first()
    if e is None:
        raise NotFoundException("Seller entity not found.")
    return e


def _get(db: Session, organization_id: Optional[int], migration_id: int) -> TenantRegimeMigration:
    q = db.query(TenantRegimeMigration).filter(TenantRegimeMigration.id == migration_id)
    if organization_id is not None:
        q = q.filter(TenantRegimeMigration.organization_id == organization_id)
    row = q.first()
    if row is None:
        raise NotFoundException("Migration not found.")
    return row


def _set_regime(db: Session, entity, target) -> None:
    from app.modules.tax.tenant_tax_service import TenantTaxService

    TenantTaxService(db).set_regime_for_migration(entity, target)


# ── readiness ────────────────────────────────────────────────────────────────────────────────────────────────────

def _item(key, label, status, count=0, detail="", fix_link=None, examples=None):
    return {"key": key, "label": label, "status": status, "count": count, "detail": detail, "fix_link": fix_link,
            "examples": examples or []}


def readiness(db: Session, organization_id: int, entity_id: int, effective_date: Optional[date] = None) -> dict:
    """Per seller. Blockers must be fixed before a request; warnings and info are explained, never hidden."""
    from app.modules.billing.models import (
        BillingCustomer, BillingSubscriptionStatus, Invoice, InvoiceStatus, Product, Subscription,
    )
    from app.modules.tax.models import CustomerTaxAddress, EntityTaxRegistration, ProductTaxClassification
    from app.modules.tax.enums import RegistrationStatus, TenantApprovalStatus
    from app.modules.tax.tenant_tax_service import TenantTaxService

    entity = _entity(db, organization_id, entity_id)
    today = _now().date()
    effective = effective_date or today
    items = []

    missing = [f for f, v in (("country", entity.country_code), ("address", entity.address_line1), ("city", entity.city),
                              ("postal code", entity.postal_code), ("legal name", entity.legal_name)) if not (v or "").strip()]
    if not entity.is_active:
        missing.append("active")
    items.append(_item("seller_entity_complete", "Seller entity details are complete", "blocker" if missing else "ok", len(missing),
                       ("Missing: " + ", ".join(missing)) if missing else "Name, address and country are set.", "/billing/tax/legal-entities"))

    regs = db.query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == organization_id,
                                                  EntityTaxRegistration.seller_entity_id == entity.id,
                                                  EntityTaxRegistration.status == RegistrationStatus.ACTIVE).all()
    valid = [r for r in regs if r.valid_from <= effective and (r.valid_to is None or r.valid_to > effective)]
    soon = [r for r in valid if r.valid_to is not None and r.valid_to <= effective + timedelta(days=60)]
    items.append(_item("registrations_approved", "Tax registrations are recorded and in force on the effective date",
                       "blocker" if not valid else ("warning" if soon else "ok"), len(valid),
                       "No active registration is in force on that date." if not valid else
                       (f"{len(soon)} registration(s) end within 60 days of the effective date." if soon else "At least one registration is in force."),
                       "/billing/tax/registrations"))

    eligibility = TenantTaxService(db).regime_eligibility(organization_id, entity.id, effective)
    items.append(_item("activation_approved", "A tax activation is approved and in effect",
                       "ok" if eligibility["would_qualify"] else "blocker", len(eligibility["unmet_conditions"]),
                       "Approved and backed by a published pack, an approved tenant rate or a provider." if eligibility["would_qualify"]
                       else "; ".join(eligibility["unmet_conditions"]), "/billing/tax/activations"))

    from app.modules.tax.country_setup import THIS, billed_by

    # Item 79: this company's customers and products only, the same way "Set up a country" counts them.
    billed = billed_by(db, organization_id, entity)
    custs = (db.query(BillingCustomer.id, BillingCustomer.display_name, BillingCustomer.billing_country)
             .filter(BillingCustomer.organization_id == organization_id, BillingCustomer.deleted_at.is_(None),
                     BillingCustomer.is_active.is_(True)).all())
    located = {cid for (cid,) in db.query(CustomerTaxAddress.customer_id).filter(
        CustomerTaxAddress.organization_id == organization_id, CustomerTaxAddress.superseded_at.is_(None),
        CustomerTaxAddress.country_code.isnot(None)).all()}
    # UK Part D, D4: only a confirmed (structured) tax address counts. The free-text billing country is not evidence:
    # a governed quote ignores it, so counting it here said "ready" when the invoice would be held.
    from app.modules.tax.models import SellerLegalEntity

    # With one company, everything the organization has is this company's, billed or not.
    only = db.query(SellerLegalEntity.id).filter(SellerLegalEntity.organization_id == organization_id,
                                                 SellerLegalEntity.is_active.is_(True)).count() == 1

    def belongs(kind, record_id):
        return only or billed[kind].get(record_id) == THIS

    mine = [c for c in custs if belongs("customers", c.id)]
    no_loc = [c for c in mine if c.id not in located]
    unbilled = [] if mine else [c for c in custs if c.id not in located]
    items.append(_item("customers_tax_location", "Customers of this company have a tax location",
                       "warning" if no_loc or not mine else "ok", len(no_loc),
                       "These customers have no confirmed tax address, so tax on their invoices can't be worked out until "
                       "one is confirmed." if no_loc else
                       "This company has not billed a customer yet. Confirm a tax address for the ones it will bill." if unbilled else "This company has not billed a customer yet." if not mine
                       else "Every active customer of this company has a confirmed tax address.", "/billing/tax/governance/country-setup",
                       [c.display_name for c in (no_loc or unbilled)[:10]]))
    if not mine:
        items[-1]["mark"] = "No customers yet"                      # item 315: nothing to check is not "Ready"

    classified = {pid for (pid,) in db.query(ProductTaxClassification.product_id).filter(
        ProductTaxClassification.organization_id == organization_id,
        ProductTaxClassification.status == TenantApprovalStatus.APPROVED).all()}
    prods = db.query(Product.id, Product.name).filter(Product.organization_id == organization_id, Product.is_active.is_(True),
                                                      Product.deleted_at.is_(None)).all()
    sold = [p for p in prods if belongs("products", p.id)]
    unclassified = [p for p in sold if p.id not in classified]
    unsold = [] if sold else [p for p in prods if p.id not in classified]
    items.append(_item("products_tax_class", "Products this company sells have an approved tax code",
                       "warning" if unclassified or not sold else "ok", len(unclassified),
                       "Tax can't be worked out for a line whose product has no tax code." if unclassified else
                       "This company has not billed a product yet. Give the ones it will sell a tax code." if unsold else "This company has not billed a product yet." if not sold
                       else "Every active product this company sells has a tax code.",
                       "/billing/tax/classifications", [p.name for p in (unclassified or unsold)[:10]]))
    if not sold:
        items[-1]["mark"] = "No products yet"

    drafts = db.query(Invoice.id).filter(Invoice.organization_id == organization_id, Invoice.deleted_at.is_(None),
                                         Invoice.status == InvoiceStatus.DRAFT, Invoice.seller_entity_id == entity.id).count()
    items.append(_item("open_drafts", "Open draft invoices on the legacy path", "info", drafts,
                       "They keep their draft status. Each is re-quoted with governed tax when it is finalized; nothing is repriced before that."
                       if drafts else "None.", "/billing/invoices?status=draft"))

    subs = sum(1 for s in db.query(Subscription).filter(Subscription.organization_id == organization_id,
                                                        Subscription.status == BillingSubscriptionStatus.ACTIVE,
                                                        Subscription.current_term_end >= effective)
               if _renews_with(db, organization_id, s, entity))
    items.append(_item("renewals", "Subscriptions that renew on or after the effective date", "info", subs,
                       "Renewals on or after the effective date are taxed with governed tax; earlier ones keep legacy tax." if subs else "None.",
                       "/billing/subscriptions"))
    clash = numbering_clash(db, organization_id, entity)
    if clash:                                   # listed only when it applies, so other sellers see the same checks as before
        items.append(_item("numbering_series", "Has its own invoice number series", "blocker", len(clash), clash_message(clash, entity.country_code),
                           "/billing/tax/governance/country-setup", [c["name"] for c in clash]))
    blockers = [i["key"] for i in items if i["status"] == "blocker"]
    waiting = sale_types_waiting(db, organization_id, entity.id, effective) if blockers == ["activation_approved"] else []
    return {"seller_entity_id": entity.id, "entity": entity.display_name or entity.legal_name, "current_regime": entity.tax_regime.name,
            "effective_date": effective.isoformat(), "ready": not blockers and entity.tax_regime != EntityTaxRegime.GOVERNED,
            "blockers": blockers, "items": items,
            # Item 231: the only thing missing is Zoiko's decision on sale types that were already asked for, so the move can be
            # asked for too and Zoiko decides both on one screen. It is confirmed only when everything is ready.
            "sale_types_waiting": waiting,
            "can_request": entity.tax_regime != EntityTaxRegime.GOVERNED and (not blockers or bool(waiting))}


def sale_types_waiting(db: Session, organization_id: int, entity_id: int, effective: date) -> list:
    """Ids of this company's sale-type requests that are waiting for a decision and would be in force on `effective`. Only the ones
    whose approval would make the company ready: without a published rule pack (or an own rate, or a provider) behind them, more
    than the decision is missing."""
    from app.modules.tax.enums import TenantApprovalStatus
    from app.modules.tax.models import EntityTaxActivation as Act

    from app.modules.tax.tenant_tax_service import CALCULATING_MODES, TenantTaxService

    svc = TenantTaxService(db)
    return [a.id for a in db.query(Act).filter(Act.organization_id == organization_id, Act.seller_entity_id == entity_id,
                                               Act.status == TenantApprovalStatus.PROPOSED, Act.effective_from <= effective).order_by(Act.id)
            if a.tenant_check_state != "rejected" and (a.effective_to is None or a.effective_to > effective)
            and a.mode in CALCULATING_MODES and svc.governed_backing_problem(a) is None]


def _renews_with(db: Session, organization_id: int, sub, entity) -> bool:
    """Whether this subscription's next invoice is issued by this company (the same rule the renewal itself uses)."""
    from app.modules.tax.legal_entity_service import LegalEntityService

    return LegalEntityService(db).renewal_entity(organization_id, sub).id == entity.id


def numbering_clash(db: Session, organization_id: int, entity, *, earlier_companies: bool = False) -> list:
    """UK Part D (D-UKD-11): other governed companies of the organization that number with the same series. Two governed
    sellers on one series draw the same number, so every new invoice of the second one is refused. earlier_companies: compare
    with the companies added before this one in the same country instead, on automatic tax or not (a prompt, never a blocker)."""
    from app.modules.billing.services import document_numbering as dn
    from app.modules.tax.models import SellerLegalEntity

    today = _now().date()
    prefix = lambda e, t: (dn.series_for(e, t), dn.period_for(e, today))     # noqa: E731  (the number before the count)
    mine = {t: prefix(entity, t) for t in ("invoice", "credit_note")}
    others = db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == organization_id,
                                                SellerLegalEntity.id != entity.id, SellerLegalEntity.is_active.is_(True),
                                                *((SellerLegalEntity.id < entity.id, SellerLegalEntity.country_code == entity.country_code)
                                                  if earlier_companies else
                                                  (SellerLegalEntity.tax_regime == EntityTaxRegime.GOVERNED,))).all()
    out = []
    for other in others:
        shared = [mine[t][0] for t in mine if prefix(other, t) == mine[t]]
        if shared:
            out.append({"entity_id": other.id, "name": other.display_name or other.legal_name, "series": shared})
    return out


def clash_message(clash: list, country=None) -> str:
    first = clash[0]
    example = "I2" if (country or "").upper() == "IN" else "UK2"
    return (f"{first['name']} already numbers its documents with the series {', '.join(first['series'])}. Give this company "
            f"its own series (for example {example}) in Set up a country > Review before switching it on.")


# ── dry run: nothing is saved ────────────────────────────────────────────────────────────────────────────────────

NOTHING_TO_COMPARE = "No invoices yet, so there's nothing to compare. Moving now is safe."


def dry_run_words(dry: dict) -> str:
    """The result of a dry run in one sentence. A bare 0 says nothing, so an empty one says why (item 344)."""
    if not dry["checked"]:
        return NOTHING_TO_COMPARE
    return f"{dry['checked']} checked, {dry['differ']} with a different tax, {dry['not_determined']} could not be worked out"


def dry_run(db: Session, organization_id: int, entity_id: int, actor, *, limit: int = 10, determination=None) -> dict:
    """Quotes the last N issued invoices with governed tax inside a savepoint that is always rolled back, and compares
    with what was issued. Lists NOT DETERMINED cases. Saves nothing: no quote, no audit row, no regime change."""
    from app.modules.billing.models import BillingSubscriptionStatus, Invoice, InvoiceStatus, Subscription
    from app.modules.tax.determination_service import TaxDeterminationService

    require_enabled(organization_id)
    entity = _entity(db, organization_id, entity_id)
    if entity.tax_regime == EntityTaxRegime.GOVERNED:
        raise BadRequestException("This seller is already on governed tax.")
    limit = max(1, min(int(limit or 10), 50))
    invs = (db.query(Invoice).filter(Invoice.organization_id == organization_id, Invoice.deleted_at.is_(None),
                                     Invoice.seller_entity_id == entity.id, Invoice.status != InvoiceStatus.DRAFT)
            .order_by(Invoice.id.desc()).limit(limit).all())
    snapshot = [(i.id, i.invoice_number, str(i.currency or ""), Decimal(str(i.tax_amount or 0)), Decimal(str(i.total_amount or 0))) for i in invs]
    original_regime, rows = entity.tax_regime, []
    real_commit = db.commit
    nested = db.begin_nested()
    try:
        _set_regime(db, entity, EntityTaxRegime.GOVERNED)
        db.flush()
        db.commit = db.flush                                   # create_quote commits; inside the savepoint that is only a flush
        for inv_id, number, currency, legacy_tax, legacy_total in snapshot:
            try:
                svc = determination(db) if determination else TaxDeterminationService(db)      # tests inject their rule packs
                q = svc.create_quote(organization_id, None, "invoice", inv_id)
                status = q.status.name
                determined = status in ("QUOTED", "VALIDATED", "COMMITTED") and q.tax_amount is not None
                gov_tax = Decimal(str(q.tax_amount)) if determined else None
                rows.append({"invoice_id": inv_id, "invoice_number": number, "currency": currency, "legacy_tax": str(legacy_tax),
                             "governed_tax": None if gov_tax is None else str(gov_tax),
                             "difference": None if gov_tax is None else str(gov_tax - legacy_tax),
                             "differs": gov_tax is not None and gov_tax != legacy_tax, "status": status,
                             "not_determined": not determined,
                             "reason": None if determined else (q.refusal_reason or q.refusal_code or "Tax could not be determined.")})
            except Exception as exc:                          # noqa: BLE001 - one case never stops the preview
                rows.append({"invoice_id": inv_id, "invoice_number": number, "currency": currency, "legacy_tax": str(legacy_tax),
                             "governed_tax": None, "difference": None, "differs": False, "status": "ERROR", "not_determined": True,
                             "reason": str(getattr(exc, "message", exc))[:300]})
    finally:
        del db.commit
        nested.rollback()                                       # always: nothing from the preview is kept
        db.expire_all()
    ent = _entity(db, organization_id, entity_id)
    assert ent.tax_regime == original_regime
    horizon = _now().date() + timedelta(days=35)
    renewals = [s for s in db.query(Subscription).filter(Subscription.organization_id == organization_id,
                                             Subscription.status == BillingSubscriptionStatus.ACTIVE,
                                             Subscription.current_term_end <= horizon).order_by(Subscription.current_term_end).all()
                if _renews_with(db, organization_id, s, ent)][:limit]
    return {"seller_entity_id": entity.id, "saved": False, "invoices": rows,
            "summary": {"checked": len(rows), "differ": sum(1 for r in rows if r["differs"]),
                        "not_determined": sum(1 for r in rows if r["not_determined"])},
            "renewals": [{"subscription_id": s.id, "subscription_number": s.subscription_number, "renews_on": s.current_term_end.isoformat(),
                          "note": "Taxed with governed tax if it renews on or after the effective date; the figure is quoted when the invoice is created."}
                         for s in renewals],
            "note": "A preview only. Nothing was saved, and no invoice, quote or setting changed."}


# ── request / approve / confirm / apply / rollback ───────────────────────────────────────────────────────────────

def _audit(db: Session, organization_id: int, actor_id, action, row, **kw):
    BillingAuditService(db).log_no_commit(organization_id, actor_id, action, "TenantRegimeMigration", row.id, **kw)


def dry_run_summary(db: Session, organization_id: int, entity_id: int, actor, *, determination=None) -> Optional[dict]:
    """Counts and totals only (no invoice numbers or customers): what Zoiko's approver sees of the dry run. None if it could
    not be run; the request still goes ahead and the card says so."""
    try:
        out = dry_run(db, organization_id, entity_id, actor, limit=10, determination=determination)
    except Exception:  # noqa: BLE001 - a failed preview never blocks the request
        return None
    rows = out.get("invoices") or []
    legacy = sum((Decimal(r["legacy_tax"]) for r in rows), Decimal("0"))
    governed = sum((Decimal(r["governed_tax"]) for r in rows if r.get("governed_tax") is not None), Decimal("0"))
    return {"checked": len(rows), "differ": sum(1 for r in rows if r.get("differs")),
            "not_determined": sum(1 for r in rows if r.get("not_determined")),
            "legacy_tax_total": str(legacy), "governed_tax_total": str(governed)}


def request(db: Session, organization_id: int, actor, entity_id: int, effective_date: date, reason: str) -> TenantRegimeMigration:
    require_enabled(organization_id)
    if len((reason or "").strip()) < 5:
        raise BadRequestException("Say why this seller is moving to governed tax (at least 5 characters).")
    if effective_date < _now().date():
        raise BadRequestException("The effective date cannot be in the past.")
    entity = _entity(db, organization_id, entity_id)
    if entity.tax_regime == EntityTaxRegime.GOVERNED:
        raise BadRequestException("This seller is already on governed tax.")
    if db.query(TenantRegimeMigration.id).filter(TenantRegimeMigration.seller_entity_id == entity.id,
                                                 TenantRegimeMigration.status.in_(OPEN)).first():
        raise ConflictException("A move to governed tax is already in progress for this seller.", error_code="MIGRATION_ALREADY_OPEN")
    ready = readiness(db, organization_id, entity.id, effective_date)
    if not ready["can_request"]:
        raise BadRequestException("Not ready: " + "; ".join(f'{i["label"]} ({i["detail"]})' for i in ready["items"]
                                                         if i["status"] == "blocker"))   # D-UKD-11: say what to fix
    ready = {**ready, "dry_run": dry_run_summary(db, organization_id, entity.id, actor)}     # kept for Zoiko's confirmation card
    row = TenantRegimeMigration(organization_id=organization_id, seller_entity_id=entity.id, status="REQUESTED",
                                effective_date=effective_date, reason=reason.strip(), readiness=ready,
                                requested_by=actor.id, requested_at=_now())
    db.add(row)
    db.flush()
    _audit(db, organization_id, actor.id, BillingAuditAction.CREATE, row,
           new_values={"seller_entity_id": entity.id, "effective_date": effective_date.isoformat()})
    from app.modules.tax.approval_notices import approval_requested

    approval_requested(db, organization_id, actor.id, _what(entity), entity_type="TenantRegimeMigration", entity_id=row.id)
    db.commit()
    return row


SETUP_LINK = "/billing/tax/governance/country-setup"


def _what(entity) -> str:
    return f"The move of {getattr(entity, 'display_name', None) or getattr(entity, 'legal_name', None) or 'a company'} to automatic tax"


def _tell_requester(db: Session, row, approved: bool, reason: Optional[str]) -> None:
    from app.modules.tax.approval_notices import approval_decided
    from app.modules.tax.models import SellerLegalEntity

    entity = db.get(SellerLegalEntity, row.seller_entity_id)
    link = f"{SETUP_LINK}?country={entity.country_code}&entity={entity.id}" if entity is not None else SETUP_LINK
    approval_decided(db, row.organization_id, row.requested_by, _what(entity), approved, reason=reason,
                     entity_type="TenantRegimeMigration", entity_id=row.id, link=link)


def approve(db: Session, organization_id: int, actor, migration_id: int, *, approve_it: bool, reason: Optional[str] = None,
            confirm_self: bool = False) -> TenantRegimeMigration:
    """Step 2: the tenant's Finance Approver, or the Org Admin fallback when it has none (decisions of 16 Dec 2026)."""
    from app.modules.tax import approval_fallback as fb

    require_enabled(organization_id)
    row = _get(db, organization_id, migration_id)
    if row.status != "REQUESTED":
        raise BadRequestException(f"This request is {row.status}, not waiting for approval.")
    verdict = fb.resolve(db, organization_id, actor, "regime_migration", row.requested_by)
    if not verdict["can"]:
        raise ForbiddenException(verdict["reason"])
    reason = require_decision_reason(reason, approve_it)
    if verdict["mode"] == "single_user_self":
        fb.self_gate(db, organization_id, actor.id, confirm=confirm_self, approve=approve_it, entity_type="TenantRegimeMigration",
                     entity_id=row.id, refusal="You requested this; a different person must decide it.")
    row.approver_id, row.approval_route, row.approved_at = actor.id, verdict["mode"], _now()
    row.status = "APPROVED" if approve_it else "REJECTED"
    row.decision_reason = reason
    _audit(db, organization_id, actor.id, BillingAuditAction.APPROVE if approve_it else BillingAuditAction.REJECT, row,
           new_values={"status": row.status, "route": verdict["mode"], "reason": reason})
    if actor.id != row.requested_by:
        _tell_requester(db, row, approve_it, reason)
    db.commit()
    return row


def confirm(db: Session, approver, migration_id: int, *, approve_it: bool, reason: Optional[str] = None,
            before_change: Optional[Callable[[], None]] = None) -> TenantRegimeMigration:
    """Step 3: Zoiko's tenant tax approver (MFA). The organization comes from the record, never from the login."""
    row = _get(db, None, migration_id)
    require_enabled(row.organization_id)
    if row.status != "APPROVED":
        raise BadRequestException(f"This request is {row.status}, not waiting for Zoiko's confirmation.")
    from app.modules.tax import same_person
    from app.modules.tax.tenant_approvals import move_conflict

    same_person.refuse(db, same_person.MOVE, row, approver, approve_it)  # item 391: also when declining
    if (conflict := move_conflict(db, row, approver)) is not None:       # item 236: also when declining, like a sale type
        raise ForbiddenException(conflict)
    reason = require_decision_reason(reason, approve_it)
    if before_change is not None:
        before_change()
    # Re-check readiness at the moment of confirming: the facts may have changed since the request.
    if approve_it:
        ready = readiness(db, row.organization_id, row.seller_entity_id, row.effective_date)
        if not ready["ready"]:
            raise BadRequestException("No longer ready: " + "; ".join(i["label"] for i in ready["items"] if i["status"] == "blocker") + ".")
    row.confirmed_by, row.confirmed_at = approver.id, _now()
    row.status = "CONFIRMED" if approve_it else "REJECTED"
    row.decision_reason = reason
    _audit(db, row.organization_id, None, BillingAuditAction.APPROVE if approve_it else BillingAuditAction.REJECT, row,
           new_values={"status": row.status, "confirmed_by_platform_user": approver.id})
    _tell_requester(db, row, approve_it, reason)
    db.commit()
    if approve_it:
        apply_due(db)
        db.refresh(row)
    return row


ROUTE_LABEL = {"finance_approver": "The organization's Finance Approver", "org_admin_fallback": "An Org Admin (no Finance Approver)",
               "single_user_self": "SINGLE_USER_SELF_APPROVED (the only Org Admin approved their own request)"}


def _role_label(db: Session, user_id) -> str:
    from app.modules.auth.models import User

    u = db.get(User, user_id) if user_id else None
    return (getattr(getattr(u, "role", None), "value", None) or "user").replace("_", " ").title()


def chain(db: Session, row: TenantRegimeMigration, *, names: bool) -> list:
    """Who did each step of the move (item 391). Zoiko's reviewers (`names`) see the name and email, and when two steps were done by
    one person; the organization sees the role."""
    from app.modules.tax.same_person import steps

    by_zoiko = row.confirmed_at is not None
    done = [("Requested", row.requested_by, _role_label(db, row.requested_by))]
    extra = [{"at": row.requested_at.isoformat() if row.requested_at else None}]
    if row.approved_at:
        refused = row.status == "REJECTED" and not by_zoiko
        done.append(("Rejected" if refused else "Approved", row.approver_id,
                     "The only Org Admin, for their own request" if not names and row.approval_route == "single_user_self"
                     else ROUTE_LABEL.get(row.approval_route, row.approval_route or "the organization")))
        extra.append({"at": row.approved_at.isoformat(), "reason": row.decision_reason if refused or row.status == "APPROVED" else None})
    if by_zoiko or row.status not in ("REJECTED", "CANCELLED"):
        done.append(("Zoiko confirmation", row.confirmed_by, "Tenant Tax Approver (MFA)"))
        extra.append({"at": row.confirmed_at.isoformat() if by_zoiko else None, "waiting": row.status == "APPROVED"})
    return [{**a, **b} for a, b in zip(steps(db, done, names=names), extra)]


def confirmation_card(db: Session, row: TenantRegimeMigration) -> dict:
    """What Zoiko's tenant tax approver sees: no invoices or customers. The readiness checklist as recorded at the request, the
    dry-run totals, and who did each step."""
    from app.modules.organizations.models import Organization
    from app.modules.tax.models import SellerLegalEntity

    org = db.get(Organization, row.organization_id)
    entity = db.get(SellerLegalEntity, row.seller_entity_id)
    ready = row.readiness or {}
    return {"kind": "regime_migration", "id": row.id, "status": row.status,
            "organization_name": (org.display_name or org.organization_name) if org else None,
            "seller_entity": {"legal_name": entity.legal_name if entity else None, "country_code": entity.country_code if entity else None},
            "effective_date": row.effective_date.isoformat(), "reason": row.reason,
            "readiness": [{"label": i.get("label"), "status": i.get("status")} for i in ready.get("items", [])],
            "dry_run": ready.get("dry_run"), "chain": chain(db, row, names=True), "rolled_back_reason": row.decision_reason if row.status == "ROLLED_BACK" else None,
            "rolled_back_at": row.rolled_back_at.isoformat() if row.rolled_back_at else None}


def pending_confirmations(db: Session, user=None) -> dict:
    """Approved moves waiting for Zoiko, and moves the Org Admin rolled back in the last 30 days (a platform user has no bell)."""
    since = _now() - timedelta(days=30)
    from app.modules.tax.tenant_approvals import active_approvers, move_conflict

    def card(r):
        why = move_conflict(db, r, user) if user is not None else None
        return {**confirmation_card(db, r), "can_decide": why is None, "reason_if_not": why,
                "who_can_decide": [u.email for u in active_approvers(db) if move_conflict(db, r, u) is None]}

    waiting = [card(r) for r in db.query(TenantRegimeMigration).filter(TenantRegimeMigration.status == "APPROVED")
               .order_by(TenantRegimeMigration.id).all() if enabled(r.organization_id)]
    rolled = [confirmation_card(db, r) for r in db.query(TenantRegimeMigration).filter(
        TenantRegimeMigration.status == "ROLLED_BACK", TenantRegimeMigration.rolled_back_at >= since)
        .order_by(TenantRegimeMigration.id.desc()).all()]
    confirmed = [confirmation_card(db, r) for r in db.query(TenantRegimeMigration).filter(
        TenantRegimeMigration.status.in_(("CONFIRMED", "APPLIED")), TenantRegimeMigration.confirmed_at >= since)
        .order_by(TenantRegimeMigration.id.desc()).all()]
    return {"items": waiting, "recent_rollbacks": rolled, "recent_confirmed": confirmed}


def apply_due(db: Session, today: Optional[date] = None) -> int:
    """Switches every CONFIRMED migration whose effective date has come. Run at confirm and by the daily job. Safe to repeat."""
    today = today or _now().date()
    n = 0
    for row in db.query(TenantRegimeMigration).filter(TenantRegimeMigration.status == "CONFIRMED",
                                                      TenantRegimeMigration.effective_date <= today).all():
        if not enabled(row.organization_id):
            continue                                            # switched off since: it waits, nothing is applied silently
        entity = _entity(db, row.organization_id, row.seller_entity_id)
        if entity.tax_regime != EntityTaxRegime.GOVERNED:
            old = entity.tax_regime
            _set_regime(db, entity, EntityTaxRegime.GOVERNED)
            BillingAuditService(db).log_no_commit(row.organization_id, None, BillingAuditAction.UPDATE, "SellerLegalEntity", entity.id,
                                                  old_values={"tax_regime": old.name},
                                                  new_values={"tax_regime": "GOVERNED", "tenant_regime_migration_id": row.id})
        row.status, row.applied_at = "APPLIED", _now()
        n += 1
    db.commit()
    return n


def governed_documents_since(db: Session, row: TenantRegimeMigration) -> int:
    """Governed documents issued for the seller since it was switched."""
    from app.modules.billing.debit_note_models import DebitNote
    from app.modules.billing.models import Invoice, InvoiceStatus
    from app.modules.tax.quote_models import TaxQuote

    since = row.applied_at if row.applied_at.tzinfo else row.applied_at.replace(tzinfo=timezone.utc)
    quotes = {q.id: q for q in db.query(TaxQuote).filter(TaxQuote.organization_id == row.organization_id,
                                                         TaxQuote.seller_entity_id == row.seller_entity_id).all()}
    n = 0
    for inv in db.query(Invoice).filter(Invoice.organization_id == row.organization_id, Invoice.seller_entity_id == row.seller_entity_id,
                                        Invoice.status != InvoiceStatus.DRAFT, Invoice.tax_quote_id.isnot(None)).all():
        q = quotes.get(inv.tax_quote_id)
        created = q.created_at if q is not None else None
        if created is not None and (created if created.tzinfo else created.replace(tzinfo=timezone.utc)) >= since:
            n += 1
    for dn in db.query(DebitNote).filter(DebitNote.organization_id == row.organization_id, DebitNote.seller_entity_id == row.seller_entity_id).all():
        c = dn.created_at
        if c is not None and (c if c.tzinfo else c.replace(tzinfo=timezone.utc)) >= since:
            n += 1
    return n


def can_roll_back(db: Session, row: TenantRegimeMigration) -> dict:
    if row.status != "APPLIED":
        return {"can": False, "reason": f"This move is {row.status}; there is nothing to roll back."}
    n = governed_documents_since(db, row)
    if n:
        return {"can": False, "reason": MANUAL_PROCESS, "governed_documents": n}
    return {"can": True, "reason": None, "governed_documents": 0}


def roll_back(db: Session, organization_id: int, actor, migration_id: int, reason: str) -> TenantRegimeMigration:
    row = _get(db, organization_id, migration_id)
    verdict = can_roll_back(db, row)
    if not verdict["can"]:
        raise ConflictException(verdict["reason"], error_code="ROLLBACK_WINDOW_CLOSED")
    if len((reason or "").strip()) < 5:
        raise BadRequestException("Say why you are rolling this back (at least 5 characters).")
    entity = _entity(db, organization_id, row.seller_entity_id)
    _set_regime(db, entity, EntityTaxRegime.LEGACY_MANUAL)
    row.status, row.rolled_back_by, row.rolled_back_at, row.decision_reason = "ROLLED_BACK", actor.id, _now(), reason.strip()
    BillingAuditService(db).log_no_commit(organization_id, actor.id, BillingAuditAction.UPDATE, "SellerLegalEntity", entity.id,
                                          old_values={"tax_regime": "GOVERNED"},
                                          new_values={"tax_regime": "LEGACY_MANUAL", "tenant_regime_migration_id": row.id, "reason": reason.strip()})
    _audit(db, organization_id, actor.id, BillingAuditAction.UPDATE, row, new_values={"status": "ROLLED_BACK", "reason": reason.strip()})
    notify_rolled_back(db, organization_id, actor, row, entity, reason.strip())
    db.commit()
    return row


def notify_rolled_back(db: Session, organization_id: int, actor, row, entity, reason: str) -> int:
    """The Org Admin alone may roll back (only before the first governed document), but the people who checked the move are
    told, with the reason: the tenant's Finance Approver(s) in the tenant, and every Tenant Tax Approver on the platform side."""
    from app.modules.auth.models import PlatformRole, User
    from app.modules.notifications import in_app

    name = getattr(entity, "legal_name", None) or f"entity {row.seller_entity_id}"
    title = f"Move to governed tax rolled back for {name}"
    body = f"Rolled back by {getattr(actor, 'email', None) or f'user {actor.id}'}. Reason: {reason}"
    n = in_app.notify_recipients(db, organization_id, in_app.REGIME_MIGRATION_ROLLED_BACK, title, roles=["finance_approver"],
                                 exclude_user_ids=[actor.id], body=body, link="/billing/tax/governance/regime",
                                 entity_type="TenantRegimeMigration", entity_id=row.id)
    by_org: dict = {}
    for uid, org in db.query(User.id, User.organization_id).filter(User.holds_platform_role(PlatformRole.TENANT_TAX_APPROVER),
                                                                    User.is_active == True).all():  # noqa: E712
        if org is not None:                      # a bell row needs an organisation; the rest see it on Tenant approvals
            by_org.setdefault(org, []).append(uid)
    for org, ids in by_org.items():
        n += in_app.notify_recipients(db, org, in_app.REGIME_MIGRATION_ROLLED_BACK, title, user_ids=ids, body=body,
                                      link="/super-admin/tax-approvals", entity_type="TenantRegimeMigration", entity_id=row.id)
    return n


def cancel(db: Session, organization_id: int, actor, migration_id: int, reason: str) -> TenantRegimeMigration:
    """The requester (or any Org Admin) withdraws a request that has not been applied."""
    row = _get(db, organization_id, migration_id)
    if row.status not in OPEN:
        raise BadRequestException(f"This request is {row.status} and cannot be cancelled.")
    row.status, row.decision_reason = "CANCELLED", (reason or "").strip() or None
    _audit(db, organization_id, actor.id, BillingAuditAction.UPDATE, row, new_values={"status": "CANCELLED"})
    db.commit()
    return row


def view(db: Session, row: TenantRegimeMigration, viewer=None) -> dict:
    out = {c: getattr(row, c) for c in ("id", "seller_entity_id", "status", "reason", "requested_by", "approver_id", "approval_route",
                                         "confirmed_by", "decision_reason")}
    for c in ("effective_date", "requested_at", "approved_at", "confirmed_at", "applied_at", "rolled_back_at"):
        v = getattr(row, c)
        out[c] = v.isoformat() if v else None
    out["steps"] = chain(db, row, names=False)
    out["rollback"] = can_roll_back(db, row) if row.status == "APPLIED" else None
    # Items 224 and 227: who it waits for, and whether THIS person may decide it (never their own request, except the
    # single-admin rule). The server refuses the rest whatever the screen shows.
    from app.modules.tax import approval_fallback as fb

    out["waits_for"] = (fb.waits_for(db, row.organization_id, "regime_migration", row.requested_by, viewer) if row.status == "REQUESTED"
                        else fb.zoiko_waits(db, move=row) if row.status == "APPROVED" else None)
    verdict = (fb.resolve(db, row.organization_id, viewer, "regime_migration", row.requested_by)
               if viewer is not None and row.status == "REQUESTED" else {"can": False, "reason": None, "needs_confirmation": False})
    out.update(can_decide=verdict["can"], cannot_decide_reason=verdict["reason"], needs_confirmation=verdict["needs_confirmation"],
               is_mine=viewer is not None and viewer.id == row.requested_by)
    return out


def list_for(db: Session, organization_id: int, entity_id: Optional[int] = None, viewer=None) -> list:
    q = db.query(TenantRegimeMigration).filter(TenantRegimeMigration.organization_id == organization_id)
    if entity_id is not None:
        q = q.filter(TenantRegimeMigration.seller_entity_id == entity_id)
    return [view(db, r, viewer) for r in q.order_by(TenantRegimeMigration.id.desc()).all()]


def apply_due_job() -> int:
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        return apply_due(db)
    finally:
        db.close()
