"""Legacy export migration (ZS-INT-19): maps the old accounting-export idempotency keys to ZoikoSuite effect ids and quarantines
earlier receipts. Billing side only: it writes effects, key-map rows and exceptions in Billing's own tables, and it NEVER writes
an outbox row, so nothing is sent.

* Dry run (the default) reads and counts; it saves nothing.
* A real run needs ``zoikosuite.outbox_recording`` on for the tenant (everything stays off otherwise) and is repeatable: an effect
  that already exists is UNCHANGED, a key that is already mapped is left alone, and one LEGACY_RECEIPT exception exists per effect.
* Each document the old export marked SENT becomes an effect plus an OPEN LEGACY_RECEIPT exception: the old export never had a
  confirmation from the Suite, so a person compares it with the Suite before anything is trusted. A document whose figures changed
  since the old export is reported as CONFLICT by the registry, as always.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.modules.zoikosuite import recording
from app.modules.zoikosuite.effects import EffectRegistry, effect_id_for, effect_kind_of
from app.modules.zoikosuite.models import ZoikoSuiteEffectKeyMap, ZoikoSuiteException

SENT = "SENT"


def _source(db: Session, organization_id: int, record_type: str, record_id: int):
    """(candidate, components) for one old export record, or None when the document is gone or is not an effect."""
    from app.modules.billing.debit_note_models import DebitNote
    from app.modules.billing.models import CreditNote, Invoice, Payment

    model = {"invoice": Invoice, "credit_note": CreditNote, "debit_note": DebitNote, "payment": Payment}.get(record_type)
    if model is None:
        return None
    doc = db.query(model).filter(model.organization_id == organization_id, model.id == record_id).first()
    if doc is None:
        return None
    code = recording._code(db, organization_id, getattr(doc, "customer_id", None))
    if record_type == "invoice":
        return recording.invoice_candidate(doc, code), recording._components(db, organization_id, doc.tax_quote_id)
    if record_type == "credit_note":
        return recording.credit_note_candidate(doc, code), recording.credit_note_components(db, doc)
    if record_type == "debit_note":
        return recording.debit_note_candidate(doc, code), recording.debit_note_components(db, doc)
    return recording.payment_candidate(doc, code), None


def run(db: Session, organization_id: int, *, dry_run: bool = True, limit: int = 1000) -> dict:
    from app.modules.billing.accounting_export_models import AccountingExportRecord

    if not dry_run and not recording.enabled(organization_id):
        return {"dry_run": False, "skipped": "ZoikoSuite recording is off for this organization; nothing was written.", **_zero()}
    rows = (db.query(AccountingExportRecord).filter(AccountingExportRecord.organization_id == organization_id,
                                                    AccountingExportRecord.status == SENT)
            .order_by(AccountingExportRecord.id).limit(max(1, min(int(limit or 1000), 5000))).all())
    mapped = {m.legacy_key for m in db.query(ZoikoSuiteEffectKeyMap.legacy_key).filter(ZoikoSuiteEffectKeyMap.organization_id == organization_id)}
    held = {x.effect_id for x in db.query(ZoikoSuiteException.effect_id).filter(
        ZoikoSuiteException.organization_id == organization_id, ZoikoSuiteException.kind == "LEGACY_RECEIPT")}
    out = {"dry_run": dry_run, **_zero()}
    registry = EffectRegistry(db)
    for r in rows:
        out["examined"] += 1
        built = _source(db, organization_id, r.record_type, r.record_id)
        if built is None:
            out["skipped_missing_or_not_an_effect"] += 1
            continue
        candidate, components = built
        kind = effect_kind_of(candidate)
        if kind is None:
            out["skipped_missing_or_not_an_effect"] += 1
            continue
        eid = effect_id_for(organization_id, candidate["data"].get("seller_entity_id"), kind, candidate["type"], candidate["id"])
        if r.idempotency_key in mapped:
            out["already_mapped"] += 1
        else:
            out["would_map" if dry_run else "mapped"] += 1
        if eid in held:
            out["already_quarantined"] += 1
        else:
            out["would_quarantine" if dry_run else "quarantined"] += 1
        if dry_run:
            continue
        outcome, _ = registry.record(organization_id, candidate, components, legacy_key=r.idempotency_key)
        if outcome == "CONFLICT":
            out["conflicts"] += 1
        mapped.add(r.idempotency_key)
        if eid not in held:
            db.add(ZoikoSuiteException(organization_id=organization_id, effect_id=eid, kind="LEGACY_RECEIPT", status="OPEN",
                                       detail={"legacy_key": r.idempotency_key, "record_type": r.record_type, "record_id": r.record_id,
                                               "action": "sent by the old export, not confirmed by ZoikoSuite; held; never resent automatically"}))
            held.add(eid)
    if not dry_run:
        db.flush()
    return out


def _zero() -> dict:
    return {"examined": 0, "would_map": 0, "mapped": 0, "already_mapped": 0, "would_quarantine": 0, "quarantined": 0,
            "already_quarantined": 0, "skipped_missing_or_not_an_effect": 0, "conflicts": 0}
