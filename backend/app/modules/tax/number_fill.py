"""The tax number is typed once, in the registration (item 319). When a registration of the company's own country takes effect, its
number becomes the company's Primary tax ID, which invoices print, and for the default company the organization's Tax ID too.
While it is that number it is read-only there. A different number somebody typed by hand is never overwritten (D-UKD-5)."""
import re
from typing import Optional

from sqlalchemy.orm import Session, object_session

from app.core.exceptions import BadRequestException
from app.modules.tax.enums import RegistrationStatus
from app.modules.tax.models import EntityTaxRegistration as Reg, SellerLegalEntity

READ_ONLY = "This number comes from the company's registration. To change it, end that registration in Tax governance > Registrations and record the new one."


def _key(number: Optional[str], country: Optional[str]) -> str:
    text = re.sub(r"[^A-Z0-9]", "", (number or "").upper())
    return text[2:] if country == "GB" and text.startswith("GB") else text


def _own(db: Session, entity: SellerLegalEntity) -> list:
    """The whole-country registrations of the company's own country (a state's registration is not the company's number)."""
    if not entity.country_code:
        return []
    return db.query(Reg).filter(Reg.organization_id == entity.organization_id, Reg.seller_entity_id == entity.id,
                                Reg.country_code == entity.country_code, Reg.subdivision_code.is_(None)).all()


def _is_registered(db: Session, entity: Optional[SellerLegalEntity], number: Optional[str]) -> bool:
    key = _key(number, entity.country_code) if entity is not None else ""
    return bool(key) and any(r.status == RegistrationStatus.ACTIVE and _key(r.registration_number, entity.country_code) == key
                             for r in _own(db, entity))


def from_registration(entity: SellerLegalEntity) -> bool:
    db = object_session(entity)
    return db is not None and _is_registered(db, entity, entity.primary_tax_id)


def _default_entity(db: Session, organization_id: int):
    return db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == organization_id,
                                              SellerLegalEntity.is_default.is_(True)).first()


def organization_state(db: Session, org) -> dict:
    """What My Organization shows beside the Tax ID."""
    waiting = any(state != "rejected" for (state,) in db.query(Reg.check_state).filter(
        Reg.organization_id == org.id, Reg.status == RegistrationStatus.PENDING))
    return {"tax_no_from_registration": _is_registered(db, _default_entity(db, org.id), org.tax_no),
            "tax_registration_waiting": waiting}


def refuse_change(is_from_registration: bool) -> None:
    if is_from_registration:
        raise BadRequestException(READ_ONLY)


def fill(db: Session, row: Reg, actor_id: Optional[int]) -> None:
    """Flush-only: part of the transaction that made the registration effective."""
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.billing.utils.country_tax_profiles import get_country_tax_profile
    from app.modules.organizations.models import Organization
    from app.modules.tax.country_setup import check_number
    from app.modules.tax.identifier_crypto import mask_or_none

    entity = db.get(SellerLegalEntity, row.seller_entity_id)
    country = entity.country_code if entity is not None else None
    if row.status != RegistrationStatus.ACTIVE or not country or row.country_code != country or row.subdivision_code:
        return
    number = (row.registration_number or "").strip()
    if country in ("GB", "AU"):
        try:
            number = check_number(country, number)
        except BadRequestException:
            pass                                        # recorded as it was typed and approved
    earlier = {_key(r.registration_number, country) for r in _own(db, entity)}
    audit = BillingAuditService(db)

    def replaceable(current):
        return not (current or "").strip() or _key(current, country) in earlier

    before = entity.primary_tax_id
    if replaceable(entity.primary_tax_id):
        profile = get_country_tax_profile(country)
        kind = "ABN" if country == "AU" else (profile.tax_id_label if profile else None) or entity.primary_tax_id_type
        if (entity.primary_tax_id, entity.primary_tax_id_type) != (number, kind):
            old = entity.primary_tax_id
            entity.primary_tax_id, entity.primary_tax_id_type = number, kind
            entity.version, entity.updated_by = (entity.version or 1) + 1, actor_id
            audit.log_no_commit(entity.organization_id, actor_id, BillingAuditAction.UPDATE, "SellerLegalEntity", entity.id,
                                old_values={"primary_tax_id": mask_or_none(old)},
                                new_values={"primary_tax_id": mask_or_none(number), "source": "registration", "registration_id": row.id})
    if entity.is_default:
        org = db.get(Organization, entity.organization_id)
        if org is not None and org.tax_no != number and replaceable(org.tax_no):
            old, org.tax_no = org.tax_no, number
            audit.log_no_commit(org.id, actor_id, BillingAuditAction.UPDATE, "Organization", org.id,
                                old_values={"tax_no": mask_or_none(old)},
                                new_values={"tax_no": mask_or_none(number), "source": "registration", "registration_id": row.id})
        if entity.primary_tax_id == number and before != number:                        # item 382: Billing Settings has the same number
            from app.modules.organizations import company_details

            if company_details.follow(db, entity.organization_id, actor_id, company_details.COMPANY, {"primary_tax_id": before}, {"primary_tax_id": number},
                                      entity_id=entity.id):
                audit.log_no_commit(entity.organization_id, actor_id, BillingAuditAction.UPDATE, "BillingConfiguration", None,
                                    new_values={"tax_number": mask_or_none(number), "source": "registration", "registration_id": row.id})
    db.flush()
