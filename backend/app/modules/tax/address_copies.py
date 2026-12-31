"""Item 346: the organization keeps its address in more than one place, and a change in one does not reach the others.

  * the company (seller legal entity): printed on its invoices;
  * My Organization: the organization's own profile, used on Zoiko's invoices to the organization. Never on a customer's invoice;
  * Billing Settings: printed when the company has no street address or enters its tax by hand, and on a receipt no company is known for.

This compares the default company, the organization's own, with the other two. A further company may be somewhere else, so it is never
compared. Copying is one click by an Org Admin, one place at a time, each with its own audit row. Issued invoices keep
their amounts and tax; a PDF is drawn again each time, so it shows the address of that day."""
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.tax.enums import EntityTaxRegime
from app.modules.tax.geo_reference import country_name, subdivision_names
from app.modules.tax.models import SellerLegalEntity
from app.modules.tax.number_check import _words

ORGANIZATION, SETTINGS = "organization", "billing_settings"


def _text(value) -> str:
    return str(value or "").strip()


def _shape(street, line2, city, state, postcode, country) -> dict:
    return {"address_line1": _text(street), "address_line2": _text(line2), "city": _text(city), "state": _text(state),
            "postal_code": _text(postcode), "country": _text(country)}


def _line(a: dict) -> Optional[str]:
    from app.modules.billing.services.printed_address import one_line

    if not any(a[k] for k in ("address_line1", "address_line2", "city", "postal_code")):
        return None
    return one_line(a["address_line1"], a["address_line2"], a["city"], a["state"], a["postal_code"], a["country"])


def _key(a: dict) -> tuple:
    """Street, town and postcode without case, punctuation or a part that is typed twice ("1 High St, Leeds" + "Leeds")."""
    from app.modules.billing.services.printed_address import tidy

    t = tidy(a["address_line1"], a["address_line2"], a["city"], a["state"], a["postal_code"], a["country"])
    return tuple("".join(_words(v)) for v in (f"{t['address_line1'] or ''} {t['address_line2'] or ''}", t["city"], t["postal_code"]))


def _company(e: SellerLegalEntity) -> dict:
    code = (e.subdivision_code or "").split("-")[-1]
    return _shape(e.address_line1, e.address_line2, e.city, subdivision_names(e.country_code).get(code, code) if code else "", e.postal_code,
                  country_name(e.country_code))


def _sources(db: Session, organization_id: int):
    from app.modules.billing.models import BillingConfiguration
    from app.modules.organizations.models import Organization

    entity = db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == organization_id, SellerLegalEntity.is_default.is_(True),
                                                SellerLegalEntity.is_active.is_(True)).first()
    return (entity, db.query(Organization).filter(Organization.id == organization_id).first(),
            db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == organization_id).first())


def _same_country(typed: str, code: str) -> bool:
    from app.modules.auth.country_currency import resolve_country_code

    return not typed or (resolve_country_code(typed) or typed.upper()) == code


def view(db: Session, organization_id: int) -> dict:
    """The places whose address differs from the company's; {"places": []} when there is nothing to say. Read only."""
    entity, org, cfg = _sources(db, organization_id)
    if entity is None or not (_text(entity.address_line1) and _text(entity.city)):
        return {"entity_id": None, "company": None, "address": None, "places": []}
    ours = _company(entity)
    governed = entity.tax_regime == EntityTaxRegime.GOVERNED
    kept = []
    if org is not None:
        kept.append((ORGANIZATION, "My Organization", _shape(org.address, None, org.city, org.state, org.postal_code, org.country),
                     "Zoiko's invoices to you use it. Your customers' invoices do not print it."))
    if cfg is not None:
        kept.append((SETTINGS, "Billing Settings", _shape(cfg.address_line1, cfg.address_line2, cfg.city, cfg.state, cfg.postal_code, cfg.country),
                     "Customer invoices print the company's address. A receipt that belongs to no single company prints this one." if governed else
                     "While you enter tax by hand, customer invoices can print this one, also an issued invoice that is opened again."))
    places = []
    for key, label, theirs, used in kept:
        same_country = _same_country(theirs["country"], entity.country_code)
        if _key(theirs) == _key(ours) and same_country:
            continue
        places.append({"place": key, "label": label, "address": _line(theirs), "used": used, "can_copy": same_country})
    return {"entity_id": entity.id, "company": entity.legal_name, "address": _line(ours), "places": places}


def copy(db: Session, organization_id: int, actor_id: int, *, place: str, shown: str, current: Optional[str]) -> dict:
    """Write the company's address in one place. `shown` and `current` are the two addresses the person saw: if either has changed since,
    nothing is saved."""
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService

    now = view(db, organization_id)
    found = next((p for p in now["places"] if p["place"] == place), None)
    if found is None or now["address"] != shown or (found["address"] or None) != (current or None):
        raise BadRequestException("One of the addresses has changed. Reload the page and look again.")
    if not found["can_copy"]:
        raise BadRequestException(f"{found['label']} is in another country. Change it there with Edit.")
    entity, org, cfg = _sources(db, organization_id)
    row = org if place == ORGANIZATION else cfg
    if row is None:
        raise NotFoundException("Organization", organization_id)
    a = {k: v or None for k, v in _company(entity).items()}
    new = {"city": a["city"], "state": a["state"], "postal_code": a["postal_code"]}
    if place == ORGANIZATION:
        new["address"] = ", ".join(filter(None, (a["address_line1"], a["address_line2"])))
    else:
        new.update(address_line1=a["address_line1"], address_line2=a["address_line2"])
    old = {k: getattr(row, k) for k in new}
    changed = {k: v for k, v in new.items() if (old[k] or None) != v}
    for k, v in changed.items():
        setattr(row, k, v)
    if place == SETTINGS:
        row.updated_by = actor_id
    BillingAuditService(db).log_no_commit(
        organization_id, actor_id, BillingAuditAction.UPDATE, "Organization" if place == ORGANIZATION else "BillingConfiguration", row.id,
        old_values={k: old[k] for k in changed}, new_values={**changed, "note": f"The address of {entity.legal_name}, copied from its company record."})
    db.commit()
    return view(db, organization_id)
