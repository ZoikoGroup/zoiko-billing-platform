"""
app/modules/tax/einvoice_inv01.py
---------------------------------
The complete FORM GST INV-01 for one invoice, in the JSON names and formats of NIC's API page. Only used when the tenant flag
india_einvoice_inv01_v12 is on (default OFF); with it off, einvoice_service builds the earlier payload, unchanged.

Sources (docs/tax-implementation/sources): IN-15 (60/2020-CT, the form), IN-28 p.98 (05/2026-CT, version 1.2), IN-W04 (NIC, JSON
names, formats and checks; supporting evidence). Decisions: DEC-2026-12-29-IN-EINV-V12. All DRAFT.

  * The version is an input (setting INDIA_EINVOICE_SCHEMA_VERSION). The sources disagree on the one the portal accepts (IN-GAP-09).
  * The supply type is always B2B. Export, SEZ, consumer and reverse-charge documents are refused, never sent as B2B.
  * A missing value is never guessed: the invoice is refused, naming every field and where to fix it. No value is quoted in the
    message, because messages are stored and logged.
  * Prices and gross amounts are without tax (IN-15 p.13), so gross amount - discount = taxable value on every line.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.tax.einvoice_service import IRP_DOC_TYPES, StatutoryRejected, financial_year
from app.modules.tax.india_gst import state_code

FLAG = "india_einvoice_inv01_v12"
VERSIONS = ("1.1", "1.2")
#: The payload built while the flag is off; not a version of the form.
FLAT = "flat"

_CENT, _MILLI = Decimal("0.01"), Decimal("0.001")
_DOC_NO = re.compile(r"^[A-Z1-9][A-Z0-9/-]{0,15}$")            # IN-W04: does not start with 0, / or -
_PIN = re.compile(r"^[1-9][0-9]{5}$")
_COMPONENTS = {"IN-CGST": "Cgst", "IN-SGST": "Sgst", "IN-UTGST": "Sgst", "IN-IGST": "Igst"}


def form_of(payload: dict) -> str:
    """Which form a stored payload was built in: FLAT, or the version of the complete form."""
    return payload["Version"] if "DocDtls" in payload else FLAT


def identity(payload: dict) -> dict:
    """The document identity (the parts of the IRN) of a payload in either form."""
    if form_of(payload) == FLAT:
        return {k: payload[k] for k in ("SellerGstin", "FinancialYear", "DocType", "DocNo")}
    from datetime import datetime

    doc = payload["DocDtls"]
    return {"SellerGstin": payload["SellerDtls"]["Gstin"], "DocType": doc["Typ"], "DocNo": doc["No"],
            "FinancialYear": financial_year(datetime.strptime(doc["Dt"], "%d/%m/%Y").date())}


def configured_version() -> str:
    from app.config import settings

    version = (settings.INDIA_EINVOICE_SCHEMA_VERSION or "").strip()
    if version not in VERSIONS:
        raise StatutoryRejected("The e-invoice form version is not set up correctly. Contact Zoiko support.",
                                "EINVOICE_VERSION_INVALID")
    return version


def _dec(value) -> Decimal:
    return Decimal(str(value or 0))


def _round(value, step=_CENT) -> Decimal:
    return _dec(value).quantize(step, rounding=ROUND_HALF_UP)


def _num(value: Decimal) -> float:
    """A JSON number. The value is already rounded to 2 or 3 decimals, which a float prints back exactly."""
    return float(value)


class _Problems:
    """Everything wrong with the names and addresses, so one message lists it all."""

    def __init__(self):
        self.company: list = []
        self.customer: list = []
        self.advice: list = []                                   # about the customer; never blocks

    def text(self, owner: list, value: Optional[str], label: str, low: int, high: int) -> str:
        v = " ".join((value or "").split())
        if not v:
            owner.append(f"add the {label}")
        elif not low <= len(v) <= high:
            owner.append(f"the {label} must have {low} to {high} characters")
        elif '"' in v or "\\" in v:
            owner.append(f'remove the " or \\ from the {label}')
        return v

    def optional_line2(self, owner: list, value: Optional[str]) -> Optional[str]:
        v = " ".join((value or "").split())
        return self.text(owner, v, "address line 2", 3, 100) if len(v) >= 3 else None      # the form does not require it

    def pin(self, owner: list, value: Optional[str], required: bool) -> Optional[int]:
        v = re.sub(r"\s", "", value or "")
        if not v:
            if required:
                owner.append("add the PIN code")
            return None
        if not _PIN.match(v):
            owner.append("the PIN code must have 6 digits and not start with 0")
            return None
        return int(v)

    def state(self, owner: list, value: Optional[str], gstin: str) -> Optional[str]:
        code = state_code(value)
        if code is None:
            owner.append("add the state")
        elif code != gstin[:2]:
            owner.append("the state must be the one in the first two digits of the GSTIN")
        return code

    @property
    def blocks(self) -> bool:
        return bool(self.company or self.customer)

    def message(self) -> Optional[str]:
        """Everything to fix and what is recommended, in one list. None when there is nothing to say."""
        parts = [f"{where}: {'; '.join(items)}." for where, items in
                 (("In your company's details", self.company), ("In the customer's details", self.customer + self.advice)) if items]
        if not parts:
            return None
        start = "This invoice needs an e-invoice" + (", but some details are missing or not accepted. " if self.blocks else ". ")
        return start + " ".join(parts)

    def raise_if_blocking(self) -> None:
        if self.blocks:
            raise StatutoryRejected(self.message(), "EINVOICE_DETAILS_INCOMPLETE")


def check_parties(db: Session, organization_id: int, invoice, seller_gstin: str, buyer_gstin: str, pos: str = "") -> tuple:
    """(problems, SellerDtls, BuyerDtls). Also used on the invoice page, to show the problems before anything is sent."""
    from app.modules.billing.models import BillingCustomer
    from app.modules.tax.enums import AddressRole
    from app.modules.tax.models import CustomerTaxAddress, SellerLegalEntity

    entity = db.query(SellerLegalEntity).filter(SellerLegalEntity.id == invoice.seller_entity_id,
                                                SellerLegalEntity.organization_id == organization_id).first()
    customer = db.query(BillingCustomer).filter(BillingCustomer.id == invoice.customer_id,
                                                BillingCustomer.organization_id == organization_id).first()
    if entity is None or customer is None:
        raise StatutoryRejected("The company or the customer of this invoice was not found.", "EINVOICE_PARTY_MISSING")
    if (entity.country_code or "").upper() != "IN":
        raise StatutoryRejected("Only a company in India can register an e-invoice.", "SELLER_NOT_IN_INDIA")
    address = db.query(CustomerTaxAddress).filter(
        CustomerTaxAddress.organization_id == organization_id, CustomerTaxAddress.customer_id == customer.id,
        CustomerTaxAddress.role == AddressRole.BILLING, CustomerTaxAddress.superseded_at.is_(None)).first()
    if address is not None and address.country_code and address.country_code.upper() != "IN":
        raise StatutoryRejected("The customer's billing address is outside India, so the invoice cannot be sent as a sale to an "
                                "Indian business.", "BUYER_NOT_IN_INDIA")

    p = _Problems()
    c, b = p.company, p.customer
    seller = {"Gstin": seller_gstin, "LglNm": p.text(c, entity.legal_name, "legal name", 3, 100),
              "Addr1": p.text(c, entity.address_line1, "address", 1, 100),
              "Addr2": p.optional_line2(c, entity.address_line2),
              "Loc": p.text(c, entity.city, "town or city", 3, 50),
              "Pin": p.pin(c, entity.postal_code, required=True), "Stcd": p.state(c, entity.subdivision_code, seller_gstin)}
    a = lambda field: getattr(address, field, None)                                      # noqa: E731  no address = all empty
    buyer = {"Gstin": buyer_gstin, "LglNm": p.text(b, customer.legal_name or customer.company_name, "legal name", 3, 100),
             "Pos": pos, "Addr1": p.text(b, a("line1"), "address", 1, 100), "Addr2": p.optional_line2(b, a("line2")),
             "Loc": p.text(b, a("city"), "town or city", 3, 100),
             # Optional in the form (IN-15 p.7, field 5.9) and in NIC's schema: recommended, sent when held, never required.
             "Pin": p.pin(b, a("postal_code"), required=False), "Stcd": p.state(b, a("subdivision_code"), buyer_gstin)}
    if not (a("postal_code") or "").strip():
        p.advice.append("adding the PIN code is recommended")
    seller, buyer = ({k: v for k, v in party.items() if v is not None} for party in (seller, buyer))
    return p, seller, buyer


def _line(ql, item, sac: str, intra_state: bool) -> tuple:
    """(the ItemList entry, its amounts as Decimals)"""
    n = ql.line_number
    category = getattr(ql.supply_category, "value", ql.supply_category)
    if category not in ("services", "digital"):
        raise StatutoryRejected(f"Line {n} is not a service. Only services can be sent as an e-invoice.", "GOODS_UNSUPPORTED")
    tax = {"Cgst": Decimal("0"), "Sgst": Decimal("0"), "Igst": Decimal("0")}
    rate = Decimal("0")
    for comp in ql.components:
        key = _COMPONENTS.get(comp.component_code)
        if key is None:
            raise StatutoryRejected(f"Tax component {comp.component_code} is not an Indian GST component.", "COMPONENT_NOT_GST")
        if comp.is_reverse_charge:
            raise StatutoryRejected(f"Line {n} is under reverse charge, which is not supported on e-invoices.",
                                    "REVERSE_CHARGE_UNSUPPORTED")
        if (key == "Igst") == intra_state:
            raise StatutoryRejected(f"The tax on line {n} does not match the states of the company and the place of supply.",
                                    "TAX_STATES_MISMATCH")
        tax[key] += _round(comp.tax_amount)
        rate += _dec(comp.rate_percent)                          # IGST, or CGST and SGST added together (IN-W04)
    divisor = (100 + rate) / 100 if ql.is_tax_inclusive else Decimal("1")
    taxable = _round(ql.taxable_base)
    discount = _round((_dec(ql.line_discount_unrounded) + _dec(ql.document_discount_unrounded)) / divisor)
    quantity = _round(ql.quantity, _MILLI)
    gross = _dec(ql.gross_unrounded) / divisor
    amounts = {"AssAmt": taxable, **{f"{k}Amt": v for k, v in tax.items()}, "TotItemVal": _round(ql.line_total)}
    if min(taxable, discount, quantity, *tax.values()) < 0:
        raise StatutoryRejected(f"Line {n} has a negative amount, which an e-invoice does not accept.", "LINE_AMOUNT_NEGATIVE")
    entry = {"SlNo": str(n), "IsServc": "Y", "HsnCd": sac, "Qty": _num(quantity),
             "UnitPrice": _num(_round(gross / quantity if quantity else gross, _MILLI)),
             "TotAmt": _num(taxable + discount), "Discount": _num(discount), "GstRt": _num(_round(rate, _MILLI)),
             **{k: _num(v) for k, v in amounts.items()}}
    description = " ".join((getattr(item, "description", "") or "").split())[:300]
    if '"' in description or "\\" in description:
        raise StatutoryRejected(f'Remove the " or \\ from the description of line {n}: an e-invoice does not accept it.',
                                "LINE_DESCRIPTION_INVALID")
    if len(description) >= 3:                                    # optional in the form
        entry["PrdDesc"] = description
    return entry, amounts


def build(db: Session, organization_id: int, invoice, quote, *, document_type: str, version: str, seller_gstin: str,
          buyer_gstin: Optional[str], pos: str, sac_for_line) -> dict:
    """The complete form. The caller has already checked both GSTINs and the place of supply; sac_for_line(quote line) returns
    the line's 6-digit SAC or refuses."""
    from app.modules.billing.models import InvoiceItem
    from app.modules.tax.india_evidence import SEZ_AUTH, SEZ_FLAG, buyer_facts

    if version not in VERSIONS:
        raise ValueError(f"unknown e-invoice form version {version!r}")
    if buyer_gstin is None:
        raise StatutoryRejected("The customer has no GSTIN, so this is not a sale to a registered business.", "BUYER_GSTIN_MISSING")
    if any(f["kind"] in (SEZ_FLAG, SEZ_AUTH) for f in buyer_facts(db, organization_id, invoice.customer_id)):
        raise StatutoryRejected("The customer is recorded as an SEZ unit. E-invoices for SEZ sales are not supported yet.",
                                "SEZ_UNSUPPORTED")
    if quote.currency != "INR":
        raise StatutoryRejected("Only an invoice in Indian rupees can be sent as an e-invoice.", "CURRENCY_NOT_INR")
    number = (invoice.invoice_number or "").strip().upper()
    if not _DOC_NO.match(number):
        raise StatutoryRejected("An e-invoice number must have 1 to 16 characters (letters, digits, / and -) and cannot start "
                                "with 0, / or -.", "DOC_NUMBER_INVALID")
    problems, seller, buyer = check_parties(db, organization_id, invoice, seller_gstin, buyer_gstin, pos)
    problems.raise_if_blocking()

    items = {i.id: i for i in db.query(InvoiceItem).filter(InvoiceItem.invoice_id == invoice.id,
                                                           InvoiceItem.organization_id == organization_id)}
    lines, totals = [], {}
    for ql in sorted(quote.lines, key=lambda x: x.line_number):
        entry, amounts = _line(ql, items.get(ql.document_line_id), sac_for_line(ql), seller["Stcd"] == pos)
        lines.append(entry)
        for k, v in amounts.items():
            totals[k] = totals.get(k, Decimal("0")) + v
    if not lines:
        raise StatutoryRejected("The document has no lines.", "NO_LINES")
    if len(lines) > 1000:
        raise StatutoryRejected("An e-invoice can have at most 1000 lines.", "TOO_MANY_LINES")
    # A discount on the whole invoice is already inside each line's Discount, so ValDtls.Discount is not sent (it would count twice).
    return {"Version": version, "TranDtls": {"TaxSch": "GST", "SupTyp": "B2B"},
            "DocDtls": {"Typ": IRP_DOC_TYPES[document_type], "No": number, "Dt": invoice.issue_date.strftime("%d/%m/%Y")},
            "SellerDtls": seller, "BuyerDtls": buyer, "ItemList": lines,
            "ValDtls": {"AssVal": _num(totals["AssAmt"]), "CgstVal": _num(totals["CgstAmt"]), "SgstVal": _num(totals["SgstAmt"]),
                        "IgstVal": _num(totals["IgstAmt"]), "TotInvVal": _num(totals["TotItemVal"])}}
