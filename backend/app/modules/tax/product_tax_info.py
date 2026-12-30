"""What the product page says about tax (items 322 and 323, 30 Dec 2026): whether the product's "price includes tax" differs from the
organization's setting, and, where the company that sells it is on automatic tax or asked to move, the tax code and the published
rate that code gives. Read only: nothing here is used to work out an invoice's tax."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.tax.enums import EntityTaxRegime, PlatformVersionStatus, SupplyCategory, TenantApprovalStatus
from app.modules.tax.models import SellerLegalEntity, TaxRegimeChange

ASKED = ("REQUESTED", "APPROVED", "CONFIRMED")


def includes_tax_default(db: Session, organization_id: int) -> bool:
    """The organization's "New items include tax", as invoice lines read it."""
    from app.modules.billing.services.document_prefs import get_document_prefs

    return bool(get_document_prefs(db, organization_id).tax_inclusive_default)


def asked_to_move(db: Session, entity: SellerLegalEntity) -> bool:
    """A request to move this company to automatic tax is open."""
    from app.modules.tax.tenant_migration import TenantRegimeMigration as M

    return (db.query(M.id).filter(M.organization_id == entity.organization_id, M.seller_entity_id == entity.id,
                                  M.status.in_(ASKED)).first() is not None
            or db.query(TaxRegimeChange.id).filter(
                TaxRegimeChange.organization_id == entity.organization_id, TaxRegimeChange.seller_entity_id == entity.id,
                TaxRegimeChange.status == TenantApprovalStatus.PROPOSED,
                TaxRegimeChange.to_regime == EntityTaxRegime.GOVERNED.name).first() is not None)


def is_automatic(db: Session, entity: SellerLegalEntity) -> bool:
    return entity.tax_regime == EntityTaxRegime.GOVERNED or asked_to_move(db, entity)


def published_rate(db: Session, country: Optional[str], tax_code) -> Optional[dict]:
    """{"rate": "20%", "treatment"} a sale inside the country gets today from the active rules, or None when they give none.
    The rules' own table maps the code's scope to a published row, so nothing is assumed here."""
    from app.modules.tax import engines
    from app.modules.tax.country_setup import COUNTRIES, _refs
    from app.modules.tax.policy_models import TaxRulePackVersion
    from app.modules.tax.rate_format import rate_text
    from app.modules.tax.registry_service import RegistryReadService, jurisdiction_local_today

    if country not in COUNTRIES:
        return None
    where, _tax_type = _refs(db, country)
    if where is None:
        return None
    today = jurisdiction_local_today(where) or date.today()        # Australia spans several time zones, so it has no single "today"
    rows = db.query(TaxRulePackVersion).filter(TaxRulePackVersion.code == COUNTRIES[country]["rule_pack"],
                                               TaxRulePackVersion.status == PlatformVersionStatus.ACTIVE).all()
    active = next((r for r in rows if engines.pack_in_range(r, today)), None)
    pack = engines.rule_pack_class(active.code, active.version) if active is not None else None
    if pack is None or tax_code.supply_category not in pack.supply_categories:
        return None
    scope = (tax_code.registry_product_scope or "").upper()
    treatment = (getattr(pack, "treatments", None) or {"GENERAL": ("STANDARD",)}).get(scope)
    if treatment is None or (tax_code.supply_category == SupplyCategory.DIGITAL and scope not in getattr(pack, "digital_scopes", {scope})):
        return None
    found = [i for i in RegistryReadService(db).lookup_rates(jurisdiction_id=where.id, tax_code=treatment[0], as_of=today)["items"]
             if (i["component_code"], i["product_scope"]) == (pack.component_code, scope)]
    if len(found) != 1:
        return None
    return {"rate": rate_text(Decimal(str(found[0]["rate_percent"]))), "treatment": treatment[0]}


def _seller(db: Session, organization_id: int, product) -> Optional[SellerLegalEntity]:
    """The company that sells it: "Sold by", else the default company."""
    mine = db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == organization_id, SellerLegalEntity.is_active.is_(True))
    chosen = mine.filter(SellerLegalEntity.id == product.sold_by_entity_id).first() if product.sold_by_entity_id else None
    return chosen or mine.filter(SellerLegalEntity.is_default.is_(True)).first()


def _automatic(db: Session, organization_id: int, product, entity: SellerLegalEntity) -> dict:
    from app.modules.tax.auto_quote import uses_provider
    from app.modules.tax.classification_service import ClassificationService
    from app.modules.tax.geo_reference import country_name

    current = ClassificationService(db).current(organization_id, product.id)
    code = current.tax_code if current is not None else None
    country = country_name(entity.country_code) if entity.country_code else None
    out = {"company": entity.display_name or entity.legal_name, "started": entity.tax_regime == EntityTaxRegime.GOVERNED,
           "tax_code": code.code if code else None, "tax_code_name": code.name if code else None, "rate": None, "country": country}
    if code is None:
        return {**out, "text": "Set by automatic tax: no approved tax code yet"}
    if uses_provider(db, organization_id, entity.id):
        return {**out, "text": f"Set by automatic tax: {code.code} → worked out by your tax provider"}
    rate = published_rate(db, entity.country_code, code)
    if rate is None:
        return {**out, "text": f"Set by automatic tax: {code.code} → no published rate for {country or 'this company'} yet"}
    kind = {"EXEMPT": "Exempt", "INPUT_TAXED": "Input-taxed", "GST_FREE": "GST-free", "ZERO_RATED": "Zero-rated"}.get(rate["treatment"])
    return {**out, "rate": rate["rate"], "text": f"Set by automatic tax: {code.code} → {f'{kind}, ' if kind else ''}{rate['rate']} {country}"}


def view(db: Session, organization_id: int, product) -> dict:
    default = includes_tax_default(db, organization_id)
    entity = _seller(db, organization_id, product)
    automatic = _automatic(db, organization_id, product, entity) if entity is not None and is_automatic(db, entity) else None
    # Without "Sold by", another company on manual tax can still sell it with the typed rate.
    others = [] if automatic is None or product.sold_by_entity_id == entity.id else db.query(SellerLegalEntity).filter(
        SellerLegalEntity.organization_id == organization_id, SellerLegalEntity.is_active.is_(True), SellerLegalEntity.id != entity.id).all()
    return {"price_includes_tax_default": default, "price_includes_tax_differs": bool(product.tax_inclusive) != default,
            "automatic_tax": automatic, "manual_rate_used": automatic is None or any(not is_automatic(db, e) for e in others)}
