"""
app/modules/tax/estimate.py
---------------------------
The governed tax an invoice would get, before it is saved (28 Dec 2026, items 85 and 86).

The invoice wizard sends the invoice it is about to save. The same context builder, engine, rate and rounding as a real tax
quote are used, on an invoice that exists only in memory: no invoice, quote or number is created, and the caller rolls the
session back. It is an estimate: the saved invoice is worked out again, and only that result is ever issued.

A provider's tax is never asked for here (it can cost money). Tax that can't be worked out is "held", with the reason: it is
never shown as 0.
"""
from decimal import Decimal
from types import SimpleNamespace
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.billing.models import InvoiceStatus
from app.modules.tax.auto_quote import NOT_GOVERNED, PROVIDER, tax_word, uses_provider
from app.modules.tax.context_builder import TaxContextBuilder
from app.modules.tax.determination_service import TaxDeterminationService, _Refusal, entity_regime
from app.modules.tax.enums import EntityTaxRegime

ESTIMATED, HELD = "estimated", "held"
ADJECTIVE = {"AU": "Australian", "GB": "UK", "IN": "Indian"}
OUTCOME = {"ZERO_RATED": "Zero-rated", "EXEMPT": "Exempt", "OUT_OF_SCOPE": "Outside the scope", "REVERSE_CHARGE": "Reverse charge"}


class _UnsavedContext(TaxContextBuilder):
    def __init__(self, db: Session, doc, lines: list):
        super().__init__(db)
        self._unsaved = (doc, lines)

    def _document(self, organization_id, document_type, document_id):
        return self._unsaved


class _Estimator(TaxDeterminationService):
    figures = None
    records_certification = False      # item 131: same check, but nothing is written, so an estimate never waits for a lock

    def _persist(self, quote, organization_id, engine, lines, decimals, warnings) -> None:
        self.figures = self._figures(lines, decimals, engine.rounding_mode)       # worked out, not stored


def estimate_invoice_tax(db: Session, organization_id: int, *, customer_id: int, seller_entity_id: Optional[int],
                         currency: str, tax_date, items: list, discount_percentage=0, shipping_amount=0,
                         round_off=0) -> dict:
    """{"action": estimated | held | provider | not_governed, "tax_word", "totals", "lines", "reason", "next_steps"}."""
    from app.modules.tax.issuance_gate import plain_next_steps
    from app.modules.tax.legal_entity_service import LegalEntityService

    if seller_entity_id is None:                                # as on save: the organization's default company
        default = LegalEntityService(db).get_default_entity(organization_id)
        seller_entity_id = default.id if default is not None else None
    out = {"action": NOT_GOVERNED, "tax_word": None, "currency": currency, "totals": None, "lines": [], "reason": None,
           "next_steps": None}
    if entity_regime(db, organization_id, seller_entity_id) != EntityTaxRegime.GOVERNED:
        return out
    word = out["tax_word"] = tax_word(db, seller_entity_id)
    if uses_provider(db, organization_id, seller_entity_id):
        return {**out, "action": PROVIDER, "reason": f"{word} comes from a tax provider and is worked out when you save."}

    doc = SimpleNamespace(id=0, organization_id=organization_id, customer_id=customer_id, seller_entity_id=seller_entity_id,
                          currency=currency, tax_date=tax_date, status=InvoiceStatus.DRAFT, invoice_number=None,
                          discount_percentage=discount_percentage, shipping_amount=shipping_amount, round_off=round_off)
    lines = [SimpleNamespace(id=n, line_number=n, product_id=i.get("product_id"), quantity=i.get("quantity"),
                             unit_price=i.get("unit_price"), original_amount=i.get("original_amount"),
                             exchange_rate=i.get("exchange_rate"), discount_percentage=i.get("discount_percentage"),
                             is_tax_inclusive=bool(i.get("is_tax_inclusive")),
                             resolved_price_type=i.get("resolved_price_type"))
             for n, i in enumerate(items, start=1)]
    service = _Estimator(db)
    context = _UnsavedContext(db, doc, lines).build(organization_id, "invoice", 0, now=service.now())
    try:
        service._determine(SimpleNamespace(), organization_id, doc, lines, context)
    except _Refusal as refusal:
        return {**out, "action": HELD, "reason": refusal.reason, "next_steps": plain_next_steps(refusal) or None}
    totals, rounded = service.figures
    from app.modules.tax.geo_reference import country_name
    from app.modules.tax.models import SellerLegalEntity

    seller = db.get(SellerLegalEntity, seller_entity_id)
    business = (context.facts.get("buyer") or {}).get("business_status") == "BUSINESS"
    place = (((context.facts.get("buyer") or {}).get("place_of_supply") or {}).get("address") or {}).get("country_code") or seller.country_code
    buyer = (f"{ADJECTIVE[place]} {'business customer' if business else 'consumer'}" if place in ADJECTIVE else
             f"{'business customer' if business else 'consumer'} in {country_name(place)}")

    def why(line):
        said = f"{word} {Decimal(line.rate).normalize():f}%" if Decimal(line.rate) else OUTCOME.get(line.result.outcome.name, f"{word} 0%")
        return f"{said}: {buyer}" + (f", {line.input.tax_code}" if line.input.tax_code else "")

    # Item 256: the heading the PDF prints ("Tax Invoice" in Australia only when GST is charged)
    title = "Tax Invoice" if seller.country_code == "AU" and totals["tax_amount"] else "Invoice"
    return {**out, "action": ESTIMATED, "document_title": title,
            "totals": {**{k: totals[k] for k in ("subtotal", "discount_amount", "tax_amount", "total_amount")},
                       "total_excluding_tax": totals["total_amount"] - totals["tax_amount"]},      # item 394
            "lines": [{"line_number": line.input.line_number, "rate": Decimal(line.rate), "taxable": base, "tax_amount": tax,
                       "line_total": base + tax, "tax_code": line.input.tax_code, "why": why(line)} for line, tax, base in rounded]}
