"""
app/modules/tax/liability_report.py
-----------------------------------
Tenant tax reporting (spec 04 s8.1, Task 13): tax LIABILITIES by seller, authority, currency and period, the effective
rate history actually applied, and the failed-calculation queue. Tenant-scoped, read-only, no customer data.

Tax collected is a liability owed to the tax authority, never revenue: every payload says so and nothing here adds it
to revenue. Source rows are the committed governed quotes of INVOICES that have been issued (not draft, not
cancelled); credit notes reduce the liability of the original period (credited tax lines point at the original
component). Transaction currency and the statutory FX evidence stored on the quote are carried through unchanged.
"""
import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.modules.billing.models import CreditNote, CreditNoteStatus, Invoice, InvoiceStatus
from app.modules.tax.enums import TaxQuoteStatus
from app.modules.tax.models import SellerLegalEntity
from app.modules.tax.quote_models import CreditNoteTaxLine, TaxQuote, TaxQuoteComponent
from app.modules.tax.registry_models import TaxAuthority, TaxJurisdiction, TaxRateVersion

BASIS = ("Tax collected is a liability payable to the tax authority. It is not revenue and is not included in any "
         "revenue figure.")
_ISSUED_INVOICE = (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED)
_COUNTED_CREDIT = (CreditNoteStatus.DRAFT, CreditNoteStatus.APPROVED, CreditNoteStatus.VOIDED)
UNASSIGNED = "UNASSIGNED"


def _d(value) -> Decimal:
    return Decimal(str(value or 0))


def _period(d: Optional[date]) -> str:
    return d.strftime("%Y-%m") if d else "UNDATED"


def _issued_quotes(db: Session, org: int, start: date, end: date):
    return (db.query(TaxQuote, Invoice).join(Invoice, Invoice.tax_quote_id == TaxQuote.id)
            .filter(TaxQuote.organization_id == org, Invoice.organization_id == org,
                    TaxQuote.status == TaxQuoteStatus.COMMITTED, TaxQuote.document_type == "invoice",
                    Invoice.status.notin_(_ISSUED_INVOICE), TaxQuote.tax_date >= start, TaxQuote.tax_date <= end).all())


def _authority_by_jurisdiction(db: Session, jurisdiction_ids: set) -> dict:
    out = {}
    if jurisdiction_ids:
        for a in db.query(TaxAuthority).filter(TaxAuthority.jurisdiction_id.in_(jurisdiction_ids)).order_by(TaxAuthority.code):
            out.setdefault(a.jurisdiction_id, a.code)
    return out


def _check_range(start: date, end: date) -> None:
    if end < start:
        raise BadRequestException("The end date is before the start date.")
    if (end - start).days > 3660:
        raise BadRequestException("Choose a range of at most ten years.")


def liabilities(db: Session, org: int, start: date, end: date) -> dict:
    _check_range(start, end)
    pairs = _issued_quotes(db, org, start, end)
    quote_ids = [q.id for q, _ in pairs]
    comps = (db.query(TaxQuoteComponent).filter(TaxQuoteComponent.tax_quote_id.in_(quote_ids or [-1])).all())
    authority = _authority_by_jurisdiction(db, {c.jurisdiction_id for c in comps if c.jurisdiction_id})
    sellers = {e.id: e.entity_code for e in db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == org)}
    qmap = {q.id: q for q, _ in pairs}
    cmap = {c.id: c for c in comps}

    credited = defaultdict(Decimal)                           # component id -> tax credited
    for line in (db.query(CreditNoteTaxLine).join(CreditNote, CreditNote.id == CreditNoteTaxLine.credit_note_id)
                 .filter(CreditNote.organization_id == org, CreditNote.status.notin_(_COUNTED_CREDIT),
                         CreditNoteTaxLine.tax_quote_component_id.in_(list(cmap) or [-1])).all()):
        credited[line.tax_quote_component_id] += abs(_d(line.credited_tax))   # stored signed (negative = reversal)

    groups: dict = {}
    for c in comps:
        q = qmap[c.tax_quote_id]
        key = (sellers.get(q.seller_entity_id, "UNKNOWN_SELLER"), authority.get(c.jurisdiction_id, UNASSIGNED),
               q.currency or "", _period(q.tax_date))
        g = groups.setdefault(key, {"seller": key[0], "authority": key[1], "currency": key[2], "period": key[3],
                                    "tax_collected": Decimal("0"), "tax_credited": Decimal("0"), "documents": set(),
                                    "fx": {}, "reporting_currency": None, "reporting_tax": Decimal("0")})
        g["tax_collected"] += _d(c.tax_amount)
        g["tax_credited"] += credited.get(c.id, Decimal("0"))
        g["documents"].add(q.id)
        fx = q.fx_snapshot or {}
        if fx.get("source_code"):                              # preserved exactly as the quote stored it
            g["fx"][(fx["source_code"], fx.get("reference_date"), fx.get("rate"))] = {
                "source": fx.get("source_name"), "reference_date": fx.get("reference_date"), "rate": fx.get("rate"),
                "from_currency": fx.get("from_currency"), "to_currency": fx.get("to_currency")}
            g["reporting_currency"] = fx.get("to_currency")

    rows = []
    for key in sorted(groups):
        g = groups[key]
        rows.append({"seller": g["seller"], "authority": g["authority"], "currency": g["currency"], "period": g["period"],
                     "documents": len(g["documents"]), "tax_collected": str(g["tax_collected"]),
                     "tax_credited": str(g["tax_credited"]), "net_liability": str(g["tax_collected"] - g["tax_credited"]),
                     "fx_evidence": sorted(g["fx"].values(), key=lambda x: str(x["reference_date"])),
                     "reporting_currency": g["reporting_currency"]})
    totals: dict = defaultdict(lambda: {"tax_collected": Decimal("0"), "tax_credited": Decimal("0")})
    for key, g in groups.items():
        totals[g["currency"]]["tax_collected"] += g["tax_collected"]
        totals[g["currency"]]["tax_credited"] += g["tax_credited"]
    report = {"basis": BASIS, "classification": "liability", "from": start.isoformat(), "to": end.isoformat(),
              "rows": rows, "by_currency": {cur: {"tax_collected": str(t["tax_collected"]), "tax_credited": str(t["tax_credited"]),
                                                  "net_liability": str(t["tax_collected"] - t["tax_credited"])}
                                            for cur, t in sorted(totals.items())},
              "note": "Credit notes reduce the liability of the period of the original invoice."}
    report["evidence_sha256"] = seal(report)
    return report


def seal(report: dict) -> str:
    """SHA-256 over the canonical JSON of the report without its own seal, so a copy can be checked later."""
    body = {k: v for k, v in report.items() if k != "evidence_sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def rule_history(db: Session, org: int, start: date, end: date) -> dict:
    """The rate versions this organization's issued documents actually used: which version, its dates and legal source."""
    _check_range(start, end)
    pairs = _issued_quotes(db, org, start, end)
    quote_ids = [q.id for q, _ in pairs]
    used: dict = {}
    for c in db.query(TaxQuoteComponent).filter(TaxQuoteComponent.tax_quote_id.in_(quote_ids or [-1])).all():
        key = (c.component_code, c.rate_source, c.rate_version_id, str(c.rate_percent))
        u = used.setdefault(key, {"component_code": c.component_code, "rate_source": c.rate_source,
                                  "rate_version_id": c.rate_version_id, "rate_percent": str(c.rate_percent),
                                  "jurisdiction_id": c.jurisdiction_id, "documents": set()})
        u["documents"].add(c.tax_quote_id)
    versions = {v.id: v for v in db.query(TaxRateVersion).filter(
        TaxRateVersion.id.in_([k[2] for k in used if k[2]] or [-1])).all()}
    codes = {j.id: j.code for j in db.query(TaxJurisdiction).filter(
        TaxJurisdiction.id.in_([u["jurisdiction_id"] for u in used.values() if u["jurisdiction_id"]] or [-1])).all()}
    items = []
    for key in sorted(used, key=lambda k: (k[0], k[1], k[2] or 0)):
        u = used[key]
        v = versions.get(u["rate_version_id"])
        items.append({"component_code": u["component_code"], "rate_source": u["rate_source"],
                      "jurisdiction": codes.get(u["jurisdiction_id"]), "rate_percent": u["rate_percent"],
                      "rate_version_id": u["rate_version_id"], "documents": len(u["documents"]),
                      "valid_from": v.valid_from.isoformat() if v and getattr(v, "valid_from", None) else None,
                      "valid_to": v.valid_to.isoformat() if v and getattr(v, "valid_to", None) else None})
    return {"from": start.isoformat(), "to": end.isoformat(), "items": items,
            "note": "Rates actually applied on issued documents in the period; a rate source of TENANT_CONFIG or PROVIDER has no registry version."}


def held_invoices(db: Session, org: int) -> dict:
    """Invoices held for tax (read-only, counts only, no customer data): draft, active invoices of a GOVERNED seller that have
    no issuable tax determination yet (no quote that is VALIDATED or COMMITTED), so they cannot be issued until tax is
    determined. Grouped by seller."""
    from sqlalchemy import and_, exists

    from app.modules.billing.models import Invoice, InvoiceStatus
    from app.modules.tax.enums import ISSUABLE_QUOTE_STATUSES, EntityTaxRegime
    from app.modules.tax.models import SellerLegalEntity
    from app.modules.tax.quote_models import TaxQuote

    determined = exists().where(and_(TaxQuote.organization_id == org, TaxQuote.document_type == "invoice",
                                     TaxQuote.document_id == Invoice.id, TaxQuote.status.in_(list(ISSUABLE_QUOTE_STATUSES))))
    rows = (db.query(Invoice.seller_entity_id, SellerLegalEntity.legal_name)
            .join(SellerLegalEntity, SellerLegalEntity.id == Invoice.seller_entity_id)
            .filter(Invoice.organization_id == org, SellerLegalEntity.organization_id == org,
                    Invoice.status == InvoiceStatus.DRAFT, Invoice.is_active.isnot(False), Invoice.deleted_at.is_(None),
                    SellerLegalEntity.tax_regime == EntityTaxRegime.GOVERNED, ~determined)
            .all())
    by_seller: dict = {}
    for seller_id, name in rows:
        row = by_seller.setdefault(seller_id, {"seller_entity_id": seller_id, "seller": name, "count": 0})
        row["count"] += 1
    return {"total": len(rows), "by_seller": sorted(by_seller.values(), key=lambda r: (-r["count"], r["seller_entity_id"])),
            "note": "Draft invoices of governed companies with no tax determined yet. Determine tax to issue them."}


def failed_calculations(db: Session, org: int, limit: int = 500) -> dict:
    """The failed-calculation queue grouped by reason, with owner and severity (counts only; no customer data)."""
    from app.modules.tax.exception_service import TaxExceptionService, _owner

    items = TaxExceptionService(db).list_exceptions(org, limit=limit).get("items", [])
    by_code: dict = {}
    for it in items:
        code = it.get("code") or "UNKNOWN"
        row = by_code.setdefault(code, {"code": code, "count": 0, **{k: v for k, v in _owner(code).items()
                                                                      if k in ("owner", "severity", "next_action")}})
        row["count"] += 1
    return {"total": len(items), "by_reason": sorted(by_code.values(), key=lambda r: (-r["count"], r["code"])),
            "note": "Open each one from Taxes > Exceptions; re-quoting is the only way to clear it."}
