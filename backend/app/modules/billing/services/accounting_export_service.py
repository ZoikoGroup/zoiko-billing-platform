"""
app/modules/billing/services/accounting_export_service.py
--------------------------------------------------------
Per-tenant accounting export (P1-7). Billing keeps no ledger: it exports invoices, payments, credit and
debit notes and their tax components to the tenant's accounting system (ZoikoSuite first).

Guarantees
  * strictly organization_id scoped: every source query and every export row carries the organization;
  * idempotent: the batch id is stable per organization + target + period, every record has an
    idempotency key = SHA-256(organization, target, record type, record id, content). A re-run skips
    what the target already holds; a record whose content changed is sent as a new revision that
    names the one it replaces; the target must treat the key as the identity (DUPLICATE, not a copy);
  * never moves or changes Billing data: it only reads documents and writes its own export rows;
  * reconciliation per batch: for every record type and currency, count and total in Billing for the
    period against what the target holds; any difference is reported (never hidden or fixed).
"""
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.billing.accounting_export_models import (
    AccountingExportBatch, AccountingExportRecord, ExportBatchStatus, ExportRecordStatus,
)
from app.modules.billing.debit_note_models import DebitNote, DebitNoteTaxLine
from app.modules.billing.models import (
    BillingAuditAction, BillingCustomer, CreditNote, CreditNoteStatus, Invoice, InvoiceStatus, Payment, PaymentStatus,
)
from app.modules.billing.services.accounting_export_contract import (
    ExportRecordPayload, SinkUnavailable, available_targets, resolve_sink, target_label,
)
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.tax.quote_models import CreditNoteTaxLine, TaxQuoteComponent

MAX_PERIOD_DAYS = 366
CHUNK = 200
RECORD_TYPES = ("invoice", "payment", "credit_note", "debit_note", "tax_component",
                "credit_note_tax_line", "debit_note_tax_line")
_Q = Decimal("0.01")
_Q3 = Decimal("0.001")


def _money(v) -> str:
    """Amount as a string with 2 decimals, or 3 when the third decimal is not zero (KWD, BHD, OMR, JOD, TND).

    A 2-decimal amount keeps its exact old text ("100.00", also for JPY) so existing idempotency keys do not
    change; a 3-decimal amount keeps its third digit instead of being cut to 2 decimals."""
    text = str(Decimal(str(v or 0)).quantize(_Q3))
    return text[:-1] if text.endswith("0") else text


def _now() -> datetime:
    return datetime.now(timezone.utc)


def batch_key(organization_id: int, target: str, start: date, end: date) -> str:
    return hashlib.sha256(f"{organization_id}|{target}|{start.isoformat()}|{end.isoformat()}".encode()).hexdigest()


def idempotency_key(organization_id: int, target: str, record_type: str, record_id: int, content: dict) -> str:
    body = json.dumps(content, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(f"{organization_id}|{target}|{record_type}|{record_id}|{body}".encode()).hexdigest()


def _d(v):
    return v.isoformat() if v is not None else None


class AccountingExportService:
    def __init__(self, db: Session):
        self.db = db

    # ── candidates: what Billing holds for the period (read only) ─────────────

    def _seller_filter(self, org: int, seller_entity_id: Optional[int]):
        """Validate the seller belongs to this organization (a foreign id is a 404) and say which documents belong to it.
        Documents with no seller recorded (older ones) belong to the organization's default seller."""
        if seller_entity_id is None:
            return None
        from app.modules.tax.legal_entity_service import LegalEntityService

        entity = LegalEntityService(self.db).get_entity(seller_entity_id, org)
        return entity

    def _candidates(self, org: int, start: date, end: date, seller_entity_id: Optional[int] = None) -> List[dict]:
        db = self.db
        seller = self._seller_filter(org, seller_entity_id)

        def _mine(col):
            if seller is None:
                return None
            return or_(col == seller.id, col.is_(None)) if seller.is_default else (col == seller.id)
        out: List[dict] = []
        codes = {c.id: c.customer_code for c in db.query(BillingCustomer.id, BillingCustomer.customer_code)
                 .filter(BillingCustomer.organization_id == org).all()}

        iq = db.query(Invoice).filter(Invoice.organization_id == org, Invoice.deleted_at.is_(None),
                                      Invoice.status != InvoiceStatus.DRAFT,
                                      Invoice.issue_date >= start, Invoice.issue_date <= end)
        if seller is not None:
            iq = iq.filter(_mine(Invoice.seller_entity_id))
        invoices = iq.all()
        for i in invoices:
            out.append(dict(type="invoice", id=i.id, currency=i.currency or "", amount=_money(i.total_amount), data={
                "number": i.invoice_number, "customer_code": codes.get(i.customer_id), "seller_entity_id": i.seller_entity_id,
                "status": i.status.value, "issue_date": _d(i.issue_date), "due_date": _d(i.due_date), "tax_date": _d(i.tax_date),
                "subtotal": _money(i.subtotal), "discount_amount": _money(i.discount_amount), "tax_amount": _money(i.tax_amount),
                "shipping_amount": _money(i.shipping_amount), "round_off": _money(i.round_off),
                "total_amount": _money(i.total_amount), "exchange_rate": str(i.exchange_rate or 1),
                "tax_quote_id": i.tax_quote_id}))
        quote_to_invoice = {i.tax_quote_id: i for i in invoices if i.tax_quote_id}
        if quote_to_invoice:
            comps = (db.query(TaxQuoteComponent).filter(TaxQuoteComponent.organization_id == org,
                                                        TaxQuoteComponent.tax_quote_id.in_(list(quote_to_invoice))).all())
            for c in comps:
                inv = quote_to_invoice[c.tax_quote_id]
                out.append(dict(type="tax_component", id=c.id, currency=inv.currency or "", amount=_money(c.tax_amount), data={
                    "invoice_number": inv.invoice_number, "component_code": c.component_code,
                    "rate_percent": str(c.rate_percent), "tax_amount": _money(c.tax_amount),
                    "reporting_code": c.reporting_code, "reverse_charge": bool(c.is_reverse_charge)}))

        pq = db.query(Payment).filter(Payment.organization_id == org, Payment.deleted_at.is_(None),
                                      Payment.status.in_([PaymentStatus.CLEARED, PaymentStatus.REFUNDED]),
                                      Payment.payment_date >= start, Payment.payment_date <= end)
        if seller is not None:
            # A payment has no seller of its own: it belongs to the seller whose invoices it is allocated to.
            from app.modules.billing.models import PaymentAllocation

            allocated = (db.query(PaymentAllocation.payment_id).join(Invoice, Invoice.id == PaymentAllocation.invoice_id)
                         .filter(PaymentAllocation.organization_id == org, _mine(Invoice.seller_entity_id)))
            pq = pq.filter(Payment.id.in_(allocated))
        payments = pq.all()
        for p in payments:
            out.append(dict(type="payment", id=p.id, currency=p.currency or "", amount=_money(p.amount), data={
                "number": p.payment_number, "customer_code": codes.get(p.customer_id), "status": p.status.value,
                "payment_type": p.payment_type.value, "payment_date": _d(p.payment_date), "amount": _money(p.amount),
                "gateway_fee": _money(p.gateway_fee), "net_amount": _money(p.net_amount),
                "exchange_rate": str(p.exchange_rate or 1)}))

        nq = db.query(CreditNote).filter(CreditNote.organization_id == org, CreditNote.deleted_at.is_(None),
                                         CreditNote.status != CreditNoteStatus.DRAFT,
                                         CreditNote.issue_date >= start, CreditNote.issue_date <= end)
        if seller is not None:
            nq = nq.filter(_mine(CreditNote.seller_entity_id))
        notes = nq.all()
        for n in notes:
            out.append(dict(type="credit_note", id=n.id, currency=n.currency or "", amount=_money(n.total_amount), data={
                "number": n.credit_note_number, "customer_code": codes.get(n.customer_id), "invoice_id": n.invoice_id,
                "status": n.status.value, "issue_date": _d(n.issue_date), "subtotal": _money(n.subtotal),
                "tax_amount": _money(n.tax_amount), "total_amount": _money(n.total_amount)}))
        if notes:
            by_id = {n.id: n for n in notes}
            for t in (db.query(CreditNoteTaxLine).filter(CreditNoteTaxLine.organization_id == org,
                                                         CreditNoteTaxLine.credit_note_id.in_(list(by_id))).all()):
                comp = (db.query(TaxQuoteComponent).filter(TaxQuoteComponent.organization_id == org,
                                                           TaxQuoteComponent.id == t.tax_quote_component_id).first())
                out.append(dict(type="credit_note_tax_line", id=t.id, currency=by_id[t.credit_note_id].currency or "",
                                amount=_money(t.credited_tax), data={
                                    "credit_note_number": by_id[t.credit_note_id].credit_note_number,
                                    "component_code": comp.component_code if comp else None,
                                    "credited_base": _money(t.credited_base), "credited_tax": _money(t.credited_tax)}))

        dq = db.query(DebitNote).filter(DebitNote.organization_id == org,
                                        DebitNote.issue_date >= start, DebitNote.issue_date <= end)
        if seller is not None:
            dq = dq.filter(_mine(DebitNote.seller_entity_id))
        debits = dq.all()
        for n in debits:
            out.append(dict(type="debit_note", id=n.id, currency=n.currency, amount=_money(n.total_amount), data={
                "number": n.debit_note_number, "customer_code": codes.get(n.customer_id), "invoice_id": n.invoice_id,
                "seller_entity_id": n.seller_entity_id, "status": n.status.value, "issue_date": _d(n.issue_date),
                "subtotal": _money(n.subtotal), "tax_amount": _money(n.tax_amount), "total_amount": _money(n.total_amount)}))
        if debits:
            by_id = {n.id: n for n in debits}
            for t in (db.query(DebitNoteTaxLine).filter(DebitNoteTaxLine.organization_id == org,
                                                        DebitNoteTaxLine.debit_note_id.in_(list(by_id))).all()):
                out.append(dict(type="debit_note_tax_line", id=t.id, currency=by_id[t.debit_note_id].currency,
                                amount=_money(t.tax_amount), data={
                                    "debit_note_number": by_id[t.debit_note_id].debit_note_number,
                                    "component_code": t.component_code, "rate_percent": str(t.rate_percent),
                                    "taxable_base": _money(t.taxable_base), "tax_amount": _money(t.tax_amount)}))
        return out

    # ── run ────────────────────────────────────────────────────────────────

    def _require_reporting_certification(self, organization_id: int, target: str) -> None:
        """R2-2 (Q2): the REPORTING flag gates the WHOLE run for the export target, never a single record (a
        partial export would leave a tenant's books silently incomplete). Not enabled: the run does not start."""
        from app.modules.tax import certification_enforcement as cert

        outcome = cert.evaluate(self.db, "REPORTING", "accounting_export.run", cert.export_parts(self.db, organization_id, target),
                                organization_id=organization_id, commit_on_block=True)
        if outcome.blocked:
            raise BadRequestException(outcome.message)

    def _require_connected(self, sink, organization_id: int, target: str) -> None:
        """A target that is not connected blocks the whole run before any record is built (never per record)."""
        try:
            ok = bool(sink.is_connected(organization_id))
        except Exception:                               # fail closed
            ok = False
        if not ok:
            raise BadRequestException(
                f"{target_label(target)} is not connected. It is available once your {target_label(target)} "
                "connection is set up.")

    def download_json(self, organization_id: int, user_id: Optional[int], start: date, end: date,
                      ip_address: Optional[str] = None, seller_entity_id: Optional[int] = None) -> dict:
        """Tenant JSON export as a file download: the document is built for the caller's own organization only,
        returned in the response and audit-logged. Nothing is written to ACCOUNTING_EXPORT_DIR (that sink stays
        for internal/ops code paths that call run() with the file_json target)."""
        self._validate_period(start, end)
        self._require_reporting_certification(organization_id, "file_json")
        keyed = self._candidates(organization_id, start, end, seller_entity_id)
        for c in keyed:
            c["key"] = idempotency_key(organization_id, "file_json", c["type"], c["id"],
                                       {"currency": c["currency"], "amount": c["amount"], "data": c["data"]})
        batch_ref = f"export-{batch_key(organization_id, 'file_json', start, end)[:24]}"
        records = [{"idempotency_key": c["key"], "record_type": c["type"], "record_id": c["id"],
                    "currency": c["currency"], "amount": c["amount"], "supersedes_key": None, "data": c["data"]}
                   for c in keyed]
        BillingAuditService(self.db).log(
            organization_id, user_id, BillingAuditAction.EXPORT, "AccountingExport", None,
            new_values={"target": "file_json", "format": "json", "file": f"{batch_ref}.json", "seller_entity_id": seller_entity_id,
                        "period_start": start, "period_end": end, "record_count": len(records), "batch_ref": batch_ref},
            ip_address=ip_address)
        return {"nothing_to_export": not records, "batch": batch_ref, "period_start": start.isoformat(),
                "period_end": end.isoformat(), "record_count": len(records), "records": records}

    @staticmethod
    def _validate_period(start: date, end: date) -> None:
        if end < start:
            raise BadRequestException("The period end is before its start.")
        if (end - start).days > MAX_PERIOD_DAYS:
            raise BadRequestException(f"An export period is at most {MAX_PERIOD_DAYS} days.")

    def run(self, organization_id: int, user_id: Optional[int], target: str, start: date, end: date) -> dict:
        if target not in available_targets():
            raise BadRequestException("Unknown export target.")
        self._validate_period(start, end)
        sink = resolve_sink(target)
        self._require_connected(sink, organization_id, target)
        self._require_reporting_certification(organization_id, target)
        db, org = self.db, organization_id
        keyed = self._candidates(org, start, end)
        if not keyed:                                   # nothing to send: no batch, no empty history row
            return {"nothing_to_export": True, "target": target, "period_start": start.isoformat(),
                    "period_end": end.isoformat(), "records_sent": 0, "records_failed": 0}
        key = batch_key(org, target, start, end)
        batch = db.query(AccountingExportBatch).filter_by(organization_id=org, target=target, batch_key=key).first()
        if batch is None:
            batch = AccountingExportBatch(organization_id=org, target=target, batch_key=key, period_start=start,
                                          period_end=end, status=ExportBatchStatus.PARTIAL.value, runs=1,
                                          records_sent=0, records_failed=0, created_by=user_id,
                                          created_at=_now(), last_run_at=_now())
            db.add(batch)
        else:
            batch.runs += 1
            batch.last_run_at = _now()
        db.flush()
        batch_ref = f"batch-{key[:24]}"

        for c in keyed:
            c["key"] = idempotency_key(org, target, c["type"], c["id"],
                                       {"currency": c["currency"], "amount": c["amount"], "data": c["data"]})

        existing: Dict[str, AccountingExportRecord] = {
            r.idempotency_key: r for r in db.query(AccountingExportRecord).filter(
                AccountingExportRecord.organization_id == org, AccountingExportRecord.target == target,
                AccountingExportRecord.idempotency_key.in_([c["key"] for c in keyed] or [""])).all()}
        # earlier revisions of the same source record still SENT (superseded once a changed one is delivered)
        sent_by_source = defaultdict(list)
        for r in db.query(AccountingExportRecord).filter(
                AccountingExportRecord.organization_id == org, AccountingExportRecord.target == target,
                AccountingExportRecord.status == ExportRecordStatus.SENT.value,
                AccountingExportRecord.record_id.in_([c["id"] for c in keyed] or [0])).all():
            sent_by_source[(r.record_type, r.record_id)].append(r)

        pending = []
        for c in keyed:
            rec = existing.get(c["key"])
            if rec is not None and rec.status == ExportRecordStatus.SENT.value:
                continue
            older = [r for r in sent_by_source.get((c["type"], c["id"]), []) if r.idempotency_key != c["key"]]
            supersedes = older[0].idempotency_key if older else None
            if rec is None:
                rec = AccountingExportRecord(
                    organization_id=org, batch_id=batch.id, target=target, record_type=c["type"], record_id=c["id"],
                    idempotency_key=c["key"], content_hash=c["key"], currency=c["currency"], amount=Decimal(c["amount"]),
                    status=ExportRecordStatus.FAILED.value, attempts=0, supersedes_key=supersedes, created_at=_now())
                db.add(rec)
            else:                                              # FAILED earlier, or an older revision coming back
                rec.supersedes_key = supersedes
            pending.append((c, rec, older))
        db.flush()

        for i in range(0, len(pending), CHUNK):
            chunk = pending[i:i + CHUNK]
            payloads = [ExportRecordPayload(c["key"], c["type"], c["id"], c["currency"], c["amount"], c["data"],
                                            rec.supersedes_key) for c, rec, _ in chunk]
            try:
                results = sink.deliver(batch_ref, payloads)
            except SinkUnavailable:
                results = {}
            for c, rec, older in chunk:
                res = results.get(c["key"])
                rec.attempts += 1
                if res is not None and res.delivered:
                    rec.status = ExportRecordStatus.SENT.value
                    rec.external_ref = res.external_ref
                    rec.error_code = None
                    rec.sent_at = _now()
                    for o in older:
                        o.status = ExportRecordStatus.SUPERSEDED.value
                else:
                    rec.status = ExportRecordStatus.FAILED.value
                    rec.error_code = "SINK_UNAVAILABLE" if res is None else (res.error_code or res.status.upper())
            db.commit()

        reconciliation = self._reconcile(org, target, batch, keyed)
        rows = self._batch_records(org, batch.id)
        sent_now = sum(1 for r in rows if r.status == ExportRecordStatus.SENT.value)
        failed = sum(1 for r in rows if r.status == ExportRecordStatus.FAILED.value)
        batch.records_sent, batch.records_failed = sent_now, failed
        batch.reconciliation = reconciliation
        batch.reconciled = 1 if reconciliation["matched"] else 0
        if reconciliation["matched"] and failed == 0:
            batch.status = ExportBatchStatus.COMPLETED.value
        elif sent_now == 0 and keyed:
            batch.status = ExportBatchStatus.FAILED.value
        else:
            batch.status = ExportBatchStatus.PARTIAL.value
        db.commit()
        return self.view(batch)

    def _batch_records(self, org, batch_id):
        return (self.db.query(AccountingExportRecord)
                .filter(AccountingExportRecord.organization_id == org, AccountingExportRecord.batch_id == batch_id).all())

    def _reconcile(self, org: int, target: str, batch, candidates: List[dict]) -> dict:
        """Billing (candidates) against the target (SENT records holding the candidates' current keys)."""
        sent_keys = {k for (k,) in self.db.query(AccountingExportRecord.idempotency_key).filter(
            AccountingExportRecord.organization_id == org, AccountingExportRecord.target == target,
            AccountingExportRecord.status == ExportRecordStatus.SENT.value,
            AccountingExportRecord.idempotency_key.in_([c["key"] for c in candidates] or [""])).all()}
        table: Dict[str, Dict[str, dict]] = {}
        for c in candidates:
            row = table.setdefault(c["type"], {}).setdefault(
                c["currency"], {"bc": 0, "bt": Decimal("0"), "ec": 0, "et": Decimal("0")})
            row["bc"] += 1
            row["bt"] += Decimal(c["amount"])
            if c["key"] in sent_keys:
                row["ec"] += 1
                row["et"] += Decimal(c["amount"])
        matched = True
        by_type: Dict[str, dict] = {}
        for rtype in sorted(table):
            by_type[rtype] = {}
            for cur in sorted(table[rtype]):
                r = table[rtype][cur]
                cdiff, tdiff = r["bc"] - r["ec"], r["bt"] - r["et"]
                ok = cdiff == 0 and tdiff == 0
                matched = matched and ok
                by_type[rtype][cur] = {"billing_count": r["bc"], "billing_total": _money(r["bt"]),
                                       "exported_count": r["ec"], "exported_total": _money(r["et"]),
                                       "count_difference": cdiff, "total_difference": _money(tdiff), "matched": ok}
        # SENT rows of this batch whose key is no longer a current candidate (source changed or removed): flag
        current = {c["key"] for c in candidates}
        stale = sum(1 for r in self._batch_records(org, batch.id)
                    if r.status == ExportRecordStatus.SENT.value and r.idempotency_key not in current)
        if stale:
            matched = False
        return {"matched": matched, "by_type": by_type, "stale_exported_records": stale}

    # ── reads (organization scoped) ───────────────────────────────────────

    @staticmethod
    def derived_states(b) -> dict:
        """Server-derived delivery and reconciliation states (INT-002 section 05). Billing has no read-back from the
        destination yet, so a batch is never reported as verified: POSTED and MATCHED_AS_OF need that evidence."""
        sent, failed = b.records_sent or 0, b.records_failed or 0
        by_type = (b.reconciliation or {}).get("by_type") or {}
        if failed:
            delivery = "BLOCKED"
        elif sent:
            delivery = "SUBMITTED_PENDING"
        else:
            delivery = "READY"
        recon = "NOTHING_TO_EXPORT" if (not by_type and not sent and not failed) else "NOT_VERIFIED"
        return {"delivery_state": delivery, "reconciliation_state": recon,
                "reconciliation_basis": "billing_records_only", "verified_by_destination": False}

    def view(self, b: AccountingExportBatch) -> dict:
        return {**self.derived_states(b), "id": b.id, "target": b.target, "batch_ref": f"batch-{b.batch_key[:24]}",
                "period_start": b.period_start.isoformat(), "period_end": b.period_end.isoformat(),
                "status": b.status, "runs": b.runs, "records_sent": b.records_sent, "records_failed": b.records_failed,
                "reconciled": bool(b.reconciled), "reconciliation": b.reconciliation,
                "created_at": b.created_at.isoformat() if b.created_at else None,
                "last_run_at": b.last_run_at.isoformat() if b.last_run_at else None}

    def list_batches(self, organization_id: int, limit: int = 50) -> List[dict]:
        rows = (self.db.query(AccountingExportBatch).filter(AccountingExportBatch.organization_id == organization_id)
                .order_by(AccountingExportBatch.last_run_at.desc(), AccountingExportBatch.id.desc()).limit(limit).all())
        return [self.view(b) for b in rows]

    def get_batch(self, organization_id: int, batch_id: int) -> dict:
        b = (self.db.query(AccountingExportBatch)
             .filter(AccountingExportBatch.organization_id == organization_id, AccountingExportBatch.id == batch_id).first())
        if b is None:
            raise NotFoundException("Export batch not found")
        return self.view(b)
