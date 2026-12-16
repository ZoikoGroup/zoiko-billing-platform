"""ZS-INT-06 (16 Dec 2026): documents issued by Billing record exactly one ZoikoSuite effect, in the same transaction,
only when the rollout flag is on for the tenant. Nothing is ever sent."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.core import rollout
from app.modules.billing.debit_note_models import DebitNote
from app.modules.billing.models import (
    CreditNote, CreditNoteStatus, CreditNoteType, Payment, PaymentStatus,
)
from app.modules.billing.services.accounting_export_service import AccountingExportService
from app.modules.billing.services.credit_note_service import CreditNoteService
from app.modules.billing.services.payment_service import PaymentService
from app.modules.tax.governed_debit_service import GovernedDebitService
from app.modules.zoikosuite import recording
from app.modules.zoikosuite.models import ZoikoSuiteEffect, ZoikoSuiteOutbox
from tests.conftest import make_payment
from tests.test_tax_phase3a_governed import draft, finalize, quote
from tests.test_tax_phase3a_governed import w  # noqa: F401

DAY = date(2026, 6, 15)


@pytest.fixture(autouse=True)
def _clean(monkeypatch, w):
    factory = sessionmaker(bind=w["db"].get_bind(), autoflush=False)
    monkeypatch.setattr(rollout, "session_factory", lambda: factory())
    rollout.invalidate()
    rollout._rows()      # warm the cache: the in-memory test DB has ONE connection, and a rollout read closing its own
                         # session would roll back the test's open transaction (production reads on its own connection)
    import time
    rollout._cache["at"] = time.monotonic() + 10 ** 9      # a slow run must never let the cache expire mid-test
    monkeypatch.setattr(settings, "ZOIKOSUITE_OUTBOX_RECORDING", False)
    yield
    rollout.invalidate()


def _on(monkeypatch):
    monkeypatch.setattr(settings, "ZOIKOSUITE_OUTBOX_RECORDING", True)


def rows(w):
    return w["db"].query(ZoikoSuiteOutbox).filter(ZoikoSuiteOutbox.organization_id == w["org"].id).all()


def effects(w, kind=None):
    q = w["db"].query(ZoikoSuiteEffect).filter(ZoikoSuiteEffect.organization_id == w["org"].id)
    return q.filter(ZoikoSuiteEffect.effect_kind == kind).all() if kind else q.all()


def issued(w, price=100):
    inv = draft(w, [(w["svc_product"], price, 1, False)])
    quote(w, inv)
    return finalize(w, inv)


def credit_note(w, inv, status=CreditNoteStatus.APPROVED):
    cn = CreditNote(organization_id=w["org"].id, customer_id=w["customer"].id, invoice_id=inv.id, credit_note_number="CN-Z1",
                    credit_note_type=CreditNoteType.PARTIAL_CREDIT, status=status, subtotal=Decimal("10"),
                    tax_amount=Decimal("2"), total_amount=Decimal("12"), remaining_amount=Decimal("12"),
                    currency="GBP", issue_date=DAY)
    w["db"].add(cn)
    w["db"].commit()
    return cn


# ── flag off: nothing changes ────────────────────────────────────────────

def test_flag_off_writes_nothing_for_any_document(w):
    inv = issued(w)
    GovernedDebitService(w["db"]).create(w["org"].id, w["maker"].id, inv.id, reason="Extra", issue_date=DAY,
                                         lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal("50.00")}])
    cn = credit_note(w, inv)
    CreditNoteService(w["db"]).issue_credit_note(cn.id, w["org"].id, w["maker"].id)
    PaymentService(w["db"]).record_payment(w["org"].id, w["customer"].id, "PAY-OFF", Decimal("10"), DAY, w["maker"].id, currency="GBP")
    assert rows(w) == [] and effects(w) == []


# ── flag on: one effect per economic event ───────────────────────────────

def test_invoice_issue_records_exactly_one_effect_with_tax_components(w, monkeypatch):
    _on(monkeypatch)
    inv = issued(w)
    got = effects(w, "INVOICE_ISSUED")
    assert len(got) == 1 and len(rows(w)) == 1 and got[0].source_id == inv.id
    assert got[0].payload["tax_components"][0]["component_code"] == "GB-VAT"
    assert rows(w)[0].state == "QUEUED" and rows(w)[0].envelope["eventType"] == "billing.invoice.issued.v1"


def test_the_recorded_shape_is_the_same_as_the_export_candidate(w, monkeypatch):
    _on(monkeypatch)
    inv = issued(w)
    cand = next(c for c in AccountingExportService(w["db"])._candidates(w["org"].id, DAY.replace(year=2020), DAY.replace(year=2030))
                if c["type"] == "invoice")
    mine = recording.invoice_candidate(inv, cand["data"]["customer_code"])
    assert mine == cand


def test_debit_note_issue_records_one_effect_and_references_the_original(w, monkeypatch):
    _on(monkeypatch)
    inv = issued(w)
    note = GovernedDebitService(w["db"]).create(w["org"].id, w["maker"].id, inv.id, reason="Extra", issue_date=DAY,
                                                lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal("50.00")}])
    got = effects(w, "DEBIT_NOTE_ISSUED")
    assert len(got) == 1 and got[0].source_id == note.id
    assert got[0].payload["fields"]["invoice_id"] == inv.id
    assert got[0].payload["tax_components"][0]["component_code"] == "GB-VAT"


def test_credit_note_issue_records_one_effect_and_references_the_original(w, monkeypatch):
    _on(monkeypatch)
    inv = issued(w)
    cn = credit_note(w, inv)
    CreditNoteService(w["db"]).issue_credit_note(cn.id, w["org"].id, w["maker"].id)
    got = effects(w, "CREDIT_NOTE_ISSUED")
    assert len(got) == 1 and got[0].payload["fields"]["invoice_id"] == inv.id
    # a second look at the same note (a resend) adds nothing
    recording.record_credit_note_issued(w["db"], w["db"].get(CreditNote, cn.id))
    w["db"].commit()
    assert len(effects(w, "CREDIT_NOTE_ISSUED")) == 1


def test_cleared_payment_records_one_receipt_effect_and_a_refund_is_its_own_effect(w, monkeypatch):
    _on(monkeypatch)
    svc = PaymentService(w["db"])
    p = svc.record_payment(w["org"].id, w["customer"].id, "PAY-ON", Decimal("10"), DAY, w["maker"].id, currency="GBP")
    assert [e.effect_kind for e in effects(w)] == ["PAYMENT_CLEARED"] and len(rows(w)) == 1
    p.status = PaymentStatus.REFUNDED
    recording.record_payment(w["db"], p)
    w["db"].commit()
    assert sorted(e.effect_kind for e in effects(w)) == ["PAYMENT_CLEARED", "PAYMENT_REFUNDED"] and len(rows(w)) == 2


def test_a_status_change_to_cleared_records_one_effect(w, monkeypatch):
    _on(monkeypatch)
    p = make_payment(w["db"], w["org"].id, w["customer"].id, amount="25.00", status=PaymentStatus.PENDING, currency="GBP", payment_number="PAY-P")
    PaymentService(w["db"]).update_payment_status(p.id, w["org"].id, PaymentStatus.CLEARED, w["maker"].id)
    assert [e.effect_kind for e in effects(w)] == ["PAYMENT_CLEARED"]


# ── what must not record ─────────────────────────────────────────────────

def test_drafts_failed_payments_and_metadata_edits_record_nothing(w, monkeypatch):
    _on(monkeypatch)
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    quote(w, inv)                                          # a draft with a quote: still a draft
    p = make_payment(w["db"], w["org"].id, w["customer"].id, amount="25.00", status=PaymentStatus.PENDING, currency="GBP", payment_number="PAY-F")
    PaymentService(w["db"]).update_payment_status(p.id, w["org"].id, PaymentStatus.FAILED, w["maker"].id)
    p2 = make_payment(w["db"], w["org"].id, w["customer"].id, amount="9.00", status=PaymentStatus.PENDING, currency="GBP", payment_number="PAY-N")
    PaymentService(w["db"]).update_payment_status(p2.id, w["org"].id, PaymentStatus.PROCESSING, w["maker"].id, notes="edited note")
    assert effects(w) == [] and rows(w) == []


def test_metadata_edit_after_issue_does_not_add_or_change_an_effect(w, monkeypatch):
    _on(monkeypatch)
    inv = issued(w)
    before = effects(w)[0].payload_hash
    inv.notes = "A new internal note"
    w["db"].commit()
    assert len(effects(w)) == 1 and effects(w)[0].payload_hash == before and len(rows(w)) == 1


# ── transaction, tenants and defects ─────────────────────────────────────

def test_a_rollback_removes_the_effect_and_its_outbox_row(w, monkeypatch):
    _on(monkeypatch)
    inv = issued(w)
    note = GovernedDebitService(w["db"]).create(w["org"].id, w["maker"].id, inv.id, reason="Extra", issue_date=DAY,
                                                lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal("5.00")}])
    cn = credit_note(w, inv)
    cn.status = CreditNoteStatus.ISSUED
    recording.record_credit_note_issued(w["db"], cn)
    w["db"].flush()
    assert len(effects(w, "CREDIT_NOTE_ISSUED")) == 1
    w["db"].rollback()
    assert effects(w, "CREDIT_NOTE_ISSUED") == [] and len([r for r in rows(w) if "credit_note" in r.envelope["eventType"]]) == 0
    assert len(effects(w, "DEBIT_NOTE_ISSUED")) == 1 and note.id        # the committed ones stay


def test_the_tenant_override_decides_and_other_tenants_are_untouched(w, monkeypatch):
    from tests.test_rollout_controls import _admin
    a1, a2 = _admin(w["db"], "ro-zs1@example.com"), _admin(w["db"], "ro-zs2@example.com")
    out = rollout.request_change(w["db"], a1, "zoikosuite.outbox_recording", w["org"].id, "on", "pilot tenant records")
    rollout.confirm_change(w["db"], a2, out["change"]["id"], approve=True, reason=None)
    rollout.invalidate()
    rollout._rows()
    assert recording.enabled(w["org"].id) is True and recording.enabled(w["org"].id + 999) is False
    issued(w)
    assert len(effects(w, "INVOICE_ISSUED")) == 1


def test_a_recording_defect_never_stops_the_invoice(w, monkeypatch):
    _on(monkeypatch)
    from app.modules.zoikosuite import outbox
    monkeypatch.setattr(outbox, "enqueue_effect", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    inv = issued(w)
    assert inv.status.value == "sent" and effects(w) == []


# ── delivery worker job ──────────────────────────────────────────────────

def test_the_worker_job_is_registered_and_does_nothing_while_recording_is_off(w, monkeypatch):
    from app.core.scheduler import get_job_definitions
    from app.modules.zoikosuite import worker_job
    jobs = {d[2]: d for d in get_job_definitions()}
    assert jobs["zoikosuite_outbox_delivery_job"][0] == "app.modules.zoikosuite.worker_job:run_outbox_delivery_job"
    assert worker_job.recording_is_on_anywhere(w["db"]) is False
    _on(monkeypatch)
    assert worker_job.recording_is_on_anywhere(w["db"]) is True


def test_a_queued_row_is_never_sent_the_transport_refuses(w, monkeypatch):
    from app.modules.zoikosuite.outbox import OutboxWorker
    _on(monkeypatch)
    issued(w)
    stats = OutboxWorker(w["db"]).run_once()
    assert stats["posted"] == 0 and all(r.state != "POSTED" for r in rows(w))


# ── exceptions queue (read only) and redrive ─────────────────────────────

def _stuck(w, state="BLOCKED"):
    from app.modules.zoikosuite.models import ZoikoSuiteException
    inv = issued(w)
    row = rows(w)[0]
    row.state = state
    exc = ZoikoSuiteException(organization_id=w["org"].id, effect_id=row.effect_id, kind=state, status="OPEN",
                              detail={"outbox_id": row.id, "code": "NO_BINDING"})
    w["db"].add(exc)
    w["db"].commit()
    return inv, row, exc


def test_the_queue_lists_stuck_items_with_owner_severity_reason_and_link_and_no_envelope(w, monkeypatch):
    from app.modules.zoikosuite.queue_view import queue
    _on(monkeypatch)
    inv, row, exc = _stuck(w)
    out = queue(w["db"], w["org"].id)
    kinds = {i["source"]: i for i in out["items"]}
    assert kinds["exception"]["owner"] == "Org Admin" and kinds["exception"]["severity"] == "medium"
    assert kinds["exception"]["link"] == f"/billing/invoices/{inv.id}" and kinds["exception"]["redrivable"] is True
    assert kinds["outbox"]["redrivable"] is False and out["counts"]["BLOCKED"] == 2
    assert "envelope" not in str(out) and "Read only" in out["note"]


def test_the_queue_is_tenant_scoped(w, monkeypatch):
    from app.modules.zoikosuite.queue_view import queue
    _on(monkeypatch)
    _stuck(w)
    assert queue(w["db"], w["org"].id + 999)["items"] == []


def test_a_conflict_is_listed_but_never_redrivable(w, monkeypatch):
    from app.modules.zoikosuite.queue_view import queue
    _on(monkeypatch)
    _stuck(w, "CONFLICT")
    items = [i for i in queue(w["db"], w["org"].id)["items"] if i["source"] == "exception"]
    assert items[0]["severity"] == "high" and items[0]["redrivable"] is False


def test_redrive_requeues_a_blocked_row_once_and_refuses_a_conflict(w, monkeypatch):
    from app.core.exceptions import BadRequestException
    from app.modules.zoikosuite import outbox
    _on(monkeypatch)
    _, row, exc = _stuck(w)
    with pytest.raises(BadRequestException):
        outbox.redrive(w["db"], exc.id, w["org"].id, w["maker"].id, False, "retry")      # no MFA, no redrive
    outbox.redrive(w["db"], exc.id, w["org"].id, w["maker"].id, True, "binding fixed")
    w["db"].commit()
    assert w["db"].get(type(row), row.id).state == "QUEUED"
    _, _, conflict = _stuck_conflict(w)
    with pytest.raises(BadRequestException):
        outbox.redrive(w["db"], conflict.id, w["org"].id, w["maker"].id, True, "try")


def _stuck_conflict(w):
    from app.modules.zoikosuite.models import ZoikoSuiteException
    row = rows(w)[0]
    exc = ZoikoSuiteException(organization_id=w["org"].id, effect_id=row.effect_id, kind="CONFLICT", status="OPEN", detail={"outbox_id": row.id})
    w["db"].add(exc)
    w["db"].commit()
    return None, row, exc
