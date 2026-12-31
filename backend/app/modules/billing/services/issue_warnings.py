"""What somebody should see before an invoice is issued or emailed (items 365 to 367, 31 Dec 2026). It only reads: nothing is blocked,
changed or approved here."""
from types import SimpleNamespace
from typing import Iterable, List, Optional

from sqlalchemy.orm import Session

COMPANIES, SETTINGS, PRODUCTS = "/billing/tax/governance/entities", "/billing/settings", "/billing/products"


def _names(names: List[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _is_indian(entity, config) -> bool:
    from app.modules.auth.country_currency import resolve_country_code

    country = (entity.country_code if entity is not None else None) or getattr(config, "country", None) or ""
    return bool(country) and resolve_country_code(country) == "IN"


def for_document(db: Session, organization_id: int, document, product_ids: Iterable[Optional[int]] = (), issuing: bool = True) -> List[dict]:
    """[{key, text, link, button}]. `issuing` False: the invoice is issued already, only what matters for sending it again."""
    from app.modules.billing.models import Product
    from app.modules.billing.services import issuing_company as ic
    from app.modules.billing.services.line_codes import product_codes
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from app.modules.billing.services.uk_vat_document import _entity

    product_ids = [i or None for i in product_ids]
    config = BillingConfigurationService(db).get_configuration(organization_id)
    entity = _entity(db, organization_id, document, live=True)
    out: List[dict] = []
    if issuing:
        typed = ic.placeholder_name(entity, config)
        if typed:
            own = entity is not None and ic._replaces_settings(entity)
            out.append({"key": "name", "text": f'Company name looks like a placeholder ("{typed}"). Put the real name in before you issue this invoice.',
                        "link": COMPANIES if own else SETTINGS, "button": "Correct the name"})
        if _is_indian(entity, config):
            ids = list(dict.fromkeys(i for i in product_ids if i is not None))
            codes = product_codes(db, organization_id, ids)
            missing = [i for i in ids if i in codes and not codes[i]["hsn"]]
            by_hand = any(i is None or i not in codes for i in product_ids)      # typed without a product: nothing to read a code from
            if missing:
                names = dict(db.query(Product.id, Product.name).filter(Product.organization_id == organization_id, Product.id.in_(missing)))
                out.append({"key": "hsn", "text": f'No HSN/SAC code for {_names([names[i] for i in missing])}. The invoice will show "—". '
                                                  "Type the code in the product's GST / VAT Group box, or on its tax code.",
                            "link": PRODUCTS, "button": "Open products"})
            elif by_hand:
                out.append({"key": "hsn", "text": 'A line has no product, so it has no HSN/SAC code. The invoice will show "—". '
                                                  "Pick a product that has a code.", "link": PRODUCTS, "button": "Open products"})
    if not ic.billing_email(entity, config):
        fallback = (config.billing_email or config.support_email or "").strip()
        out.append({"key": "reply", "text": "This company has no billing email. " + (
                        f"If a customer replies to the invoice email, it goes to {fallback}." if fallback else
                        "If a customer replies to the invoice email, it goes to Zoiko, not to you."),
                    "link": SETTINGS if entity is None or entity.is_default else COMPANIES, "button": "Add the billing email"})
    return out


def before_saving(db: Session, organization_id: int, seller_entity_id: Optional[int], product_ids: Iterable[int]) -> List[dict]:
    """For the invoice wizard, before there is an invoice. Without a company: the organization's default one."""
    draft = SimpleNamespace(organization_id=organization_id, seller_entity_id=seller_entity_id)
    return for_document(db, organization_id, draft, product_ids)
