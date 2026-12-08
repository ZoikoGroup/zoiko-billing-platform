"""Task 12 follow-up: provider latency and verification-outage metrics per scope (spec 05), thresholds provisional."""
from datetime import datetime, timedelta, timezone

import pytest

from app.modules.tax import ops_health
from app.modules.tax import provider_call_samples as samples
from app.modules.tax.enums import TaxQuoteStatus
from app.modules.tax.provider_models import TaxProviderCallSample
from app.modules.tax.verification_models import VerificationAttempt
from tests.test_tax_phase3a_governed import build_world, draft, finalize, quote
from tests.test_tax_phase4a_outbox import issuance, provider_draft  # noqa: F401

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def w(db_session):
    return build_world(db_session, org_code="OPM")


def _sample(db, provider="fake-provider", ms=100, ok=True, kind="determine", age_min=1):
    db.add(TaxProviderCallSample(provider_name=provider, call_kind=kind, duration_ms=ms, ok=ok,
                                 created_at=NOW - timedelta(minutes=age_min)))
    db.commit()


def _attempt(db, service, outcome, org_id):
    db.add(VerificationAttempt(organization_id=org_id, service=service, outcome=outcome, code="X", created_at=NOW))
    db.commit()


def _all(db):
    return ops_health.collect(db)["scopes"][0]


def test_a_provider_quote_and_a_commit_each_leave_a_timing_sample(w):
    db = w["db"]
    inv, _q = provider_draft(w)
    finalize(w, inv)
    rows = db.query(TaxProviderCallSample).all()
    kinds = {r.call_kind for r in rows}
    assert {"determine", "commit"} <= kinds and all(r.ok and r.duration_ms >= 0 for r in rows)
    assert {c.name for c in TaxProviderCallSample.__table__.columns} == {
        "id", "provider_name", "call_kind", "duration_ms", "ok", "created_at"}      # no tenant, document or amount


def test_a_failing_provider_records_failed_samples_and_still_fails_closed(w):
    db = w["db"]
    w["provider"].fail = {"determine_error"}
    q = quote(w, draft(w, [(w["dig_product"], 100, 1, False)]))
    assert q.status == TaxQuoteStatus.PROVIDER_UNAVAILABLE and q.tax_amount is None
    rows = db.query(TaxProviderCallSample).all()
    assert rows and not any(r.ok for r in rows)
    lat = _all(db)["metrics"]["provider_latency"]["providers"]["fake-provider"]
    assert lat["errors"] == lat["calls"] >= 1


def test_a_timing_failure_never_breaks_a_quote(w, monkeypatch):
    import app.modules.tax.provider_models as pm

    class Boom:
        def __init__(self, *a, **k):
            raise RuntimeError("metrics broke")

    monkeypatch.setattr(pm, "TaxProviderCallSample", Boom)
    _inv, q = provider_draft(w)
    assert q.status == TaxQuoteStatus.QUOTED


def test_latency_p95_per_provider_alerts_only_with_enough_calls_and_over_threshold(db_session):
    db = db_session
    for ms in [100] * 18 + [9000, 9500]:                       # 20 calls, p95 = 9000
        _sample(db, "slow-provider", ms)
    for _ in range(3):                                         # too few calls to judge
        _sample(db, "rare-provider", 60000)
    s = _all(db)
    p = s["metrics"]["provider_latency"]["providers"]
    assert p["slow-provider"]["calls"] == 20 and p["slow-provider"]["p95_ms"] == 9000
    alert = next(a for a in s["alerts"] if a["metric"] == "provider_latency_p95_ms")
    assert alert["value"] == 9000 and alert["firing"] and "provisional" in alert["threshold_status"]


def test_fast_provider_does_not_alert_and_no_data_is_not_a_number(db_session):
    s = _all(db_session)
    a = next(x for x in s["alerts"] if x["metric"] == "provider_latency_p95_ms")
    assert a["value"] is None and not a["firing"]
    for _ in range(12):
        _sample(db_session, "ok-provider", 80)
    a = next(x for x in _all(db_session)["alerts"] if x["metric"] == "provider_latency_p95_ms")
    assert a["value"] == 80 and not a["firing"]


def test_old_samples_fall_outside_the_window_and_prune_removes_them(db_session):
    _sample(db_session, "p", 99999, age_min=60 * 24 * 20)
    assert "p" not in _all(db_session)["metrics"]["provider_latency"]["providers"]
    assert samples.prune(db_session) == 1
    assert db_session.query(TaxProviderCallSample).count() == 0


def test_verification_outage_is_counted_per_market_from_stored_unavailable_attempts(w):
    db, org = w["db"], w["org"].id
    for _ in range(4):
        _attempt(db, "hmrc_vat", "UNAVAILABLE", org)
    for _ in range(2):
        _attempt(db, "hmrc_vat", "VALID", org)
    for _ in range(2):
        _attempt(db, "abn_lookup", "UNAVAILABLE", org)           # too few attempts to judge
    scopes = {s["scope"]: s for s in ops_health.collect(db)["scopes"]}
    gb = scopes["GB"]
    assert gb["metrics"]["verification"] == {"attempts": 6, "unavailable": 4, "unavailable_rate": 0.6667}
    firing = {a["metric"]: a for a in gb["alerts"]}["verification_unavailable_rate"]
    assert firing["value"] == 0.6667 and firing["firing"]
    au = {a["metric"]: a for a in scopes["AU"]["alerts"]}["verification_unavailable_rate"]
    assert au["value"] is None and not au["firing"]


def test_the_not_recorded_list_is_now_empty_and_no_identifier_appears(w):
    import json

    db, org = w["db"], w["org"].id
    _attempt(db, "vies", "UNAVAILABLE", org)
    data = ops_health.collect(db)
    assert data["scopes"][0]["metrics"]["not_recorded"] == {}
    assert f'"organization_id": {org}' not in json.dumps(data, default=str)
