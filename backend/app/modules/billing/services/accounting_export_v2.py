"""
app/modules/billing/services/accounting_export_v2.py
---------------------------------------------------
Versioned CSV + JSON export (ZoikoSuite decision 10). A download for a person to hand to an accountant: it does NOT
post anything to ZoikoSuite, and the screen says so.

Package (one ZIP): manifest.json, documents.csv, lines.csv, tax_components.csv, allocations.csv, export.json.

  * Read only, one organization only. Drafts, failed or pending payments and anything not issued are excluded because
    the existing candidate rules exclude them (the v1 export and this one share ``_candidates``).
  * Tax facts come from ``issued_tax_facts`` (stored values, never recomputed).
  * Money is exact decimal text. Files are UTF-8. Text cells that could be read as a spreadsheet formula are
    neutralised; amount columns are checked against a strict decimal pattern instead, so "-20.00" stays exact.
  * Privacy allowlist: only the columns named below are written. No customer names, emails, addresses or tax ids.
  * Period is half-open in UTC: [start 00:00:00Z, end_exclusive 00:00:00Z). The caller's inclusive end date is turned
    into end + 1 day.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional

from app.core.exceptions import BadRequestException
from app.modules.billing.debit_note_models import DebitNote
from app.modules.billing.models import BillingAuditAction, CreditNote, Invoice, PaymentAllocation
from app.modules.billing.services.accounting_export_service import AccountingExportService, _money
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.tax.issued_tax_facts import issued_tax_facts

SCHEMA_VERSION = "zoiko-billing-export/2"
_DECIMAL = re.compile(r"^-?\d+(\.\d+)?$")
_FORMULA_LEAD = ("=", "+", "-", "@", "\t", "\r")

DOCUMENT_COLUMNS = ["record_type", "record_id", "number", "status", "document_date", "currency", "net", "tax", "gross",
                    "customer_code", "seller_entity_id", "original_invoice_id"]
LINE_COLUMNS = ["document_type", "document_id", "line_id", "line_number", "tax_code", "taxable_base", "tax_amount"]
COMPONENT_COLUMNS = ["document_type", "document_id", "line_id", "component_id", "component_code", "tax_type", "jurisdiction",
                     "rate", "taxable_base", "amount", "reporting_code"]
ALLOCATION_COLUMNS = ["allocation_id", "payment_id", "invoice_id", "currency", "amount"]
_AMOUNT_COLS = {"net", "tax", "gross", "taxable_base", "tax_amount", "amount"}


def safe_cell(value, column: str = "") -> str:
    """Text for one CSV cell. Amount columns must be exact decimals (or empty / NOT_RECORDED); other text that starts
    with a formula character gets a leading apostrophe so a spreadsheet never evaluates it."""
    if value is None:
        return ""
    text = str(value)
    if column in _AMOUNT_COLS:
        if text in ("", "NOT_RECORDED"):
            return text
        if not _DECIMAL.match(text):
            raise ValueError(f"column {column} must be an exact decimal, got {text!r}")
        return text
    if text.startswith(_FORMULA_LEAD):
        return "'" + text
    return text


def _csv(columns: List[str], rows: List[dict]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    w.writerow(columns)
    for r in rows:
        w.writerow([safe_cell(r.get(c), c) for c in columns])
    return buf.getvalue().encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _utc(d: date) -> str:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ExportV2:
    def __init__(self, db):
        self.db = db

    def build(self, organization_id: int, user_id: Optional[int], start: date, end: date,
              ip_address: Optional[str] = None, now: Optional[datetime] = None, seller_entity_id: Optional[int] = None) -> dict:
        """Returns {"nothing_to_export", "export_id", "manifest", "files": {name: bytes}}. Audit-logged."""
        svc = AccountingExportService(self.db)
        svc._validate_period(start, end)
        svc._require_reporting_certification(organization_id, "file_json")
        now = now or datetime.now(timezone.utc)
        end_exclusive = end + timedelta(days=1)
        cands = svc._candidates(organization_id, start, end, seller_entity_id)

        documents: List[dict] = []
        lines: List[dict] = []
        components: List[dict] = []
        facts_by_doc: Dict[str, dict] = {}
        models = {"invoice": Invoice, "credit_note": CreditNote, "debit_note": DebitNote}
        payment_ids: List[int] = []
        invoice_ids: List[int] = []

        for c in cands:
            t, rid, d = c["type"], c["id"], c["data"]
            if t in models:
                gross, net, tax = d.get("total_amount"), d.get("subtotal"), d.get("tax_amount")
                documents.append({"record_type": t, "record_id": rid, "number": d.get("number"), "status": d.get("status"),
                                  "document_date": d.get("issue_date"), "currency": c["currency"], "net": net, "tax": tax,
                                  "gross": gross, "customer_code": d.get("customer_code"),
                                  "seller_entity_id": d.get("seller_entity_id"), "original_invoice_id": d.get("invoice_id")})
                doc = (self.db.query(models[t]).filter(models[t].id == rid, models[t].organization_id == organization_id).first())
                if doc is None:
                    continue
                if t == "invoice":
                    invoice_ids.append(rid)
                facts = issued_tax_facts(doc)
                facts_by_doc[f"{t}:{rid}"] = facts
                flines = facts["lines"] if isinstance(facts["lines"], list) else []
                for ln in flines:
                    lines.append({"document_type": t, "document_id": rid, "line_id": ln.get("line_id"),
                                  "line_number": ln.get("line_number"), "tax_code": ln.get("tax_code"),
                                  "taxable_base": ln.get("taxable_base"), "tax_amount": ln.get("tax_amount")})
                    comps = ln.get("components")
                    for comp in (comps if isinstance(comps, list) else []):
                        components.append({"document_type": t, "document_id": rid, "line_id": ln.get("line_id"),
                                           "component_id": comp.get("component_id"), "component_code": comp.get("component_code"),
                                           "tax_type": comp.get("tax_type"), "jurisdiction": comp.get("jurisdiction"),
                                           "rate": comp.get("rate"), "taxable_base": comp.get("taxable_base"),
                                           "amount": comp.get("amount"), "reporting_code": comp.get("reporting_code")})
            elif t == "payment":
                payment_ids.append(rid)
                documents.append({"record_type": "payment", "record_id": rid, "number": d.get("number"), "status": d.get("status"),
                                  "document_date": d.get("payment_date"), "currency": c["currency"], "net": d.get("net_amount"),
                                  "tax": None, "gross": d.get("amount"), "customer_code": d.get("customer_code"),
                                  "seller_entity_id": None, "original_invoice_id": None})

        allocations: List[dict] = []
        if payment_ids:
            cur = {r["record_id"]: r["currency"] for r in documents if r["record_type"] == "payment"}
            for a in (self.db.query(PaymentAllocation).filter(PaymentAllocation.organization_id == organization_id,
                                                              PaymentAllocation.payment_id.in_(payment_ids))
                      .order_by(PaymentAllocation.id).all()):
                allocations.append({"allocation_id": a.id, "payment_id": a.payment_id, "invoice_id": a.invoice_id,
                                    "currency": cur.get(a.payment_id), "amount": _money(a.amount)})

        export_id = f"exp2-{uuid.uuid4().hex[:24]}"
        export_json = {"schema": SCHEMA_VERSION, "export_id": export_id, "documents": documents, "lines": lines,
                       "tax_components": components, "allocations": allocations,
                       "issued_tax_facts": facts_by_doc}
        files = {
            "documents.csv": _csv(DOCUMENT_COLUMNS, documents),
            "lines.csv": _csv(LINE_COLUMNS, lines),
            "tax_components.csv": _csv(COMPONENT_COLUMNS, components),
            "allocations.csv": _csv(ALLOCATION_COLUMNS, allocations),
            "export.json": json.dumps(export_json, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8"),
        }

        totals: Dict[str, Dict[str, dict]] = {}
        for r in documents:
            slot = totals.setdefault(r["record_type"], {}).setdefault(r["currency"] or "", {"count": 0, "gross": Decimal("0")})
            slot["count"] += 1
            slot["gross"] += Decimal(r["gross"] or "0")
        manifest = {
            "schema_version": SCHEMA_VERSION, "export_id": export_id, "organization_id": organization_id,
            "scope": "issued documents, cleared payments and payment allocations",
            "seller": "ALL_SELLERS_OF_ORGANIZATION" if seller_entity_id is None else f"SELLER_ENTITY:{seller_entity_id}",
            "period": {"start": _utc(start), "end_exclusive": _utc(end_exclusive), "interval": "[start, end_exclusive)"},
            "as_of": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "posted_to_zoikosuite": False,
            "counts": {"documents": len(documents), "lines": len(lines), "tax_components": len(components),
                       "allocations": len(allocations)},
            "row_ids": {"documents": [f"{r['record_type']}:{r['record_id']}" for r in documents],
                        "allocations": [r["allocation_id"] for r in allocations]},
            "totals": {t: {cur: {"count": v["count"], "gross": _money(v["gross"])} for cur, v in sorted(by.items())}
                       for t, by in sorted(totals.items())},
            "files": {name: {"sha256": _sha(data), "bytes": len(data)} for name, data in sorted(files.items())},
        }
        files["manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8")

        BillingAuditService(self.db).log(
            organization_id, user_id, BillingAuditAction.EXPORT, "AccountingExportV2", None,
            new_values={"export_id": export_id, "format": "csv_json_package", "file": f"{export_id}.zip",
                        "seller_entity_id": seller_entity_id, "period_start": start, "period_end": end,
                        "documents": len(documents), "manifest_sha256": _sha(files["manifest.json"])},
            ip_address=ip_address)
        return {"nothing_to_export": not documents and not allocations, "export_id": export_id, "manifest": manifest,
                "files": files}

    @staticmethod
    def to_zip(files: Dict[str, bytes]) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name in sorted(files):
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))   # fixed time: same content, same zip
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, files[name])
        return buf.getvalue()
