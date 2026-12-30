"""Indian GST document facts (India B5, 30 Dec 2026). DRAFT for the Tax Lead, to be confirmed by an Indian chartered accountant.

What a tax invoice (CGST Rules, rule 46, IN-21 p.43) and a credit note (rule 53(1A), IN-21 p.48) of an Indian company on
automatic GST print on top of the normal layout, and the check on the seller's GSTIN before issue. Everything comes from the
committed tax result, so a later change to the customer never changes an issued document. Read-only; every query is scoped by
organization_id and a GSTIN is never logged.

Only a company on automatic GST is affected. An Indian company that types its tax by hand keeps its documents as they are.
"""
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

TITLE = "Tax Invoice"
MISSING_GSTIN = ("Add a valid GSTIN for the company that issues this invoice, in Tax governance > Legal entities — an Indian tax "
                 "invoice must show the seller's GSTIN")
WRONG_GSTIN = ("The GSTIN of the company that issues this invoice is not the one in its approved GST registration for the tax "
               "date. Correct the company's GSTIN, or its registration, before issuing")
#: Tax Lead, 30 Dec 2026: in place of the signature (rule 46(q), rule 53(1A)(i)); an Indian CA confirms it, also for credit notes.
ELECTRONIC = "This is a computer-generated document issued electronically"
#: Settings that would hide something rule 46 asks for (tax, SAC) or call GST by another name do not apply here.
DISPLAY = {"tax_label": "GST", "show_tax_breakdown": True, "hide_tax_column": False, "show_discount": True, "show_shipping": True,
           "template": "standard", "pdf_template": "standard"}


@dataclass
class IndiaFacts:
    gstin: Optional[str]
    place_of_supply: Optional[str] = None         # "Karnataka (29)"
    reverse_charge: Optional[str] = None          # "Yes" / "No"; None while the tax is not worked out
    buyer_gstin: Optional[str] = None
    buyer_state: Optional[str] = None             # an unregistered buyer only
    split: list = field(default_factory=list)
    sac: Dict[int, str] = field(default_factory=dict)

    @property
    def worked_out(self) -> bool:
        return self.reverse_charge is not None

    @property
    def meta(self) -> List[tuple]:
        """Rule 46(n) and 46(p)."""
        return [(label, value) for label, value in (("Place of supply", self.place_of_supply),
                                                    ("Tax payable on reverse charge", self.reverse_charge)) if value]

    def buyer_lines(self, contact: List[str], as_before: List[str]) -> List[str]:
        """Rule 46(d) to (f), rule 53(1A)(e) and (f): the GSTIN the tax was worked out with, else the State and its code."""
        if self.buyer_gstin:
            return contact + [f"GSTIN: {self.buyer_gstin}"]
        return as_before + ([f"State: {self.buyer_state}"] if self.buyer_state else [])


def state_text(code: Optional[str]) -> Optional[str]:
    from app.modules.tax.india_gst import STATES

    return f"{STATES[code][1]} ({code})" if code in STATES else None


def _gstin(value: Any) -> Optional[str]:
    from app.modules.tax.buyer_evidence_service import normalize_tax_id
    from app.modules.tax.india_gst import check_gstin

    return normalize_tax_id(value) if value and check_gstin(value).ok else None


def governed_seller(db: Optional[Session], organization_id: Optional[int], document) -> Any:
    """The issuing company when it is an Indian one on automatic GST, else None."""
    from app.modules.billing.services.uk_vat_document import _entity
    from app.modules.tax.enums import EntityTaxRegime

    entity = _entity(db, organization_id, document)
    if entity is None or (entity.country_code or "").upper() != "IN" or entity.tax_regime != EntityTaxRegime.GOVERNED:
        return None
    return entity


def _other_state(gstin: str, entity) -> Optional[str]:
    """The first 2 digits of a GSTIN are its State. The message names both States, never the GSTIN."""
    from app.modules.tax.india_gst import state_code

    own = state_code(entity.subdivision_code)
    if own is not None and own == gstin[:2]:
        return None
    return (f"The company's GSTIN is registered in {state_text(gstin[:2]) or 'another State'}, but the company's State is "
            f"{state_text(own) or 'not filled in'}. Correct the GSTIN or the State in Tax governance > Legal entities before issuing")


def issue_problem(db: Optional[Session], organization_id: int, invoice) -> Optional[str]:
    """Rule 46(a) before issue: the seller's GSTIN is there, it belongs to the company's own State, and it is the one registered
    on the tax date (the UK and Australia do the same with their numbers). None when nothing is wrong or the company is not on automatic Indian GST."""
    entity = governed_seller(db, organization_id, invoice)
    if entity is None:
        return None
    own = _gstin(entity.primary_tax_id)
    if own is None:
        return MISSING_GSTIN
    problem = _other_state(own, entity)
    if problem:
        return problem
    from app.modules.tax.enums import RegistrationStatus
    from app.modules.tax.models import EntityTaxRegistration as Reg
    from app.modules.tax.registry_models import TaxJurisdiction

    day = getattr(invoice, "tax_date", None) or getattr(invoice, "issue_date", None)
    rows = (db.query(Reg).join(TaxJurisdiction, TaxJurisdiction.id == Reg.jurisdiction_id)
            .filter(Reg.organization_id == organization_id, Reg.seller_entity_id == entity.id,
                    Reg.status == RegistrationStatus.ACTIVE, TaxJurisdiction.country_code == "IN").all())
    registered = {_gstin(r.registration_number) for r in rows
                  if day is None or (r.valid_from <= day and (r.valid_to is None or r.valid_to > day))}
    return None if own in registered else WRONG_GSTIN


def _quote(db: Session, organization_id: int, invoice):
    """The invoice's committed tax result; for a draft, its latest one."""
    from app.modules.tax.enums import COMMITTABLE_QUOTE_STATUSES
    from app.modules.tax.quote_models import TaxQuote

    mine = db.query(TaxQuote).filter(TaxQuote.organization_id == organization_id)
    if invoice.tax_quote_id:
        return mine.filter(TaxQuote.id == invoice.tax_quote_id).first()
    latest = (mine.filter(TaxQuote.document_type == "invoice", TaxQuote.document_id == invoice.id)
              .order_by(TaxQuote.created_at.desc(), TaxQuote.id.desc()).first())
    return latest if latest is not None and latest.status in COMMITTABLE_QUOTE_STATUSES else None


def invoice_facts(db: Optional[Session], invoice) -> Optional[IndiaFacts]:
    """The Indian facts of an invoice, or None when the company is not on automatic Indian GST."""
    organization_id = getattr(invoice, "organization_id", None)
    entity = governed_seller(db, organization_id, invoice)
    if entity is None:
        return None
    facts = IndiaFacts(gstin=_gstin(entity.primary_tax_id))
    quote = _quote(db, organization_id, invoice)
    if quote is None:
        return facts
    from app.modules.tax.document_statutory import india_place_of_supply, split_components
    from app.modules.tax.models import CustomerTaxId

    recorded = (quote.decision_facts or {}).get("india") or {}
    components = [c for line in quote.lines for c in line.components]
    facts.place_of_supply = state_text(india_place_of_supply(quote))
    facts.reverse_charge = "Yes" if any(c.is_reverse_charge for c in components) else "No"
    facts.split = split_components(components)
    facts.sac = {int(k): v for k, v in (recorded.get("sac") or {}).items()}
    if recorded.get("buyer_tax_id_id"):
        row = db.query(CustomerTaxId).filter(CustomerTaxId.id == recorded["buyer_tax_id_id"],
                                             CustomerTaxId.organization_id == organization_id).first()
        facts.buyer_gstin = row.value_normalized if row is not None else None
    if not facts.buyer_gstin:
        facts.buyer_state = state_text(recorded.get("buyer_state"))
    return facts


def debit_note_statements(db: Optional[Session], debit_note) -> List[str]:
    """The text in place of the signature, rule 53(1A)(i); nothing for a company that is not on automatic Indian GST."""
    if governed_seller(db, getattr(debit_note, "organization_id", None), debit_note) is None:
        return []
    return [ELECTRONIC]


def debit_note_meta(db: Optional[Session], debit_note) -> List[tuple]:
    """The place of supply of the invoice a debit note adds to; nothing for a company that is not on automatic Indian GST."""
    from app.modules.billing.services.uk_vat_document import _original_invoice

    organization_id = getattr(debit_note, "organization_id", None)
    if governed_seller(db, organization_id, debit_note) is None:
        return []
    original = _original_invoice(db, organization_id, debit_note.invoice_id)
    facts = invoice_facts(db, original) if original is not None else None
    return facts.meta[:1] if facts is not None and facts.place_of_supply else []


@dataclass
class IndiaCredit:
    invoice: IndiaFacts
    rows: list                                    # uk_vat_document.UkCreditRow: what was credited, its rate and its GST
    split: list                                   # the credited tax per component


def credit_note_facts(db: Optional[Session], credit_note) -> Optional[IndiaCredit]:
    """Rule 53(1A)(h): the rate and the tax credited, from the note's own tax rows; never today's rate."""
    organization_id = getattr(credit_note, "organization_id", None)
    if governed_seller(db, organization_id, credit_note) is None:
        return None
    from types import SimpleNamespace

    from app.modules.billing.services import uk_vat_document as docs
    from app.modules.tax.document_statutory import split_components
    from app.modules.tax.quote_models import CreditNoteTaxLine, TaxQuoteComponent

    original = docs._original_invoice(db, organization_id, credit_note.invoice_id)
    rows = docs._governed_rows(db, organization_id, credit_note, original) if original is not None else []
    if not rows:
        return None
    credited = (db.query(CreditNoteTaxLine, TaxQuoteComponent)
                .join(TaxQuoteComponent, TaxQuoteComponent.id == CreditNoteTaxLine.tax_quote_component_id)
                .filter(CreditNoteTaxLine.credit_note_id == credit_note.id,
                        CreditNoteTaxLine.organization_id == organization_id).all())
    split = split_components(SimpleNamespace(component_code=c.component_code, rate_percent=c.rate_percent,
                                             tax_amount=-Decimal(str(t.credited_tax))) for t, c in credited)
    return IndiaCredit(invoice=invoice_facts(db, original), rows=rows, split=split)
