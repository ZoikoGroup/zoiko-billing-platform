"""
app/modules/tax/ops_baseline.py
-------------------------------
Operations baseline and alerts (T4, 22 Dec 2026). Builds on ops_health.py and adds, behind the Rollout controls flag
"ops_baseline.alerts" (OFF by default):

  1. a recorder: once an hour the scheduled job stores, per scope and metric, the day's worst value (one row a day);
  2. a proposal: from the last 14 days, threshold = p95 of the daily values x a factor. It is only a proposal;
  3. an accept step: a person (platform administrator) accepts chosen proposals with MFA and a reason; it is audited, and
     only then does a threshold change. Nothing here ever applies a threshold by itself;
  4. alert delivery: when a metric starts firing, one email goes to every active reliability operator. While it keeps
     firing nothing more is sent (dedupe); when it clears and fires again, a new notice goes out.

Aggregate only: scope codes, metric names, counts, ages, rates. No tenant, customer, invoice or amount.
"""
from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.tax import ops_health
from app.modules.tax.ops_baseline_models import OpsAlertState, OpsBaselineSample, OpsThresholdSetting

logger = logging.getLogger("zoiko_billing.tax.ops_baseline")

FLAG = "ops_baseline.alerts"
BASELINE_DAYS = 14
MIN_DAYS_FOR_PROPOSAL = 7            # fewer measured days than this is not a baseline yet
RETENTION_DAYS = 60
DEFAULT_FACTOR = 1.5
FACTOR_RANGE = (1.1, 10.0)
RATE_METRICS = {"quote_error_rate", "verification_unavailable_rate"}
MIN_PROPOSAL = {"rate": 0.05, "other": 1.0}      # a threshold of 0 would fire on a healthy zero

LABELS = {
    "webhook_backlog": "Open webhooks", "webhook_oldest_age_minutes": "Oldest open webhook (min)",
    "unmatched_items": "Unresolved reconciliation items", "unmatched_oldest_age_hours": "Oldest unresolved item (h)",
    "provider_latency_p95_ms": "Slowest provider p95 latency (ms)", "quote_error_rate": "Quote error rate",
    "missing_rule_quotes": "Quotes with no effective rule", "verification_unavailable_rate": "Authority lookups unavailable",
    "fx_stale_policies": "FX policies stale", "irp_pending_age_minutes": "Oldest IRP pending (min)",
    "irp_rejected_count": "IRP rejected",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def is_enabled() -> bool:
    from app.core import rollout

    try:
        return bool(rollout.is_on(FLAG, None, False))
    except Exception:                                       # noqa: BLE001 - a flag read never breaks the page
        return False


# ── 1. the recorder ────────────────────────────────────────────────────────────────────────────────────────────
def record_daily(db: Session, now: Callable = _now, health: Optional[dict] = None) -> dict:
    """Upsert today's worst value per (scope, metric). Safe to run any number of times a day."""
    current = now()
    today = current.date()
    health = health if health is not None else ops_health.collect(db, now=now)
    seen = {(s.scope, s.metric): s for s in db.query(OpsBaselineSample).filter(OpsBaselineSample.day == today)}
    written = 0
    for scope in health["scopes"]:
        for alert in scope["alerts"]:
            key, value = (scope["scope"], alert["metric"]), alert["value"]
            row = seen.get(key)
            if row is None:
                db.add(OpsBaselineSample(day=today, scope=key[0], metric=key[1],
                                         value=None if value is None else float(value), recorded_at=current))
                written += 1
            elif value is not None and (row.value is None or float(value) > row.value):
                row.value, row.recorded_at = float(value), current
                written += 1
    db.query(OpsBaselineSample).filter(OpsBaselineSample.day < today - timedelta(days=RETENTION_DAYS)).delete()
    db.flush()
    return {"day": today.isoformat(), "rows_written": written}


# ── 2. the proposal ────────────────────────────────────────────────────────────────────────────────────────────
def _p95(values: list) -> float:
    ordered = sorted(values)
    return float(ordered[min(len(ordered) - 1, max(0, math.ceil(0.95 * len(ordered)) - 1))])     # nearest rank


def propose_value(metric: str, p95: float, factor: float) -> float:
    raw = p95 * factor
    if metric in RATE_METRICS:
        return round(min(1.0, max(raw, MIN_PROPOSAL["rate"])), 4)
    return float(math.ceil(max(raw, MIN_PROPOSAL["other"])))


def _clean_factor(factor) -> float:
    try:
        f = float(factor)
    except (TypeError, ValueError):
        raise BadRequestException("factor must be a number")
    if not (FACTOR_RANGE[0] <= f <= FACTOR_RANGE[1]):
        raise BadRequestException(f"factor must be between {FACTOR_RANGE[0]} and {FACTOR_RANGE[1]}")
    return f


def accepted_thresholds(db: Session, scope: str) -> dict:
    return {r.metric: r.value for r in db.query(OpsThresholdSetting).filter(OpsThresholdSetting.scope == scope)}


def proposals(db: Session, factor=DEFAULT_FACTOR, today: Optional[date] = None) -> dict:
    """The proposed thresholds. Read-only: it writes nothing and applies nothing."""
    f = _clean_factor(factor)
    today = today or _now().date()
    start = today - timedelta(days=BASELINE_DAYS - 1)
    series: dict = {}
    for s in db.query(OpsBaselineSample).filter(OpsBaselineSample.day >= start, OpsBaselineSample.day <= today):
        series.setdefault((s.scope, s.metric), []).append(s.value)
    accepted = {(r.scope, r.metric): r for r in db.query(OpsThresholdSetting)}
    items = []
    for (scope, metric), values in sorted(series.items()):
        measured = [v for v in values if v is not None]
        current = ops_health.thresholds_for(scope).get(metric)
        row = accepted.get((scope, metric))
        item = {"scope": scope, "metric": metric, "label": LABELS.get(metric, metric), "days_recorded": len(values),
                "days_measured": len(measured), "current_threshold": current,
                "accepted_threshold": row.value if row else None,
                "accepted_at": row.accepted_at.isoformat() if row else None}
        if len(measured) < MIN_DAYS_FOR_PROPOSAL:
            item.update(status="collecting", p95=None, proposed=None,
                        note=f"Needs {MIN_DAYS_FOR_PROPOSAL - len(measured)} more measured day(s).")
        else:
            p = _p95(measured)
            item.update(status="ready", p95=p, max=max(measured), proposed=propose_value(metric, p, f), note=None)
        items.append(item)
    return {"baseline_days": BASELINE_DAYS, "min_days": MIN_DAYS_FOR_PROPOSAL, "factor": f, "flag_on": is_enabled(),
            "method": f"proposed = p95 of the daily worst values over {BASELINE_DAYS} days x {f}; a person must accept it",
            "items": items}


# ── 3. accept (person, MFA, audited) ───────────────────────────────────────────────────────────────────────────
def accept(db: Session, actor, items: list, factor, reason: str, step_up: Callable[[], None]) -> dict:
    """Accept chosen proposals. The numbers are recomputed here from the stored baseline, never taken from the caller."""
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Accepting thresholds needs a reason (at least 5 characters).")
    if not items:
        raise BadRequestException("Choose at least one proposal to accept.")
    f = _clean_factor(factor)
    wanted = {(str(i.get("scope", "")), str(i.get("metric", ""))) for i in items}
    ready = {(p["scope"], p["metric"]): p for p in proposals(db, f)["items"]}
    for key in sorted(wanted):
        p = ready.get(key)
        if p is None:
            raise BadRequestException(f"No baseline recorded for {key[0]} / {key[1]}.")
        if p["status"] != "ready":
            raise ConflictException(f"{key[0]} / {key[1]} is still collecting its baseline ({p['note']})")
    step_up()                                               # MFA before anything is written (it commits the session)
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    now, done = _now(), []
    existing = {(r.scope, r.metric): r for r in db.query(OpsThresholdSetting)}
    for key in sorted(wanted):
        p = ready[key]
        basis = {"days": BASELINE_DAYS, "samples": p["days_measured"], "p95": p["p95"], "factor": f,
                 "previous": p["accepted_threshold"] if p["accepted_threshold"] is not None else p["current_threshold"]}
        row = existing.get(key)
        old = None if row is None else row.value
        if row is None:
            db.add(OpsThresholdSetting(scope=key[0], metric=key[1], value=p["proposed"], basis=basis, reason=reason,
                                       accepted_by=actor.id, accepted_at=now))
        else:
            row.value, row.basis, row.reason, row.accepted_by, row.accepted_at = p["proposed"], basis, reason, actor.id, now
        PlatformAuditService(db).log_no_commit(
            actor_id=actor.id, actor_role="platform_administrator", action=PlatformAuditAction.UPDATE,
            entity_type="ops_threshold", old_values={"threshold": old if old is not None else p["current_threshold"]},
            new_values={"threshold": p["proposed"]},
            metadata={"scope": key[0], "metric": key[1], "basis": basis, "event": "threshold_accepted"}, reason=reason)
        done.append({"scope": key[0], "metric": key[1], "threshold": p["proposed"]})
    db.commit()
    return {"accepted": done}


def apply_accepted(db: Session, scope: str, thresholds: dict) -> dict:
    """Layer accepted thresholds over the defaults for one scope. Does nothing while the flag is off."""
    if not is_enabled():
        return thresholds
    try:
        for metric, value in accepted_thresholds(db, scope).items():
            if metric in thresholds:
                thresholds[metric] = value
    except Exception:                                       # noqa: BLE001 - never break the health page
        logger.exception("Could not read accepted ops thresholds")
    return thresholds


# ── 4. alert delivery (deduped) ────────────────────────────────────────────────────────────────────────────────
def _operators(db: Session) -> list:
    from app.modules.auth.models import PlatformRole, User

    return [u for u in db.query(User).filter(User.is_active == True,                          # noqa: E712
                                              User.holds_platform_role(PlatformRole.RELIABILITY_OPERATOR)).all()]


def _fmt(v) -> str:
    return "n/a" if v is None else (f"{v:g}" if isinstance(v, (int, float)) else str(v))


def deliver_alerts(db: Session, now: Callable = _now, health: Optional[dict] = None, send: Optional[Callable] = None) -> dict:
    """Email each reliability operator once per episode. Returns what was newly firing and who was told."""
    current = now()
    health = health if health is not None else ops_health.collect(db, now=now)
    states = {(s.scope, s.metric): s for s in db.query(OpsAlertState)}
    firing_now, new = set(), []
    for scope in health["scopes"]:
        for a in scope["alerts"]:
            key = (scope["scope"], a["metric"])
            if not a["firing"]:
                continue
            firing_now.add(key)
            st = states.get(key)
            if st is None:
                st = OpsAlertState(scope=key[0], metric=key[1], active=False)
                db.add(st)
                states[key] = st
            st.last_value = None if a["value"] is None else float(a["value"])
            if not st.active:                                # a new episode: this one is announced
                st.active, st.firing_since, st.last_notified_at = True, current, current
                new.append({"scope": key[0], "metric": key[1], "label": a["label"], "value": a["value"],
                            "threshold": a["threshold"], "since": current})
    for key, st in states.items():                           # cleared: the next time it fires is a new episode
        if st.active and key not in firing_now:
            st.active, st.firing_since = False, None
    db.flush()
    sent = 0
    if new:
        lines = [f"{'Platform' if n['scope'] == 'ALL' else 'Market ' + n['scope']}: {n['label']} is {_fmt(n['value'])} "
                 f"(threshold {_fmt(n['threshold'])})" for n in new]
        stamp = ",".join(sorted(f"{n['scope']}:{n['metric']}:{n['since'].isoformat()}" for n in new))
        db.commit()
        send = send or _send_email
        for user in _operators(db):
            try:
                send(db, user, lines, stamp)
                sent += 1
            except Exception:                                # noqa: BLE001 - one bad mailbox never stops the others
                logger.exception("Ops alert email failed for one operator")
    db.commit()
    return {"newly_firing": [{k: v for k, v in n.items() if k != "since"} for n in new], "operators_notified": sent,
            "still_firing": len(firing_now) - len(new)}


def _send_email(db: Session, user, lines: list, stamp: str) -> None:
    import hashlib

    from app.config import settings
    from app.modules.notifications.service import dispatch_email

    digest = hashlib.sha256(stamp.encode()).hexdigest()[:24]
    dispatch_email(
        template_id="ZB-TAX-003", recipient_email=user.email,
        context={"recipient_first_name": user.first_name or "there", "alert_lines": lines,
                 "health_url": f"{(getattr(settings, 'FRONTEND_URL', '') or '').rstrip('/')}/super-admin/ops-health"},
        event_name="ops.alert_firing", entity_type="OpsAlert", entity_id=user.id, organization_id=None, db=db,
        idempotency_key=f"ops.alert_firing:{digest}:{user.id}")


# ── the scheduled job ──────────────────────────────────────────────────────────────────────────────────────────
def run_ops_baseline_job() -> None:
    """Hourly. Does nothing while the Rollout controls flag is off."""
    if not is_enabled():
        return
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        health = ops_health.collect(db)
        record_daily(db, health=health)
        db.commit()
        deliver_alerts(db, health=health)
    finally:
        db.close()
