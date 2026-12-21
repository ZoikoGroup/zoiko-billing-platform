"""ZS-INT-19: legacy export keys mapped to effect ids and earlier receipts quarantined. Dry run saves nothing; a real run needs
recording on, is repeatable, never writes an outbox row (nothing is sent)."""
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.modules.billing.accounting_export_models import AccountingExportBatch, AccountingExportRecord
from app.modules.zoikosuite import legacy_backfill as lb
from app.modules.zoikosuite.models import ZoikoSuiteEffect, ZoikoSuiteEffectKeyMap, ZoikoSuiteException, ZoikoSuiteOutbox
from tests.test_zoikosuite_recording import _clean, _on, issued  # noqa: F401
from tests.test_tax_phase3a_governed import w  # noqa: F401

NOW = datetime(2026, 6, 15, tzinfo=timezone.utc)


def _sent(w, record_type, record_id, key, status="SENT"):
    db = w["db"]
    b = db.query(AccountingExportBatch).filter(AccountingExportBatch.organization_id == w["org"].id).first()
    if b is None:
        b = AccountingExportBatch(organization_id=w["org"].id, target="file_json", batch_key="bk", period_start=date(2026, 1, 1),
                                  period_end=date(2026, 12, 31), status="COMPLETED", created_at=NOW, last_run_at=NOW)
        db.add(b)
        db.flush()
    db.add(AccountingExportRecord(organization_id=w["org"].id, batch_id=b.id, target="file_json", record_type=record_type,
                                  record_id=record_id, idempotency_key=key, content_hash="h", currency="GBP", amount=Decimal("1"),
                                  status=status, created_at=NOW))
    db.commit()


def _count(w, model):
    return w["db"].query(model).filter(model.organization_id == w["org"].id).count()


def test_dry_run_counts_and_saves_nothing_even_with_recording_off(w):
    inv = issued(w)
    _sent(w, "invoice", inv.id, "k-inv")
    out = lb.run(w["db"], w["org"].id)
    assert out["dry_run"] is True and out["examined"] == 1 and out["would_map"] == 1 and out["would_quarantine"] == 1
    assert [_count(w, m) for m in (ZoikoSuiteEffect, ZoikoSuiteEffectKeyMap, ZoikoSuiteException, ZoikoSuiteOutbox)] == [0, 0, 0, 0]


def test_a_real_run_with_recording_off_writes_nothing(w):
    inv = issued(w)
    _sent(w, "invoice", inv.id, "k-inv")
    out = lb.run(w["db"], w["org"].id, dry_run=False)
    assert "skipped" in out and _count(w, ZoikoSuiteEffect) == 0


def test_a_real_run_maps_the_key_holds_the_receipt_and_sends_nothing_and_a_repeat_changes_nothing(w, monkeypatch):
    _on(monkeypatch)
    inv = issued(w)
    from app.modules.zoikosuite.queue_view import queue
    before_outbox = _count(w, ZoikoSuiteOutbox)
    _sent(w, "invoice", inv.id, "k-inv")
    _sent(w, "invoice", inv.id, "k-failed", status="FAILED")             # only what the old export marked SENT is migrated
    out = lb.run(w["db"], w["org"].id, dry_run=False)
    w["db"].commit()
    assert out["examined"] == 1 and out["mapped"] == 1 and out["quarantined"] == 1
    mapped = w["db"].query(ZoikoSuiteEffectKeyMap).filter(ZoikoSuiteEffectKeyMap.legacy_key == "k-inv").one()
    held = w["db"].query(ZoikoSuiteException).filter(ZoikoSuiteException.kind == "LEGACY_RECEIPT").all()
    assert len(held) == 1 and held[0].effect_id == mapped.effect_id and held[0].status == "OPEN"
    assert _count(w, ZoikoSuiteOutbox) == before_outbox                 # the backfill queues nothing
    again = lb.run(w["db"], w["org"].id, dry_run=False)
    assert again["mapped"] == 0 and again["quarantined"] == 0 and again["already_mapped"] == 1 and again["already_quarantined"] == 1
    assert len(w["db"].query(ZoikoSuiteException).filter(ZoikoSuiteException.kind == "LEGACY_RECEIPT").all()) == 1
    item = next(i for i in queue(w["db"], w["org"].id)["items"] if i.get("kind") == "LEGACY_RECEIPT" or "old accounting export" in str(i))
    assert item


def test_a_missing_document_is_skipped_and_other_tenants_are_untouched(w, monkeypatch):
    _on(monkeypatch)
    _sent(w, "invoice", 999999, "k-gone")
    out = lb.run(w["db"], w["org"].id, dry_run=False)
    assert out["skipped_missing_or_not_an_effect"] == 1 and out["mapped"] == 0
    from tests.conftest import make_organization
    other = make_organization(w["db"], code="LBX", name="Other")
    assert lb.run(w["db"], other.id)["examined"] == 0
