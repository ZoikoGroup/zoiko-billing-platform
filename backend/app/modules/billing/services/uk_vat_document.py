"""UK VAT document facts (UK Part A, 23 Dec 2026).

One place decides whether an invoice or credit note gets the UK VAT layout and prepares the facts it prints, from
stored data only (VAT Notice 700 paras 16.3.1, 16.5, 18.2.3, 18.2.5; summaries in the task brief, to be confirmed by
the tax adviser). Read-only: nothing here calculates tax, changes an amount or writes to the database. Every query is
scoped by organization_id. A tax number is never logged.

The UK layout applies when BOTH hold:
  1. the seller's country is GB: the document's seller entity ``country_code`` when the entity has one, else the
     billing configuration's country (``resolve_country_code``); never decided from the currency;
  2. a seller VAT registration number exists: the entity's ``primary_tax_id`` (unless ``primary_tax_id_type`` says it
     is something other than VAT), else the configuration's ``vat_number``, else the Tax tab's ``tax_number`` when its
     label is VAT. ``business_registration_number``, ``gst_number`` and ``registration_number`` are never a VAT number.

Australia (28 Dec 2026): an Australian GST seller uses the same facts and the same tables with Australian words
(``DocumentTerms``) and its ABN in place of the VAT number; the Australian rules are in ``au_gst_document``. Nothing a UK
document prints changes.
"""
import logging
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException

logger = logging.getLogger(__name__)

ZERO = Decimal("0")

#: TaxOutcome name -> how a line's rate is printed when the outcome is not a positive rate.
_OUTCOME_WORDS = {
    "ZERO_RATED": "0% (zero-rated)",
    "EXEMPT": "Exempt",
    "REVERSE_CHARGE": "Reverse charge",
    "OUT_OF_SCOPE": "Outside the scope of VAT",
    "NON_TAXABLE_BY_RULE": "Not taxable",
    "NOT_DETERMINED": "Not determined",
}


@dataclass(frozen=True)
class DocumentTerms:
    """The words a tax document prints, per seller country. The defaults are the UK ones."""
    tax: str = "VAT"
    number_label: str = "VAT No."
    outcome_words: Any = field(default_factory=lambda: _OUTCOME_WORDS)
    zero_total: str = "Zero-rated supplies (excluding VAT)"
    exempt_total: str = "Exempt supplies (excluding VAT)"
    zero_credits: str = "Zero-rated credits (no VAT credited)"
    exempt_credits: str = "Exempt credits (no VAT credited)"
    not_tax_credit: str = "This is not a credit note for VAT"
    invoice_title: str = "Invoice"
    adjustment_title: Optional[str] = None      # heading of a credit note that adjusts tax; None keeps "Credit Note"


UK_TERMS = DocumentTerms()
AU_TERMS = DocumentTerms(
    tax="GST", number_label="ABN",
    outcome_words={**_OUTCOME_WORDS, "ZERO_RATED": "GST-free", "EXEMPT": "Input taxed", "OUT_OF_SCOPE": "Outside the scope of GST"},
    zero_total="GST-free sales", exempt_total="Input-taxed sales", zero_credits="GST-free credits (no GST credited)",
    exempt_credits="Input-taxed credits (no GST credited)", not_tax_credit="No GST is adjusted by this credit note",
    invoice_title="Tax Invoice", adjustment_title="Adjustment Note")


class UkVatDocumentError(RuntimeError):
    """Stored credit-note tax rows that do not add up to the note's own totals (raised under tests only)."""


# ── small helpers ────────────────────────────────────────────────────────────────────────────────────────────────

def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _dec(value: Any) -> Decimal:
    return Decimal(str(value)) if value is not None else ZERO


def normalise_vat(value: Any) -> str:
    """Comparison key for a UK VAT number: 'GB123456789', 'GB 123 4567 89' and '123456789' are the same number.
    Used only to avoid printing a number twice; the stored value is what gets printed."""
    v = re.sub(r"[\s.\-]", "", _clean(value)).upper()
    return v[2:] if v.startswith("GB") else v


def rate_text(rate: Any) -> str:
    """'20.0000' -> '20%', '17.5000' -> '17.5%' (trailing zeros removed, no precision lost)."""
    d = _dec(rate)
    s = format(d.normalize(), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return f"{s}%"


def outcome_name(outcome: Any) -> Optional[str]:
    if outcome is None:
        return None
    return getattr(outcome, "name", None) or str(outcome).upper()


def governed_rate_label(outcome: Any, effective_rate: Any, terms: DocumentTerms = UK_TERMS) -> str:
    name = outcome_name(outcome)
    if name in ("STANDARD", "REDUCED"):
        return rate_text(effective_rate)
    return terms.outcome_words.get(name, (name or "").replace("_", " ").capitalize() or "Not determined")


def _under_test() -> bool:
    return bool(os.environ.get("PYTEST_CURRENT_TEST"))


# ── seller ───────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class SellerVat:
    country_code: Optional[str]
    vat_number: Optional[str]
    entity: Any = None
    trading_name: str = ""
    legal_name: str = ""
    address_lines: List[str] = field(default_factory=list)
    company_registration: Optional[str] = None
    gst_seller: bool = False          # Australia only: see au_gst_document (vat_number then holds the ABN)

    @property
    def is_au(self) -> bool:
        return self.country_code == "AU"

    @property
    def au_layout(self) -> bool:
        return self.is_au and self.gst_seller and bool(self.vat_number)

    @property
    def tax_layout(self) -> bool:
        """The document prints as a UK VAT or an Australian GST document."""
        return self.uk_layout or self.au_layout

    @property
    def local_labels(self) -> bool:
        """The seller's own number labels are known (never the legacy 'GSTIN')."""
        return self.is_gb or self.is_au

    @property
    def terms(self) -> DocumentTerms:
        return AU_TERMS if self.is_au else UK_TERMS

    @property
    def is_gb(self) -> bool:
        return self.country_code == "GB"

    @property
    def uk_layout(self) -> bool:
        return self.is_gb and bool(self.vat_number)


def _entity(db: Optional[Session], organization_id: Optional[int], document, live: bool = False) -> Any:
    """The issuing company: as it was at issue for an issued document (item 358), unless `live`."""
    if db is None or not organization_id:
        return None
    if not live:
        from app.modules.billing.services import issued_details

        saved = issued_details.of(db, document)
        if saved is not None:
            return saved.entity
    from app.modules.billing.services.document_identifiers import _invoice_seller_entity_id
    from app.modules.tax.models import SellerLegalEntity

    entity_id = _invoice_seller_entity_id(db, organization_id, document)
    if not entity_id:
        return None
    return (db.query(SellerLegalEntity)
            .filter(SellerLegalEntity.id == entity_id, SellerLegalEntity.organization_id == organization_id).first())


def _says_vat(label: Any) -> bool:
    return "VAT" in _clean(label).upper()


def _config_country(org_config) -> Optional[str]:
    from app.modules.auth.country_currency import resolve_country_code

    raw = _clean(getattr(org_config, "country", None))
    return resolve_country_code(raw) if raw else None


def _country_name(code: Optional[str]) -> str:
    if not code:
        return ""
    from app.modules.billing.utils.country_tax_profiles import get_country_tax_profile

    profile = get_country_tax_profile(code)
    return profile.country_name if profile else code


def _config_address_lines(org_config) -> List[str]:
    lines = [
        _clean(getattr(org_config, "address_line1", None)),
        _clean(getattr(org_config, "address_line2", None)),
        ", ".join(filter(None, [_clean(getattr(org_config, f, None)) for f in ("city", "state", "postal_code")])),
        _clean(getattr(org_config, "country", None)),
    ]
    return [l for l in lines if l]


def seller(db: Optional[Session], organization_id: Optional[int], document, org_config, live: bool = False) -> SellerVat:
    """The seller's country, VAT number, legal name and address for this document (see the module docstring). `live` = today's,
    also for an issued document: what a NEW credit or debit note for it would say."""
    entity = _entity(db, organization_id, document, live)
    if not live:
        from app.modules.billing.services import issued_details

        org_config = issued_details.config(db, document, org_config)
    country = _clean(getattr(entity, "country_code", None)).upper() if entity is not None else ""
    country = country or _config_country(org_config)

    vat = None
    if entity is not None and _clean(getattr(entity, "primary_tax_id", None)):
        kind = _clean(getattr(entity, "primary_tax_id_type", None))
        if not kind or _says_vat(kind):
            vat = _clean(entity.primary_tax_id)
    if not vat and _clean(getattr(org_config, "vat_number", None)):
        vat = _clean(org_config.vat_number)
    if not vat and _clean(getattr(org_config, "tax_number", None)):
        label = _clean(getattr(org_config, "tax_id_label", None)) or _clean(getattr(org_config, "tax_label", None))
        if _says_vat(label):
            vat = _clean(org_config.tax_number)
    gst_seller = False
    if country == "AU":
        from app.modules.billing.services import au_gst_document as au

        vat = au.seller_abn(entity, org_config)
        gst_seller = au.is_gst_seller(db, organization_id, entity, org_config, document)

    trading = _clean(getattr(org_config, "company_name", None))
    from app.modules.billing.services.issuing_company import _name

    legal = _name(entity, getattr(entity, "legal_name", None)) if entity is not None else ""
    address: List[str] = []
    if entity is not None:
        from app.modules.billing.services import printed_address

        own = {"address_line1": _clean(entity.address_line1), "address_line2": _clean(entity.address_line2), "city": _clean(entity.city),
               "state": _clean(getattr(entity, "subdivision_code", None)) if country == "AU" else "", "postal_code": _clean(entity.postal_code)}
        in_country = _country_name(_clean(entity.country_code).upper())
        if printed_address.applies_to(document):                # item 275: no part of the address twice
            own = printed_address.tidy(*(own[f] for f in printed_address.FIELDS), in_country)
        entity_lines = [
            own["address_line1"], own["address_line2"],
            ", ".join(filter(None, [own["city"], own["state"], own["postal_code"]])),
            in_country,
        ]
        if _clean(entity.address_line1):                        # an entity address needs at least its first line
            address = [l for l in entity_lines if l]
    if not address:
        if entity is not None and country == "GB" and vat:
            logger.warning("uk_vat_document: seller entity %s has no address; using the billing configuration address",
                           getattr(entity, "id", None))
        address = _config_address_lines(org_config)
    return SellerVat(country_code=country or None, vat_number=vat or None, entity=entity, trading_name=trading,
                     legal_name=legal or trading, address_lines=address,
                     company_registration=_clean(getattr(org_config, "business_registration_number", None)) or None,
                     gst_seller=gst_seller)


def resolve_layout(db, organization_id, document, org_config) -> SellerVat:
    """``seller()`` plus the warning for a GB seller without a VAT number (document id only)."""
    s = seller(db, organization_id, document, org_config)
    if s.is_gb and not s.vat_number:
        logger.warning("uk_vat_document: GB seller without a VAT number; normal layout kept for document %s",
                       getattr(document, "id", None))
    return s


def seller_block_lines(s: SellerVat, org_config) -> List[str]:
    """Seller block of a UK VAT document: legal name (when it differs from the trading-name heading), address,
    contact lines, and the VAT number once."""
    lines: List[str] = []
    if s.legal_name and s.legal_name != s.trading_name:
        lines.append(s.legal_name)
    lines.extend(s.address_lines)
    email = _clean(getattr(org_config, "billing_email", None)) or _clean(getattr(org_config, "email", None))
    phone = _clean(getattr(org_config, "billing_phone", None)) or _clean(getattr(org_config, "phone", None))
    if email and phone:
        lines.append(f"{email}, {phone}")
    elif email or phone:
        lines.append(email or phone)
    website = _clean(getattr(org_config, "website", None))
    if website:
        lines.append(website)
    lines.append(f"{s.terms.number_label} {s.vat_number}")
    return lines


def heading_name(s: SellerVat) -> str:
    """The name that heads the document: the legal name of a company on governed tax, never Billing Settings' company name."""
    from app.modules.tax.enums import EntityTaxRegime

    governed = getattr(s.entity, "tax_regime", None) == EntityTaxRegime.GOVERNED
    return s.legal_name if governed and s.legal_name else s.trading_name or s.legal_name


def footer_lines(s: SellerVat, org_config) -> List[str]:
    """Footer of a UK VAT document (item 132): the company once (its legal name on governed tax), then its address, its VAT
    number with the same label as in the seller block, and its phone. A company registration number keeps its own label."""
    name = heading_name(s)
    legal = s.legal_name if s.legal_name and s.legal_name != name else ""
    head = f"{name} ({legal})" if legal else name
    if s.company_registration and normalise_vat(s.company_registration) != normalise_vat(s.vat_number):
        head = f"{head} — Company registration no. {s.company_registration}"
    return [head, ", ".join(s.address_lines), f"{s.terms.number_label} {s.vat_number}" if s.vat_number else "",
            _clean(getattr(org_config, "billing_phone", None)) or _clean(getattr(org_config, "phone", None))]


# ── buyer ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _label_for(id_type: Any, country_code: Any) -> str:
    t = _clean(id_type).upper()
    if "GST" in t:
        return "GSTIN:"
    if "VAT" in t or _clean(country_code).upper() == "GB":
        return "VAT No."
    return "Tax ID:"


def buyer_lines(db: Optional[Session], organization_id: Optional[int], customer,
                terms: DocumentTerms = UK_TERMS) -> List[str]:
    """Buyer tax-number lines on a GB seller's document: a VAT number is 'VAT No.', never 'GSTIN'; an Indian GSTIN
    keeps 'GSTIN:'; a number from the governed registry (or the generic tax_id when it is the same number) is
    labelled by the registry's id_type and country. Each number once."""
    if terms is AU_TERMS:
        from app.modules.billing.services import au_gst_document as au

        return au.buyer_lines(db, organization_id, customer)
    out: List[str] = []
    seen = set()
    from app.modules.billing.services.issued_details import registered_tax_id

    row = registered_tax_id(db, organization_id, customer)
    registry_key = normalise_vat(row.value_raw) if row is not None else None
    registry_label = _label_for(row.id_type, row.country_code) if row is not None else None

    def add(label: str, value: Any) -> None:
        v = _clean(value)
        key = normalise_vat(v)
        if v and key not in seen:
            seen.add(key)
            out.append(f"{label} {v}")

    add("GSTIN:", getattr(customer, "gst_number", None))
    add("VAT No.", getattr(customer, "vat_number", None))
    tax_id = getattr(customer, "tax_id", None)
    add(registry_label if registry_key and normalise_vat(tax_id) == registry_key else "Tax ID:", tax_id)
    if not out and row is not None:
        add(registry_label, row.value_raw)
    return out


def buyer_vat_registered(db: Optional[Session], organization_id: Optional[int], customer) -> bool:
    """Whether the buyer is a VAT-registered business on our records: a VAT number on the customer, a tax ID whose
    type says VAT, or a current VAT entry in the governed tax-ID registry. Read-only."""
    if customer is None:
        return False
    if _clean(getattr(customer, "vat_number", None)):
        return True
    if _clean(getattr(customer, "tax_id", None)) and _says_vat(getattr(customer, "tax_id_type", None)):
        return True
    if db is None or not organization_id or getattr(customer, "id", None) is None:
        return False
    from app.modules.tax.models import CustomerTaxId

    rows = (db.query(CustomerTaxId.id_type)
            .filter(CustomerTaxId.organization_id == organization_id, CustomerTaxId.customer_id == customer.id,
                    CustomerTaxId.superseded_at.is_(None)).all())
    return any(_says_vat(t) for (t,) in rows)


#: VAT Regulations 1995 reg 14(1)(e) (UK-12c): a VAT invoice states "the name and address of the person to whom the
#: goods or services are supplied". Shown to the person issuing the invoice.
MISSING_BUYER_ADDRESS = "Add the customer's address — required on a UK VAT invoice"
MISSING_BUYER_NAME = "Add the customer's name — required on a UK VAT invoice"


def missing_buyer_particular(db: Optional[Session], organization_id: Optional[int], invoice, customer,
                             org_config) -> Optional[str]:
    """Reg 14(1)(e) before issue (26 Dec 2026): for an invoice that prints as a UK VAT invoice (GB seller with a VAT
    number, the same test the PDF uses) to a VAT-registered business buyer, the message for a missing buyer name or
    address; None when nothing is missing or the rule does not apply. The address is the customer's billing address,
    because that is what the invoice prints.

    A company on governed VAT (release memo T09, 28 Dec 2026) needs the name of every customer, and the address of every
    customer that is not a private person, whether or not a VAT number is on record.

    UK_BUYER_ADDRESS_ALL=on (spec v2.0 section 7, waiting for Tax; off by default) asks for both on every UK VAT invoice."""
    if customer is None:
        return None
    from app.config import settings

    everyone = settings.UK_BUYER_ADDRESS_ALL == "on"
    governed = governed_uk_seller(db, organization_id, invoice) is not None
    registered = buyer_vat_registered(db, organization_id, customer)
    if not governed and not registered and not everyone:
        return None
    if not governed and not seller(db, organization_id, invoice, org_config).uk_layout:
        return None
    if not (_clean(getattr(customer, "display_name", None)) or _clean(getattr(customer, "company_name", None))):
        return MISSING_BUYER_NAME
    kind = getattr(customer, "customer_type", None)
    private = _clean(getattr(kind, "value", kind)).lower() == "individual" and not registered and not everyone
    if not private and not _clean(getattr(customer, "billing_address", None)):
        return MISSING_BUYER_ADDRESS
    return None


#: Reg 14(1)(d) (UK-12c): "the name, address and registration number of the supplier".
MISSING_SELLER_NAME = "Add the legal name of the company that issues this invoice — required on a UK VAT invoice"
MISSING_SELLER_ADDRESS = "Add the address of the company that issues this invoice — required on a UK VAT invoice"
MISSING_SELLER_VAT = "Add the VAT number of the company that issues this invoice — required on a UK VAT invoice"
WRONG_SELLER_VAT = ("The VAT number on the company that issues this invoice is not the one in its VAT registration. "
                    "Correct the company's VAT number before issuing")


# Spec v2.0 section 7 (T09), 1 Jan 2027. TODO spec v2.0 section 7 (T10 to T12): VAT groups need Legal evidence first, so nothing
# here looks at whether the seller belongs to one.
TEST_COMPANY = ("{name} is a test company, so it can't issue real UK VAT invoices. Choose your real company, or ask Zoiko to mark this "
                "organization as a test organization")
BRAND_ONLY = ("{name} looks like a brand, not a registered company name. Add the full legal name, for example with Ltd, Limited, PLC or "
              "LLP. Required on a UK VAT invoice")
#: The same refusal when nobody has set the company's legal form: it may be a sole trader or a partnership, which is fine.
BRAND_OR_FORM = ("Is {name} a sole trader or partnership? Set its legal form, or enter its registered company name (for example with "
                 "Ltd, Limited, PLC or LLP). Required on a UK VAT invoice")

#: The error code of each refusal before a UK VAT invoice is issued.
REFUSAL_CODES = {MISSING_BUYER_NAME: "UK_BUYER_NAME_MISSING", MISSING_BUYER_ADDRESS: "UK_BUYER_ADDRESS_MISSING",
                 MISSING_SELLER_NAME: "UK_SELLER_LEGAL_NAME_MISSING", MISSING_SELLER_ADDRESS: "UK_SELLER_ADDRESS_MISSING",
                 MISSING_SELLER_VAT: "UK_SELLER_VAT_NUMBER_MISSING", WRONG_SELLER_VAT: "UK_SELLER_VAT_NUMBER_WRONG"}


class UkInvoiceRefused(BadRequestException):
    """A UK VAT invoice that may not be issued. Nothing has changed: it is still a draft."""

    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = self.code = error_code


def unfit_seller(db: Optional[Session], organization_id: Optional[int], invoice) -> Optional[tuple]:
    """(error code, message) when a UK company on governed VAT is a test company in a real organization, or has only a brand for a
    legal name. A missing legal name is found by missing_seller_particular."""
    entity = governed_uk_seller(db, organization_id, invoice)
    if entity is None:
        return None
    from app.core.company_numbers import is_test_organization
    from app.modules.tax import company_name

    if company_name.is_test(entity) and not is_test_organization(db, organization_id):
        return "UK_SELLER_TEST_COMPANY", TEST_COMPANY.format(name=company_name.shown(entity))
    if company_name.brand_only(entity):
        text = BRAND_ONLY if company_name.legal_form(entity) else BRAND_OR_FORM
        return "UK_SELLER_LEGAL_NAME_BRAND_ONLY", text.format(name=company_name.shown(entity))
    return None


def governed_uk_seller(db: Optional[Session], organization_id: Optional[int], invoice) -> Any:
    """The issuing company when it is a UK one on governed VAT, else None."""
    from app.modules.tax.enums import EntityTaxRegime

    entity = _entity(db, organization_id, invoice)
    if entity is None or _clean(entity.country_code).upper() != "GB" or entity.tax_regime != EntityTaxRegime.GOVERNED:
        return None
    return entity


def missing_seller_particular(db: Optional[Session], organization_id: Optional[int], invoice, org_config) -> Optional[str]:
    """Before issue (release memo T08): what the invoice would print about a UK company on governed VAT must be complete,
    and its VAT number must be the one registered for the tax date. None when nothing is wrong. Companies that type their
    tax by hand are not checked: they may not be VAT-registered at all."""
    entity = governed_uk_seller(db, organization_id, invoice)
    if entity is None:
        return None
    from app.modules.billing.services.issuing_company import issuing_config
    from app.modules.tax.enums import RegistrationStatus
    from app.modules.tax.models import EntityTaxRegistration as Reg
    from app.modules.tax.registry_models import TaxJurisdiction

    config = issuing_config(db, invoice, org_config)
    from app.modules.tax.company_name import real

    if not real(entity.legal_name):                                          # item 366: "NA" is not a legal name
        return MISSING_SELLER_NAME
    source = entity if _clean(entity.address_line1) else config             # the same choice as seller()
    if not _clean(getattr(source, "address_line1", None)) or not (
            _clean(getattr(source, "city", None)) or _clean(getattr(source, "postal_code", None))):
        return MISSING_SELLER_ADDRESS
    number = normalise_vat(seller(db, organization_id, invoice, config).vat_number)
    if not number:
        return MISSING_SELLER_VAT
    day = tax_point(invoice)
    rows = (db.query(Reg).join(TaxJurisdiction, TaxJurisdiction.id == Reg.jurisdiction_id)
            .filter(Reg.organization_id == organization_id, Reg.seller_entity_id == entity.id,
                    Reg.status == RegistrationStatus.ACTIVE, TaxJurisdiction.country_code == "GB").all())
    registered = {normalise_vat(r.registration_number).removeprefix("XI")[:9] for r in rows
                  if day is None or (r.valid_from <= day and (r.valid_to is None or r.valid_to > day))}
    # Compared only with a registration that holds a normal number: nine digits, or twelve with a branch suffix.
    registered = {n for n in registered if re.fullmatch(r"\d{9}", n)}
    if registered and number.removeprefix("XI")[:9] not in registered:
        return WRONG_SELLER_VAT
    return None


def manual_vat_without_number(db: Optional[Session], organization_id: Optional[int], invoice, org_config,
                              charges_vat: bool) -> Optional[str]:
    """Item 109: a UK company that types its tax by hand may charge VAT only when it has a VAT number (on the company, in its
    settings, or on a GB registration). None for governed companies (checked above) and for every other country."""
    if db is None or not charges_vat or governed_uk_seller(db, organization_id, invoice) is not None:
        return None
    from app.modules.billing.services.issuing_company import issuing_config
    from app.modules.tax.enums import EntityTaxRegime, RegistrationStatus
    from app.modules.tax.models import EntityTaxRegistration as Reg
    from app.modules.tax.registry_models import TaxJurisdiction

    s = seller(db, organization_id, invoice, issuing_config(db, invoice, org_config))
    if not s.is_gb or s.vat_number or getattr(s.entity, "tax_regime", None) == EntityTaxRegime.GOVERNED:
        return None
    if s.entity is not None and db.query(Reg.id).join(TaxJurisdiction, TaxJurisdiction.id == Reg.jurisdiction_id).filter(
            Reg.organization_id == organization_id, Reg.seller_entity_id == s.entity.id, Reg.status == RegistrationStatus.ACTIVE,
            Reg.registration_number.isnot(None), TaxJurisdiction.country_code == "GB").first() is not None:
        return None
    return MANUAL_VAT_WITHOUT_NUMBER


MANUAL_VAT_WITHOUT_NUMBER = ("This UK company has no VAT number, so it cannot charge VAT. Add its VAT number first, or set the "
                             "tax on every line to 0%.")


def without_number(lines: List[str], number: Any) -> List[str]:
    """Drop identifier lines ('Label: value') whose value is the given number, compared normalised."""
    key = normalise_vat(number)
    return [l for l in lines if normalise_vat(l.split(":", 1)[-1]) != key]


def gb_buyer_line(customer) -> Optional[str]:
    """GB seller without a VAT number (normal layout): the buyer number line the legacy code labelled 'GSTIN'."""
    gst = _clean(getattr(customer, "gst_number", None))
    if gst:
        return f"GSTIN: {gst}"
    vat = _clean(getattr(customer, "vat_number", None))
    return f"VAT No. {vat}" if vat else None


def gb_seller_label(org_config, default_value: Any) -> Optional[str]:
    """GB seller WITHOUT a VAT number (normal layout): the label for the registration number the legacy code
    printed as 'GSTIN'. A GST number keeps 'GSTIN'; a company registration number is labelled as one."""
    value = _clean(default_value)
    if not value:
        return None
    if value == _clean(getattr(org_config, "gst_number", None)):
        return f"GSTIN: {value}"
    if value == _clean(getattr(org_config, "vat_number", None)):
        return f"VAT No. {value}"
    return f"Company registration no. {value}"


def seller_label(s: SellerVat, org_config, default_value: Any) -> Optional[str]:
    """Normal layout, seller in a country whose labels are known: the seller's number line."""
    if s.is_au:
        from app.modules.billing.services import au_gst_document as au

        return au.buyer_number_line(default_value, "Registration no.") if _clean(default_value) else None
    return gb_seller_label(org_config, default_value)


def buyer_line(s: SellerVat, customer) -> Optional[str]:
    """Normal layout: the buyer's number line for a seller in a country whose labels are known."""
    if s.is_au:
        return next(iter(buyer_lines(None, None, customer, AU_TERMS)), None)
    return gb_buyer_line(customer)


# ── invoice ──────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class UkLine:
    rate_label: str
    net: Decimal
    outcome: Optional[str]          # TaxOutcome name for a governed line; None for a manual line


@dataclass
class UkInvoiceFacts:
    seller: SellerVat
    tax_point: Any                   # date or None
    lines: Dict[int, UkLine]
    total_excluding_vat: Decimal
    zero_rated_total: Optional[Decimal]
    exempt_total: Optional[Decimal]
    no_vat_total: Optional[Decimal]  # manual invoices: lines with a 0 rate (zero-rated vs exempt is not stored)
    no_vat_before_invoice_discount: bool
    governed: bool
    vat_not_worked_out: bool = False   # D-UKD-14: a governed draft whose VAT is held (set by the PDF)


def tax_point(invoice) -> Any:
    tp = getattr(invoice, "tax_date", None)
    return tp if tp and tp != getattr(invoice, "issue_date", None) else None


def _quote_lines(db: Session, organization_id: int, tax_quote_id: Optional[int]) -> Dict[int, Any]:
    if not tax_quote_id:
        return {}
    from app.modules.tax.quote_models import TaxQuote, TaxQuoteLine

    quote = (db.query(TaxQuote)
             .filter(TaxQuote.id == tax_quote_id, TaxQuote.organization_id == organization_id).first())
    if quote is None:
        return {}
    rows = (db.query(TaxQuoteLine)
            .filter(TaxQuoteLine.tax_quote_id == quote.id, TaxQuoteLine.organization_id == organization_id).all())
    return {r.document_line_id: r for r in rows}


def invoice_lines(db: Optional[Session], invoice, items, terms: DocumentTerms = UK_TERMS) -> Dict[int, UkLine]:
    organization_id = getattr(invoice, "organization_id", None)
    qlines = _quote_lines(db, organization_id, getattr(invoice, "tax_quote_id", None)) if db is not None else {}
    out: Dict[int, UkLine] = {}
    for item in items:
        net = _dec(getattr(item, "total", None)) - _dec(getattr(item, "tax_amount", None))
        q = qlines.get(getattr(item, "id", None))
        if q is not None:
            out[item.id] = UkLine(governed_rate_label(q.outcome, q.effective_rate, terms), net, outcome_name(q.outcome))
        else:
            out[item.id] = UkLine(rate_text(getattr(item, "tax_percentage", None) or 0), net, None)
    return out


def invoice_facts(db: Optional[Session], invoice, items, org_config,
                  seller_vat: Optional[SellerVat] = None) -> Optional[UkInvoiceFacts]:
    """The UK facts of an invoice, or None when the UK layout does not apply."""
    organization_id = getattr(invoice, "organization_id", None)
    s = seller_vat or resolve_layout(db, organization_id, invoice, org_config)
    if not s.tax_layout:
        return None
    lines = invoice_lines(db, invoice, items, s.terms)
    governed = any(l.outcome is not None for l in lines.values())
    zero = exempt = no_vat = None
    before_discount = False
    if governed:
        z = [l.net for l in lines.values() if l.outcome == "ZERO_RATED"]
        e = [l.net for l in lines.values() if l.outcome == "EXEMPT"]
        zero = sum(z, ZERO) if z else None
        exempt = sum(e, ZERO) if e else None
    else:
        n = [lines[i.id].net for i in items if _dec(getattr(i, "tax_percentage", None)) == 0]
        no_vat = sum(n, ZERO) if n else None
        line_discounts = sum((_dec(getattr(i, "discount_amount", None)) for i in items), ZERO)
        document_discount = _dec(getattr(invoice, "discount_amount", None)) - line_discounts
        has_document_discount = (document_discount != 0
                                 or _dec(getattr(invoice, "discount_percentage", None)) != 0)
        # UK Part B, B2: decided from the stored numbers, not the flag. When the invoice discount was applied before
        # tax, it is already inside the lines: the line totals add up to the invoice total (less shipping and round
        # off), so the no-VAT total printed from the lines is already after the discount.
        line_totals = sum((_dec(getattr(i, "total", None)) for i in items), ZERO)
        discount_in_lines = line_totals == (_dec(getattr(invoice, "total_amount", None))
                                            - _dec(getattr(invoice, "shipping_amount", None))
                                            - _dec(getattr(invoice, "round_off", None)))
        before_discount = bool(no_vat is not None and has_document_discount and not discount_in_lines)
    total_ex = (_dec(getattr(invoice, "total_amount", None)) - _dec(getattr(invoice, "tax_amount", None))
                - _dec(getattr(invoice, "round_off", None)))
    return UkInvoiceFacts(seller=s, tax_point=tax_point(invoice) if s.is_gb else None, lines=lines, total_excluding_vat=total_ex,
                          zero_rated_total=zero, exempt_total=exempt, no_vat_total=no_vat,
                          no_vat_before_invoice_discount=before_discount, governed=governed)


# ── credit note ──────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class UkCreditRow:
    description: str
    quantity: str
    rate_label: str
    net: Decimal
    vat: Decimal
    outcome: Optional[str] = None    # TaxOutcome name for a governed row

    @property
    def total(self) -> Decimal:
        return self.net + self.vat


@dataclass
class UkCreditFacts:
    seller: SellerVat
    original_number: Optional[str]
    original_date: Any
    rows: List[UkCreditRow]
    total_excluding_vat: Decimal
    rate_note: Optional[str]          # "VAT rate: see original invoice" (manual note against a mixed-rate invoice)
    not_vat_credit: bool              # no VAT adjusted although the original invoice had VAT
    linked: bool

    def _total(self, outcome: str) -> Optional[Decimal]:
        vals = [r.net for r in self.rows if r.outcome == outcome]
        return sum(vals, ZERO) if vals else None

    @property
    def zero_rated_total(self) -> Optional[Decimal]:
        return self._total("ZERO_RATED")

    @property
    def exempt_total(self) -> Optional[Decimal]:
        return self._total("EXEMPT")


def _original_invoice(db: Optional[Session], organization_id: Optional[int], invoice_id: Optional[int]):
    if db is None or not organization_id or not invoice_id:
        return None
    from app.modules.billing.models import Invoice

    return db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id).first()


def credited_quantity(quote_line, tax_line) -> str:
    """Item 106: how much of the invoice line is credited: "1", "2" (of 5), or "50% of 1" when it is not a whole number."""
    quantity, base = _dec(quote_line.quantity), _dec(quote_line.taxable_base_unrounded)
    plain = lambda v: f"{v.normalize():f}"  # noqa: E731
    if base == 0:
        return plain(quantity)
    share = -_dec(tax_line.credited_base_unrounded) / base
    if abs(share - 1) < Decimal("0.0001"):
        return plain(quantity)
    units = quantity * share
    if units >= Decimal("0.5") and abs(units - round(units)) < Decimal("0.0005"):
        return plain(Decimal(round(units)))
    return f"{plain((share * 100).quantize(Decimal('0.01')))}% of {plain(quantity)}"


def _governed_rows(db: Session, organization_id: int, credit_note, original,
                   terms: DocumentTerms = UK_TERMS) -> List[UkCreditRow]:
    from app.modules.billing.models import InvoiceItem
    from app.modules.tax.quote_models import CreditNoteTaxLine, TaxQuoteLine

    note_id = getattr(credit_note, "id", None)
    tax_rows = (db.query(CreditNoteTaxLine)
                .filter(CreditNoteTaxLine.credit_note_id == note_id, CreditNoteTaxLine.organization_id == organization_id)
                .order_by(CreditNoteTaxLine.id).all())
    if not tax_rows:
        return []
    grouped: Dict[int, list] = {}
    for r in tax_rows:
        grouped.setdefault(r.tax_quote_line_id, []).append(r)
    qlines = {q.id: q for q in db.query(TaxQuoteLine).filter(TaxQuoteLine.id.in_(list(grouped)),
                                                               TaxQuoteLine.organization_id == organization_id)}
    item_ids = [q.document_line_id for q in qlines.values()]
    items = {}
    if original is not None and item_ids:
        items = {i.id: i for i in db.query(InvoiceItem).filter(InvoiceItem.id.in_(item_ids),
                                                                InvoiceItem.invoice_id == original.id,
                                                                InvoiceItem.organization_id == organization_id)}
    rows = []
    for qline_id, parts in grouped.items():
        q = qlines.get(qline_id)
        item = items.get(q.document_line_id) if q is not None else None
        rows.append(UkCreditRow(
            description=_clean(getattr(item, "description", None)) or "Credited line",
            quantity=credited_quantity(q, parts[0]) if q is not None else "",
            rate_label=governed_rate_label(q.outcome, q.effective_rate, terms) if q is not None else "",
            net=-_dec(parts[0].credited_base),                         # one credited base per line and note
            vat=-sum((_dec(p.credited_tax) for p in parts), ZERO),
            outcome=outcome_name(q.outcome) if q is not None else None,
        ))
    net_sum = sum((r.net for r in rows), ZERO)
    vat_sum = sum((r.vat for r in rows), ZERO)
    if net_sum != _dec(credit_note.subtotal) or vat_sum != _dec(credit_note.tax_amount):
        logger.error("uk_vat_document: credit note %s tax rows do not add up to its stored totals", note_id)
        if _under_test():
            raise UkVatDocumentError(f"credit note {note_id}: rows {net_sum}/{vat_sum} vs stored "
                                     f"{credit_note.subtotal}/{credit_note.tax_amount}")
    return rows


def _original_rate_labels(db: Session, organization_id: int, original, terms: DocumentTerms = UK_TERMS) -> List[str]:
    qlines = _quote_lines(db, organization_id, getattr(original, "tax_quote_id", None))
    if qlines:
        labels = {governed_rate_label(q.outcome, q.effective_rate, terms) for q in qlines.values()}
    else:
        from app.modules.billing.models import InvoiceItem

        items = db.query(InvoiceItem).filter(InvoiceItem.invoice_id == original.id,
                                             InvoiceItem.organization_id == organization_id).all()
        labels = {rate_text(i.tax_percentage or 0) for i in items}
    return sorted(labels)


def credit_note_facts(db: Optional[Session], credit_note, org_config,
                      seller_vat: Optional[SellerVat] = None) -> Optional[UkCreditFacts]:
    """The UK facts of a credit note, or None when the UK layout does not apply. Never looks up today's rate."""
    organization_id = getattr(credit_note, "organization_id", None)
    s = seller_vat or resolve_layout(db, organization_id, credit_note, org_config)
    if not s.tax_layout:
        return None
    original = _original_invoice(db, organization_id, getattr(credit_note, "invoice_id", None))
    if getattr(credit_note, "invoice_id", None) and original is None:
        logger.warning("uk_vat_document: credit note %s has no original invoice in its organization",
                       getattr(credit_note, "id", None))
    total = _dec(credit_note.total_amount)
    tax = _dec(credit_note.tax_amount)
    rows: List[UkCreditRow] = []
    rate_note = None
    if db is not None and organization_id:
        rows = _governed_rows(db, organization_id, credit_note, original, s.terms)
    if not rows:
        label = ""
        if original is not None and db is not None:
            labels = _original_rate_labels(db, organization_id, original, s.terms)
            if len(labels) == 1:
                label = labels[0]
            elif len(labels) > 1:
                rate_note = f"{s.terms.tax} rate: see original invoice"
        rows = [UkCreditRow(description="Credit note", quantity="1",
                            rate_label=label, net=total - tax, vat=tax)]
    not_vat = bool(original is not None and tax == 0 and _dec(getattr(original, "tax_amount", None)) != 0)
    return UkCreditFacts(
        seller=s,
        original_number=getattr(original, "invoice_number", None) if original is not None else None,
        original_date=getattr(original, "issue_date", None) if original is not None else None,
        rows=rows, total_excluding_vat=total - tax, rate_note=rate_note, not_vat_credit=not_vat,
        linked=original is not None,
    )
