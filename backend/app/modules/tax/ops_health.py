"""
app/modules/tax/ops_health.py
-----------------------------
Per-scope operational health (spec 05, Task 12). Aggregate only: counts, ages
and market codes. No tenant, invoice, customer, amount or error text ever
appears here. Reuses tax/monitoring.py for quote and provider metrics and the
existing models for the rest; nothing new is stored.

A "scope" is a market (ISO country code) plus a platform-wide scope "ALL".

Thresholds: defaults below, overridable per scope with the setting
TAX_OPS_THRESHOLD_OVERRIDES, a JSON object like {"IN": {"irp_pending_age_minutes": 120}}.
Every default is PROVISIONAL: set from a real workload baseline before
anyone relies on it. No default here is an SLO.
"""
import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings

logger = logging.getLogger("zoiko_billing.tax.ops_health")

PROVISIONAL_NOTE = "provisional — set from real workload baseline"

#: Defaults. Names are the metric each one gates.
DEFAULT_THRESHOLDS = {
    "webhook_backlog": 25,
    "webhook_oldest_age_minutes": 30,
    "unmatched_items": 1,
    "unmatched_oldest_age_hours": 24,
    "irp_pending_age_minutes": 60,
    "irp_rejected_count": 1,
    "missing_rule_quotes": 1,
    "fx_stale_policies": 1,
    "quote_error_rate": 0.2,
}

#: Metrics we cannot measure today, with the reason. Shown so nobody reads a missing number as a good one.
NOT_RECORDED = {
    "provider_latency": "response times are not stored; add a timing column before this can be alerted on",
    "verification_outage": "an UNAVAILABLE authority answer is not stored (only decided answers are), so an outage cannot be counted",
}

#: Codes that mean no effective rule covered the supply.
_MISSING_RULE_MARKERS = ("no_approved_rate", "no_effective_activation", "outside_pack_coverage", "no effective")


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _age(current: datetime, then) -> Optional[int]:
    then = _aware(then)
    return None if then is None else max(0, int((current - then).total_seconds()))


def thresholds_for(scope: str) -> dict:
    """Defaults, then any per-scope override from settings. Unknown names and non-numbers are ignored."""
    out = dict(DEFAULT_THRESHOLDS)
    raw = getattr(settings, "TAX_OPS_THRESHOLD_OVERRIDES", "") or ""
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
        except ValueError:
            logger.warning("TAX_OPS_THRESHOLD_OVERRIDES is not valid JSON; defaults used")
            data = {}
        for key in ("ALL", scope):                       # platform-wide first, then the scope's own
            block = data.get(key) if isinstance(data, dict) else None
            if isinstance(block, dict):
                for name, value in block.items():
                    if name in out and isinstance(value, (int, float)) and not isinstance(value, bool):
                        out[name] = value
    return out


def _webhooks(db: Session, current: datetime) -> dict:
    from app.modules.billing.models import StripeEvent

    open_states = ("received", "processing", "failed", "dead_letter", "quarantined")
    rows = dict(db.query(StripeEvent.status, func.count(StripeEvent.id)).filter(
        StripeEvent.status.in_(open_states)).group_by(StripeEvent.status).all())
    oldest = db.query(func.min(StripeEvent.received_at)).filter(StripeEvent.status.in_(open_states)).scalar()
    return {"counts": {s: int(rows.get(s, 0)) for s in open_states}, "backlog": int(sum(rows.values())),
            "oldest_age_seconds": _age(current, oldest)}


def _unmatched(db: Session, current: datetime) -> dict:
    from app.modules.super_admin.models import ReconciliationException, ReconciliationExceptionStatus

    open_q = db.query(ReconciliationException).filter(
        ReconciliationException.status != ReconciliationExceptionStatus.RESOLVED)
    unowned = open_q.filter(ReconciliationException.owner_user_id.is_(None)).count()
    # run start is the first time we knew about it
    from app.modules.super_admin.models import ReconciliationRun

    oldest = db.query(func.min(ReconciliationRun.started_at)).join(
        ReconciliationException, ReconciliationException.run_id == ReconciliationRun.id).filter(
        ReconciliationException.status != ReconciliationExceptionStatus.RESOLVED).scalar()
    return {"open": int(open_q.count()), "without_owner": int(unowned), "oldest_age_seconds": _age(current, oldest)}


def _einvoice(db: Session, current: datetime) -> dict:
    from app.modules.tax.einvoice_models import EInvoiceRecord, EInvoiceState

    def block(state):
        q = db.query(func.count(EInvoiceRecord.id), func.min(EInvoiceRecord.updated_at)).filter(
            EInvoiceRecord.state == state).one()
        return int(q[0] or 0), _age(current, q[1])

    pending, pending_age = block(EInvoiceState.PENDING)
    rejected, rejected_age = block(EInvoiceState.REJECTED)
    review, review_age = block(EInvoiceState.REVIEW_REQUIRED)
    return {"pending": pending, "pending_oldest_age_seconds": pending_age,
            "rejected": rejected, "rejected_oldest_age_seconds": rejected_age,
            "review_required": review, "review_oldest_age_seconds": review_age}


def _fx(db: Session, today: date) -> dict:
    from app.modules.tax.fx_service import policy_status

    by_country: dict = {}
    for p in policy_status(db, today):
        row = by_country.setdefault((p["country_code"] or "UNKNOWN").upper(), {"policies": 0, "stale": 0})
        row["policies"] += 1
        row["stale"] += 1 if p["stale"] else 0
    return by_country


def _missing_rules(db: Session, since: datetime) -> dict:
    from app.modules.tax.monitoring import _market
    from app.modules.tax.quote_models import TaxQuote

    out: dict = {}
    for supply, reason in db.query(TaxQuote.supply_address, TaxQuote.refusal_reason).filter(
            TaxQuote.created_at >= since, TaxQuote.refusal_reason.isnot(None)):
        text = (reason or "").lower()
        if any(m in text for m in _MISSING_RULE_MARKERS):
            code = _market(supply)
            out[code] = out.get(code, 0) + 1
    return out


def _flag(metric, value, limit, label):
    firing = value is not None and value >= limit
    return {"metric": metric, "value": value, "threshold": limit, "firing": bool(firing), "label": label,
            "threshold_status": PROVISIONAL_NOTE}


def collect(db: Session, now: Callable = _now) -> dict:
    """Health per scope. Each scope: metrics, thresholds used and the alerts firing."""
    from app.modules.tax import monitoring

    current = now()
    mon = monitoring.collect(db, now=now)
    window = int(mon["quotes_window_minutes"])
    since = current - timedelta(minutes=window)
    webhooks, unmatched, einv = _webhooks(db, current), _unmatched(db, current), _einvoice(db, current)
    fx, missing = _fx(db, current.date()), _missing_rules(db, since)

    scopes: dict = {}

    def scope(code):
        return scopes.setdefault(code, {"scope": code, "metrics": {}})

    # platform-wide
    allm = scope("ALL")["metrics"]
    allm["webhooks"] = webhooks
    allm["unmatched_items"] = unmatched
    allm["outbox"] = mon["outbox"]
    allm["reconciliation_heartbeat"] = mon["reconciliation"]
    allm["open_circuits"] = mon["open_circuits"]
    allm["not_recorded"] = dict(NOT_RECORDED)

    # per market
    codes = set(mon["by_market"]) | set(fx) | set(missing)
    codes.update(c for c in ("IN",) if einv["pending"] or einv["rejected"] or einv["review_required"])
    for code in sorted(codes):
        m = scope(code)["metrics"]
        q = mon["by_market"].get(code, {"quotes": 0, "provider_unavailable": 0, "not_determined": 0,
                                        "provider_unavailable_rate": 0.0, "not_determined_rate": 0.0})
        m["quotes"] = {**q, "window_minutes": window,
                       "error_rate": round((q["provider_unavailable"] + q["not_determined"]) / q["quotes"], 4)
                       if q["quotes"] else 0.0}
        m["missing_effective_rule_quotes"] = int(missing.get(code, 0))
        m["fx"] = fx.get(code, {"policies": 0, "stale": 0})
        if code == "IN":                                  # IRP is India only
            m["irp"] = einv

    for code, s in scopes.items():
        t = thresholds_for(code)
        s["thresholds"] = t
        alerts = []
        mm = s["metrics"]
        if code == "ALL":
            alerts.append(_flag("webhook_backlog", mm["webhooks"]["backlog"], t["webhook_backlog"],
                                "Webhook inbox backlog"))
            age = mm["webhooks"]["oldest_age_seconds"]
            alerts.append(_flag("webhook_oldest_age_minutes", None if age is None else age // 60,
                                t["webhook_oldest_age_minutes"], "Oldest open webhook"))
            alerts.append(_flag("unmatched_items", mm["unmatched_items"]["open"], t["unmatched_items"],
                                "Unresolved reconciliation items"))
            ua = mm["unmatched_items"]["oldest_age_seconds"]
            alerts.append(_flag("unmatched_oldest_age_hours", None if ua is None else ua // 3600,
                                t["unmatched_oldest_age_hours"], "Oldest unresolved item"))
        else:
            n = mm["quotes"]
            enough = n["quotes"] >= mon["thresholds"]["rate_min_quotes"]
            alerts.append(_flag("quote_error_rate", n["error_rate"] if enough else None, t["quote_error_rate"],
                                "Quote error rate"))
            alerts.append(_flag("missing_rule_quotes", mm["missing_effective_rule_quotes"],
                                t["missing_rule_quotes"], "Quotes with no effective rule"))
            alerts.append(_flag("fx_stale_policies", mm["fx"]["stale"], t["fx_stale_policies"], "FX policies stale"))
            if "irp" in mm:
                age = mm["irp"]["pending_oldest_age_seconds"]
                alerts.append(_flag("irp_pending_age_minutes", None if age is None else age // 60,
                                    t["irp_pending_age_minutes"], "Oldest IRP pending"))
                alerts.append(_flag("irp_rejected_count", mm["irp"]["rejected"], t["irp_rejected_count"],
                                    "IRP rejected"))
        s["alerts"] = alerts
        s["firing"] = [a["metric"] for a in alerts if a["firing"]]

    return {"generated_at": current.isoformat(), "threshold_status": PROVISIONAL_NOTE,
            "scopes": [scopes[k] for k in sorted(scopes, key=lambda c: (c != "ALL", c))]}
