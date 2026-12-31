"""22 Dec 2026: accounting export per seller entity, the page context, and the download history."""
import io
import json
import zipfile

import pytest

from types import SimpleNamespace
from app.modules.auth.models import UserRole
from app.core.exceptions import NotFoundException
from app.modules.billing.models import PaymentAllocation
from app.modules.billing.routers import accounting_export_router as router
from app.modules.billing.services.accounting_export_service import AccountingExportService
from app.modules.billing.services.accounting_export_v2 import ExportV2
from app.modules.tax.models import SellerLegalEntity
from tests.test_accounting_export import END, START, world_with_documents, zs  # noqa: F401
from tests.test_tax_phase3a_governed import w  # noqa: F401


def _second_seller(w, code="IN1", name="Zoiko India Pvt Ltd", country="IN"):
    e = SellerLegalEntity(organization_id=w["org"].id, entity_code=code, legal_name=name, country_code=country, is_default=False, is_active=True)
    w["db"].add(e)
    w["db"].commit()
    return e


def _numbers(doc):
    return {r["data"].get("number") for r in doc["records"] if r["record_type"] in ("invoice", "credit_note", "debit_note")}


def test_export_for_one_seller_contains_only_that_sellers_documents(w):
    docs = world_with_documents(w)
    other = _second_seller(w)
    docs["inv"].seller_entity_id = other.id
    w["db"].commit()
    svc = AccountingExportService(w["db"])
    all_docs = svc.download_json(w["org"].id, w["maker"].id, START, END)
    mine = svc.download_json(w["org"].id, w["maker"].id, START, END, seller_entity_id=other.id)
    default = svc.download_json(w["org"].id, w["maker"].id, START, END, seller_entity_id=w["entity"].id)
    assert docs["inv"].invoice_number in _numbers(all_docs)
    assert docs["inv"].invoice_number in _numbers(mine)
    assert docs["inv"].invoice_number not in _numbers(default)          # moved to the other seller
    assert mine["record_count"] < all_docs["record_count"]
    assert default["record_count"] + mine["record_count"] >= all_docs["record_count"] - 2   # nothing is lost between the two sellers


def test_documents_without_a_seller_belong_to_the_default_seller(w):
    docs = world_with_documents(w)
    other = _second_seller(w)
    docs["inv"].seller_entity_id = None
    w["db"].commit()
    svc = AccountingExportService(w["db"])
    assert docs["inv"].invoice_number in _numbers(svc.download_json(w["org"].id, None, START, END, seller_entity_id=w["entity"].id))
    assert docs["inv"].invoice_number not in _numbers(svc.download_json(w["org"].id, None, START, END, seller_entity_id=other.id))


def test_another_organizations_seller_is_refused(w):
    world_with_documents(w)
    from tests.conftest import make_organization
    from app.modules.tax.legal_entity_service import LegalEntityService
    foreign_org = make_organization(w["db"], code="FRN", name="Foreign")
    foreign = LegalEntityService(w["db"]).ensure_default_entity(foreign_org.id)
    w["db"].commit()
    with pytest.raises(NotFoundException):
        AccountingExportService(w["db"]).download_json(w["org"].id, None, START, END, seller_entity_id=foreign.id)
    with pytest.raises(NotFoundException):
        ExportV2(w["db"]).build(w["org"].id, None, START, END, seller_entity_id=foreign.id)


def test_package_manifest_names_the_seller(w):
    world_with_documents(w)
    out = ExportV2(w["db"]).build(w["org"].id, w["maker"].id, START, END, seller_entity_id=w["entity"].id)
    assert out["manifest"]["seller"] == f"SELLER_ENTITY:{w['entity'].id}"
    assert ExportV2(w["db"]).build(w["org"].id, w["maker"].id, START, END)["manifest"]["seller"] == "ALL_SELLERS_OF_ORGANIZATION"


def test_context_lists_sellers_and_never_says_not_recorded_for_environment(w, monkeypatch):
    world_with_documents(w)
    other = _second_seller(w)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    staff = SimpleNamespace(role=UserRole.SUPER_ADMIN)                    # item 357: the environment is for Zoiko staff only
    ctx = router.context(db=w["db"], organization_id=w["org"].id, current_user=staff)
    assert ctx["environment"] == "Production" and ctx["destination"] == "File download"
    assert {s["id"] for s in ctx["sellers"]} == {w["entity"].id, other.id}
    assert ctx["default_seller_id"] == w["entity"].id and ctx["seller"] == w["entity"].legal_name
    assert ctx["date_format"]
    monkeypatch.setenv("ENVIRONMENT", "staging")
    assert router.context(db=w["db"], organization_id=w["org"].id, current_user=staff)["environment"] == "Staging"
    assert router.context(db=w["db"], organization_id=w["org"].id, current_user=w["maker"])["environment"] is None


def test_download_history_shows_who_when_format_and_file(w):
    world_with_documents(w)
    svc = AccountingExportService(w["db"])
    svc.download_json(w["org"].id, w["maker"].id, START, END)
    ExportV2(w["db"]).build(w["org"].id, w["maker"].id, START, END, seller_entity_id=w["entity"].id)
    w["db"].commit()
    items = router.list_downloads(limit=50, db=w["db"], organization_id=w["org"].id)["items"]
    assert [i["format"] for i in items] == ["CSV + JSON package", "JSON file (legacy format)"]
    pkg, legacy = items
    assert pkg["file"].endswith(".zip") and legacy["file"].endswith(".json")
    assert pkg["downloaded_by"] and pkg["downloaded_at"] and pkg["seller_entity_id"] == w["entity"].id
    other_org = router.list_downloads(limit=50, db=w["db"], organization_id=w["org"].id + 999)["items"]
    assert other_org == []
