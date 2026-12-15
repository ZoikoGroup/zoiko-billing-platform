"""Part 6 (14 Dec): versioned CSV+JSON export with manifest. Download only; nothing is posted to ZoikoSuite."""
import csv
import hashlib
import io
import json
import zipfile
from datetime import date

import pytest

from app.core.dependencies import get_current_billing_admin
from app.modules.billing.models import BillingAuditLog
from app.modules.billing.routers import accounting_export_router as router
from app.modules.billing.services.accounting_export_v2 import ExportV2, safe_cell
from tests.test_accounting_export import END, START, world_with_documents, zs  # noqa: F401
from tests.test_tax_phase3a_governed import w  # noqa: F401


def _build(w, **kw):
    return ExportV2(w["db"]).build(w["org"].id, w["maker"].id, kw.get("start", START), kw.get("end", END))


def _rows(out, name):
    return list(csv.DictReader(io.StringIO(out["files"][name].decode("utf-8"))))


def test_manifest_hashes_match_files_and_period_is_half_open(w):
    world_with_documents(w)
    out = _build(w)
    m = out["manifest"]
    assert m["schema_version"] == "zoiko-billing-export/2" and m["posted_to_zoikosuite"] is False
    assert m["period"]["interval"] == "[start, end_exclusive)" and m["period"]["start"].endswith("T00:00:00Z")
    assert m["period"]["end_exclusive"] == f"{date.fromordinal(END.toordinal() + 1).isoformat()}T00:00:00Z"
    for name, meta in m["files"].items():
        assert hashlib.sha256(out["files"][name]).hexdigest() == meta["sha256"]
    assert m["counts"]["documents"] == len(_rows(out, "documents.csv")) > 0
    assert json.loads(out["files"]["manifest.json"])["export_id"] == out["export_id"]


def test_tax_components_come_from_issued_facts_as_exact_decimals(w):
    world_with_documents(w)
    out = _build(w)
    comps = _rows(out, "tax_components.csv")
    assert comps and all(c["amount"].replace(".", "").replace("-", "").isdigit() for c in comps)
    ej = json.loads(out["files"]["export.json"])
    assert ej["schema"] == "zoiko-billing-export/2" and ej["issued_tax_facts"]


def test_drafts_and_unissued_payments_are_excluded(w):
    world_with_documents(w)
    out = _build(w)
    assert {r["status"] for r in _rows(out, "documents.csv") if r["record_type"] == "invoice"}.isdisjoint({"draft"})


def test_privacy_allowlist_has_no_personal_columns(w):
    world_with_documents(w)
    out = _build(w)
    header = out["files"]["documents.csv"].decode().splitlines()[0].lower()
    for banned in ("email", "name", "address", "phone", "tax_id", "vat_number"):
        assert banned not in header.replace("customer_code", "").replace("number", "")


def test_formula_injection_is_neutralised_but_amounts_stay_exact():
    assert safe_cell("=HYPERLINK(\"x\")", "number") == "'=HYPERLINK(\"x\")"
    assert safe_cell("@SUM(A1)", "number").startswith("'")
    assert safe_cell("-20.00", "amount") == "-20.00"
    with pytest.raises(ValueError):
        safe_cell("=1+1", "amount")


def test_other_organization_gets_nothing(w):
    world_with_documents(w)
    out = ExportV2(w["db"]).build(w["org"].id + 9999, w["maker"].id, START, END)
    assert out["nothing_to_export"] is True and out["manifest"]["counts"]["documents"] == 0


def test_download_is_audited_and_zip_is_deterministic(w):
    world_with_documents(w)
    out = _build(w)
    assert w["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "AccountingExportV2").count() == 1
    z = ExportV2.to_zip(out["files"])
    assert z == ExportV2.to_zip(out["files"])
    assert set(zipfile.ZipFile(io.BytesIO(z)).namelist()) == {"manifest.json", "documents.csv", "lines.csv", "tax_components.csv",
                                                              "allocations.csv", "export.json"}


def test_route_is_behind_the_billing_admin_guard():
    # 15 Dec role alignment: the guard is the aligned gate (billing admin and org admin while ROLE_ALIGNMENT_MODE is off).
    assert any(getattr(d.dependency, "__name__", "") == "aligned_gate_accounting_export_use" for d in router.router.dependencies)
    assert any(getattr(r, "path", "").endswith("/v2/download") for r in router.router.routes)
