"""R3-6: Accounting Export screen backend: readable targets, ZoikoSuite blocked before the run while not connected,
tenant JSON as an audit-logged download (never the server file sink), zero-record periods."""
import json
from types import SimpleNamespace

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.accounting_export_models import AccountingExportBatch, AccountingExportRecord
from app.modules.billing.models import BillingAuditAction, BillingAuditLog
from app.modules.billing.routers import accounting_export_router as router
from app.modules.billing.services import accounting_export_contract as contract
from app.modules.billing.services.accounting_export_service import AccountingExportService
from tests.test_accounting_export import END, START, run, world_with_documents, zs  # noqa: F401  (fixtures)
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)


def _caps(org):
    return {t["code"]: t for t in contract.target_capabilities(org)}


def test_targets_have_readable_labels_and_zoikosuite_is_not_connected_by_default(w):
    caps = _caps(w["org"].id)
    assert caps["file_json"]["label"] == "JSON file download" and caps["file_json"]["available"] is True
    assert caps["zoikosuite"]["label"] == "ZoikoSuite" and caps["zoikosuite"]["available"] is False
    assert caps["zoikosuite"]["reason"].startswith("Not connected")
    out = router.targets(organization_id=w["org"].id)
    assert out["items"] == ["file_json", "zoikosuite"]          # codes stay for existing callers
    assert {t["code"] for t in out["targets"]} == {"file_json", "zoikosuite"}


def test_zoikosuite_with_a_reviewed_transport_is_available(w, zs):
    assert _caps(w["org"].id)["zoikosuite"]["available"] is True


def test_capability_fails_closed_when_the_sink_cannot_answer(w):
    class Broken(contract.ExportSink):
        def is_connected(self, organization_id=None):
            raise RuntimeError("boom")

        def deliver(self, batch_ref, records):
            return {}
    contract.register_sink("broken", Broken)
    try:
        assert _caps(w["org"].id)["broken"]["available"] is False
        with pytest.raises(BadRequestException):
            run(w, target="broken")
    finally:
        contract.unregister_sink("broken")


def test_not_connected_zoikosuite_blocks_the_whole_run_before_any_record_is_built(w):
    world_with_documents(w)
    with pytest.raises(BadRequestException, match="not connected"):
        run(w)
    db = w["db"]
    assert db.query(AccountingExportBatch).count() == 0 and db.query(AccountingExportRecord).count() == 0


def test_tenant_route_refuses_the_server_file_target_and_never_writes_the_export_dir(w, tmp_path, monkeypatch):
    monkeypatch.setenv("ACCOUNTING_EXPORT_DIR", str(tmp_path))
    world_with_documents(w)
    body = router.ExportRun(target="file_json", period_start=START, period_end=END)
    with pytest.raises(BadRequestException):
        router.run_export(body, db=w["db"], organization_id=w["org"].id, current_user=SimpleNamespace(id=w["maker"].id))
    assert list(tmp_path.iterdir()) == []


def _download(w, **kw):
    req = SimpleNamespace(client=SimpleNamespace(host="203.0.113.7"))
    body = router.ExportDownload(period_start=kw.get("start", START), period_end=kw.get("end", END))
    return router.download_json(body, req, db=w["db"], organization_id=kw.get("org", w["org"].id),
                                current_user=SimpleNamespace(id=w["maker"].id))


def test_tenant_json_download_returns_the_period_as_an_attachment_and_writes_no_file(w, tmp_path, monkeypatch):
    monkeypatch.setenv("ACCOUNTING_EXPORT_DIR", str(tmp_path))
    world_with_documents(w)
    resp = _download(w)
    assert resp.headers["content-disposition"].startswith("attachment; filename=")
    doc = json.loads(resp.body)
    assert doc["nothing_to_export"] is False and doc["record_count"] == len(doc["records"]) > 0
    assert {r["record_type"] for r in doc["records"]} >= {"invoice", "payment", "credit_note", "debit_note"}
    keys = [r["idempotency_key"] for r in doc["records"]]
    assert len(keys) == len(set(keys))
    assert list(tmp_path.iterdir()) == []
    assert w["db"].query(AccountingExportBatch).count() == 0       # a download is not a push: no batch state


def test_tenant_json_download_is_audit_logged(w):
    world_with_documents(w)
    _download(w)
    row = (w["db"].query(BillingAuditLog).filter(BillingAuditLog.organization_id == w["org"].id,
                                                 BillingAuditLog.entity_type == "AccountingExport").one())
    assert row.action == BillingAuditAction.EXPORT and row.actor_id == w["maker"].id
    assert row.new_values["target"] == "file_json" and row.new_values["record_count"] > 0
    assert row.ip_address == "203.0.113.7"


def test_tenant_json_download_is_scoped_to_the_callers_organization(w):
    from tests.conftest import make_customer, make_invoice, make_organization
    from app.modules.billing.models import InvoiceStatus
    db = w["db"]
    world_with_documents(w)
    other = make_organization(db, code="DLOTH", name="Other tenant")
    cust = make_customer(db, other.id, code="DL1")
    make_invoice(db, other.id, cust.id, status=InvoiceStatus.SENT, invoice_number="OTHER-DL-INV",
                 total_amount="999.00", currency="GBP")
    db.commit()
    assert "OTHER-DL-INV" not in _download(w).body.decode()
    theirs = json.loads(_download(w, org=other.id).body)
    assert "OTHER-DL-INV" in json.dumps(theirs)
    assert (db.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "AccountingExport",
                                             BillingAuditLog.organization_id == other.id).count()) == 1


def test_download_validates_the_period(w):
    from datetime import timedelta
    with pytest.raises(BadRequestException):
        _download(w, start=END, end=START)
    with pytest.raises(BadRequestException):
        _download(w, start=START - timedelta(days=400), end=START)


def test_a_period_with_no_records_says_nothing_to_export_and_creates_no_batch(w, zs):
    out = run(w)                                                    # connected target, empty period
    assert out["nothing_to_export"] is True and out["records_sent"] == 0
    assert w["db"].query(AccountingExportBatch).count() == 0
    doc = json.loads(_download(w).body)
    assert doc["nothing_to_export"] is True and doc["records"] == []


def test_internal_service_path_still_writes_the_file_sink(w, tmp_path):
    world_with_documents(w)
    contract.register_sink("file_json", lambda: contract.FileJsonSink(str(tmp_path)))
    try:
        out = AccountingExportService(w["db"]).run(w["org"].id, None, "file_json", START, END)
    finally:
        contract.register_sink("file_json", contract.FileJsonSink)
    assert out["status"] == "completed" and len(list(tmp_path.glob("*.json"))) == 1


# ── Part 5 (14 Dec): truthful states ──────────────────────────────────────────

def test_connection_card_is_not_connected_by_default_and_fails_closed(w):
    c = contract.connection_status(w["org"].id)
    assert c["state"] == "NOT_CONNECTED" and c["detail"] == "Connection unavailable" and c["controls_enabled"] is False
    assert router.targets(organization_id=w["org"].id)["connection"]["state"] == "NOT_CONNECTED"


def test_connection_card_connected_only_with_a_reviewed_transport(w, zs):
    assert contract.connection_status(w["org"].id)["state"] == "CONNECTED"


def test_batch_states_never_claim_verification(w, zs):
    world_with_documents(w)
    out = run(w)
    assert out is not None
    assert out["delivery_state"] in {"SUBMITTED_PENDING", "BLOCKED", "READY"}
    assert out["delivery_state"] != "POSTED"
    assert out["reconciliation_state"] == "NOT_VERIFIED" and out["verified_by_destination"] is False


def test_empty_batch_is_nothing_to_export_not_matched():
    s = AccountingExportService.derived_states(SimpleNamespace(records_sent=0, records_failed=0, reconciliation={"matched": True, "by_type": {}}))
    assert s["reconciliation_state"] == "NOTHING_TO_EXPORT" and s["delivery_state"] == "READY"


def test_failed_records_mean_blocked():
    s = AccountingExportService.derived_states(SimpleNamespace(records_sent=3, records_failed=1, reconciliation={"by_type": {"invoice": {}}}))
    assert s["delivery_state"] == "BLOCKED" and s["reconciliation_state"] == "NOT_VERIFIED"
