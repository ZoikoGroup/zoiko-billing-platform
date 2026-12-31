"""Australian GST document facts (Australia pilot, 28 Dec 2026). DRAFT for the Tax Lead.

The Australian side of ``uk_vat_document``: who the seller is (ABN, GST registration), how the buyer's number is labelled,
and what must be present before an Australian tax invoice is issued. Read-only; every query is scoped by organization_id
and a tax number is never logged. Sources (quotes and pages in docs/tax-implementation/AU_TAX_INVOICE_CHECK.md):
GST Act s 29-70(1) (AU-10), ATO "What your tax invoice needs to include" (AU-03 pp.3-4), ABN check digits (AU-09).

An Australian document gets the GST layout when the seller's country is AU, it has a valid ABN, and it is a GST seller:
on governed tax, with an active AU GST registration, with a GST number in the billing configuration, or charging tax on
this document. An AU business that does none of these keeps the normal layout.

Issuing is refused only for a company on automatic Australian GST (``on_automatic_gst``). A company that types its tax by
hand sees the same message as a warning and can still issue (Tax Lead decision C1, 28 Dec 2026).

On automatic GST the ABN must also be the one of the company's GST registration. A missing address only warns: the Act and
the ATO ask for the seller's identity and ABN, not its address (Tax Lead decisions, 29 Dec 2026).
"""
import re
from decimal import Decimal
from typing import Any, List, Optional

from sqlalchemy.orm import Session

#: "Tax invoices for sales of $1,000 or more also need to show the buyer's identity or ABN." (AU-03 p.4; s 29-70(1)(c)(ii)).
BUYER_IDENTITY_FROM = Decimal("1000")

MISSING_ABN = ("Add a valid ABN (11 digits) for the company that issues this invoice — an Australian tax invoice must "
               "show the seller's ABN")
MISSING_SELLER_NAME = "Add the seller's name — required on an Australian tax invoice"
MISSING_BUYER = ("Add the customer's name or ABN — required on an Australian tax invoice of $1,000 or more")
MISSING_REASON = ("Give a short reason for the adjustment (at least two words), e.g. 'Price corrected'. "
                  "Australian adjustment notes must show it.")
WRONG_ABN = ("The ABN of the company that issues this invoice is not the one in its approved Australian GST registration for "
             "the tax date. Correct the company's ABN, or its GST registration, before issuing")
MISSING_ADDRESS = "Add the address of the company that issues this invoice, so your customer can see who it is from"
MISSING_DESCRIPTION = "Add a description to every line — required on an Australian tax invoice"


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def valid_abn(value: Any) -> Optional[str]:
    """The 11 digits when the value is an ABN with correct check digits (AU-09), else None. Never looked up."""
    from app.modules.tax.verification_services import check_abn

    digits = re.sub(r"[\s\-]", "", _clean(value))
    return digits if check_abn(digits) else None


def format_abn(digits: str) -> str:
    """'51824753556' -> '51 824 753 556', the way the ABR page writes it (AU-09 p.1)."""
    return f"{digits[:2]} {digits[2:5]} {digits[5:8]} {digits[8:]}"


def _config_speaks_for(entity, org_config) -> bool:
    """The billing configuration's numbers belong to this seller only when there is no separate seller entity, or it is
    the default one, and the configuration itself is Australian: another company's ABN is never printed."""
    from app.modules.billing.services.uk_vat_document import _config_country

    return (entity is None or bool(getattr(entity, "is_default", False))) and _config_country(org_config) == "AU"


def seller_abn(entity, org_config) -> Optional[str]:
    values = [getattr(entity, "primary_tax_id", None)]
    if _config_speaks_for(entity, org_config):
        values += [getattr(org_config, f, None) for f in ("business_registration_number", "gst_number", "tax_number")]
    found = next((a for a in map(valid_abn, values) if a), None)
    return format_abn(found) if found else None


def is_gst_seller(db: Optional[Session], organization_id: Optional[int], entity, org_config, document) -> bool:
    if Decimal(str(getattr(document, "tax_amount", None) or 0)) != 0:
        return True
    if _config_speaks_for(entity, org_config) and _clean(getattr(org_config, "gst_number", None)):
        return True
    if entity is None:
        return False
    from app.modules.tax.enums import EntityTaxRegime

    if getattr(entity, "tax_regime", None) == EntityTaxRegime.GOVERNED:
        return True
    saved = getattr(entity, "gst_registered", None)            # saved with an issued document (item 358)
    return saved if isinstance(saved, bool) else registered_for_gst(db, organization_id, entity)


def registered_for_gst(db: Optional[Session], organization_id: Optional[int], entity) -> bool:
    if db is None or not organization_id:
        return False
    from app.modules.tax.enums import RegistrationStatus
    from app.modules.tax.models import EntityTaxRegistration as Reg
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    return (db.query(Reg.id).join(TaxJurisdiction, TaxJurisdiction.id == Reg.jurisdiction_id)
            .join(TaxTypeDefinition, TaxTypeDefinition.id == Reg.tax_type_id)
            .filter(Reg.organization_id == organization_id, Reg.seller_entity_id == entity.id,
                    Reg.status == RegistrationStatus.ACTIVE, TaxJurisdiction.country_code == "AU",
                    TaxTypeDefinition.code == "GST").first()) is not None


def on_automatic_gst(db: Optional[Session], organization_id: Optional[int], entity) -> bool:
    """The seller is on governed tax, or has an approved Australian GST activation."""
    if entity is None or db is None or not organization_id:
        return False
    from app.modules.tax.enums import EntityTaxRegime, TenantApprovalStatus
    from app.modules.tax.models import EntityTaxActivation as Act
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    if getattr(entity, "tax_regime", None) == EntityTaxRegime.GOVERNED:
        return True
    return (db.query(Act.id).join(TaxJurisdiction, TaxJurisdiction.id == Act.jurisdiction_id)
            .join(TaxTypeDefinition, TaxTypeDefinition.id == Act.tax_type_id)
            .filter(Act.organization_id == organization_id, Act.seller_entity_id == entity.id,
                    Act.status == TenantApprovalStatus.APPROVED, TaxJurisdiction.country_code == "AU",
                    TaxTypeDefinition.code == "GST").first()) is not None


def buyer_number_line(value: Any, fallback: str) -> str:
    abn = valid_abn(value)
    return f"ABN {format_abn(abn)}" if abn else f"{fallback} {_clean(value)}"


def buyer_lines(db: Optional[Session], organization_id: Optional[int], customer) -> List[str]:
    """Buyer tax-number lines on an AU seller's document. A valid ABN is 'ABN', whichever field holds it; anything else
    keeps a neutral label (never 'GSTIN' unless it has the shape of an Indian GSTIN). Each number once."""
    values = [(getattr(customer, "gst_number", None), "GST"), (getattr(customer, "vat_number", None), "VAT No."),
              (getattr(customer, "tax_id", None), "Tax ID:")]
    if not any(_clean(v) for v, _ in values):
        from app.modules.billing.services.issued_details import registered_tax_id

        row = registered_tax_id(db, organization_id, customer)
        values = [(getattr(row, "value_raw", None), "Tax ID:")]
    out, seen = [], set()
    for value, label in values:
        key = re.sub(r"[\s.\-]", "", _clean(value)).upper()
        if not key or key in seen:
            continue
        seen.add(key)
        if label == "GST":
            label = "GSTIN:" if re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]{3}", key) else "GST No."
        out.append(buyer_number_line(value, label))
    return out


def is_brief_reason(reason: Any) -> bool:
    """"a brief explanation of the reason for the adjustment" (AU-19 s 4(1)(e)): at least two words."""
    return len([word for word in _clean(reason).split() if any(ch.isalpha() for ch in word)]) >= 2


def prints_reason(db: Session, organization_id: int, document) -> bool:
    """A credit note of this document's seller that adjusts GST prints as an adjustment note, with the note to the customer or
    else the reason on it (AU-19 s 4(1)(e)). The same rule as the PDF; the screen says so under the reason (Tax Lead, 29 Dec
    2026). False for every other country."""
    from app.modules.billing.services import uk_vat_document as docs
    from app.modules.billing.services.settings_service import BillingConfigurationService

    return docs.seller(db, organization_id, document, BillingConfigurationService(db).get_configuration(organization_id),
                       live=_is_invoice(document)).au_layout


def _is_invoice(document) -> bool:
    """The invoice stands for a note that does not exist yet: that note will say what is true today (item 358)."""
    from app.modules.billing.models import Invoice

    return isinstance(document, Invoice)


def adjustment_check(db: Session, organization_id: int, note, org_config, *, tax_amount=None, reason=None) -> tuple:
    """(message, blocks) for a credit or debit note of an Australian seller that adjusts GST without a brief reason;
    (None, False) otherwise. Tax Lead decision C6/C7 (28 Dec 2026): refused on automatic GST, a warning when the company
    types its own tax and has a valid ABN. ``note`` may be the invoice when the note does not exist yet."""
    from app.modules.billing.services import uk_vat_document as docs

    tax = getattr(note, "tax_amount", None) if tax_amount is None else tax_amount
    if Decimal(str(tax or 0)) == 0 or is_brief_reason(getattr(note, "reason", None) if reason is None else reason):
        return None, False
    s = docs.seller(db, organization_id, note, org_config, live=_is_invoice(note))
    if not s.is_au:
        return None, False
    entity = s.entity
    if entity is None:                         # a note with no invoice belongs to the organization's default company
        from app.modules.tax.models import SellerLegalEntity as Entity

        entity = db.query(Entity).filter(Entity.organization_id == organization_id, Entity.is_default.is_(True),
                                         Entity.country_code == "AU").first()
    if on_automatic_gst(db, organization_id, entity):
        return MISSING_REASON, True
    return (MISSING_REASON, False) if s.vat_number else (None, False)


def issue_check(db: Session, organization_id: int, invoice, customer, org_config) -> tuple:
    """(message, blocks): the first missing tax-invoice item, and whether issuing is refused for it. (None, False) when
    nothing is missing."""
    from app.modules.billing.services import uk_vat_document as docs

    entity = docs._entity(db, organization_id, invoice)
    automatic = on_automatic_gst(db, organization_id, entity)
    message = missing_particular(db, organization_id, invoice, customer, org_config)
    if message is not None:
        return message, automatic
    s = docs.seller(db, organization_id, invoice, org_config)
    if not s.is_au or not s.gst_seller:
        return None, False
    if automatic and not registered_abn(db, organization_id, entity, s.vat_number, invoice):
        return WRONG_ABN, True
    if not _has_address(db, invoice, entity, org_config):
        return MISSING_ADDRESS, False
    return None, False


def registered_abn(db: Session, organization_id: int, entity, abn, invoice) -> bool:
    """The ABN the invoice prints is the one of an active Australian GST registration of this company on the tax date (Tax
    Lead decision, 29 Dec 2026; the UK does the same with the VAT number). Digits are compared, spaces are not."""
    from app.modules.tax.enums import RegistrationStatus
    from app.modules.tax.models import EntityTaxRegistration as Reg
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    day = getattr(invoice, "tax_date", None) or getattr(invoice, "issue_date", None)
    rows = (db.query(Reg).join(TaxJurisdiction, TaxJurisdiction.id == Reg.jurisdiction_id)
            .join(TaxTypeDefinition, TaxTypeDefinition.id == Reg.tax_type_id)
            .filter(Reg.organization_id == organization_id, Reg.seller_entity_id == entity.id,
                    Reg.status == RegistrationStatus.ACTIVE, TaxJurisdiction.country_code == "AU",
                    TaxTypeDefinition.code == "GST").all())
    return valid_abn(abn) in {valid_abn(r.registration_number) or "" for r in rows
                              if day is None or (r.valid_from <= day and (r.valid_to is None or r.valid_to > day))}


def _has_address(db: Session, invoice, entity, org_config) -> bool:
    """A street and a town or postcode, from the same place seller() takes the printed address from."""
    from app.modules.billing.services.issuing_company import issuing_config

    source = entity if _clean(getattr(entity, "address_line1", None)) else issuing_config(db, invoice, org_config)
    return bool(_clean(getattr(source, "address_line1", None)) and (_clean(getattr(source, "city", None))
                                                                    or _clean(getattr(source, "postal_code", None))))


def missing_particular(db: Optional[Session], organization_id: Optional[int], invoice, customer,
                       org_config) -> Optional[str]:
    """Before issue: the message for the first required tax-invoice item that is missing, or None when nothing is
    missing or the seller is not an Australian GST seller."""
    from app.modules.billing.services import uk_vat_document as docs

    s = docs.seller(db, organization_id, invoice, org_config)
    if not s.is_au or not s.gst_seller:
        return None
    if not s.vat_number:
        return MISSING_ABN
    if not (s.legal_name or s.trading_name):
        return MISSING_SELLER_NAME
    if any(not _clean(getattr(i, "description", None)) for i in (getattr(invoice, "items", None) or [])):
        return MISSING_DESCRIPTION
    if Decimal(str(getattr(invoice, "total_amount", None) or 0)) >= BUYER_IDENTITY_FROM:
        named = customer is not None and (_clean(getattr(customer, "display_name", None))
                                          or _clean(getattr(customer, "company_name", None)))
        if not named and not any(l.startswith("ABN ") for l in (buyer_lines(db, organization_id, customer)
                                                                if customer is not None else [])):
            return MISSING_BUYER
    return None
