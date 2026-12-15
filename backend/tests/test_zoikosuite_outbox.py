"""Part 8 (14 Dec): outbox recording (flag), delivery state machine, worker, bindings, emergency pause, redrive."""
import copy
import importlib.util
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.config import settings
from app.core.exceptions import BadRequestException
from app.modules.zoikosuite import outbox as ob
from app.modules.zoikosuite import transport as tp
from app.modules.zoikosuite.models import ZoikoSuiteException, ZoikoSuiteOutbox
from tests.test_accounting_export import END, START, world_with_documents, zs  # noqa: F401
from tests.test_tax_phase3a_governed import w  # noqa: F401
from app.modules.billing.services.accounting_export_service import AccountingExportService

T0 = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _fixed_clock(monkeypatch):
    """The tests drive the worker with the fixed clock T0; rows enqueued by the code under test must use it too, or
    they are 'in the future' (or the past) depending on the day the suite runs."""
    monkeypatch.setattr(ob, "_now", lambda: T0)


class Scripted(tp.EffectTransport):
    """Returns queued results in order; records every call. Test-only."""
    def __init__(self, *results, status=None):
        self.results, self.submits, self.queries, self.status = list(results), [], [], status

    def submit(self, envelope):
        self.submits.append(envelope["effectId"])
        return self.results.pop(0) if self.results else tp.TransportResult(tp.POSTED, external_ref="ref")

    def query_status(self, effect_id, revision):
        self.queries.append(effect_id)
        return self.status


@pytest.fixture()
def cands(w):
    world_with_documents(w)
    return {c["type"]: c for c in AccountingExportService(w["db"])._candidates(w["org"].id, START, END)}


def _row(w, cands, kind="invoice", **kw):
    r = ob.enqueue_effect(w["db"], w["org"].id, cands[kind], force=True, **kw)
    w["db"].commit()
    return r


def _worker(w, t, at=T0, **kw):
    return ob.OutboxWorker(w["db"], t, now=lambda: at, rng=random.Random(1), **kw)


# ── recording ────────────────────────────────────────────────────────────────

def test_flag_is_off_by_default_and_nothing_is_recorded(w, cands):
    assert settings.ZOIKOSUITE_OUTBOX_RECORDING is False
    assert ob.enqueue_effect(w["db"], w["org"].id, cands["invoice"]) is None
    assert w["db"].query(ZoikoSuiteOutbox).count() == 0


def test_flag_on_records_in_the_callers_transaction_and_rolls_back_with_it(w, cands, monkeypatch):
    monkeypatch.setattr(settings, "ZOIKOSUITE_OUTBOX_RECORDING", True)
    row = ob.enqueue_effect(w["db"], w["org"].id, cands["invoice"])
    assert row is not None and row.state == "QUEUED" and row.envelope["effectId"] == row.effect_id
    w["db"].rollback()                                          # the caller's transaction fails: both rows vanish
    assert w["db"].query(ZoikoSuiteOutbox).count() == 0


def test_recording_twice_makes_one_outbox_row(w, cands):
    a = _row(w, cands)
    b = _row(w, cands)
    assert a.id == b.id and w["db"].query(ZoikoSuiteOutbox).count() == 1


def test_conflict_is_quarantined_and_gets_no_outbox_row(w, cands):
    _row(w, cands)
    changed = copy.deepcopy(cands["invoice"])
    changed["data"]["total_amount"] = "1.00"
    assert ob.enqueue_effect(w["db"], w["org"].id, changed, force=True) is None
    assert w["db"].query(ZoikoSuiteException).filter_by(kind="CONFLICT").count() == 1
    assert w["db"].query(ZoikoSuiteOutbox).count() == 1


# ── worker ───────────────────────────────────────────────────────────────────

def test_default_transport_refuses_so_nothing_is_ever_sent(w, cands):
    r = _row(w, cands)
    stats = ob.OutboxWorker(w["db"], now=lambda: T0, rng=random.Random(1)).run_once()
    w["db"].refresh(r)
    assert r.state == "QUEUED" and r.last_error_code == "TRANSPORT_UNAVAILABLE" and stats["retry"] == 1
    assert isinstance(tp.get_effect_transport(), tp.RefusingEffectTransport)


def test_posted_and_duplicate_posted(w, cands):
    a, b = _row(w, cands), _row(w, cands, "payment")
    t = Scripted(tp.TransportResult(tp.POSTED, "r1"), tp.TransportResult(tp.DUPLICATE, "r2"))
    _worker(w, t).run_once()
    w["db"].refresh(a), w["db"].refresh(b)
    assert (a.state, b.state) == ("POSTED", "DUPLICATE_POSTED") and a.external_ref == "r1"


def test_retryable_backs_off_with_jitter_and_honours_retry_after(w, cands):
    r = _row(w, cands)
    _worker(w, Scripted(tp.TransportResult(tp.RETRYABLE, retry_after_seconds=600, code="RATE_LIMITED"))).run_once()
    w["db"].refresh(r)
    wait = (r.next_attempt_at.replace(tzinfo=timezone.utc) - T0).total_seconds()
    assert r.state == "QUEUED" and r.attempts == 1 and wait >= 600
    s = _worker(w, Scripted(), at=T0 + timedelta(seconds=10)).run_once()       # too early: not claimed
    assert s["claimed"] == 0
    assert 15 <= ob.backoff_seconds(1, random.Random(3)) <= 30 and ob.backoff_seconds(30, random.Random(3)) <= ob.BACKOFF_CAP_SECONDS


def test_timeout_goes_unknown_and_a_status_query_settles_it_without_resubmitting(w, cands):
    r = _row(w, cands)
    _worker(w, Scripted(tp.TransportResult(tp.TIMEOUT))).run_once()
    w["db"].refresh(r)
    assert r.state == "UNKNOWN"
    t2 = Scripted(status=tp.TransportResult(tp.POSTED, "found"))
    _worker(w, t2, at=T0 + timedelta(hours=2)).run_once()
    w["db"].refresh(r)
    assert r.state == "POSTED" and t2.queries == [r.effect_id] and t2.submits == []


@pytest.mark.parametrize("kind,state", [(tp.UNAUTHORIZED, "BLOCKED"), (tp.PERIOD_CLOSED, "BLOCKED"),
                                        (tp.VALIDATION, "REJECTED"), (tp.CONFLICT, "CONFLICT")])
def test_non_retryable_errors_stop_and_go_to_the_exception_queue(w, cands, kind, state):
    r = _row(w, cands)
    t = Scripted(tp.TransportResult(kind, code="X"))
    _worker(w, t).run_once()
    _worker(w, t, at=T0 + timedelta(days=1)).run_once()                         # a second run must not retry it
    w["db"].refresh(r)
    assert r.state == state and len(t.submits) == 1 and r.next_attempt_at is None
    assert w["db"].query(ZoikoSuiteException).filter_by(kind=state).count() == 1


def test_dependency_order_dependent_waits_for_its_parent(w, cands):
    parent = _row(w, cands)
    child = _row(w, cands, "payment", dependency_effect_ids=[parent.effect_id])
    t = Scripted(tp.TransportResult(tp.RETRYABLE))                              # parent fails first
    _worker(w, t).run_once()
    w["db"].refresh(child)
    assert t.submits == [parent.effect_id] and child.state == "QUEUED" and child.attempts == 0
    t2 = Scripted()
    _worker(w, t2, at=T0 + timedelta(days=1)).run_once()
    assert t2.submits == [parent.effect_id]                                      # child still waits this run
    _worker(w, t2, at=T0 + timedelta(days=2)).run_once()
    assert t2.submits == [parent.effect_id, child.effect_id]


def test_pause_global_and_binding_stop_delivery_and_resume_needs_mfa(w, cands):
    r = _row(w, cands)
    p = ob.set_pause(w["db"], scope="GLOBAL", paused=True, reason="incident", user_id=w["maker"].id, mfa_verified=False)
    t = Scripted()
    assert _worker(w, t).run_once()["claimed"] == 0 and t.submits == []
    with pytest.raises(BadRequestException):
        ob.set_pause(w["db"], scope="GLOBAL", paused=False, reason="ok", user_id=w["maker"].id, mfa_verified=False)
    ob.set_pause(w["db"], scope="GLOBAL", paused=False, reason="resolved", user_id=w["maker"].id, mfa_verified=True)
    assert _worker(w, t).run_once()["posted"] == 1
    with pytest.raises(BadRequestException):
        ob.set_pause(w["db"], scope="GLOBAL", paused=True, reason="  ", user_id=None, mfa_verified=False)
    assert p.set_by == w["maker"].id and p.reason == "incident"


def test_binding_pause_only_stops_that_binding(w, cands):
    b1 = ob.create_binding(w["db"], w["org"].id, 1, "sandbox", w["maker"].id)
    b2 = ob.create_binding(w["db"], w["org"].id, 2, "sandbox", w["maker"].id)
    r1, r2 = _row(w, cands, binding=b1), _row(w, cands, "payment", binding=b2)
    ob.set_pause(w["db"], scope="BINDING", binding=b1, paused=True, reason="seller issue", user_id=1, mfa_verified=False)
    t = Scripted()
    _worker(w, t).run_once()
    assert t.submits == [r2.effect_id]


def test_per_binding_rate_limit_and_chunk_size(w, cands):
    b = ob.create_binding(w["db"], w["org"].id, 1, "sandbox", None)
    for k in ("invoice", "payment", "credit_note", "debit_note"):
        _row(w, cands, k, binding=b)
    t = Scripted()
    s = _worker(w, t, per_binding_limit=2).run_once()
    assert len(t.submits) == 2 and s["skipped_rate_limit"] == 2
    t2 = Scripted()
    _worker(w, t2, chunk_size=1, at=T0 + timedelta(days=1)).run_once()
    assert len(t2.submits) == 1


def test_a_leased_row_is_not_taken_by_a_second_worker(w, cands):
    r = _row(w, cands)
    r.lease_owner, r.lease_until = "other", T0 + timedelta(seconds=60)
    w["db"].commit()
    t = Scripted()
    assert _worker(w, t, owner="me").run_once()["claimed"] == 0
    assert _worker(w, t, owner="me", at=T0 + timedelta(seconds=120)).run_once()["claimed"] == 1      # lease expired


# ── redrive and bindings ─────────────────────────────────────────────────────

def test_redrive_needs_mfa_requeues_blocked_and_never_a_conflict(w, cands):
    r = _row(w, cands)
    _worker(w, Scripted(tp.TransportResult(tp.UNAUTHORIZED))).run_once()
    exc = w["db"].query(ZoikoSuiteException).filter_by(kind="BLOCKED").one()
    with pytest.raises(BadRequestException):
        ob.redrive(w["db"], exc.id, w["org"].id, w["maker"].id, False, "x")
    row = ob.redrive(w["db"], exc.id, w["org"].id, w["maker"].id, True, "token renewed")
    w["db"].commit()
    assert row.state == "QUEUED" and row.attempts == 0
    conflict = ZoikoSuiteException(organization_id=w["org"].id, effect_id="ze_x", kind="CONFLICT", status="OPEN", detail={})
    w["db"].add(conflict)
    w["db"].commit()
    with pytest.raises(BadRequestException):
        ob.redrive(w["db"], conflict.id, w["org"].id, 1, True, "x")
    with pytest.raises(BadRequestException):                    # another tenant cannot redrive this one
        ob.redrive(w["db"], exc.id, w["org"].id + 1, 1, True, "x")


def test_binding_cannot_activate_while_the_transport_refuses(w):
    b = ob.create_binding(w["db"], w["org"].id, 1, "sandbox", None)
    with pytest.raises(BadRequestException):
        ob.activate_binding(w["db"], b)
    assert b.status == "DRAFT"
    b.suite_company_ref = "SYNTHETIC-CO"
    assert ob.activate_binding(w["db"], b, transport=Scripted()).status == "ACTIVE"      # a non-refusing transport (tests only)


def test_test_transport_cannot_be_installed_outside_a_test_run(monkeypatch):
    monkeypatch.delitem(sys.modules, "pytest")
    with pytest.raises(RuntimeError):
        tp.install_test_transport(Scripted())
    monkeypatch.setitem(sys.modules, "pytest", pytest)


# ── migration ────────────────────────────────────────────────────────────────

def test_outbox_migration_additive_idempotent_downgrade_safe():
    path = next((Path(__file__).resolve().parent.parent / "alembic" / "versions").glob("e6b8d0f2a4c7_*.py"))
    spec = importlib.util.spec_from_file_location("zs_outbox_migration", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    engine = sa.create_engine("sqlite://")
    with engine.begin() as c:
        for t in ("organizations", "users", "zs_effects"):
            c.execute(sa.text(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY)"))

    def run(fn):
        with engine.begin() as c:
            with Operations.context(MigrationContext.configure(c)):
                fn()
    assert m.down_revision == "c8e0a2b4d6f9"
    run(m.upgrade), run(m.upgrade)
    assert {"zs_outbox", "zs_bindings", "zs_pauses"} <= set(sa.inspect(engine).get_table_names())
    run(m.downgrade)
    after = set(sa.inspect(engine).get_table_names())
    assert not ({"zs_outbox", "zs_bindings", "zs_pauses"} & after) and "zs_effects" in after
