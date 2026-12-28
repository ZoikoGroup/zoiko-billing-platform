"""Tax Control Center polish (items 16-23, seen in production on 24 Dec 2026 after publishing the UK 20% rate).
Runs on PostgreSQL when BILLING_DATABASE_URL points at one.

16. A published proposal's comparison names the version it became, when, and who published it ("Name (email)").
19. The approvals inbox has a decided history: outcome, who decided, when, the reason and the value ("20%").
20. Readiness says when the staff MFA switch is off; the go-live check (`ready`) itself is unchanged.
23. Rule-pack rows say which coded pack/version they run, and newer coded versions not registered yet. Read-only.
"""
import pytest

from app.config import settings
from app.modules.tax.policy_models import TaxRulePackVersion
from tests.privacy.test_tax_decision_reasons_and_rates import WHY, _in_approval, db_session  # noqa: F401 (fixture)
from tests.test_tax_phase1_registry import _publish, people, registry  # noqa: F401 (fixtures)

BASE = "/api/v1/super-admin/tax-registry"
GB_PACK = "GB-VAT-DOMESTIC-SERVICES"


# ── 16 ───────────────────────────────────────────────────────────────────

def test_a_published_proposal_names_its_version_date_and_publisher(db_session, client_for, registry, people):  # noqa: F811
    version = _publish(registry, people)
    db_session.commit()
    from app.modules.tax.registry_models import TaxRateStaging

    row = db_session.query(TaxRateStaging).filter(TaxRateStaging.published_rate_version_id == version.id).one()
    body = client_for(people["maker"]).get(f"{BASE}/staged-rates/{row.id}/comparison").json()
    pv = body["published_version"]
    assert pv["id"] == version.id and pv["status"] == "ACTIVE" and pv["published_at"]
    assert pv["published_by_label"] == "Chen Checker (checker@tax.example)"


def test_an_unpublished_proposal_has_no_published_version(db_session, client_for, registry, people):  # noqa: F811
    row = _in_approval(registry, people)
    db_session.commit()
    body = client_for(people["maker"]).get(f"{BASE}/staged-rates/{row.id}/comparison").json()
    assert body["published_version"] is None


# ── 19 ───────────────────────────────────────────────────────────────────

def test_the_decided_history_lists_approve_and_publish_with_people_reasons_and_value(db_session, client_for, registry, people):  # noqa: F811
    p = registry["pipeline"]
    row = _in_approval(registry, people)
    p.approve(actor_id=people["checker"].id, staged_id=row.id, reason=WHY)
    p.publish(actor_id=people["checker"].id, staged_id=row.id, reason="Publishing the checked HMRC rate")
    db_session.commit()
    body = client_for(people["maker"]).get(f"{BASE}/approvals-history", params={"kind": "staged_rate"}).json()
    mine = [e for e in body["items"] if e["id"] == row.id]
    assert [e["outcome"] for e in mine] == ["PUBLISHED", "APPROVED"]          # newest first
    published, approved = mine
    assert approved["reason"] == WHY and published["reason"] == "Publishing the checked HMRC rate"
    for e in mine:
        assert e["value"] == "20%" and " 20% " in f" {e['title']} "
        assert e["decided_by_label"] == "Chen Checker (checker@tax.example)" and e["decided_at"]
        assert e["submitted_by_label"] == "Mara Maker (maker@tax.example)"


def test_a_rejection_shows_in_the_history_with_its_reason(db_session, client_for, registry, people):  # noqa: F811
    row = _in_approval(registry, people)
    registry["pipeline"].reject(actor_id=people["checker"].id, staged_id=row.id, reason="The source date does not match")
    db_session.commit()
    body = client_for(people["maker"]).get(f"{BASE}/approvals-history").json()
    entry = next(e for e in body["items"] if e["kind"] == "staged_rate" and e["id"] == row.id)
    assert entry["outcome"] == "REJECTED" and entry["reason"] == "The source date does not match"


def test_pending_changes_are_not_in_the_history(db_session, client_for, registry, people):  # noqa: F811
    row = _in_approval(registry, people)
    db_session.commit()
    body = client_for(people["maker"]).get(f"{BASE}/approvals-history").json()
    assert not any(e["kind"] == "staged_rate" and e["id"] == row.id for e in body["items"])


# The history is staff-only: it is in STAFF_ONLY in test_staff_names_and_rate_context.py.


# ── 20 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("switch_on", [False, True])
def test_readiness_reports_the_mfa_switch_and_keeps_the_go_live_check(db_session, client_for, people, monkeypatch, switch_on):  # noqa: F811
    monkeypatch.setattr(settings, "SUPER_ADMIN_MFA_REQUIRED", switch_on)
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)
    db_session.commit()
    body = client_for(people["maker"]).get(f"{BASE}/readiness").json()
    assert body["staff_mfa_switched_off"] is (not switch_on)
    # Nobody here has MFA enrolled, so the go-live check fails in both states: switching MFA off does not relax it.
    assert body["publishers_with_mfa"] == 0 and body["ready"] is False


# ── 23 ───────────────────────────────────────────────────────────────────

def _register_v1(db_session, people):  # noqa: F811
    from app.modules.tax.policy_service import RulePackService

    row = db_session.query(TaxRulePackVersion).filter_by(code=GB_PACK, version="1").first()
    if row is None:
        row = RulePackService(db_session).register(actor_id=people["maker"].id, code=GB_PACK, version="1")
    db_session.commit()
    return row


def test_a_registry_row_says_which_coded_pack_it_runs_and_flags_newer_code(db_session, client_for, people):  # noqa: F811
    row = _register_v1(db_session, people)
    registered = {v for (v,) in db_session.query(TaxRulePackVersion.version).filter_by(code=GB_PACK)}
    count = db_session.query(TaxRulePackVersion).count()
    body = client_for(people["maker"]).get(f"{BASE}/rule-packs", params={"limit": max(count, 1)}).json()
    item = next(i for i in body["items"] if i["id"] == row.id)
    assert item["runs"]["class_name"] == "UkVatDomesticServices" and item["runs"]["code_version"] == "1"
    assert item["runs"]["running_code_hash"] and len(item["runs"]["running_code_hash"]) == 64
    if registered == {"1"}:
        assert item["newer_code_versions"] == ["2", "3"]
    assert db_session.query(TaxRulePackVersion).count() == count             # nothing registered by reading


def test_the_catalogue_lists_every_coded_version_and_whether_it_is_registered(db_session, client_for, people):  # noqa: F811
    _register_v1(db_session, people)
    body = client_for(people["maker"]).get(f"{BASE}/rule-packs/catalogue").json()
    gb = next(i for i in body["items"] if i["code"] == GB_PACK)
    versions = {v["version"]: v for v in gb["versions"]}
    assert set(versions) >= {"1", "2", "3"}
    assert versions["1"]["catalogue_default"] is True and versions["1"]["registered"] is True
    assert versions["3"]["catalogue_default"] is False and versions["3"]["class_name"]
    assert all(len(v["code_hash"]) == 64 for v in versions.values())
