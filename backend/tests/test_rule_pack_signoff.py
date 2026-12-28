"""Fixtures must be signed before Approve and Publish (item 36), people are named (item 35), and a published version is
read-only (item 45). 28 Dec 2026."""
import json

import pytest

from app.core.exceptions import ConflictException
from app.modules.auth.models import PlatformRole
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import registry_router as rr
from app.modules.tax import rule_pack_review as rpr
from app.modules.tax.enums import PlatformVersionStatus
from app.modules.tax.policy_models import TaxRulePackVersion
from app.modules.tax.policy_service import RulePackService
from app.modules.tax.registry_service import RegistryStateError
from app.modules.tax.rule_pack_integrity import compute_hash
from app.modules.tax.rule_packs import UkVatDomesticServicesV3
from app.modules.tax.rule_pack_signoff import fixture_counts, signoff_problem
from tests.pack_signatures import sign_all_fixtures
from tests.test_rule_pack_panel import _page
from tests.test_rule_pack_review import _comment, _decide, _no_mfa
from tests.test_tax_phase3b_packs import GOLDEN, w  # noqa: F401

CODE = UkVatDomesticServicesV3.code
WHY = "Checked against HMRC notices"


@pytest.fixture()
def submitted(w, monkeypatch):  # noqa: F811
    """UK v3 as it was on 28 Dec 2026 before signing: submitted, regression current, 11 fixtures pending."""
    _no_mfa(monkeypatch)
    for ref in ("UK-04", "UK-06"):
        from app.modules.tax.registry_models import TaxAuthority
        from tests.test_tax_phase3b_packs import _source

        _source(w, w["db"].query(TaxAuthority).filter(TaxAuthority.code == "GB-HMRC").one(), ref)
    svc = RulePackService(w["db"])
    row = svc.register(actor_id=w["reviewer"].id, code=CODE, version="3")
    svc.amend(actor_id=w["reviewer"].id, version_id=row.id, changes={"golden_test_report": GOLDEN})
    svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
    assert row.validation_errors is None, row.validation_errors
    rr.run_regression("rule_pack", row.id, db=w["db"], current_user=w["reviewer"])
    svc.submit(actor_id=w["reviewer"].id, version_id=row.id, reason="pilot")
    w["db"].commit()
    return row


def _act(w, action, row, who="publisher"):  # noqa: F811
    cap = "tax_registry.approve" if action in ("approve", "reject", "publish") else "tax_registry.write"
    return rr._rule_pack_action(action, cap, action in ("approve", "publish"))(
        row.id, db=w["db"], current_user=w[who], data=rr.PolicyActionRequest(reason=WHY, code="123456"))


def _sign(w, row, ids, decision="sign"):  # noqa: F811
    for fid in ids:
        _decide(w["db"], w["publisher"], row, decision=decision, fixture=fid, reason=WHY)


def _inbox(w, row):  # noqa: F811
    items = rr.approvals_inbox(kind="rule_pack", page=_page(), db=w["db"], current_user=w["publisher"])["items"]
    return next(i for i in items if i["id"] == row.id)


# ── 36: approve ────────────────────────────────────────────────────────
def test_approve_is_409_while_a_fixture_is_pending_and_the_reason_counts_them(w, submitted):  # noqa: F811
    ids = [f["fixture_id"] for f in rpr.signable_fixtures(submitted)]
    assert len(ids) == 11
    _sign(w, submitted, ids[:9])
    with pytest.raises(RegistryStateError) as exc:
        _act(w, "approve", submitted)
    assert exc.value.status_code == 409 and exc.value.message == "Approve needs all fixtures signed · 9 signed · 2 pending"
    assert submitted.status == PlatformVersionStatus.IN_APPROVAL and submitted.checker_user_id is None
    item = _inbox(w, submitted)                                # the approvals inbox gives the same answer
    assert (item["can_approve"], item["reason_if_not"]) == (False, exc.value.message)


def test_approve_is_409_while_a_fixture_is_rejected_and_works_once_all_are_signed(w, submitted):  # noqa: F811
    ids = [f["fixture_id"] for f in rpr.signable_fixtures(submitted)]
    _sign(w, submitted, ids[:10])
    _sign(w, submitted, ids[10:], decision="reject")
    with pytest.raises(RegistryStateError, match="10 signed · 1 rejected · 0 pending"):
        _act(w, "approve", submitted)
    _sign(w, submitted, ids[10:])                             # looked at again, now signed: the latest decision counts
    assert _inbox(w, submitted)["can_approve"] is True
    assert _act(w, "approve", submitted)["status"] == "APPROVED"
    assert _act(w, "publish", submitted)["status"] == "ACTIVE"


# ── 36: publish ────────────────────────────────────────────────────────
@pytest.mark.parametrize("when", [{}, {"activate_at_local": "2030-06-01T09:00"}])
def test_publish_now_or_scheduled_is_409_for_a_version_approved_without_signatures(w, submitted, when):  # noqa: F811
    submitted.status, submitted.checker_user_id = PlatformVersionStatus.APPROVED, w["publisher"].id     # as before this rule
    w["db"].flush()
    with pytest.raises(RegistryStateError) as exc:
        RulePackService(w["db"]).publish(actor_id=w["publisher"].id, version_id=submitted.id, **when)
    assert exc.value.status_code == 409 and exc.value.message == "Publish needs all fixtures signed · 0 signed · 11 pending"
    assert submitted.status == PlatformVersionStatus.APPROVED and submitted.published_at is None


def test_a_pack_without_fixtures_has_nothing_to_sign(w):  # noqa: F811
    row = RulePackService(w["db"]).register(actor_id=w["reviewer"].id, code="IN-GST-DOMESTIC-SERVICES")
    assert fixture_counts(w["db"], row)["total"] == 0 and signoff_problem(w["db"], row, "Approve") is None


def _published(w, row):  # noqa: F811
    sign_all_fixtures(w["db"], row, w["publisher"])
    _act(w, "approve", row)
    _act(w, "publish", row)
    return row


def test_v3_already_active_with_11_signatures_is_not_affected(w, submitted):  # noqa: F811
    row = _published(w, submitted)
    before = {c.name: getattr(row, c.name) for c in TaxRulePackVersion.__table__.columns}
    assert row.status == PlatformVersionStatus.ACTIVE and row.code_hash == compute_hash(UkVatDomesticServicesV3)
    assert fixture_counts(w["db"], row) == {"total": 11, "signed": 11, "rejected": 0, "pending": 0}
    assert signoff_problem(w["db"], row, "Approve") is None
    listed = next(i for i in rr.list_rule_packs(page=_page(), db=w["db"], _user=w["publisher"])["items"] if i["id"] == row.id)
    assert listed["status"] == "ACTIVE" and listed["integrity"] == "MATCH"
    w["db"].refresh(row)
    assert {c.name: getattr(row, c.name) for c in TaxRulePackVersion.__table__.columns} == before


# ── 35: names, never ids ───────────────────────────────────────────────
def test_the_panel_names_everyone_even_someone_who_left_the_tax_team(w, submitted):  # noqa: F811
    from app.core.people import person_label

    row, pub, rev = _published(w, submitted), w["publisher"], w["reviewer"]
    pub.platform_role = PlatformRole.AUDITOR                # no longer tax staff: not in the /people list
    w["db"].flush()
    decided = rr.list_rule_pack_fixtures(row.id, db=w["db"], current_user=rev)["decisions"]
    assert len(decided) == 11 and {d["actor_label"] for d in decided} == {person_label(pub)} and pub.email in person_label(pub)
    listed = next(i for i in rr.list_rule_packs(page=_page(), db=w["db"], _user=rev)["items"] if i["id"] == row.id)
    assert listed["people"] == {rev.id: person_label(rev), pub.id: person_label(pub)}
    assert listed["publisher_user_id"] == pub.id


def test_a_draft_beside_an_active_version_says_which_one_is_in_use(w, submitted):  # noqa: F811
    v1 = RulePackService(w["db"]).register(actor_id=w["reviewer"].id, code=CODE, version="1")
    _published(w, submitted)
    items = {i["version"]: i for i in rr.list_rule_packs(page=_page(), db=w["db"], _user=w["reviewer"])["items"]}
    assert (items["1"]["status"], items["1"]["versions_in_use"], items["3"]["versions_in_use"]) == ("PENDING_REVIEW", ["3"], [])
    assert v1.status == PlatformVersionStatus.PENDING_REVIEW


# ── 45: a published version is read-only ───────────────────────────────
def test_an_active_version_accepts_no_workflow_action(w, submitted):  # noqa: F811
    row, db = _published(w, submitted), w["db"]
    db.commit()
    entries = db.query(PlatformAuditLog).count()
    for action, who in (("validate", "reviewer"), ("submit", "reviewer"), ("approve", "publisher"), ("reject", "publisher"),
                        ("publish", "publisher")):
        with pytest.raises(RegistryStateError) as exc:
            _act(w, action, row, who)
        assert exc.value.status_code == 409, action
    with pytest.raises(RegistryStateError):
        rr.amend_rule_pack(row.id, rr.RulePackAmendRequest(notes="x"), db=db, current_user=w["reviewer"])
    calls = (lambda: rr.run_regression("rule_pack", row.id, db=db, current_user=w["reviewer"]),
             lambda: _comment(db, w["reviewer"], row),
             lambda: _sign(w, row, ["DRAFT-UK-001"]),
             lambda: _sign(w, row, ["DRAFT-UK-001"], decision="reject"),
             lambda: rr.sign_all_rule_pack_fixtures(row.id, rr._SignAllRequest(fixture_ids=["DRAFT-UK-001"], reason=WHY, code="123456"),
                                                    db=db, current_user=w["publisher"]))
    for call in calls:
        with pytest.raises(ConflictException) as exc:
            call()
        assert exc.value.status_code == 409
    assert db.query(PlatformAuditLog).count() == entries and row.status == PlatformVersionStatus.ACTIVE


def test_the_catalogue_lists_the_sources_of_each_version(w):  # noqa: F811
    items = {i["code"]: i for i in rr.rule_pack_catalogue(db=w["db"], _user=w["reviewer"])["items"]}
    refs = {v["version"]: v["source_refs"] for v in items[CODE]["versions"]}
    assert refs["1"] == ["S11"] and refs["3"] == ["S11", "UK-04", "UK-06"]
    assert "S11" not in json.dumps(items["IN-GST-DOMESTIC-SERVICES"])
