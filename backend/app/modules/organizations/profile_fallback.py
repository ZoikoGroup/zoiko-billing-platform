"""
modules/organizations/profile_fallback.py
-----------------------------------------
Super-admin read of an organization's identity.

The tenant can enter its company identity in three places:

  * Organization (Organization page -> PUT /organizations/me)
  * BillingConfiguration (Billing Settings -> company name, address,
    business registration / GST / VAT / PAN / TIN numbers)
  * the default SellerLegalEntity (Tax -> legal entities)

Most tenants only ever fill in Billing Settings, so the Organization columns
the super-admin "Organization Identity" card reads stay empty. This module
composes the identity for that read: a non-empty Organization column always
wins; otherwise legal identity (names, registration number) comes from the
default legal entity before the billing configuration, and contact / address
data from the billing configuration before the legal entity.

Read-only: nothing is seeded or written (no get_configuration(), which can
seed + commit). Tax and encrypted registration identifiers are only ever
returned MASKED (last 4).
"""
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from app.modules.tax.identifier_crypto import mask_identifier


def _clean(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _first(*values: Any) -> Optional[str]:
    for value in values:
        cleaned = _clean(value)
        if cleaned:
            return cleaned
    return None


def _short_label(label: Optional[str]) -> Optional[str]:
    """'EIN (Employer Identification Number)' -> 'EIN'; 'GSTIN' -> 'GSTIN'."""
    label = _clean(label)
    if not label:
        return None
    head = label.split(" (", 1)[0].strip()
    return head or label


def _load_sources(db: Session, organization_id: int) -> Tuple[Any, Any]:
    from app.modules.billing.models import BillingConfiguration
    from app.modules.tax.models import SellerLegalEntity

    config = (
        db.query(BillingConfiguration)
        .filter(BillingConfiguration.organization_id == organization_id)
        .first()
    )
    entity = (
        db.query(SellerLegalEntity)
        .filter(
            SellerLegalEntity.organization_id == organization_id,
            SellerLegalEntity.is_default.is_(True),
        )
        .first()
    )
    return config, entity


def _resolve_tax_number(org, config, entity) -> Tuple[Optional[str], Optional[str]]:
    """(plaintext tax identifier, label) -- the caller masks the value."""
    from app.modules.billing.utils.country_tax_profiles import get_country_tax_profile

    country = _first(getattr(org, "country", None), getattr(config, "country", None))
    profile = get_country_tax_profile(country)
    profile_label = profile.tax_id_label if profile else None
    configured_label = _clean(getattr(config, "tax_id_label", None)) if config is not None else None
    generic_label = _short_label(configured_label or profile_label)

    org_tax = _clean(getattr(org, "tax_no", None))
    if org_tax:
        return org_tax, generic_label

    if config is not None:
        generic = _clean(getattr(config, "tax_number", None))
        if generic:
            return generic, generic_label

        is_india = bool(profile and profile.country_code == "IN")
        typed = {
            "gst_number": "GSTIN" if is_india else "GST number",
            "vat_number": "VAT number",
            "tin_number": "TIN",
            "pan_number": "PAN",
        }
        # The identifier the country's tax system actually uses comes first.
        if is_india:
            order = ["gst_number", "pan_number", "vat_number", "tin_number"]
        elif profile and profile.tax_system == "VAT":
            order = ["vat_number", "tin_number", "gst_number", "pan_number"]
        elif profile and profile.tax_system == "GST":
            order = ["gst_number", "tin_number", "vat_number", "pan_number"]
        else:
            order = ["tin_number", "vat_number", "gst_number", "pan_number"]
        for field in order:
            value = _clean(getattr(config, field, None))
            if value:
                return value, typed[field]

    if entity is not None:
        primary = _clean(getattr(entity, "primary_tax_id", None))
        if primary:
            return primary, _short_label(getattr(entity, "primary_tax_id_type", None)) or generic_label

    return None, generic_label


def compose_super_admin_profile(db: Session, org) -> Dict[str, Any]:
    """OrganizationResponse-shaped dict for the super-admin organization read,
    with empty identity columns filled from the tenant's own entries elsewhere.

    ``tax_no`` is returned in plaintext here only because OrganizationResponse
    masks it in its validator; every other identifier taken from an encrypted
    column is masked before it leaves this function.
    """
    from app.modules.organizations.schemas import OrganizationResponse

    config, entity = _load_sources(db, org.id)
    data = {name: getattr(org, name, None) for name in OrganizationResponse.model_fields if hasattr(org, name)}

    def cfg(attr):
        return getattr(config, attr, None) if config is not None else None

    def ent(attr):
        return getattr(entity, attr, None) if entity is not None else None

    data["display_name"] = _first(org.display_name, ent("display_name"), cfg("company_name"))
    data["legal_name"] = _first(org.legal_name, ent("legal_name"), cfg("company_name"))
    data["address"] = _first(
        org.address,
        ", ".join(p for p in (_clean(cfg("address_line1")), _clean(cfg("address_line2"))) if p) or None,
        ", ".join(p for p in (_clean(ent("address_line1")), _clean(ent("address_line2"))) if p) or None,
    )
    data["city"] = _first(org.city, cfg("city"), ent("city"))
    data["state"] = _first(org.state, cfg("state"))
    data["postal_code"] = _first(org.postal_code, cfg("postal_code"), ent("postal_code"))
    data["email"] = _first(org.email, cfg("billing_email"))
    data["phone"] = _first(org.phone, cfg("billing_phone"))
    data["website"] = _first(org.website, cfg("website"))

    # Registration number: the Organization / legal-entity columns are plain
    # text (and already returned unmasked by their own APIs); the billing
    # configuration's copy is encrypted at rest and masked everywhere else,
    # so it is masked here too.
    registration = _first(org.registration_number, ent("registration_number"))
    if registration is None:
        brn = _clean(cfg("business_registration_number"))
        registration = mask_identifier(brn) if brn else None
    data["registration_number"] = registration

    tax_value, tax_label = _resolve_tax_number(org, config, entity)
    data["tax_no"] = tax_value          # masked by OrganizationResponse._mask_tax_no
    data["tax_no_label"] = tax_label
    return data
