"""Issued tax facts accessor for downstream accounting export (ZB-ZS-INT-001 §04, ZB-ZS-INT-002 §06–07).

issued_tax_facts(document) returns the legally issued tax facts of an invoice, credit note or debit note exactly as
stored on its immutable snapshot (tax_quotes / tax_quote_lines / tax_quote_components and the credit and debit
note tax-line tables). READ ONLY. It never calls the tax engine, a rule pack, a rate table or the FX service, so
its output cannot change when a rule pack, rate or provider is updated later (historical replay).

Anything the stored snapshot does not hold is reported as NOT_RECORDED, never guessed or defaulted. Old documents
that predate the governed snapshot therefore return the few fields they do have (header, totals, line tax) and
NOT_RECORDED for the rest.

Money and rates are exact decimal strings (never floats). A rate is given as a fraction (20% -> "0.20").
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session, object_session

SCHEMA = "issued_tax_facts/1"
NOT_RECORDED = "NOT_RECORDED"


def _d(value) -> Optional[str]:
    return None if value is None else format(Decimal(str(value)), "f")


def _fraction(percent) -> Optional[str]:
    return None if percent is None else format((Decimal(str(percent)) / Decimal(100)).normalize(), "f")


def _iso(value) -> Optional[str]:
    return None if value is None else value.isoformat()


def _name(value) -> Optional[str]:
    return None if value is None else getattr(value, "name", str(value))


def _nr(value):
    return NOT_RECORDED if value is None else value


def _fx_for(quote, country: Optional[str], reporting_currency) -> dict:
    """The statutory FX stored for one component's reporting country. Never fetches a rate."""
    snap = (quote.fx_snapshot or {}) if quote is not None else {}
    for item in snap.get("items") or []:
        if (item.get("country_code") or "").upper() == (country or "").upper():
            return {"status": "RECORDED", "rate": item.get("rate"), "rate_base": item.get("rate_base"),
                    "rate_quote": item.get("rate_quote"), "direction": item.get("direction"),
                    "rate_date": item.get("rate_date"), "reference_date": item.get("reference_date"),
                    "source_code": item.get("source_code"), "source_hash": item.get("source_hash"),
                    "policy_id": item.get("policy_id"), "policy_version": item.get("policy_version"),
                    "from_currency": item.get("from_currency"), "to_currency": item.get("to_currency"),
                    "converted_tax": item.get("converted_tax")}
    cur = (quote.currency or "").upper() if quote is not None else ""
    if cur and reporting_currency and cur == reporting_currency.upper():
        return {"status": "NOT_REQUIRED", "reason": "document currency is the reporting currency"}
    return {"status": NOT_RECORDED}


def _component_rows(db: Session, quote, line, components: list, sign: Optional[dict] = None) -> list:
    from app.modules.tax.fx_service import reporting_currency
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    out = []
    for c in components:
        j = db.get(TaxJurisdiction, c.jurisdiction_id) if c.jurisdiction_id else None
        t = db.get(TaxTypeDefinition, c.tax_type_id) if c.tax_type_id else None
        country = j.country_code if j else None
        row = {
            "component_id": f"tqc_{c.id}", "component_code": c.component_code, "label": _nr(c.label),
            "tax_type": t.code if t else NOT_RECORDED, "tax_code": _nr(line.tax_code),
            "jurisdiction": j.code if j else NOT_RECORDED,
            "treatment": {"outcome": _name(line.outcome), "explanation_code": line.explanation_code,
                          "legal_reason": _nr(line.legal_reason), "reverse_charge": bool(c.is_reverse_charge)},
            "rate": _fraction(c.rate_percent), "rate_source": c.rate_source,
            "rate_version_id": c.rate_version_id, "reporting_code": _nr(c.reporting_code),
            "taxable_base": _d(c.taxable_unrounded) if sign is None else None,
            "amount": _d(c.tax_amount),
            "statutory_fx": _fx_for(quote, country, reporting_currency(country)),
        }
        if sign is not None:                     # credit / debit notes carry their own base and tax for the component
            row.update(sign)
        out.append(row)
    return out


def _quote_block(quote) -> dict:
    if quote is None:
        return {"tax_quote_id": NOT_RECORDED}
    return {"tax_quote_id": quote.id, "engine_kind": _name(quote.engine_kind), "engine_name": quote.engine_name,
            "engine_version": quote.engine_version, "rule_pack_version_id": quote.rule_pack_version_id,
            "rule_pack_code_hash": quote.rule_pack_code_hash, "context_fingerprint": quote.context_fingerprint,
            "pricing_mode": quote.pricing_mode}


def _rounding(quote) -> dict:
    if quote is None:
        return {"rule": NOT_RECORDED, "mode": NOT_RECORDED, "currency_decimals": NOT_RECORDED}
    return {"rule": _name(quote.rounding_rule) or NOT_RECORDED, "mode": _name(quote.rounding_mode) or NOT_RECORDED,
            "currency_decimals": _nr(quote.currency_decimals)}


def _original(db: Session, invoice_id) -> dict:
    from app.modules.billing.models import Invoice

    inv = db.get(Invoice, invoice_id) if invoice_id else None
    if inv is None:
        return {"type": "invoice", "id": NOT_RECORDED, "number": NOT_RECORDED}
    return {"type": "invoice", "id": f"inv_{inv.id}", "number": inv.invoice_number}


def _legacy_lines(invoice) -> list:
    """Documents issued before the governed snapshot: only what the invoice rows themselves hold."""
    return [{"line_id": f"ii_{i.id}", "line_number": i.line_number, "tax_code": NOT_RECORDED,
             "treatment": NOT_RECORDED, "taxable_base": NOT_RECORDED, "tax_amount": _d(i.tax_amount),
             "rate": _fraction(i.tax_percentage), "components": NOT_RECORDED} for i in invoice.items]


def _quote_lines(db: Session, quote, only_line_ids=None) -> list:
    from app.modules.tax.quote_models import TaxQuoteComponent, TaxQuoteLine

    lines = db.query(TaxQuoteLine).filter(TaxQuoteLine.tax_quote_id == quote.id).order_by(
        TaxQuoteLine.line_number, TaxQuoteLine.id).all()
    out = []
    for ln in lines:
        if only_line_ids is not None and ln.id not in only_line_ids:
            continue
        comps = db.query(TaxQuoteComponent).filter(TaxQuoteComponent.tax_quote_line_id == ln.id).order_by(
            TaxQuoteComponent.id).all()
        out.append({
            "line_id": f"tql_{ln.id}", "source_line_id": ln.document_line_id, "line_number": ln.line_number,
            "tax_code": _nr(ln.tax_code),
            "treatment": {"outcome": _name(ln.outcome), "explanation_code": ln.explanation_code,
                          "legal_reason": _nr(ln.legal_reason)},
            "taxable_base": _d(ln.taxable_base), "tax_amount": _d(ln.tax_amount), "line_total": _d(ln.line_total),
            "effective_rate": _fraction(ln.effective_rate), "tax_inclusive": bool(ln.is_tax_inclusive),
            "components": _component_rows(db, quote, ln, comps)})
    return out


def issued_tax_facts(document) -> dict:
    """Stored tax facts of an issued Invoice, CreditNote or DebitNote. See the module docstring."""
    from app.modules.billing.debit_note_models import DebitNote, DebitNoteTaxLine
    from app.modules.billing.models import CreditNote, Invoice
    from app.modules.tax.quote_models import CreditNoteTaxLine, TaxQuote, TaxQuoteComponent, TaxQuoteLine

    if not isinstance(document, (Invoice, CreditNote, DebitNote)):
        raise TypeError("issued_tax_facts supports Invoice, CreditNote and DebitNote")
    db = object_session(document)
    if db is None:
        raise ValueError("issued_tax_facts needs a persisted document attached to a session")

    if isinstance(document, Invoice):
        quote = db.get(TaxQuote, document.tax_quote_id) if document.tax_quote_id else None
        head = {"type": "invoice", "id": f"inv_{document.id}", "number": document.invoice_number,
                "seller_entity_id": _nr(document.seller_entity_id), "currency": document.currency,
                "issue_date": _iso(document.issue_date), "tax_point_date": _nr(_iso(document.tax_date)),
                "service_period": NOT_RECORDED, "original_document": None}
        lines = _quote_lines(db, quote) if quote is not None else _legacy_lines(document)
        totals = {"net": _d(document.subtotal), "tax": _d(document.tax_amount), "gross": _d(document.total_amount)}
    elif isinstance(document, CreditNote):
        tls = db.query(CreditNoteTaxLine).filter(CreditNoteTaxLine.credit_note_id == document.id).order_by(
            CreditNoteTaxLine.id).all()
        quote_id = tls[0].tax_quote_id if tls else None
        quote = db.get(TaxQuote, quote_id) if quote_id else None
        head = {"type": "credit_note", "id": f"cn_{document.id}", "number": document.credit_note_number,
                "seller_entity_id": _nr(document.seller_entity_id), "currency": document.currency,
                "issue_date": _iso(document.issue_date),
                "tax_point_date": _nr(_iso(quote.tax_date)) if quote is not None else NOT_RECORDED,
                "service_period": NOT_RECORDED, "original_document": _original(db, document.invoice_id)}
        lines = []
        if tls:
            by_line: dict = {}
            for tl in tls:
                by_line.setdefault(tl.tax_quote_line_id, []).append(tl)
            for line_id, group in by_line.items():
                ln = db.get(TaxQuoteLine, line_id)
                comps = []
                for tl in group:
                    comp = db.get(TaxQuoteComponent, tl.tax_quote_component_id)
                    comps.extend(_component_rows(db, quote, ln, [comp], sign={
                        "taxable_base": _d(tl.credited_base), "amount": _d(tl.credited_tax),
                        "original_component_id": f"tqc_{comp.id}", "direction": "CREDIT"}))
                lines.append({"line_id": f"tql_{ln.id}", "line_number": ln.line_number, "tax_code": _nr(ln.tax_code),
                              "treatment": {"outcome": _name(ln.outcome), "explanation_code": ln.explanation_code,
                                            "legal_reason": _nr(ln.legal_reason)},
                              "taxable_base": _d(sum((Decimal(str(t.credited_base)) for t in group), Decimal(0))),
                              "tax_amount": _d(sum((Decimal(str(t.credited_tax)) for t in group), Decimal(0))),
                              "components": comps})
            lines.sort(key=lambda r: (r["line_number"], r["line_id"]))
        else:
            lines = NOT_RECORDED
        totals = {"net": _d(document.subtotal), "tax": _d(document.tax_amount), "gross": _d(document.total_amount)}
    elif isinstance(document, DebitNote):
        quote = db.get(TaxQuote, document.tax_quote_id) if document.tax_quote_id else None
        tls = db.query(DebitNoteTaxLine).filter(DebitNoteTaxLine.debit_note_id == document.id).order_by(
            DebitNoteTaxLine.id).all()
        head = {"type": "debit_note", "id": f"dn_{document.id}", "number": document.debit_note_number,
                "seller_entity_id": _nr(document.seller_entity_id), "currency": document.currency,
                "issue_date": _iso(document.issue_date),
                "tax_point_date": _nr(_iso(quote.tax_date)) if quote is not None else NOT_RECORDED,
                "service_period": NOT_RECORDED, "original_document": _original(db, document.invoice_id)}
        lines = []
        by_line: dict = {}
        for tl in tls:
            by_line.setdefault(tl.tax_quote_line_id, []).append(tl)
        for line_id, group in by_line.items():
            ln = db.get(TaxQuoteLine, line_id)
            comps = []
            for tl in group:
                comp = db.get(TaxQuoteComponent, tl.tax_quote_component_id)
                comps.extend(_component_rows(db, quote, ln, [comp], sign={
                    "taxable_base": _d(tl.taxable_base), "amount": _d(tl.tax_amount),
                    "original_component_id": f"tqc_{comp.id}", "direction": "DEBIT"}))
            lines.append({"line_id": f"tql_{ln.id}", "line_number": ln.line_number, "tax_code": _nr(ln.tax_code),
                          "treatment": {"outcome": _name(ln.outcome), "explanation_code": ln.explanation_code,
                                        "legal_reason": _nr(ln.legal_reason)},
                          "taxable_base": _d(sum((Decimal(str(t.taxable_base)) for t in group), Decimal(0))),
                          "tax_amount": _d(sum((Decimal(str(t.tax_amount)) for t in group), Decimal(0))),
                          "components": comps})
        lines.sort(key=lambda r: (r["line_number"], r["line_id"]))
        if not lines:
            lines = NOT_RECORDED
        totals = {"net": _d(document.subtotal), "tax": _d(document.tax_amount), "gross": _d(document.total_amount)}
    else:
        raise TypeError("issued_tax_facts supports Invoice, CreditNote and DebitNote")

    return {"schema": SCHEMA, "document": head, "snapshot": _quote_block(quote), "rounding": _rounding(quote),
            "lines": lines, "totals": totals}
