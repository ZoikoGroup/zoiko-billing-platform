"""Part 1 (18 Dec): per-rule comments and fixture signatures on a draft rule pack, inside the app.

Roles: tax_reviewer / tax_publisher comment; only tax_publisher signs or rejects, with MFA step-up, never the pack's
drafter. A decision is gate-04 evidence in the platform audit log. It never publishes or activates a pack. No new table."""
from datetime import date

import pytest

from app.core.capabilities import require_capability
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import registry_router as rr
from app.modules.tax import rule_pack_review as rpr
from app.modules.tax.enums import PlatformVersionStatus
from app.modules.tax.policy_models import TaxRulePackVersion
from app.modules.tax.policy_service import RulePackService
from app.modules.tax.registry_schemas import StepUpRequest
from tests.test_tax_phase1_registry import _publish, people, registry  # noqa: F401

PACK = "GB-VAT-DOMESTIC-SERVICES"


@pytest.fixture()
def pack(db_session, registry, people):  # noqa: F811
    _publish(registry, people, rate="20", valid_from=date(2011, 1, 4))
    row = RulePackService(db_session).register(actor_id=people["maker"].id, code=PACK)
    db_session.commit()
    return row


def _no_mfa(monkeypatch):
    monkeypatch.setattr("app.modules.auth.mfa_service.verify_step_up", lambda *a, **k: None)
    monkeypatch.setattr("app.modules.auth.mfa_service.refuse_new_factor_for_tax", lambda *a, **k: None)


def _comment(db, who, pack, rule="UK-R01", text="Please confirm the source.", parent=None):
    out = rr.add_rule_pack_comment(pack.id, rr._CommentRequest(rule_id=rule, text=text, parent_id=parent), db=db,
                                   current_user=who)
    return out


def _decide(db, who, pack, decision="sign", fixture="DRAFT-UK-001", reason=None, code="123456"):
    return rr.decide_rule_pack_fixture(
        pack.id, fixture, rr._FixtureDecisionRequest(decision=decision, reason=reason, code=code), db=db,
        current_user=who)


# ── roles ──────────────────────────────────────────────────────────────
def test_both_tax_roles_can_comment_but_only_the_publisher_can_decide_fixtures(db_session, people):  # noqa: F811
    read = require_capability("tax_registry.read")
    approve = require_capability("tax_registry.approve")
    for who in (people["maker"], people["checker"]):
        assert read(request=None, db=db_session, current_user=who) is who
    assert approve(request=None, db=db_session, current_user=people["checker"]) is people["checker"]
    with pytest.raises(ForbiddenException):
        approve(request=None, db=db_session, current_user=people["maker"])


def test_a_tenant_user_cannot_reach_the_review_routes(db_session, people):  # noqa: F811
    tenant = User(email="t@tenant.example", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=None,
                  first_name="T", last_name="T", is_active=True, is_verified=True)
    db_session.add(tenant)
    db_session.flush()
    for cap in ("tax_registry.read", "tax_registry.approve"):
        with pytest.raises(ForbiddenException):
            require_capability(cap)(request=None, db=db_session, current_user=tenant)


# ── comments ───────────────────────────────────────────────────────────
def test_comment_is_stored_in_the_audit_log_with_actor_role_and_reply_thread(db_session, pack, people):  # noqa: F811
    first = _comment(db_session, people["maker"], pack)
    reply = _comment(db_session, people["checker"], pack, text="Confirmed.", parent=first["id"])
    assert first["actor_role"] == "tax_reviewer" and reply["actor_role"] == "tax_publisher"
    assert reply["parent_id"] == first["id"] and first["actor_id"] == people["maker"].id
    listed = rr.list_rule_pack_comments(pack.id, rule_id="UK-R01", db=db_session, current_user=people["maker"])["items"]
    assert [c["text"] for c in listed] == ["Please confirm the source.", "Confirmed."]
    assert rr.list_rule_pack_comments(pack.id, rule_id="UK-R02", db=db_session, current_user=people["maker"])["items"] == []
    row = db_session.query(PlatformAuditLog).filter_by(id=first["id"]).one()
    assert row.row_hash and row.organization_id is None           # hash-chained, platform plane only


def test_comment_refused_for_unknown_rule_empty_text_wrong_parent_and_decided_pack(db_session, pack, people):  # noqa: F811
    with pytest.raises(BadRequestException):
        _comment(db_session, people["maker"], pack, rule="AU-R01")          # AU rule on a GB pack
    with pytest.raises(BadRequestException):
        _comment(db_session, people["maker"], pack, text="   ")
    first = _comment(db_session, people["maker"], pack, rule="UK-R01")
    with pytest.raises(BadRequestException):
        _comment(db_session, people["maker"], pack, rule="UK-R02", parent=first["id"])
    pack.status = PlatformVersionStatus.ACTIVE
    db_session.commit()
    with pytest.raises(ConflictException):
        _comment(db_session, people["maker"], pack)


# ── fixtures: MFA, maker-checker, evidence, no publish ─────────────────
def test_signing_needs_mfa_and_records_nothing_without_it(db_session, pack, people):  # noqa: F811
    with pytest.raises(BadRequestException, match="step-up is required"):
        rr.decide_rule_pack_fixture(pack.id, "DRAFT-UK-001", rr._FixtureDecisionRequest(decision="sign"),
                                    db=db_session, current_user=people["checker"])
    assert rpr.list_decisions(db_session, version_id=pack.id) == []


def test_signature_records_the_gate_04_evidence_and_never_publishes(db_session, pack, people, monkeypatch):  # noqa: F811
    _no_mfa(monkeypatch)
    before = (pack.status, pack.published_at, pack.approved_at, pack.checker_user_id, pack.publisher_user_id)
    out = _decide(db_session, people["checker"], pack)
    assert out["gate"] == "gate-04" and out["decision"] == "signed" and out["matches"] is True
    assert out["actor_id"] == people["checker"].id and out["actor_role"] == "tax_publisher" and out["signed_at"]
    assert out["fixture_id"] == "DRAFT-UK-001" and out["fixture_version"] == "uk_au_draft_v1"
    assert out["expected"]["tax"] == "20.00" and out["actual"]["tax"] == "20.00"
    assert out["pack_version"] == pack.version and out["pack_version_id"] == pack.id and out["code_hash"] == pack.code_hash
    db_session.refresh(pack)
    assert (pack.status, pack.published_at, pack.approved_at, pack.checker_user_id, pack.publisher_user_id) == before
    assert pack.status == PlatformVersionStatus.PENDING_REVIEW
    listed = rr.list_rule_pack_fixtures(pack.id, db=db_session, current_user=people["maker"])
    assert "DRAFT-UK-001" in [f["fixture_id"] for f in listed["fixtures"]] and len(listed["decisions"]) == 1


def test_the_pack_drafter_cannot_sign_or_reject_their_own_pack(db_session, registry, people, monkeypatch):  # noqa: F811
    _no_mfa(monkeypatch)
    _publish(registry, people, rate="20", valid_from=date(2011, 1, 4))
    own = RulePackService(db_session).register(actor_id=people["checker"].id, code=PACK)   # publisher drafted it
    db_session.commit()
    with pytest.raises(ForbiddenException):
        _decide(db_session, people["checker"], own)
    with pytest.raises(ForbiddenException):
        _decide(db_session, people["checker"], own, decision="reject", reason="no")
    assert rpr.list_decisions(db_session, version_id=own.id) == []


def test_a_mismatch_cannot_be_signed_but_can_be_rejected_with_a_reason(db_session, registry, people, monkeypatch):  # noqa: F811
    _no_mfa(monkeypatch)
    _publish(registry, people, rate="19", valid_from=date(2011, 1, 4))          # registry differs from expected 20
    row = RulePackService(db_session).register(actor_id=people["maker"].id, code=PACK)
    db_session.commit()
    with pytest.raises(ConflictException):
        _decide(db_session, people["checker"], row)
    with pytest.raises(BadRequestException):
        _decide(db_session, people["checker"], row, decision="reject")             # reason missing
    out = _decide(db_session, people["checker"], row, decision="reject", reason="Registry rate differs from source.")
    assert out["decision"] == "rejected" and out["matches"] is False and out["actual"]["tax"] != out["expected"]["tax"]
    entry = db_session.query(PlatformAuditLog).filter_by(id=out["id"]).one()
    assert entry.reason == "Registry rate differs from source."


def test_only_signable_fixtures_of_this_pack_are_accepted(db_session, pack, people, monkeypatch):  # noqa: F811
    _no_mfa(monkeypatch)
    for bad in ("DRAFT-UK-004",        # blocked: EMPTY source value
                "DRAFT-AU-001",        # other pack
                "DRAFT-UK-002",        # e2e kind
                "NOPE-1"):
        with pytest.raises(BadRequestException):
            _decide(db_session, people["checker"], pack, fixture=bad)


def test_no_new_table_and_no_workflow_call():
    import inspect
    src = inspect.getsource(rpr)
    for forbidden in ("RulePackService", ".publish(", ".approve(", ".submit(", "Base.metadata", "Column("):
        assert forbidden not in src, forbidden


def test_fixture_list_shows_expected_and_actual_side_by_side(db_session, pack, people):  # noqa: F811
    listed = rr.list_rule_pack_fixtures(pack.id, db=db_session, current_user=people["maker"])["fixtures"]
    one = next(f for f in listed if f["fixture_id"] == "DRAFT-UK-001")
    assert one["expected"]["tax"] == "20.00" and one["actual"]["tax"] == "20.00" and one["matches"] is True


def test_comment_list_carries_the_rules_and_whether_commenting_is_open(db_session, pack, people):  # noqa: F811
    out = rr.list_rule_pack_comments(pack.id, db=db_session, current_user=people["maker"])
    assert out["commentable"] is True and {"UK-R01", "UK-R02"} <= {r["id"] for r in out["rules"]}
    assert all(r["market"] == "GB" for r in out["rules"])
    pack.status = PlatformVersionStatus.ACTIVE
    db_session.commit()
    assert rr.list_rule_pack_comments(pack.id, db=db_session, current_user=people["maker"])["commentable"] is False
