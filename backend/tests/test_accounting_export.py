"""tests/test_accounting_export.py
P1-7: per-tenant accounting export (ZoikoSuite first). Contract, idempotency, reconciliation, scoping."""
import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from app.core.exceptions import BadRequestException
from app.modules.billing.accounting_export_models import (
    AccountingExportBatch, AccountingExportRecord, ExportBatchStatus,
)
from app.modules.billing.models import CreditNote, CreditNoteStatus, CreditNoteType, InvoiceStatus
from app.modules.billing.services import accounting_export_contract as contract
from app.modules.billing.services.accounting_export_service import AccountingExportService
from app.modules.tax.governed_debit_service import GovernedDebitService
from tests.conftest import make_customer, make_invoice, make_organization, make_payment
from tests.fixtures.zoikosuite_fake_sink import FakeZoikoSuiteTransport
from tests.test_tax_phase3a_governed import draft, finalize, quote
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)

TODAY = date.today()
START, END = TODAY - timedelta(days=3), TODAY + timedelta(days=3)


@pytest.fixture()
def zs():
    fake = FakeZoikoSuiteTransport()
    contract.register_sink("zoikosuite", lambda: contract.ZoikoSuiteSink(fake))
    yield fake
    contract.register_sink("zoikosuite", contract.ZoikoSuiteSink)


def governed_invoice(w, price=100):
    inv = draft(w, [(w["svc_product"], price, 1, False)])
    quote(w, inv)
    inv = finalize(w, inv)
    inv.issue_date = TODAY
    w["db"].commit()
    return inv


def world_with_documents(w):
    db, org = w["db"], w["org"].id
    inv = governed_invoice(w)
    item = inv.items[0]
    note = GovernedDebitService(db).create(org, w["maker"].id, inv.id, lines=[{"invoice_item_id": item.id, "net_amount": Decimal("50.00")}],
                                           reason="Extra usage", issue_date=TODAY)
    pay = make_payment(db, org, w["customer"].id, amount="120.00", currency="GBP", payment_number="PAY-A")
    usd = make_payment(db, org, w["customer"].id, amount="30.00", currency="USD", payment_number="PAY-B")
    cn = CreditNote(organization_id=org, customer_id=w["customer"].id, invoice_id=inv.id, credit_note_number="CN-1",
                    credit_note_type=CreditNoteType.PARTIAL_CREDIT, status=CreditNoteStatus.ISSUED, subtotal=Decimal("10"),
                    tax_amount=Decimal("2"), total_amount=Decimal("12"), remaining_amount=Decimal("12"), currency="GBP",
                    issue_date=TODAY)
    db.add(cn)
    db.commit()
    return dict(inv=inv, note=note, pay=pay, usd=usd, cn=cn)


def run(w, target="zoikosuite", **kw):
    return AccountingExportService(w["db"]).run(w["org"].id, w["maker"].id, target, kw.get("start", START), kw.get("end", END))


def records(w, **filters):
    q = w["db"].query(AccountingExportRecord).filter(AccountingExportRecord.organization_id == w["org"].id)
    for k, v in filters.items():
        q = q.filter(getattr(AccountingExportRecord, k) == v)
    return q.all()


# ── what is exported ───────────────────────────────────────────────────

def test_exports_invoices_payments_tax_components_and_notes(w, zs):
    docs = world_with_documents(w)
    out = run(w)
    kinds = sorted({e["kind"] for e in zs.entries.values()})
    assert kinds == ["RECEIPT", "SALES_CREDIT_NOTE", "SALES_DEBIT_NOTE", "SALES_INVOICE", "TAX_LINE"]
    by_type = out["reconciliation"]["by_type"]
    assert by_type["invoice"]["GBP"]["billing_count"] == 1 and by_type["payment"]["USD"]["billing_total"] == "30.00"
    assert by_type["debit_note"]["GBP"]["billing_total"] == "60.00" and by_type["credit_note"]["GBP"]["billing_total"] == "12.00"
    assert by_type["tax_component"]["GBP"]["exported_total"] == by_type["tax_component"]["GBP"]["billing_total"]
    assert out["status"] == "completed" and out["reconciled"] is True and out["records_failed"] == 0
    inv_entry = next(e for e in zs.entries.values() if e["kind"] == "SALES_INVOICE")
    assert inv_entry["fields"]["number"] == docs["inv"].invoice_number and inv_entry["fields"]["customer_code"]
    assert "email" not in json.dumps(inv_entry).lower()            # no customer contact data leaves Billing


def test_drafts_and_out_of_period_documents_are_not_exported(w, zs):
    db, org = w["db"], w["org"].id
    make_invoice(db, org, w["customer"].id, status=InvoiceStatus.DRAFT, invoice_number="DRAFT-1")
    old = make_invoice(db, org, w["customer"].id, status=InvoiceStatus.SENT, invoice_number="OLD-1")
    old.issue_date = TODAY - timedelta(days=90)
    db.commit()
    out = run(w)
    assert out["reconciliation"]["by_type"] == {} and zs.entries == {}


# ── idempotency ──────────────────────────────────────────────────────────

def test_rerun_sends_nothing_twice(w, zs):
    world_with_documents(w)
    first = run(w)
    sent = dict(zs.entries)
    n_records = len(records(w))
    second = run(w)
    assert zs.entries == sent and len(records(w)) == n_records
    assert len(zs.calls) == len(zs.calls) and all(len(k) for _, k in zs.calls[:1])
    assert sum(len(k) for _, k in zs.calls) == len(sent)             # the second run made no delivery at all
    assert second["id"] == first["id"] and second["runs"] == 2 and second["batch_ref"] == first["batch_ref"]
    assert w["db"].query(AccountingExportBatch).filter_by(organization_id=w["org"].id).count() == 1


def test_idempotency_keys_are_stable_and_unique(w, zs):
    world_with_documents(w)
    run(w)
    keys = [r.idempotency_key for r in records(w)]
    assert len(keys) == len(set(keys)) and all(len(k) == 64 for k in keys)
    ids = {r.idempotency_key for r in records(w)}
    run(w)
    assert {r.idempotency_key for r in records(w)} == ids


def test_a_lost_acknowledgement_is_retried_with_the_same_key_and_the_target_answers_duplicate(w, zs):
    docs = world_with_documents(w)
    key_pay = None
    run(w)                                                           # warm: all delivered
    for r in records(w, record_type="payment", record_id=docs["pay"].id):
        key_pay = r.idempotency_key
    # a fresh target where the payment's ack is lost
    w["db"].query(AccountingExportRecord).delete()
    w["db"].query(AccountingExportBatch).delete()
    w["db"].commit()
    zs.entries.clear()
    zs.drop_replies_for = {key_pay}
    out = run(w)
    assert out["status"] == "partial" and out["records_failed"] == 1 and key_pay in zs.entries
    zs.drop_replies_for = set()
    out = run(w)
    assert out["status"] == "completed" and len(zs.entries) == len({r.idempotency_key for r in records(w)})
    assert [c for c in zs.calls[-1][1]] == [key_pay]                 # only the unacknowledged record was resent


def test_a_changed_record_is_sent_as_a_new_revision_naming_the_old_one(w, zs):
    docs = world_with_documents(w)
    run(w)
    old_key = records(w, record_type="payment", record_id=docs["pay"].id)[0].idempotency_key
    docs["pay"].gateway_fee = Decimal("1.50")
    w["db"].commit()
    out = run(w)
    rows = records(w, record_type="payment", record_id=docs["pay"].id)
    assert {r.status for r in rows} == {"sent", "superseded"}
    new = next(r for r in rows if r.status == "sent")
    assert new.supersedes_key == old_key and zs.entries[new.idempotency_key]["replaces"] == old_key
    assert out["reconciled"] is True and out["reconciliation"]["by_type"]["payment"]["GBP"]["exported_count"] == 1


# ── failures and reconciliation ──────────────────────────────────────

def test_outage_marks_records_failed_then_the_next_run_completes(w, zs):
    world_with_documents(w)
    zs.down = True
    out = run(w)
    assert out["status"] == "failed" and out["records_sent"] == 0 and out["reconciled"] is False
    assert {r.error_code for r in records(w)} == {"SINK_UNAVAILABLE"}
    zs.down = False
    out = run(w)
    assert out["status"] == "completed" and out["records_failed"] == 0
    assert len(records(w)) == len(zs.entries)


def test_a_rejected_record_is_flagged_in_the_reconciliation_and_never_hidden(w, zs):
    world_with_documents(w)
    zs.reject_kinds = {"RECEIPT"}
    out = run(w)
    pay = out["reconciliation"]["by_type"]["payment"]
    assert out["status"] == "partial" and out["reconciled"] is False
    assert pay["GBP"] == {"billing_count": 1, "billing_total": "120.00", "exported_count": 0, "exported_total": "0.00",
                          "count_difference": 1, "total_difference": "120.00", "matched": False}
    assert out["reconciliation"]["by_type"]["invoice"]["GBP"]["matched"] is True
    assert {r.error_code for r in records(w, status="failed")} == {"ACCOUNT_NOT_MAPPED"}


def test_reconciliation_is_per_currency(w, zs):
    world_with_documents(w)
    pay = run(w)["reconciliation"]["by_type"]["payment"]
    assert set(pay) == {"GBP", "USD"} and pay["USD"]["exported_total"] == "30.00" and pay["GBP"]["exported_total"] == "120.00"


def test_unknown_target_bad_period_and_default_zoikosuite_has_no_live_path(w):
    with pytest.raises(BadRequestException):
        run(w, target="nope")
    with pytest.raises(BadRequestException):
        run(w, start=END, end=START)
    with pytest.raises(BadRequestException):
        run(w, start=TODAY - timedelta(days=400), end=TODAY)
    world_with_documents(w)
    out = run(w)                                  # the shipped ZoikoSuite sink refuses every call: nothing leaves
    assert out["status"] == "failed" and {r.error_code for r in records(w)} == {"SINK_UNAVAILABLE"}


# ── file / JSON sink ─────────────────────────────────────────────────────

def test_file_sink_writes_one_file_per_batch_and_never_duplicates_a_line(w, tmp_path):
    world_with_documents(w)
    contract.register_sink("file_json", lambda: contract.FileJsonSink(str(tmp_path)))
    try:
        out = run(w, target="file_json")
        again = run(w, target="file_json")
    finally:
        contract.register_sink("file_json", contract.FileJsonSink)
    (path,) = list(tmp_path.glob("*.json"))
    doc = json.loads(path.read_text(encoding="utf-8"))
    keys = [r["idempotency_key"] for r in doc["records"]]
    assert doc["batch"] == out["batch_ref"] and len(keys) == len(set(keys)) == out["records_sent"]
    assert out["status"] == again["status"] == "completed"


def test_file_sink_without_a_directory_is_unavailable(w, monkeypatch):
    monkeypatch.delenv("ACCOUNTING_EXPORT_DIR", raising=False)
    world_with_documents(w)
    assert run(w, target="file_json")["status"] == "failed"


# ── organization scoping ─────────────────────────────────────────────────

def test_another_organizations_documents_are_never_exported_or_counted(w, zs):
    db = w["db"]
    world_with_documents(w)
    other = make_organization(db, code="EXPOT", name="Other tenant")
    cust = make_customer(db, other.id, code="X1")
    make_invoice(db, other.id, cust.id, status=InvoiceStatus.SENT, invoice_number="OTHER-INV", total_amount="999.00", currency="GBP")
    make_payment(db, other.id, cust.id, amount="555.00", currency="GBP", payment_number="OTHER-PAY")
    db.commit()
    out = run(w)
    blob = json.dumps(list(zs.entries.values()))
    assert "OTHER-INV" not in blob and "OTHER-PAY" not in blob
    assert out["reconciliation"]["by_type"]["invoice"]["GBP"]["billing_total"] != "999.00"
    mine = AccountingExportService(db).list_batches(w["org"].id)
    theirs = AccountingExportService(db).list_batches(other.id)
    assert len(mine) == 1 and theirs == []
    with pytest.raises(Exception):
        AccountingExportService(db).get_batch(other.id, mine[0]["id"])
    out2 = AccountingExportService(db).run(other.id, None, "zoikosuite", START, END)
    assert out2["batch_ref"] != out["batch_ref"] and out2["reconciliation"]["by_type"]["invoice"]["GBP"]["billing_total"] == "999.00"
    assert all(r.organization_id in (w["org"].id, other.id) for r in db.query(AccountingExportRecord).all())
    assert {r.organization_id for r in db.query(AccountingExportRecord).filter(AccountingExportRecord.record_type == "invoice").all()} == {w["org"].id, other.id}
