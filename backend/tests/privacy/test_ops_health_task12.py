"""Task 12: per-scope operational health, provisional thresholds, exception ownership, kill-switch recovery."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.modules.auth.models import PlatformRole
from app.modules.billing.models import StripeEvent
from app.modules.tax import ops_health
from app.modules.tax import exception_service as xs
from tests.privacy.conftest import make_super_admin  # noqa: F401
from tests.privacy.conftest import client_for  # noqa: F401

URL = "/api/v1/super-admin/ops-health"


def _seed_webhook(db, status, age_minutes, eid):
    db.add(StripeEvent(event_id=eid, event_type="x", status=status, provider="stripe",
                       received_at=datetime.now(timezone.utc) - timedelta(minutes=age_minutes)))
    db.commit()


def test_webhook_backlog_and_age_appear_in_the_platform_scope_and_fire_past_threshold(db_session):
    _seed_webhook(db_session, "failed", 90, "evt_a")
    _seed_webhook(db_session, "dead_letter", 5, "evt_b")
    _seed_webhook(db_session, "processed", 500, "evt_c")            # processed events are not backlog
    data = ops_health.collect(db_session)
    allscope = data["scopes"][0]
    assert allscope["scope"] == "ALL"
    wh = allscope["metrics"]["webhooks"]
    assert wh["backlog"] == 2 and wh["counts"]["failed"] == 1 and wh["oldest_age_seconds"] >= 89 * 60
    assert "webhook_oldest_age_minutes" in allscope["firing"]
    assert "webhook_backlog" not in allscope["firing"]              # 2 < provisional 25


def test_thresholds_are_provisional_and_overridable_per_scope(db_session, monkeypatch):
    assert "provisional" in ops_health.PROVISIONAL_NOTE and "baseline" in ops_health.PROVISIONAL_NOTE
    data = ops_health.collect(db_session)
    assert data["threshold_status"] == ops_health.PROVISIONAL_NOTE
    assert all(a["threshold_status"] == ops_health.PROVISIONAL_NOTE for s in data["scopes"] for a in s["alerts"])
    from app.config import settings
    monkeypatch.setattr(settings, "TAX_OPS_THRESHOLD_OVERRIDES",
                        json.dumps({"IN": {"irp_pending_age_minutes": 5}, "ALL": {"webhook_backlog": 1}, "IN2": "bad"}),
                        raising=False)
    assert ops_health.thresholds_for("IN")["irp_pending_age_minutes"] == 5
    assert ops_health.thresholds_for("IN")["webhook_backlog"] == 1          # platform-wide override reaches the scope
    assert ops_health.thresholds_for("GB")["irp_pending_age_minutes"] == ops_health.DEFAULT_THRESHOLDS["irp_pending_age_minutes"]
    monkeypatch.setattr(settings, "TAX_OPS_THRESHOLD_OVERRIDES", "not json", raising=False)
    assert ops_health.thresholds_for("IN") == ops_health.DEFAULT_THRESHOLDS     # bad config falls back, never crashes


def test_unmeasurable_metrics_are_declared_not_silently_green(db_session):
    allm = ops_health.collect(db_session)["scopes"][0]["metrics"]
    assert set(allm["not_recorded"]) == {"provider_latency", "verification_outage"}


def test_unresolved_reconciliation_items_count_and_age(db_session):
    from app.modules.super_admin.models import (ReconciliationException, ReconciliationRun,
                                                ReconciliationRunState)
    run = ReconciliationRun(state=ReconciliationRunState.PARTIAL, started_at=datetime.utcnow() - timedelta(hours=30))
    db_session.add(run)
    db_session.flush()
    db_session.add(ReconciliationException(run_id=run.id, kind="invoice_balance", entity_type="invoice", entity_id=1))
    db_session.commit()
    allscope = ops_health.collect(db_session)["scopes"][0]
    assert allscope["metrics"]["unmatched_items"]["open"] == 1 and allscope["metrics"]["unmatched_items"]["without_owner"] == 1
    assert {"unmatched_items", "unmatched_oldest_age_hours"} <= set(allscope["firing"])


def test_no_identifier_leaks_into_the_payload(db_session):
    _seed_webhook(db_session, "failed", 1, "evt_secret_identifier")
    text = json.dumps(ops_health.collect(db_session), default=str)
    assert "evt_secret_identifier" not in text and "organization" not in text.lower()


@pytest.mark.parametrize("role,status", [(PlatformRole.RELIABILITY_OPERATOR, 200), (PlatformRole.AUDITOR, 200),
                                         (PlatformRole.TAX_REVIEWER, 403), (PlatformRole.SUPPORT_OPERATOR, 403)])
def test_endpoint_access_by_role(db_session, client_for, role, status):
    user = make_super_admin(db_session, f"{role.name}@ops.example", role)
    c = client_for(user)
    assert c.get(URL).status_code == status
    assert c.get(URL + "/alerts").status_code == status


def test_alerts_endpoint_lists_only_what_is_firing_and_is_read_only(db_session, client_for):
    _seed_webhook(db_session, "failed", 120, "evt_old")
    c = client_for(make_super_admin(db_session, "rel@ops.example", PlatformRole.RELIABILITY_OPERATOR))
    body = c.get(URL + "/alerts").json()
    assert body["count"] == len(body["firing"]) >= 1
    assert all(a["firing"] and a["scope"] for a in body["firing"])
    assert body["threshold_status"] == ops_health.PROVISIONAL_NOTE
    assert c.post(URL, json={}).status_code in (404, 405)
    assert c.delete(URL).status_code in (404, 405)


def test_every_exception_code_has_owner_severity_next_action_and_evidence():
    for code in list(xs.OWNERS) + ["SOMETHING_NEW"]:
        o = xs._owner(code)
        assert o["owner"] and o["next_action"] and o["evidence_code"] == code
        assert o["severity"] in ("HIGH", "MEDIUM")
    assert xs._owner("PROVIDER_REVIEW_REQUIRED")["severity"] == "HIGH"
    assert xs.HIGH_SEVERITY <= set(xs.OWNERS)               # no severity for a code that does not exist


# ── kill-switch recovery (D03-R02 / spec 05): suspend stops new documents; resuming does not duplicate fiscal records ──
from app.modules.billing.models import Invoice, InvoiceStatus  # noqa: E402
from app.modules.tax import certification_enforcement as cert  # noqa: E402
from app.modules.tax.certification_models import ScopeState  # noqa: E402
from tests.privacy.test_cert_flag_enforcement import (  # noqa: E402,F401
    _no_step_up, all_modes, consumer_invoice, make_live, w,
)
from tests.test_tax_phase3a_governed import finalize, quote  # noqa: E402


def test_suspend_then_resume_keeps_the_issued_document_and_never_reuses_its_number(w):
    db = w["db"]
    first = consumer_invoice(w, "K1")
    _, parts = cert.quote_flag_and_parts(db, quote(w, first))
    all_modes(db, "enforce")
    scope = make_live(db, parts[0], "TAX_NATIVE")
    assert quote(w, first).status.name == "QUOTED"
    issued = finalize(w, first)
    number, tax_total = issued.invoice_number, issued.tax_amount
    assert issued.status == InvoiceStatus.SENT

    scope.state = ScopeState.SUSPENDED
    scope.flag_tax_native = False
    db.commit()
    stopped = quote(w, consumer_invoice(w, "K2"))
    assert stopped.refusal_code == "CERT_HELD"                   # new work stops
    db.refresh(issued)
    assert (issued.invoice_number, issued.tax_amount, issued.status) == (number, tax_total, InvoiceStatus.SENT)

    scope.state = ScopeState.LIVE
    scope.flag_tax_native = True
    db.commit()
    later = consumer_invoice(w, "K3")
    assert quote(w, later).status.name == "QUOTED"
    second = finalize(w, later)
    assert second.invoice_number != number                        # recovery never reissues an old fiscal number
    numbers = [n for (n,) in db.query(Invoice.invoice_number).filter(Invoice.status == InvoiceStatus.SENT)]
    assert len(numbers) == len(set(numbers))
