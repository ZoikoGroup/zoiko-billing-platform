"""
app/modules/tax/legal_entity_service.py
---------------------------------------
Seller legal entity lifecycle (ZB-TAX-ARCH-001 §02, §07, §15).

Every organization has exactly one *default* entity, created lazily from the
organization profile the first time anything needs it (registration,
invoice creation, invoice finalization, or the Phase 0 migration backfill).
Additional entities are explicit.

Guardrails enforced here:
  * Entities are strictly tenant-scoped; every lookup filters by
    organization_id, and a foreign entity id behaves exactly like a missing
    one (NotFound, no existence leak).
  * An entity's home country cannot be changed once it has issued (non-draft)
    invoices — that would silently re-attribute historical tax obligations.
    Register a new entity instead.
  * The GOVERNED tax regime cannot be switched on by a settings toggle
    (§13 T12). It requires approved jurisdiction activation records, which
    arrive in Phase 2; until then the request is refused.
"""
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AlreadyExistsException, BadRequestException, NotFoundException
from app.modules.auth.country_currency import resolve_country_code
from app.modules.billing.models import BillingAuditAction, Invoice, InvoiceStatus
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.utils.country_tax_profiles import get_country_tax_profile
from app.modules.tax.enums import EntityTaxRegime
from app.modules.tax.geo_reference import check_subdivision, check_timezone
from app.modules.tax.identifier_crypto import MASK_CHAR, mask_identifier
from app.modules.tax.models import SellerLegalEntity

logger = logging.getLogger("zoiko_billing")

DEFAULT_ENTITY_CODE = "PRIMARY"

ENTITY_WRITABLE_FIELDS = {
    "entity_code", "legal_name", "display_name",
    "country_code", "subdivision_code", "address_line1", "address_line2",
    "city", "postal_code", "timezone",
    "primary_tax_id", "primary_tax_id_type", "registration_number", "contact_email", "contact_phone",
    "is_merchant_of_record", "tax_regime", "aggregate_turnover_band", "notes",
}

# Fields whose change re-attributes tax obligations of already-issued
# invoices. Locked once the entity has issued anything.
JURISDICTION_LOCKED_FIELDS = {"country_code", "subdivision_code"}


def _audit_value(key, value):
    """Audit-safe value: enums as text, the primary tax id masked."""
    if key == "primary_tax_id":
        return mask_identifier(value) if value else None
    return value.value if hasattr(value, "value") else value


def _normalize(data: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in data.items() if k in ENTITY_WRITABLE_FIELDS}
    for key in ("entity_code", "legal_name", "display_name", "primary_tax_id", "registration_number",
                "contact_email", "contact_phone"):
        if isinstance(out.get(key), str):
            out[key] = out[key].strip() or None
    if isinstance(out.get("primary_tax_id"), str) and out["primary_tax_id"].startswith(MASK_CHAR):
        out.pop("primary_tax_id")  # a masked value echoed back by a form is never a new identifier
    if out.get("entity_code"):
        out["entity_code"] = out["entity_code"].upper()
    if "country_code" in out and out["country_code"] is not None:
        resolved = resolve_country_code(out["country_code"])
        if not resolved:
            raise BadRequestException(f"Unrecognized country: {out['country_code']!r}. Use an ISO 3166-1 alpha-2 code.")
        out["country_code"] = resolved
    if isinstance(out.get("subdivision_code"), str):
        out["subdivision_code"] = out["subdivision_code"].strip().upper() or None
    if isinstance(out.get("tax_regime"), str):
        try:
            out["tax_regime"] = EntityTaxRegime(out["tax_regime"].lower())
        except ValueError:
            raise BadRequestException(f"Unknown tax_regime {out['tax_regime']!r}.")
    return out


class LegalEntityService:
    def __init__(self, db: Session):
        self.db = db
        self.audit = BillingAuditService(db)

    # ── Queries ──────────────────────────────────────────────────────────

    def _query(self, organization_id: int):
        return self.db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == organization_id)

    def list_entities(self, organization_id: int, include_inactive: bool = False) -> List[SellerLegalEntity]:
        q = self._query(organization_id)
        if not include_inactive:
            q = q.filter(SellerLegalEntity.is_active.is_(True))
        return q.order_by(SellerLegalEntity.is_default.desc(), SellerLegalEntity.entity_code).all()

    def get_entity(self, entity_id: int, organization_id: int) -> SellerLegalEntity:
        entity = self._query(organization_id).filter(SellerLegalEntity.id == entity_id).first()
        if entity is None:
            raise NotFoundException("SellerLegalEntity", entity_id)
        return entity

    def get_default_entity(self, organization_id: int) -> Optional[SellerLegalEntity]:
        return self._query(organization_id).filter(SellerLegalEntity.is_default.is_(True)).first()

    def has_issued_invoices(self, entity_id: int, organization_id: int) -> bool:
        return self.db.query(Invoice.id).filter(
            Invoice.organization_id == organization_id,
            Invoice.seller_entity_id == entity_id,
            Invoice.status != InvoiceStatus.DRAFT,
        ).first() is not None

    # ── Default entity bootstrap ─────────────────────────────────────────

    @staticmethod
    def default_entity_values_from_org(org) -> Dict[str, Any]:
        """Map an Organization profile onto a default entity. Pure function
        so the Alembic backfill and the lazy bootstrap stay identical."""
        country_code = resolve_country_code(getattr(org, "country", None))
        profile = get_country_tax_profile(country_code) if country_code else None
        tax_id = (getattr(org, "tax_no", None) or "").strip() or None
        return {
            "entity_code": DEFAULT_ENTITY_CODE,
            "legal_name": (getattr(org, "legal_name", None) or getattr(org, "organization_name", None) or "Primary entity").strip(),
            "display_name": getattr(org, "display_name", None) or getattr(org, "organization_name", None),
            "country_code": country_code,
            "address_line1": getattr(org, "address", None),
            "city": getattr(org, "city", None),
            "postal_code": getattr(org, "postal_code", None),
            "timezone": getattr(org, "timezone", None),
            "primary_tax_id": tax_id,
            "primary_tax_id_type": (profile.tax_id_label if (profile and tax_id) else None),
            "registration_number": getattr(org, "registration_number", None),
        }

    def ensure_default_entity(self, organization_id: int, created_by: Optional[int] = None) -> SellerLegalEntity:
        """Return the org's default entity, creating it from the org profile
        if missing. Flush-only (never commits) so callers keep their own
        transaction boundary — registration stays all-or-nothing."""
        existing = self.get_default_entity(organization_id)
        if existing is not None:
            return existing

        from app.modules.organizations.models import Organization
        org = self.db.query(Organization).filter(Organization.id == organization_id).first()
        if org is None:
            raise NotFoundException("Organization", organization_id)

        values = self.default_entity_values_from_org(org)
        # If a non-default entity already took the PRIMARY code, pick a free one.
        code = values["entity_code"]
        suffix = 1
        while self._query(organization_id).filter(SellerLegalEntity.entity_code == code).first() is not None:
            suffix += 1
            code = f"{DEFAULT_ENTITY_CODE}{suffix}"
        values["entity_code"] = code

        entity = SellerLegalEntity(
            organization_id=organization_id, is_default=True, is_active=True,
            created_by=created_by, **values,
        )
        try:
            with self.db.begin_nested():
                self.db.add(entity)
                self.db.flush()
        except IntegrityError:
            # Lost a race with a concurrent bootstrap for the same org; the
            # partial unique index guarantees the winner is the only default.
            winner = self.get_default_entity(organization_id)
            if winner is None:
                raise
            return winner
        self.audit.log_no_commit(
            organization_id, created_by, BillingAuditAction.CREATE, "SellerLegalEntity", entity.id,
            new_values={"entity_code": entity.entity_code, "source": "organization_profile_bootstrap"},
        )
        return entity

    def resolve_issuing_entity(self, organization_id: int, entity_id: Optional[int] = None) -> SellerLegalEntity:
        """The entity an invoice is issued by: the explicit one (validated as
        this tenant's and active) or the org default."""
        if entity_id is None:
            return self.ensure_default_entity(organization_id)
        entity = self.get_entity(entity_id, organization_id)
        if not entity.is_active:
            raise BadRequestException("Seller legal entity is inactive and cannot issue invoices.")
        return entity

    def default_issuing_entity(self, organization_id: int, customer=None, product_id: Optional[int] = None) -> SellerLegalEntity:
        """The company a new document starts with when nobody picked one (item 82): the customer's "Billed by", then the
        product's "Sold by", then the organization's default. An inactive or missing company is skipped, never an error."""
        chosen = [getattr(customer, "billed_by_entity_id", None)]
        if product_id is not None and chosen[0] is None:
            from app.modules.billing.models import Product

            chosen.append(self.db.query(Product.sold_by_entity_id).filter(
                Product.id == product_id, Product.organization_id == organization_id).scalar())
        for entity_id in chosen:
            if entity_id is not None:
                entity = self._query(organization_id).filter(SellerLegalEntity.id == entity_id,
                                                             SellerLegalEntity.is_active.is_(True)).first()
                if entity is not None:
                    return entity
        return self.ensure_default_entity(organization_id)

    def renewal_entity(self, organization_id: int, sub) -> SellerLegalEntity:
        """The company a subscription's next invoice is issued by: the same rule as any other new invoice."""
        product_id = sub.product_id
        if product_id is None and sub.pricing_plan_id is not None:
            from app.modules.billing.models import PricingPlan

            product_id = self.db.query(PricingPlan.product_id).filter(
                PricingPlan.id == sub.pricing_plan_id, PricingPlan.organization_id == organization_id).scalar()
        return self.default_issuing_entity(organization_id, sub.customer, product_id)

    # ── Mutations ────────────────────────────────────────────────────────

    def _check_numbers(self, organization_id: int, data: Dict[str, Any], entity: Optional[SellerLegalEntity] = None) -> None:
        """Item 381: a new or changed VAT number, ABN, GSTIN or company number has to be right."""
        from app.core import company_numbers

        def now(key):
            return data[key] if key in data else getattr(entity, key, None)

        country = now("country_code")
        if data.get("primary_tax_id") and company_numbers.type_is_checked(now("primary_tax_id_type"), country):
            data["primary_tax_id"] = company_numbers.checked(self.db, organization_id, data["primary_tax_id"], country,
                                                             old=getattr(entity, "primary_tax_id", None), state=now("subdivision_code"))
        if data.get("registration_number"):
            data["registration_number"] = company_numbers.checked(self.db, organization_id, data["registration_number"], country,
                                                                  old=getattr(entity, "registration_number", None), company=True)

    def _guard_regime(self, data: Dict[str, Any]) -> None:
        if data.get("tax_regime") == EntityTaxRegime.GOVERNED:
            raise BadRequestException(
                "The governed tax regime cannot be enabled from settings. It requires an approved, "
                "effective jurisdiction activation backed by a published rule pack or approved tenant "
                "configuration. Ask for it in Set up a country."
            )

    def create_entity(self, organization_id: int, created_by: int, **data: Any) -> SellerLegalEntity:
        make_default = bool(data.pop("is_default", False))
        data = _normalize(data)
        if data.get("subdivision_code"):
            data["subdivision_code"] = check_subdivision(data.get("country_code"), data["subdivision_code"])
        if data.get("timezone"):
            data["timezone"] = check_timezone(data["timezone"])
        self._guard_regime(data)
        if not data.get("entity_code") or not data.get("legal_name"):
            raise BadRequestException("entity_code and legal_name are required.")
        self._check_numbers(organization_id, data)
        if self._query(organization_id).filter(SellerLegalEntity.entity_code == data["entity_code"]).first():
            raise AlreadyExistsException("SellerLegalEntity", "entity_code")

        # Guarantee the org has its bootstrap default before adding siblings.
        current_default = self.ensure_default_entity(organization_id, created_by)
        if make_default:
            current_default.is_default = False
            self.db.flush()
        entity = SellerLegalEntity(
            organization_id=organization_id, created_by=created_by,
            is_default=make_default, is_active=True, **data,
        )
        self.db.add(entity)
        self.db.flush()
        self.audit.log_no_commit(
            organization_id, created_by, BillingAuditAction.CREATE, "SellerLegalEntity", entity.id,
            new_values={k: _audit_value(k, v) for k, v in data.items()},
        )
        self.db.commit()
        self.db.refresh(entity)
        return entity

    def update_entity(
        self, entity_id: int, organization_id: int, updated_by: int,
        expected_version: Optional[int] = None, audit_note: Optional[str] = None, **data: Any,
    ) -> SellerLegalEntity:
        data.pop("is_default", None)  # default switching has its own endpoint
        data = _normalize(data)
        self._guard_regime(data)
        entity = self.get_entity(entity_id, organization_id)
        # Only a CHANGED value is checked: a value saved before the lists existed stays editable for the other fields.
        if data.get("subdivision_code") and data["subdivision_code"] != entity.subdivision_code:
            data["subdivision_code"] = check_subdivision(data.get("country_code") or entity.country_code, data["subdivision_code"])
        if data.get("timezone") and data["timezone"] != entity.timezone:
            data["timezone"] = check_timezone(data["timezone"])
        if "tax_regime" in data and data["tax_regime"] != entity.tax_regime \
                and entity.tax_regime == EntityTaxRegime.GOVERNED:
            raise BadRequestException(
                "The governed tax regime cannot be left from settings: propose the change in "
                "Tax governance > Regime; Zoiko's tax approver decides it.")
        if expected_version is not None and entity.version != expected_version:
            raise BadRequestException("This legal entity was modified by someone else. Reload and try again.")

        self._check_numbers(organization_id, data, entity)
        if "legal_name" in data and not (data["legal_name"] or "").strip():
            raise BadRequestException("Enter the company's legal name. It is printed on every invoice.")
        changed = {k: v for k, v in data.items() if getattr(entity, k) != v}
        if not changed:
            return entity
        locked = JURISDICTION_LOCKED_FIELDS & changed.keys()
        if locked and self.has_issued_invoices(entity_id, organization_id):
            raise BadRequestException(
                f"Cannot change {', '.join(sorted(locked))} on an entity that has issued invoices; "
                "doing so would re-attribute historical tax obligations. Register a new legal entity instead."
            )
        if {"primary_tax_id", "primary_tax_id_type"} & changed.keys():
            from app.modules.tax import number_fill

            number_fill.refuse_change(number_fill.from_registration(entity))
        if "entity_code" in changed and self.has_issued_invoices(entity_id, organization_id):
            raise BadRequestException("This company has issued invoices, so its code can't change.")     # item 318
        if "entity_code" in changed and self._query(organization_id).filter(
            SellerLegalEntity.entity_code == changed["entity_code"], SellerLegalEntity.id != entity_id,
        ).first():
            raise AlreadyExistsException("SellerLegalEntity", "entity_code")

        old = {k: getattr(entity, k) for k in changed}
        for k, v in changed.items():
            setattr(entity, k, v)
        from app.core import cache_service
        from app.modules.organizations import company_details

        # Item 382: the organization's own company shares its details; any other company keeps its own.
        also = company_details.follow(self.db, organization_id, updated_by, company_details.COMPANY, old, changed, entity_id=entity.id) if entity.is_default else {}
        entity.updated_by = updated_by
        entity.version = (entity.version or 1) + 1
        self.audit.log_no_commit(
            organization_id, updated_by, BillingAuditAction.UPDATE, "SellerLegalEntity", entity_id,
            old_values={k: _audit_value(k, v) for k, v in old.items()},
            new_values={**{k: _audit_value(k, v) for k, v in changed.items()}, **({"note": audit_note} if audit_note else {}),
                        **({"also_updated": also} if also else {})},
        )
        self.db.commit()
        if also:
            cache_service.invalidate_billing_config(organization_id)
        self.db.refresh(entity)
        return entity

    def set_default(self, entity_id: int, organization_id: int, updated_by: int) -> SellerLegalEntity:
        entity = self.get_entity(entity_id, organization_id)
        if not entity.is_active:
            raise BadRequestException("An inactive entity cannot be the default.")
        if entity.is_default:
            return entity
        current = self.get_default_entity(organization_id)
        if current is not None:
            current.is_default = False
            self.db.flush()  # release the partial unique index first
        entity.is_default = True
        entity.updated_by = updated_by
        self.audit.log_no_commit(
            organization_id, updated_by, BillingAuditAction.UPDATE, "SellerLegalEntity", entity_id,
            new_values={"is_default": True, "previous_default_id": current.id if current else None},
        )
        self.db.commit()
        self.db.refresh(entity)
        return entity

    def deactivate(self, entity_id: int, organization_id: int, updated_by: int) -> SellerLegalEntity:
        entity = self.get_entity(entity_id, organization_id)
        if entity.is_default:
            raise BadRequestException("The default legal entity cannot be deactivated. Set another default first.")
        entity.is_active = False
        entity.updated_by = updated_by
        self.audit.log_no_commit(
            organization_id, updated_by, BillingAuditAction.DELETE, "SellerLegalEntity", entity_id,
        )
        self.db.commit()
        self.db.refresh(entity)
        return entity


def _numbering_audit(entity) -> dict:
    return {"invoice_series_code": entity.invoice_series_code, "credit_note_series_code": entity.credit_note_series_code,
            "numbering_period": entity.numbering_period}


def view_numbering(db, entity) -> dict:
    """The seller's numbering rules as they apply today, with an example number. No document is numbered."""
    from datetime import date

    from app.modules.billing.services import document_numbering as dn

    today = date.today()
    return {
        "entity_id": entity.id, "regime": entity.tax_regime.name,
        "invoice_series_code": dn.series_for(entity, "invoice"), "credit_note_series_code": dn.series_for(entity, "credit_note"),
        "period_rule": entity.numbering_period or "COUNTRY_DEFAULT", "period_key": dn.period_for(entity, today),
        "example_invoice_number": dn.render_number(dn.series_for(entity, "invoice"), dn.period_for(entity, today), 1),
        "applies": entity.tax_regime == EntityTaxRegime.GOVERNED,
        "confirmed_by_tax_lead_at": entity.numbering_confirmed_at,
        "confirmation": "CONFIRMED" if entity.numbering_confirmed_at else "PENDING_TAX_LEAD_CONFIRMATION",
    }


def set_numbering(db, audit, entity_id: int, organization_id: int, updated_by: int, *, invoice_series_code=None,
                  credit_note_series_code=None, numbering_period=None):
    """Configure a seller's numbering (E02-MODEL, decided 9 Dec). Refused once the seller has drawn numbers: a changed
    series or period would silently start a second count. The rules stay PENDING_TAX_LEAD_CONFIRMATION until the Tax
    Lead confirms them (not settable here)."""
    from app.modules.billing.debit_note_models import DocumentNumberSeries
    from app.modules.billing.services import document_numbering as dn

    entity = LegalEntityService(db).get_entity(entity_id, organization_id)
    if db.query(DocumentNumberSeries.id).filter(
            DocumentNumberSeries.organization_id == organization_id, DocumentNumberSeries.seller_entity_id == entity.id,
            DocumentNumberSeries.document_type.in_(("invoice", "credit_note"))).first() is not None:
        raise BadRequestException("This seller has already issued numbered documents, so its series and period "
                                  "can no longer change.")
    changes = {}
    try:
        if invoice_series_code is not None:
            changes["invoice_series_code"] = dn.validate_series(invoice_series_code)
        if credit_note_series_code is not None:
            changes["credit_note_series_code"] = dn.validate_series(credit_note_series_code)
    except ValueError as exc:
        raise BadRequestException(str(exc))
    if numbering_period is not None:
        if numbering_period not in dn.PERIOD_RULES:
            raise BadRequestException(f"numbering_period must be one of {', '.join(dn.PERIOD_RULES)}.")
        changes["numbering_period"] = numbering_period
    if not changes:
        return entity
    old = _numbering_audit(entity)
    for key, value in changes.items():
        setattr(entity, key, value)
    entity.numbering_confirmed_at = None
    entity.updated_by = updated_by
    entity.version = (entity.version or 1) + 1
    for kind in ("invoice", "credit_note"):                 # reject a configuration that cannot render a legal number
        try:
            from datetime import date as _d

            if len(dn.render_number(dn.series_for(entity, kind), dn.period_for(entity, _d.today()), 99999)) > dn.MAX_STATUTORY_LENGTH:
                raise ValueError(f"The {kind.replace('_', ' ')} series gives numbers longer than {dn.MAX_STATUTORY_LENGTH} characters.")
        except ValueError as exc:
            db.rollback()
            raise BadRequestException(str(exc))
    audit.log_no_commit(organization_id, updated_by, BillingAuditAction.UPDATE, "SellerLegalEntity", entity_id,
                        old_values=old, new_values=_numbering_audit(entity))
    db.commit()
    db.refresh(entity)
    return entity
