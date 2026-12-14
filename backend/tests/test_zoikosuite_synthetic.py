"""Part 9 (14 Dec): SYNTHETIC Suite double, golden fixtures F01-F12, reconciliation layer 1. Everything here is synthetic."""
import random
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.modules.zoikosuite import outbox as ob
from app.modules.zoikosuite import reconciliation as rc
from app.modules.zoikosuite import transport as tp
from app.modules.zoikosuite.models import ZoikoSuiteOutbox, ZoikoSuiteReconRun
from tests import zs_golden_fixtures as G
from tests.zs_synthetic_suite import SyntheticSuite
from tests.test_tax_phase3a_governed import w  # noqa: F401

T0 = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)


@pytest.fixture()
def suite():
    s = SyntheticSuite()
    tp.install_test_transport(s)
    yield s
    tp.install_test_transport(None)


def _queue(w, env, deps=()):
    r = ZoikoSuiteOutbox(organization_id=w["org"].id, effect_id=env["effectId"], financial_revision=env["financialRevision"],
                         state="QUEUED", envelope=env, dependency_effect_ids=sorted(deps or env["dependencyEffectIds"]),
                         attempts=0, next_attempt_at=T0)
    w["db"].add(r)
    w["db"].commit()
    return r


def _drain(w, suite, rounds=6, step=timedelta(hours=3)):
    t = T0
    for _ in range(rounds):
        ob.OutboxWorker(w["db"], suite, now=lambda t=t: t, rng=random.Random(2)).run_once()
        t += step


# ── safety ────────────────────────────────────────────────────────────────────

def test_the_double_is_labelled_synthetic_and_lives_only_under_tests():
    from tests import zs_synthetic_suite as m
    assert m.SYNTHETIC is True and "SYNTHETIC" in (m.__doc__ or "")
    app_dir = Path(__file__).resolve().parent.parent / "app"
    assert not [p for p in app_dir.rglob("*.py") if "zs_synthetic_suite" in p.read_text(encoding="utf-8", errors="ignore")]


def test_double_cannot_be_installed_outside_a_test_run():
    code = ("import sys; sys.path.insert(0, '.');\n"
            "from app.modules.zoikosuite import transport as tp\n"
            "class T(tp.EffectTransport):\n"
            "    def submit(self, e): ...\n"
            "    def query_status(self, a, b): ...\n"
            "try:\n    tp.install_test_transport(T())\nexcept RuntimeError:\n    print('REFUSED')\n"
            "print(type(tp.get_effect_transport()).__name__)")
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True,
                         env={**__import__("os").environ, "ENVIRONMENT": "production"}, timeout=120).stdout
    assert "REFUSED" in out and "RefusingEffectTransport" in out


# ── golden fixtures ──────────────────────────────────────────────────────────

def test_F01_F02_F03_F07_closing_balances(w, suite):
    for env, fid in ((G.INV, "F01"), (G.CN, "F02"), (G.PAY, "F03")):
        _queue(w, env)
        _drain(w, suite, rounds=3)
        assert suite.closing() == G.EXPECTED[fid][1], fid
    suite.confirm_bank("ze_pay")
    assert suite.closing() == G.EXPECTED["F07"][1]
    for acct in ("AR", "BANK_IN_TRANSIT", "UNALLOCATED_CASH"):
        assert acct not in suite.closing()                       # AR 0, clearing 0, in-transit 0 after the bank confirms


def test_F04_duplicate_submission_has_zero_effect(w, suite):
    r = _queue(w, G.INV)
    _drain(w, suite, 1)
    before = suite.closing()
    again = ZoikoSuiteOutbox(organization_id=w["org"].id, effect_id="ze_inv", financial_revision=2, state="QUEUED",
                             envelope=G.INV, dependency_effect_ids=[], attempts=0, next_attempt_at=T0)
    w["db"].add(again); w["db"].commit()
    _drain(w, suite, 1)
    w["db"].refresh(again)
    assert again.state == "DUPLICATE_POSTED" and suite.closing() == before


def test_F05_lost_reply_is_checked_before_retry_and_posts_once(w, suite):
    suite.lose_reply_next = True
    r = _queue(w, G.INV)
    _drain(w, suite, 3)
    w["db"].refresh(r)
    assert r.state == "POSTED" and suite.closing() == G.EXPECTED["F01"][1]
    assert suite.submit_count == 1                               # the second pass asked "is it there?" instead of resubmitting


def test_F06_child_waits_for_parent_and_nothing_posts_out_of_order(w, suite):
    parent_fail = [tp.TransportResult(tp.RETRYABLE, code="BUSY")]
    suite.fail_next(*parent_fail)
    _queue(w, G.INV); child = _queue(w, G.PAY)
    ob.OutboxWorker(w["db"], suite, now=lambda: T0, rng=random.Random(2)).run_once()
    w["db"].refresh(child)
    assert child.state == "QUEUED" and "ze_pay" not in suite.effects
    _drain(w, suite, 4)
    assert "ze_pay" in suite.effects and "ze_inv" in suite.effects


def test_F08_debit_note_plus_11(w, suite):
    _queue(w, G.INV); _queue(w, G.DN)
    _drain(w, suite, 4)
    assert suite.closing()["AR"] == "121.00" and suite.closing()["TAX_PAYABLE"] == "-11.00"


def test_F09_partial_payment_and_F10_unallocated_payment(w, suite):
    _queue(w, G.INV); _queue(w, G.PAY_PARTIAL)
    _drain(w, suite, 4)
    assert suite.closing() == G.EXPECTED["F09"][1]
    s2 = SyntheticSuite()
    _queue(w, G.PAY_UNALLOC)
    _drain(w, s2, 2)
    assert s2.closing() == G.EXPECTED["F10"][1]


def test_F11_failed_or_draft_effects_never_reach_the_suite(w, suite):
    r = _queue(w, G.INV)
    suite.fail_next(tp.TransportResult(tp.VALIDATION, code="REJECTED"))
    _drain(w, suite, 2)
    w["db"].refresh(r)
    assert r.state == "REJECTED" and suite.closing() == {} and suite.effects == {}


def test_F12_duplicate_and_metadata_only_changes_have_zero_effect(w, suite):
    _queue(w, G.INV)
    _drain(w, suite, 1)
    snap = (dict(suite.effects), suite.closing())
    same = G.envelope("ze_inv", "INVOICE_ISSUED", net="100.00", tax="10.00", gross="110.00")      # identical content
    again = ZoikoSuiteOutbox(organization_id=w["org"].id, effect_id="ze_inv", financial_revision=3, state="QUEUED",
                             envelope=same, dependency_effect_ids=[], attempts=0, next_attempt_at=T0)
    w["db"].add(again); w["db"].commit()
    _drain(w, suite, 1)
    assert (dict(suite.effects), suite.closing()) == snap


def test_conflict_on_the_double_is_never_applied(w, suite):
    _queue(w, G.INV)
    _drain(w, suite, 1)
    other = G.envelope("ze_inv", "INVOICE_ISSUED", net="999.00", tax="0.00", gross="999.00")
    r = ZoikoSuiteOutbox(organization_id=w["org"].id, effect_id="ze_inv", financial_revision=9, state="QUEUED", envelope=other,
                         dependency_effect_ids=[], attempts=0, next_attempt_at=T0)
    w["db"].add(r); w["db"].commit()
    _drain(w, suite, 1)
    w["db"].refresh(r)
    assert r.state == "CONFLICT" and suite.closing() == G.EXPECTED["F01"][1]


def test_period_closed_blocks_without_retry(w, suite):
    suite.closed_periods.add("2026-11")
    r = _queue(w, G.INV)
    _drain(w, suite, 3)
    w["db"].refresh(r)
    assert r.state == "BLOCKED" and suite.submit_count == 1


# ── reconciliation ───────────────────────────────────────────────────────────

def _effect(w, env):
    from app.modules.zoikosuite.models import ZoikoSuiteEffect
    e = ZoikoSuiteEffect(organization_id=w["org"].id, effect_id=env["effectId"], effect_kind=env["payload"]["effect_kind"],
                         source_type="synthetic", source_id=1, financial_revision=1, payload_hash=env["payloadHash"],
                         payload=env["payload"])
    w["db"].add(e); w["db"].commit()
    return e


def test_layer1_states_nothing_not_verified_matched_missing_mismatch(w, suite):
    assert rc.run_layer1(w["db"], w["org"].id, suite).state == "NOTHING_TO_EXPORT"
    _effect(w, G.INV)
    assert rc.run_layer1(w["db"], w["org"].id, None).state == "NOT_VERIFIED"          # no read-back: never "matched"
    assert rc.run_layer1(w["db"], w["org"].id, suite).state == "PARTIAL"              # destination holds nothing yet
    _queue(w, G.INV); _drain(w, suite, 1)
    run = rc.run_layer1(w["db"], w["org"].id, suite)
    assert run.state == "MATCHED_AS_OF" and run.details["plug"] is None
    suite.effects["ze_inv"]["fields"] = dict(suite.effects["ze_inv"]["fields"], total_amount="110.01")
    bad = rc.run_layer1(w["db"], w["org"].id, suite)
    assert bad.state == "MISMATCH" and bad.details["items"][0]["status"] == "AMOUNT_MISMATCH"
    assert bad.details["items"][0]["destination_gross_minor"] - bad.details["items"][0]["billing_gross_minor"] == 1   # one cent, shown as is


def test_minor_units_are_exact_per_currency():
    assert rc.to_minor("110.00", "USD") == 11000 and rc.to_minor("5", "JPY") == 5 and rc.to_minor("1.234", "KWD") == 1234
    with pytest.raises(ValueError):
        rc.to_minor("1.005", "USD")                               # never rounded


def test_runs_are_immutable(w, suite):
    run = rc.run_layer1(w["db"], w["org"].id, suite)
    run.state = "MATCHED_AS_OF"
    with pytest.raises(Exception):
        w["db"].commit()
    w["db"].rollback()
    w["db"].delete(w["db"].get(ZoikoSuiteReconRun, run.id))
    with pytest.raises(Exception):
        w["db"].commit()
    w["db"].rollback()


def test_layers_2_and_3_are_interfaces_on_the_double(suite, w):
    _queue(w, G.INV); _drain(w, suite, 1)
    assert rc.run_layer2(suite) == {"INVOICE_ISSUED": {"USD": 11000}}
    class Bare(rc.DestinationReader):
        def read_effect(self, e): return None
    with pytest.raises(NotImplementedError):
        rc.run_layer3(Bare())


def test_recon_migration_additive_and_downgrade_safe():
    import importlib.util
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    path = next((Path(__file__).resolve().parent.parent / "alembic" / "versions").glob("f8a0c2e4b6d9_*.py"))
    spec = importlib.util.spec_from_file_location("zs_recon_mig", path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as c:
        for t in ("organizations", "users", "zs_outbox"):
            c.execute(sa.text(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY)"))
    def run(fn):
        with engine.begin() as c:
            with Operations.context(MigrationContext.configure(c)):
                fn()
    assert m.down_revision == "e6b8d0f2a4c7"
    run(m.upgrade); run(m.upgrade)
    assert "zs_recon_runs" in sa.inspect(engine).get_table_names()
    run(m.downgrade)
    after = set(sa.inspect(engine).get_table_names())
    assert "zs_recon_runs" not in after and "zs_outbox" in after


def test_read_endpoints_are_tenant_scoped(w, suite):
    from app.modules.billing.routers import accounting_export_router as router
    from app.modules.zoikosuite.models import ZoikoSuiteException
    w["db"].add(ZoikoSuiteException(organization_id=w["org"].id, effect_id="ze_a", kind="CONFLICT", status="OPEN", detail={}))
    w["db"].commit()
    rc.run_layer1(w["db"], w["org"].id, suite)
    mine = router.zoikosuite_exceptions(db=w["db"], organization_id=w["org"].id)["items"]
    other = router.zoikosuite_exceptions(db=w["db"], organization_id=w["org"].id + 500)["items"]
    assert len(mine) == 1 and other == []
    assert router.zoikosuite_reconciliation(db=w["db"], organization_id=w["org"].id)["items"][0]["state"] == "NOTHING_TO_EXPORT"
    assert router.zoikosuite_reconciliation(db=w["db"], organization_id=w["org"].id + 500)["items"] == []
