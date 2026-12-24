"""Tax Control Center fixes seen while publishing the UK 20% rate (24 Dec 2026). Runs on PostgreSQL when
BILLING_DATABASE_URL points at one.

13. Rates read as plain numbers everywhere the backend writes them: "20%", never "2E+1%" or "20.000000%".
14. Approve, reject and publish of a tax registry change need a reason (at least 10 characters): a clear 400 without
    one; the reason is kept on the approval record and in the audit log.
15. A published proposal is not compared with the version it became (no "duplicate" error), and the comparison says
    which version that is so the timeline lists it once.
"""
from decimal import Decimal

import pytest

from app.modules.super_admin.models import ApprovalRequest, PlatformAuditAction, PlatformAuditLog
from app.modules.tax.approvals_inbox import approvals_inbox
from app.modules.tax.rate_format import plain_rate, rate_text
from tests.test_tax_phase1_registry import _publish, _stage, people, registry  # noqa: F401 (fixtures)

BASE = "/api/v1/super-admin/tax-registry"
WHY = "Matches HMRC VAT notice 700, section 3"


@pytest.fixture()
def db_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.config import settings
    from app.database import Base

    url = settings.BILLING_DATABASE_URL or ""
    if url.startswith("postgresql"):
        engine = create_engine(url)
        conn = engine.connect()
        outer = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint", autoflush=False)
        try:
            yield session
        finally:
            session.close()
            outer.rollback()
            conn.close()
            engine.dispose()
    else:
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=engine)
        session = Session(bind=engine, autoflush=False)
        try:
            yield session
        finally:
            session.close()
            engine.dispose()


def _in_approval(reg, people):  # noqa: F811
    p = reg["pipeline"]
    row = _stage(reg, people["maker"])
    p.validate(actor_id=people["maker"].id, staged_id=row.id)
    p.submit(actor_id=people["maker"].id, staged_id=row.id, reason="New HMRC rate")
    return row


# ── 13: one plain formatter ──────────────────────────────────────────────

@pytest.mark.parametrize("value,text", [
    (Decimal("20"), "20%"), (Decimal("2E+1"), "20%"), (Decimal("20.000000"), "20%"), (Decimal("5.000000"), "5%"),
    (Decimal("17.500000"), "17.5%"), (Decimal("0.000000"), "0%"), ("12.50", "12.5%"), (None, "Not set"),
])
def test_rates_are_plain_numbers(value, text):
    assert rate_text(value) == text


def test_inbox_title_shows_twenty_percent_not_scientific(db_session, registry, people):  # noqa: F811
    row = _in_approval(registry, people)
    row.rate_percent = Decimal("2E+1")                       # what PostgreSQL's NUMERIC hands back after normalize()
    db_session.flush()
    items = [i for i in approvals_inbox(db_session, people["checker"], None) if i["kind"] == "staged_rate"]
    title = next(i["title"] for i in items if i["id"] == row.id)
    assert " 20% " in f" {title} " and "E+" not in title and "20.000000" not in title


def test_audit_values_carry_plain_rates(db_session, registry, people):  # noqa: F811
    row = _stage(registry, people["maker"], rate="17.5")
    db_session.flush()
    log = (db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "TaxRateStaging",
                                                     PlatformAuditLog.entity_id == row.id).order_by(PlatformAuditLog.id).first())
    assert log.new_values["rate_percent"] == "17.5"
    assert plain_rate(Decimal("2E+1")) == "20"


# ── 14: a reason for every decision ──────────────────────────────────────

@pytest.mark.parametrize("action,body", [("approve", {}), ("approve", {"reason": "ok"}), ("publish", {"reason": "   "}),
                                         ("reject", {"reason": "too short"})])
def test_staged_rate_decisions_without_a_reason_are_a_clear_400(db_session, client_for, registry, people, action, body):  # noqa: F811
    row = _in_approval(registry, people)
    db_session.commit()
    res = client_for(people["checker"]).post(f"{BASE}/staged-rates/{row.id}/{action}", json=body)
    assert res.status_code == 400, res.text
    assert res.json()["message"] == f"A reason of at least 10 characters is required to {action} this change."


@pytest.mark.parametrize("path", ["market-availability", "rule-packs", "tax-code-sets"])
@pytest.mark.parametrize("action", ["approve", "reject", "publish"])
def test_version_decisions_without_a_reason_are_a_clear_400(db_session, client_for, people, path, action):  # noqa: F811
    res = client_for(people["checker"]).post(f"{BASE}/{path}/999999/{action}", json={"reason": "short"})
    assert res.status_code == 400, res.text
    assert "at least 10 characters" in res.json()["message"]


def test_the_reason_is_kept_on_the_approval_record_and_in_the_audit_log(db_session, registry, people):  # noqa: F811
    p = registry["pipeline"]
    row = _in_approval(registry, people)
    p.approve(actor_id=people["checker"].id, staged_id=row.id, reason=WHY)
    version = p.publish(actor_id=people["checker"].id, staged_id=row.id, reason="Publishing the checked HMRC rate")
    db_session.flush()
    request = db_session.get(ApprovalRequest, row.change_approval.approval_request_id)
    decisions = request.evidence["decisions"]
    assert [d["action"] for d in decisions] == ["approve", "publish"]
    assert decisions[0]["reason"] == WHY and decisions[0]["by_user_id"] == people["checker"].id
    approved = (db_session.query(PlatformAuditLog)
                .filter(PlatformAuditLog.action == PlatformAuditAction.TAX_RATE_APPROVED, PlatformAuditLog.entity_id == row.id).one())
    assert approved.reason == WHY
    published = (db_session.query(PlatformAuditLog)
                 .filter(PlatformAuditLog.action == PlatformAuditAction.TAX_RATE_PUBLISHED, PlatformAuditLog.entity_id == version.id).one())
    assert published.reason == "Publishing the checked HMRC rate" and published.new_values["rate_percent"] == "20"


# ── 15: a published proposal is not its own duplicate ────────────────────

def test_a_published_proposal_is_not_compared_with_its_own_version(db_session, registry, people):  # noqa: F811
    version = _publish(registry, people)
    db_session.flush()
    from app.modules.tax.registry_models import TaxRateStaging

    row = db_session.query(TaxRateStaging).filter(TaxRateStaging.published_rate_version_id == version.id).one()
    cmp = registry["pipeline"].comparison(row)
    assert not any("duplicate" in e.lower() for e in cmp["errors"]), cmp["errors"]
    assert cmp["overlapping_active"] == []
    assert cmp["published_version_id"] == version.id
    assert [v["id"] for v in cmp["active_for_key"]] == [version.id]
