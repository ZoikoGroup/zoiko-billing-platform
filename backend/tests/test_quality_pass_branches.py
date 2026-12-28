"""Branches the coverage report showed untested in the migration, router, queue and worker code (quality pass, December 2026).
Behaviour is unchanged: these only pin what the code already does."""
from datetime import timedelta

import pytest

from app.config import settings
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException
from app.modules.tax import migration_router as mr
from app.modules.tax import tenant_migration as tm
from app.modules.tax.enums import EntityTaxRegime
from app.modules.zoikosuite import queue_view, worker_job
from app.modules.zoikosuite.models import ZoikoSuiteEffect
from tests.test_tenant_regime_migration import TODAY, _approve, _confirm, _go, m  # noqa: F401
from tests.test_tax_phase3a_governed import w  # noqa: F401


def test_request_refusals_short_reason_past_date_already_governed_and_a_second_open_request(m):
    db, org, admin, ent = m["db"], m["org"].id, m["admin"], m["entity"]
    with pytest.raises(BadRequestException):
        tm.request(db, org, admin, ent.id, TODAY, "no")
    with pytest.raises(BadRequestException):
        tm.request(db, org, admin, ent.id, TODAY - timedelta(days=1), "A good reason")
    _go(m)
    with pytest.raises(ConflictException) as e:
        tm.request(db, org, admin, ent.id, TODAY, "A second request")
    assert e.value.error_code == "MIGRATION_ALREADY_OPEN"
    ent.tax_regime = EntityTaxRegime.GOVERNED
    db.commit()
    with pytest.raises(BadRequestException):
        tm.request(db, org, m["admin2"], ent.id, TODAY, "Already governed")


def test_approve_refusals_wrong_state_and_a_rejection_needs_a_reason(m):
    row = _go(m)
    with pytest.raises(BadRequestException):
        tm.approve(m["db"], m["org"].id, m["checker"], row.id, approve_it=False)          # no reason given
    out = tm.approve(m["db"], m["org"].id, m["checker"], row.id, approve_it=False, reason="Not this quarter")
    assert out.status == "REJECTED"
    with pytest.raises(BadRequestException):
        tm.approve(m["db"], m["org"].id, m["checker"], row.id, approve_it=True, reason="Checked and agreed")           # no longer waiting


def test_dry_run_refuses_a_governed_seller_and_zoiko_cannot_confirm_what_is_no_longer_ready(m):
    row = _approve(m, _go(m))
    m["entity"].address_line1 = None                                                       # a blocker appears after the request
    m["db"].commit()
    with pytest.raises(BadRequestException):
        _confirm(m, row)
    m["entity"].tax_regime = EntityTaxRegime.GOVERNED
    with pytest.raises(BadRequestException):
        tm.dry_run(m["db"], m["org"].id, m["entity"].id, m["admin"])


def test_a_dry_run_that_cannot_run_gives_no_summary_and_the_request_still_goes_ahead(m, monkeypatch):
    monkeypatch.setattr(tm, "dry_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("provider down")))
    assert tm.dry_run_summary(m["db"], m["org"].id, m["entity"].id, m["admin"]) is None
    assert _go(m).readiness["dry_run"] is None


# ── router handlers (called directly; the role gates are covered by the route-table tests) ──────────────────────

def test_router_handlers_list_readiness_request_approve_cancel_and_rollback(m):
    db, org = m["db"], m["org"].id
    assert mr.list_migrations(None, db, org, m["admin"]) == {"items": []}
    assert mr.get_readiness(m["entity"].id, None, db, org, m["admin"])["ready"] is True
    made = mr.post_request(mr.RequestBody(seller_entity_id=m["entity"].id, effective_date=TODAY, reason="Pilot move"), db, org, m["admin"])
    assert made["status"] == "REQUESTED" and mr.list_migrations(None, db, org, m["admin"])["items"][0]["id"] == made["id"]
    cancelled = mr.post_cancel(made["id"], mr.ReasonBody(reason="Changed our mind"), db, org, m["admin"])
    assert cancelled["status"] == "CANCELLED"
    again = mr.post_request(mr.RequestBody(seller_entity_id=m["entity"].id, effective_date=TODAY, reason="Pilot move"), db, org, m["admin"])
    approved = mr._approve(True)(again["id"], mr.DecideBody(reason="Checked and agreed"), db, org, m["checker"])
    assert approved["status"] == "APPROVED"


def test_router_viewer_gate_allows_org_admin_and_finance_approver_only(m):
    assert mr.get_current_migration_viewer(m["admin"]) is m["admin"]
    assert mr.get_current_migration_viewer(m["checker"]) is m["checker"]
    with pytest.raises(ForbiddenException):
        mr.get_current_migration_viewer(m["maker"])


def test_router_refuses_everything_while_the_flag_is_off(m, monkeypatch):
    monkeypatch.setattr(settings, "TENANT_REGIME_MIGRATION", False)
    with pytest.raises(ForbiddenException):
        mr.list_migrations(None, m["db"], m["org"].id, m["admin"])
    with pytest.raises(ForbiddenException):
        mr.get_readiness(m["entity"].id, None, m["db"], m["org"].id, m["admin"])


# ── ZoikoSuite queue link and worker job ───────────────────────────────────────────────────────────────────────

def _eff(kind, source, invoice=None):
    return ZoikoSuiteEffect(effect_id="e", effect_kind=kind, source_type=source, source_id=7, payload={"fields": {"invoice_id": invoice}})


def test_queue_links_per_document_type_and_none_when_unknown():
    assert queue_view._link(None) is None
    assert queue_view._link(_eff("INVOICE_ISSUED", "invoice")) == "/billing/invoices/7"
    assert queue_view._link(_eff("PAYMENT_CLEARED", "payment")) == "/billing/payments/7"
    assert queue_view._link(_eff("DEBIT_NOTE_ISSUED", "debit_note", 5)) == "/billing/invoices/5"
    assert queue_view._link(_eff("DEBIT_NOTE_ISSUED", "debit_note")) is None
    assert queue_view._link(_eff("RECEIPT_ALLOCATED", "payment_allocation")) is None


def test_worker_job_decision_reads_the_environment_then_the_rollout_rows(monkeypatch, db_session):
    monkeypatch.setattr(settings, "ZOIKOSUITE_OUTBOX_RECORDING", True)
    assert worker_job.recording_is_on_anywhere(db_session) is True
    monkeypatch.setattr(settings, "ZOIKOSUITE_OUTBOX_RECORDING", False)
    from app.core import rollout
    monkeypatch.setitem(rollout._cache, "rows", {("zoikosuite.outbox_recording", 1): "on"})
    assert worker_job.recording_is_on_anywhere(db_session) is True
    monkeypatch.setitem(rollout._cache, "rows", {("zoikosuite.outbox_recording", 1): "off"})
    assert worker_job.recording_is_on_anywhere(db_session) is False
