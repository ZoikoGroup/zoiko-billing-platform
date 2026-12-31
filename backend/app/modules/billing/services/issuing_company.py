"""The company that issues a document (28 Dec 2026, items 77 and 82).

An organization can have several companies (seller legal entities). A customer must see the company that bills them, not the
organization: on the PDF, in the email and on the public page. Billing Settings holds one set of details, those of the
organization's own (default) company, so this module puts the issuing company's details over them:

  * a further company (not the default), or any company on governed tax: its name (the legal name on governed tax), address and tax number;
  * the default company on manual tax: Billing Settings as before (that is where its details are kept).

Read-only. Nothing is stored: an issued invoice's record, amounts and tax are never touched.
"""
from typing import Any, Optional

from sqlalchemy.orm import Session, object_session

from app.core.exceptions import BadRequestException


TAX_NAMES = {"GB": "VAT", "AU": "GST"}


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def check_own_company(db: Session, organization_id: int, entity_id: Optional[int]) -> None:
    """"Sold by" / "Billed by" must be one of this organization's own active companies. None is allowed (not chosen)."""
    if entity_id is None:
        return
    from app.modules.tax.models import SellerLegalEntity

    if db.query(SellerLegalEntity.id).filter(SellerLegalEntity.id == entity_id,
                                             SellerLegalEntity.organization_id == organization_id,
                                             SellerLegalEntity.is_active.is_(True)).first() is None:
        raise BadRequestException("Choose one of your organization's own active companies.")


def issuing_entity(db: Optional[Session], organization_id: Optional[int], document):
    """The company whose details replace Billing Settings on this document, or None to keep Billing Settings."""
    from app.modules.billing.services import issued_details

    saved = issued_details.of(db, document)
    if saved is not None:                       # item 358: the company as it was when the document was issued
        return saved.entity if _replaces_settings(saved.entity) else None
    organization_id = organization_id or getattr(document, "organization_id", None)
    if db is None:
        try:
            db = object_session(document)
        except Exception:  # noqa: BLE001 - a plain object (preview, test) has no session
            db = None
    if db is None or not organization_id:
        return None
    from app.modules.billing.services.document_identifiers import _invoice_seller_entity_id
    from app.modules.tax.models import SellerLegalEntity

    entity_id = _invoice_seller_entity_id(db, organization_id, document)
    if not isinstance(entity_id, int):
        return None
    entity = db.query(SellerLegalEntity).filter(SellerLegalEntity.id == entity_id,
                                                SellerLegalEntity.organization_id == organization_id).first()
    return entity if _replaces_settings(entity) else None


def _replaces_settings(entity) -> bool:
    from app.modules.tax.enums import EntityTaxRegime

    return entity is not None and not (entity.is_default and entity.tax_regime != EntityTaxRegime.GOVERNED)


def _country_name(code: Any) -> str:
    from app.modules.billing.services.uk_vat_document import _country_name as name

    return name(_clean(code).upper())


def _heading_name(entity) -> str:
    """A company on governed tax: always its legal name, the name on its tax documents (item 100). Its display name can be
    anything typed at sign-up ("NA"). A manual-tax company: its own trading name, else its legal name. The default company's record starts with the organization's
    name as its display name; that is not a trading name once the legal name says something else."""
    display, legal = _clean(entity.display_name), _clean(entity.legal_name)
    from app.modules.tax.enums import EntityTaxRegime

    if legal and entity.tax_regime == EntityTaxRegime.GOVERNED:
        return legal
    if not display or display == legal or not legal:
        return display or legal
    row = getattr(entity, "organization_names", None)              # saved with an issued document
    if row is None:
        from app.modules.organizations.models import Organization

        db = object_session(entity)
        row = db.query(Organization.organization_name, Organization.display_name).filter(
            Organization.id == entity.organization_id).first() if db is not None else None
    return legal if row and display in {_clean(row[0]), _clean(row[1])} else display


def _details(entity) -> dict:
    """The issuing company's own values, under Billing Settings' field names. A further company never falls back to the
    organization's address or tax numbers: they belong to another company."""
    label = _clean(entity.primary_tax_id_type)
    number = _clean(entity.primary_tax_id) or None
    kind = label.upper()
    out = {"company_name": _heading_name(entity), "legal_name": _clean(entity.legal_name)}
    if _clean(entity.address_line1) or not entity.is_default:
        out.update(address_line1=entity.address_line1, address_line2=entity.address_line2, city=entity.city, state=None,
                   postal_code=entity.postal_code, country=_country_name(entity.country_code) or None)
    if number or not entity.is_default:
        gst = number if "GST" in kind else None
        vat = number if number and not gst and ("VAT" in kind or (not kind and entity.country_code == "GB")) else None
        out.update(gst_number=gst, vat_number=vat, pan_number=None, tin_number=None, tax_number=number,
                   tax_id_label=label or None)
    if _clean(entity.registration_number) or not entity.is_default:
        out["business_registration_number"] = _clean(entity.registration_number) or None
    if not entity.is_default:      # never the organization's phone, email and website
        out.update(dict.fromkeys(("billing_phone", "phone", "billing_email", "support_email", "email", "website")))
    if _clean(entity.contact_email):
        out.update(dict.fromkeys(("billing_email", "support_email", "email"), _clean(entity.contact_email)))
    if _clean(entity.contact_phone):
        out.update(dict.fromkeys(("billing_phone", "phone"), _clean(entity.contact_phone)))
    return out


class _IssuerConfig:
    """Billing Settings with the issuing company's details over them; everything else reads through."""

    def __init__(self, base, over: dict):
        self._base, self._over = base, over

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self._over:
            return self._over[name]
        return getattr(self._base, name)


def issuing_config(db: Optional[Session], document, org_config):
    """What a PDF prints in its heading, seller block and footer."""
    if isinstance(org_config, _IssuerConfig):
        return org_config
    from app.modules.billing.services import issued_details
    from app.modules.billing.services.printed_address import tidy_config

    org_config = issued_details.config(db, document, org_config)          # item 358: as they were when it was issued

    entity = issuing_entity(db, getattr(org_config, "organization_id", None), document)
    config = org_config if entity is None else _IssuerConfig(org_config, _details(entity))
    address = tidy_config(document, config)                               # item 275: no part of the address twice
    if not address:
        return config
    return _IssuerConfig(org_config, {**(config._over if entity is not None else {}), **address})


def issuer_branding(db: Optional[Session], organization_id: Optional[int], document) -> dict:
    """What a customer email and the public page show: {} = the organization's own Billing Settings."""
    from app.modules.billing.services import issued_details

    saved = issued_details.of(db, document)
    entity = issuing_entity(db, organization_id, document)
    if saved is None:
        return _entity_branding(entity) if entity is not None else {}
    # Item 358: every line as it was at issue. Only a reply goes to the address in use today.
    from app.services.email_service import branding_of

    names = saved.organization
    settings = issued_details.config(db, document, None)
    return {**branding_of(settings, settings.company_name or names.organization_name or names.display_name),
            **(_entity_branding(entity) if entity is not None else {}),
            "reply_to_email": _reply_address_today(db, organization_id or document.organization_id, document)}


def _reply_address_today(db: Optional[Session], organization_id: int, document) -> str:
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from app.modules.billing.services.uk_vat_document import _entity

    db = db or object_session(document)
    entity = _entity(db, organization_id, document, live=True)
    own = _clean(entity.contact_email) if _replaces_settings(entity) else ""
    settings = BillingConfigurationService(db).get_configuration(organization_id)
    return own or settings.support_email or settings.billing_email or ""


def _entity_branding(entity) -> dict:
    d = _details(entity)
    legal = d["legal_name"] or d["company_name"]
    numbers = [f"company registration no. {entity.registration_number}"] if _clean(entity.registration_number) else []
    if _clean(entity.primary_tax_id):
        kind = _clean(entity.primary_tax_id_type).upper()
        word = "ABN" if "ABN" in kind else "GST" if "GST" in kind else "VAT" if "VAT" in kind or entity.country_code == "GB" else "Tax"
        numbers.append(f"{word} no. {_clean(entity.primary_tax_id)}")
    out = {"company_name": d["company_name"], "legal_entity": legal + (f" — {', '.join(numbers)}" if numbers else "")}
    if "address_line1" in d:
        from app.modules.billing.services.printed_address import one_line

        out["billing_address"] = one_line(d["address_line1"], d["address_line2"], d["city"], None, d["postal_code"], d["country"])
    # the short emails (credit note, receipt, reminder...) have no company block: they print this one line
    out["issuer_line"] = ", ".join(_clean(v) for v in (out["legal_entity"], out.get("billing_address")) if _clean(v))
    # Its own contact details, or none. With no email of its own nothing is printed, and a reply still goes to the
    # organization's address (email_service).
    out.update({k: _clean(d[k]) for k in ("support_email", "billing_phone", "website") if k in d})
    # What the tax is called in this company's emails and public page (item 88); other countries keep the Billing Settings label
    out["tax_name"] = TAX_NAMES.get(_clean(entity.country_code).upper(), "")
    return out


def payment_issuer_branding(db: Optional[Session], organization_id: int, payment) -> dict:
    """issuer_branding() for a payment receipt. A payment is recorded before it is put against an invoice, so the company is
    the one that issued every open invoice of this customer (in the payment's currency), else the customer's "Billed by"
    company. When neither says, {} = Billing Settings, as before: a company is never guessed between two."""
    from types import SimpleNamespace

    from app.modules.billing.models import BillingCustomer, Invoice, InvoiceStatus
    from app.modules.tax.models import SellerLegalEntity

    default_id = (db.query(SellerLegalEntity.id).filter(SellerLegalEntity.organization_id == organization_id,
                                                        SellerLegalEntity.is_default.is_(True)).scalar())
    sellers = {seller or default_id for (seller,) in db.query(Invoice.seller_entity_id).filter(
        Invoice.organization_id == organization_id, Invoice.customer_id == payment.customer_id,
        Invoice.currency == payment.currency, Invoice.deleted_at.is_(None),
        Invoice.status.in_([InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE])).distinct()}
    if len(sellers) == 1:
        entity_id = sellers.pop()
    else:
        entity_id = db.query(BillingCustomer.billed_by_entity_id).filter(
            BillingCustomer.id == payment.customer_id, BillingCustomer.organization_id == organization_id).scalar()
    return issuer_branding(db, organization_id, SimpleNamespace(seller_entity_id=entity_id)) if entity_id else {}
