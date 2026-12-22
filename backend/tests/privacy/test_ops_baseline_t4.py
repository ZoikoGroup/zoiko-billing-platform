"""T4 (22 Dec 2026): operations baseline recorder, proposal maths, accept flow (MFA, audit), alert dedupe, flag off by default."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core import rollout
from app.modules.auth.models import PlatformRole
from app.modules.tax import ops_baseline, ops_health
from app.modules.tax.ops_baseline_models import OpsAlertState, OpsBaselineSample, OpsThresholdSetting
from tests.privacy.conftest import client_for, make_super_admin  # noqa: F401

URL = "/api/v1/super-admin/ops-health/baseline"
TODAY = date(2026, 12, 22)


@pytest.fixture()
def flag_on(monkeypatch):
    monkeypatch.setattr(ops_baseline, "is_enabled", lambda: True)


def _fake_health(**values):
    """Health in the shape ops_health.collect returns: one scope per key, each metric = (value, threshold)."""
    scopes = []
    for scope, metrics in values.items():
        alerts = [{"metric": m, "value": v, "threshold": t, "firing": v is not None and v >= t, "label": ops_baseline.LABELS.get(m, m)}
                  for m, (v, t) in metrics.items()]
        scopes.append({"scope": scope, "alerts": alerts})
    return {"scopes": scopes}


def _samples(db, scope, metric, values, end=TODAY):
    for i, v in enumerate(values):
        db.add(OpsBaselineSample(day=end - timedelta(days=len(values) - 1 - i), scope=scope, metric=metric, value=v,
                                 recorded_at=datetime.now(timezone.utc)))
    db.commit()


# ── flag ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_flag_is_in_rollout_controls_and_off_by_default():
    d = rollout.REGISTRY["ops_baseline.alerts"]
    assert d["default"] == "off" and d["modes"] == ["off", "on"]
    assert ops_baseline.is_enabled() is False


def test_the_job_does_nothing_while_the_flag_is_off(db_session, monkeypatch):
    called = []
    monkeypatch.setattr(ops_baseline, "record_daily", lambda *a, **k: called.append(1))
    ops_baseline.run_ops_baseline_job()
    assert called == []


def test_accepted_thresholds_are_ignored_while_the_flag_is_off(db_session):
    db_session.add(OpsThresholdSetting(scope="ALL", metric="webhook_backlog", value=999, basis={}, reason="test reason",
                                       accepted_by=1, accepted_at=datetime.now(timezone.utc)))
    db_session.commit()
    t = ops_baseline.apply_accepted(db_session, "ALL", dict(ops_health.DEFAULT_THRESHOLDS))
    assert t["webhook_backlog"] == ops_health.DEFAULT_THRESHOLDS["webhook_backlog"]


def test_accepted_thresholds_apply_when_the_flag_is_on(db_session, flag_on):
    db_session.add(OpsThresholdSetting(scope="ALL", metric="webhook_backlog", value=999, basis={}, reason="test reason",
                                       accepted_by=1, accepted_at=datetime.now(timezone.utc)))
    db_session.commit()
    assert ops_health.collect(db_session)["scopes"][0]["thresholds"]["webhook_backlog"] == 999
    assert ops_baseline.apply_accepted(db_session, "GB", {"webhook_backlog": 25})["webhook_backlog"] == 25   # other scope untouched


# ── recorder ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_recorder_stores_one_row_per_scope_metric_day_and_keeps_the_worst(db_session):
    now = lambda: datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)                # noqa: E731
    ops_baseline.record_daily(db_session, now=now, health=_fake_health(ALL={"webhook_backlog": (3, 25)}, GB={"quote_error_rate": (None, 0.2)}))
    ops_baseline.record_daily(db_session, now=now, health=_fake_health(ALL={"webhook_backlog": (7, 25)}, GB={"quote_error_rate": (0.1, 0.2)}))
    ops_baseline.record_daily(db_session, now=now, health=_fake_health(ALL={"webhook_backlog": (2, 25)}, GB={"quote_error_rate": (0.05, 0.2)}))
    rows = {(r.scope, r.metric): r.value for r in db_session.query(OpsBaselineSample)}
    assert rows == {("ALL", "webhook_backlog"): 7.0, ("GB", "quote_error_rate"): 0.1}          # the day's worst, one row each


def test_recorder_covers_every_required_metric_from_the_real_health(db_session):
    ops_baseline.record_daily(db_session)
    metrics = {r.metric for r in db_session.query(OpsBaselineSample)}
    assert {"webhook_backlog", "webhook_oldest_age_minutes", "unmatched_items", "provider_latency_p95_ms"} <= metrics


def test_a_value_that_could_not_be_measured_is_stored_as_null_not_zero(db_session):
    ops_baseline.record_daily(db_session, health=_fake_health(ALL={"provider_latency_p95_ms": (None, 5000)}))
    assert db_session.query(OpsBaselineSample).one().value is None


def test_old_samples_are_pruned(db_session):
    old = datetime.now(timezone.utc).date() - timedelta(days=ops_baseline.RETENTION_DAYS + 5)
    db_session.add(OpsBaselineSample(day=old, scope="ALL", metric="x", value=1, recorded_at=datetime.now(timezone.utc)))
    db_session.commit()
    ops_baseline.record_daily(db_session, health=_fake_health(ALL={"webhook_backlog": (1, 25)}))
    assert [r.metric for r in db_session.query(OpsBaselineSample)] == ["webhook_backlog"]


# ── proposal maths ───────────────────────────────────────────────────────────────────────────────────────────
def test_p95_is_nearest_rank_and_the_proposal_is_p95_times_factor():
    assert ops_baseline._p95(list(range(1, 15))) == 14.0               # 14 values: rank ceil(.95*14)=14
    assert ops_baseline._p95([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 100]) == 19.0
    assert ops_baseline.propose_value("webhook_backlog", 10, 1.5) == 15.0
    assert ops_baseline.propose_value("webhook_backlog", 10.2, 1.5) == 16.0          # whole numbers round UP
    assert ops_baseline.propose_value("quote_error_rate", 0.1, 1.5) == 0.15
    assert ops_baseline.propose_value("quote_error_rate", 0.9, 3) == 1.0             # a rate never exceeds 1
    assert ops_baseline.propose_value("webhook_backlog", 0, 2) == 1.0                # never a threshold of 0
    assert ops_baseline.propose_value("quote_error_rate", 0, 2) == 0.05


def test_proposal_needs_enough_measured_days(db_session):
    _samples(db_session, "ALL", "webhook_backlog", [1, 2, 3, 4, 5, 6])
    item = ops_baseline.proposals(db_session, today=TODAY)["items"][0]
    assert item["status"] == "collecting" and item["proposed"] is None and "1 more" in item["note"]
    _samples(db_session, "ALL", "unmatched_items", [1, None, 2, None, 3, None, 4, None, 5, None])      # 5 measured of 10
    item = next(i for i in ops_baseline.proposals(db_session, today=TODAY)["items"] if i["metric"] == "unmatched_items")
    assert item["status"] == "collecting" and item["days_measured"] == 5


def test_proposal_uses_the_last_14_days_only_and_reports_current_threshold(db_session):
    _samples(db_session, "ALL", "webhook_backlog", [500] * 3 + list(range(2, 16)), end=TODAY)
    # 17 days of data; the 3 old 500s are older than the 14-day window
    item = ops_baseline.proposals(db_session, factor=2, today=TODAY)["items"][0]
    assert item["status"] == "ready" and item["p95"] == 15.0 and item["proposed"] == 30.0
    assert item["current_threshold"] == ops_health.DEFAULT_THRESHOLDS["webhook_backlog"] and item["accepted_threshold"] is None


def test_factor_out_of_range_is_refused(db_session):
    from app.core.exceptions import BadRequestException
    with pytest.raises(BadRequestException):
        ops_baseline.proposals(db_session, factor=0.5)
    with pytest.raises(BadRequestException):
        ops_baseline.proposals(db_session, factor=50)


def test_proposing_never_writes_a_threshold(db_session):
    _samples(db_session, "ALL", "webhook_backlog", list(range(1, 15)))
    ops_baseline.proposals(db_session, today=TODAY)
    assert db_session.query(OpsThresholdSetting).count() == 0


# ── accept: MFA, reason, audit, recomputed server-side ───────────────────────────────────────────────────────
def _ready(db):
    _samples(db, "ALL", "webhook_backlog", list(range(1, 15)), end=datetime.now(timezone.utc).date())


def _admin(db):
    return make_super_admin(db, "padmin@t4.example", PlatformRole.PLATFORM_ADMINISTRATOR)


def test_accept_writes_the_threshold_and_an_audit_entry_after_step_up(db_session):
    from app.modules.super_admin.models import PlatformAuditLog
    _ready(db_session)
    admin, calls = _admin(db_session), []
    out = ops_baseline.accept(db_session, admin, [{"scope": "ALL", "metric": "webhook_backlog"}], 1.5, "baseline accepted",
                              step_up=lambda: calls.append(1))
    assert calls == [1] and out["accepted"] == [{"scope": "ALL", "metric": "webhook_backlog", "threshold": 21.0}]
    row = db_session.query(OpsThresholdSetting).one()
    assert row.value == 21.0 and row.accepted_by == admin.id and row.basis["p95"] == 14.0 and row.basis["factor"] == 1.5
    audit = db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "ops_threshold").one()
    assert audit.actor_id == admin.id and audit.new_values == {"threshold": 21.0} and audit.reason == "baseline accepted"


def test_a_failed_step_up_writes_nothing(db_session):
    _ready(db_session)

    def refuse():
        raise PermissionError("MFA required")
    with pytest.raises(PermissionError):
        ops_baseline.accept(db_session, _admin(db_session), [{"scope": "ALL", "metric": "webhook_backlog"}], 1.5, "baseline accepted", refuse)
    assert db_session.query(OpsThresholdSetting).count() == 0


def test_accept_refuses_a_missing_reason_an_empty_choice_and_unready_baselines(db_session):
    from app.core.exceptions import BadRequestException, ConflictException
    _ready(db_session)
    _samples(db_session, "GB", "quote_error_rate", [0.1, 0.2], end=datetime.now(timezone.utc).date())
    admin, item = _admin(db_session), {"scope": "ALL", "metric": "webhook_backlog"}
    with pytest.raises(BadRequestException):
        ops_baseline.accept(db_session, admin, [item], 1.5, "  ", lambda: None)
    with pytest.raises(BadRequestException):
        ops_baseline.accept(db_session, admin, [], 1.5, "baseline accepted", lambda: None)
    with pytest.raises(ConflictException):
        ops_baseline.accept(db_session, admin, [{"scope": "GB", "metric": "quote_error_rate"}], 1.5, "baseline accepted", lambda: None)
    with pytest.raises(BadRequestException):
        ops_baseline.accept(db_session, admin, [{"scope": "ZZ", "metric": "nothing"}], 1.5, "baseline accepted", lambda: None)
    assert db_session.query(OpsThresholdSetting).count() == 0


def test_accepting_again_replaces_the_value_and_audits_the_old_one(db_session):
    from app.modules.super_admin.models import PlatformAuditLog
    _ready(db_session)
    admin, item = _admin(db_session), [{"scope": "ALL", "metric": "webhook_backlog"}]
    ops_baseline.accept(db_session, admin, item, 1.5, "first acceptance", lambda: None)
    ops_baseline.accept(db_session, admin, item, 2.0, "second acceptance", lambda: None)
    assert db_session.query(OpsThresholdSetting).one().value == 28.0
    last = db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "ops_threshold").order_by(PlatformAuditLog.id.desc()).first()
    assert last.old_values == {"threshold": 21.0} and last.new_values == {"threshold": 28.0}


def test_http_accept_needs_mfa_a_reason_and_the_platform_administrator(db_session, client_for, monkeypatch):
    _ready(db_session)
    body = {"items": [{"scope": "ALL", "metric": "webhook_backlog"}], "factor": 1.5, "reason": "baseline accepted"}
    operator = make_super_admin(db_session, "op@t4.example", PlatformRole.RELIABILITY_OPERATOR)
    assert client_for(operator).post(URL + "/accept", json=body).status_code == 403          # can read, cannot accept
    c = client_for(_admin(db_session))
    assert c.post(URL + "/accept", json={**body, "reason": "x"}).status_code == 422
    r = c.post(URL + "/accept", json=body)                                                    # no MFA code given
    assert r.status_code == 400 and r.json()["code"] == "TAX_REGISTRY_STEP_UP_REQUIRED", r.text                                       # refused for want of MFA
    assert db_session.query(OpsThresholdSetting).count() == 0
    monkeypatch.setattr("app.modules.tax.registry_router.require_tax_step_up", lambda *a, **k: None)
    ok = c.post(URL + "/accept", json={**body, "code": "123456"})
    assert ok.status_code == 200 and ok.json()["accepted"][0]["threshold"] == 21.0


def test_the_client_cannot_choose_the_number(db_session, client_for, monkeypatch):
    _ready(db_session)
    monkeypatch.setattr("app.modules.tax.registry_router.require_tax_step_up", lambda *a, **k: None)
    c = client_for(_admin(db_session))
    r = c.post(URL + "/accept", json={"items": [{"scope": "ALL", "metric": "webhook_backlog", "value": 99999}],
                                       "factor": 1.5, "reason": "baseline accepted", "code": "123456"})
    assert r.status_code == 200 and db_session.query(OpsThresholdSetting).one().value == 21.0


def test_baseline_view_is_readable_by_the_operator_and_auditor_only(db_session, client_for):
    _ready(db_session)
    for role, status in ((PlatformRole.RELIABILITY_OPERATOR, 200), (PlatformRole.AUDITOR, 200), (PlatformRole.TAX_REVIEWER, 403)):
        u = make_super_admin(db_session, f"{role.name}@t4.example", role)
        assert client_for(u).get(URL).status_code == status
    body = client_for(make_super_admin(db_session, "aud2@t4.example", PlatformRole.AUDITOR)).get(URL).json()
    assert body["baseline_days"] == 14 and body["flag_on"] is False and body["items"][0]["status"] == "ready"


# ── alerts: delivery and dedupe ──────────────────────────────────────────────────────────────────────────────
@pytest.fixture()
def operators(db_session):
    a = make_super_admin(db_session, "op1@t4.example", PlatformRole.RELIABILITY_OPERATOR)
    b = make_super_admin(db_session, "op2@t4.example", PlatformRole.RELIABILITY_OPERATOR)
    make_super_admin(db_session, "aud@t4.example", PlatformRole.AUDITOR)                # an auditor is not an operator
    gone = make_super_admin(db_session, "op3@t4.example", PlatformRole.RELIABILITY_OPERATOR)
    gone.is_active = False
    db_session.commit()
    return a, b


def _run(db, health, sent):
    return ops_baseline.deliver_alerts(db, health=health, send=lambda d, user, lines, stamp: sent.append((user.email, tuple(lines), stamp)))


def test_alert_goes_to_active_reliability_operators_only(db_session, operators):
    sent = []
    out = _run(db_session, _fake_health(ALL={"webhook_backlog": (40, 25)}), sent)
    assert sorted(e for e, _, _ in sent) == ["op1@t4.example", "op2@t4.example"] and out["operators_notified"] == 2
    assert "Open webhooks is 40 (threshold 25)" in sent[0][1][0]


def test_a_metric_that_keeps_firing_is_announced_once(db_session, operators):
    sent = []
    h = _fake_health(ALL={"webhook_backlog": (40, 25)})
    _run(db_session, h, sent)
    again = _run(db_session, _fake_health(ALL={"webhook_backlog": (55, 25)}), sent)
    assert len(sent) == 2 and again["newly_firing"] == [] and again["still_firing"] == 1       # nothing new on the second run
    assert db_session.query(OpsAlertState).one().last_value == 55.0                            # but the value is kept current


def test_a_new_alert_while_another_keeps_firing_announces_only_the_new_one(db_session, operators):
    sent = []
    _run(db_session, _fake_health(ALL={"webhook_backlog": (40, 25)}), sent)
    sent.clear()
    _run(db_session, _fake_health(ALL={"webhook_backlog": (40, 25), "unmatched_items": (2, 1)}), sent)
    assert len(sent) == 2 and all("Unresolved" in lines[0] and len(lines) == 1 for _, lines, _ in sent)


def test_after_it_clears_a_new_episode_is_announced_again(db_session, operators):
    sent = []
    _run(db_session, _fake_health(ALL={"webhook_backlog": (40, 25)}), sent)
    _run(db_session, _fake_health(ALL={"webhook_backlog": (3, 25)}), sent)                     # cleared
    assert db_session.query(OpsAlertState).one().active is False
    n = len(sent)
    _run(db_session, _fake_health(ALL={"webhook_backlog": (41, 25)}), sent)
    assert len(sent) == n + 2


def test_a_scope_is_part_of_the_dedupe_key(db_session, operators):
    sent = []
    _run(db_session, _fake_health(GB={"quote_error_rate": (0.5, 0.2)}), sent)
    out = _run(db_session, _fake_health(GB={"quote_error_rate": (0.5, 0.2)}, IN={"quote_error_rate": (0.5, 0.2)}), sent)
    assert [n["scope"] for n in out["newly_firing"]] == ["IN"]


def test_one_failing_mailbox_does_not_stop_the_others(db_session, operators):
    sent = []

    def flaky(d, user, lines, stamp):
        if user.email == "op1@t4.example":
            raise RuntimeError("smtp down")
        sent.append(user.email)
    out = ops_baseline.deliver_alerts(db_session, health=_fake_health(ALL={"webhook_backlog": (40, 25)}), send=flaky)
    assert sent == ["op2@t4.example"] and out["operators_notified"] == 1


def test_the_real_email_path_sends_one_mail_per_operator_with_no_tenant_data(db_session, operators, monkeypatch):
    from app.modules.notifications import service
    mails = []
    monkeypatch.setattr(service, "_execute_send", lambda send_row_id, template_id, to, ctx, *a, **k: mails.append((to, ctx)))
    health = _fake_health(ALL={"webhook_backlog": (40, 25)})
    ops_baseline.deliver_alerts(db_session, health=health)
    assert sorted(m[0] for m in mails) == ["op1@t4.example", "op2@t4.example"]
    _subject, html = service.render_notification(service.get_template_meta("ZB-TAX-003"), mails[0][1])
    assert "Open webhooks is 40 (threshold 25)" in html and "organization" not in html.lower()
    ops_baseline.deliver_alerts(db_session, health=health)             # the same episode again: still firing, nothing new
    assert len(mails) == 2


def test_the_job_records_and_alerts_when_the_flag_is_on(db_session, flag_on, operators, monkeypatch):
    sent = []
    monkeypatch.setattr(ops_baseline, "_send_email", lambda db, user, lines, stamp: sent.append(user.email))
    monkeypatch.setattr("app.database.SessionLocal", lambda: db_session)
    monkeypatch.setattr(db_session, "close", lambda: None)
    monkeypatch.setattr(ops_health, "collect", lambda db, now=None: _fake_health(ALL={"webhook_backlog": (40, 25)}))
    ops_baseline.run_ops_baseline_job()
    assert db_session.query(OpsBaselineSample).count() == 1 and sorted(sent) == ["op1@t4.example", "op2@t4.example"]


def test_the_job_is_registered_in_the_scheduler():
    from app.core.scheduler import get_job_definitions
    assert any(j[2] == "ops_baseline_job" and j[0].endswith("run_ops_baseline_job") for j in get_job_definitions())
