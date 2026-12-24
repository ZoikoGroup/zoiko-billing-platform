"""R2-1: assigning platform roles (tenant_tax_approver, tax_publisher,
release_signatory) is platform-administrator only, needs MFA step-up, cannot be
self-assigned, cannot remove the last tenant tax approver while proposals wait,
and writes a full audit entry."""
from datetime import date

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from app.modules.tax.certification_models import TaxReleaseSignatoryGate
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_tenant_tax_approver import _activation, _regime  # noqa: F401
from tests.test_tax_phase3a_governed import build_world

URL = "/api/super-admin/users/{}/platform-role"


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


@pytest.fixture()
def people(db_session):
    p = {"admin": make_super_admin(db_session, "adm@r21.example", PlatformRole.PLATFORM_ADMINISTRATOR),
         "admin2": make_super_admin(db_session, "adm2@r21.example", PlatformRole.PLATFORM_ADMINISTRATOR),
         "target": make_super_admin(db_session, "t@r21.example", PlatformRole.SUPPORT_OPERATOR)}
    for who in ("tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory", "auditor",
                "support_operator", "security_operator", "reliability_operator", "finance_readonly"):
        p[who] = make_super_admin(db_session, f"{who}@r21.example", PlatformRole(who))
    return p


def put(client, uid, role, body=None):
    return client.put(URL.format(uid), params={"platform_role": role}, json=body)


def audit(db):
    return db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "User").all()


# ── who may assign ──────────────────────────────────────────────────────

@pytest.mark.parametrize("who", ["tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory",
                                 "auditor", "support_operator", "security_operator", "reliability_operator",
                                 "finance_readonly"])
def test_only_platform_role_manage_can_assign(db_session, client_for, people, who):
    c = client_for(people[who])
    for role in ("tenant_tax_approver", "release_signatory", "support_operator"):
        assert put(c, people["target"].id, role).status_code == 403
    assert c.get(URL.format(people["target"].id)).status_code == 403
    db_session.refresh(people["target"])
    assert people["target"].platform_role == PlatformRole.SUPPORT_OPERATOR


def approve_held(client_for, approver, response):
    """24 Dec 2026: a grant of a sensitive role is held until a DIFFERENT Platform Administrator approves it."""
    held = response.json().get("pending")
    if held:
        r = client_for(approver).post(f"/api/super-admin/platform-role-changes/{held['id']}/approve")
        assert r.status_code == 200, r.text
    return held


def test_platform_administrator_assigns_every_role_with_a_description_target(db_session, client_for, people):
    for role in PlatformRole:
        if role == PlatformRole.PLATFORM_ADMINISTRATOR:
            continue
        r = put(client_for(people["admin"]), people["target"].id, role.value)
        assert r.status_code == 200, (role, r.text)
        held = approve_held(client_for, people["admin2"], r)
        assert bool(held) == (role.value in ("tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory",
                                             "security_operator")), role
        db_session.refresh(people["target"])
        assert people["target"].platform_role == role
    assert put(client_for(people["admin"]), people["target"].id, "nonsense").status_code == 400


# ── self-assignment ─────────────────────────────────────────────────────

@pytest.mark.parametrize("role", ["tenant_tax_approver", "tax_publisher", "release_signatory"])
def test_self_assignment_of_tax_roles_is_refused(db_session, client_for, people, role):
    r = put(client_for(people["admin"]), people["admin"].id, role)
    assert r.status_code == 403 and "yourself" in r.text
    db_session.refresh(people["admin"])
    assert people["admin"].platform_role == PlatformRole.PLATFORM_ADMINISTRATOR
    assert put(client_for(people["admin"]), people["admin2"].id, role).status_code == 200  # another admin may


def test_self_change_of_non_sensitive_roles_is_unchanged(db_session, client_for, people):
    # support_operator used to be pinned here as self-assignable. It is now a sensitive role (22 Dec 2026, product decision:
    # support staff see customer data), so the "unchanged" example is a role that is still not sensitive.
    assert put(client_for(people["admin"]), people["admin"].id, "auditor").status_code == 200


def test_support_operator_is_sensitive_for_self_assignment_but_not_for_others(db_session, client_for, people):
    r = put(client_for(people["admin"]), people["admin"].id, "support_operator")
    assert r.status_code == 403 and "yourself" in r.text
    assert put(client_for(people["admin"]), people["admin2"].id, "support_operator").status_code == 200   # another admin may


# ── last approver protection ────────────────────────────────────────────

@pytest.fixture()
def world(db_session, people):
    w = build_world(db_session, org_code="R21")
    w["tta"] = people["tenant_tax_approver"]
    return w


def test_last_approver_cannot_be_removed_while_proposals_wait(db_session, client_for, people, world):
    _activation(world)
    r = put(client_for(people["admin"]), people["tenant_tax_approver"].id, "auditor")
    assert r.status_code == 409 and "LAST_TENANT_TAX_APPROVER" in r.text and "last active tenant tax approver" in r.text
    db_session.refresh(people["tenant_tax_approver"])
    assert people["tenant_tax_approver"].platform_role == PlatformRole.TENANT_TAX_APPROVER


def test_a_pending_regime_change_also_blocks(db_session, client_for, people, world):
    _regime(world)
    assert put(client_for(people["admin"]), people["tenant_tax_approver"].id, "auditor").status_code == 409


def test_removal_allowed_when_no_pending_proposals(db_session, client_for, people, world):
    assert put(client_for(people["admin"]), people["tenant_tax_approver"].id, "auditor").status_code == 200


def test_removal_allowed_when_another_active_approver_exists(db_session, client_for, people, world):
    _activation(world)
    make_super_admin(db_session, "tta2@r21.example", PlatformRole.TENANT_TAX_APPROVER)
    assert put(client_for(people["admin"]), people["tenant_tax_approver"].id, "auditor").status_code == 200


def test_an_inactive_second_approver_does_not_count(db_session, client_for, people, world):
    _activation(world)
    other = make_super_admin(db_session, "tta3@r21.example", PlatformRole.TENANT_TAX_APPROVER)
    other.is_active = False
    db_session.commit()
    assert put(client_for(people["admin"]), people["tenant_tax_approver"].id, "auditor").status_code == 409


# ── gates ───────────────────────────────────────────────────────────────

def test_release_signatory_gates_are_set_and_cleared(db_session, client_for, people):
    c = client_for(people["admin"])
    t = people["target"]
    r = put(c, t.id, "release_signatory", {"gates": ["G2", "g5"]})
    assert r.status_code == 200 and r.json()["pending"]["gates"] == ["G2", "G5"]
    approve_held(client_for, people["admin2"], r)
    c = client_for(people["admin"])
    assert c.get(URL.format(t.id)).json()["gates"] == ["G2", "G5"]
    assert put(c, t.id, "release_signatory", {"gates": ["G9"]}).status_code == 400
    assert put(c, t.id, "auditor", {"gates": ["G1"]}).status_code == 400          # gates only for signatories
    assert put(c, t.id, "auditor").status_code == 200
    assert db_session.query(TaxReleaseSignatoryGate).filter_by(user_id=t.id).count() == 0


# ── audit ───────────────────────────────────────────────────────────────

def test_full_audit_entry_actor_target_old_new_role_and_gates(db_session, client_for, people):
    t = people["target"]
    approve_held(client_for, people["admin2"],
                 put(client_for(people["admin"]), t.id, "release_signatory", {"gates": ["G1", "G8"], "reason": "go-live"}))
    put(client_for(people["admin"]), t.id, "auditor")
    rows = [r for r in audit(db_session) if (r.new_values or {}).get("platform_role") in ("release_signatory", "auditor")
            and r.entity_id == t.id]
    grant, removal = rows[0], rows[1]
    assert grant.actor_id == people["admin2"].id and grant.entity_id == t.id     # applied by the approver (24 Dec 2026)
    assert grant.reason.startswith("Approved role change #") and grant.reason.endswith("go-live")
    assert grant.old_values == {"platform_role": "support_operator", "gates": []}
    assert grant.new_values == {"platform_role": "release_signatory", "gates": ["G1", "G8"]}
    assert grant.action == PlatformAuditAction.UPDATE
    assert removal.old_values == {"platform_role": "release_signatory", "gates": ["G1", "G8"]}
    assert removal.new_values == {"platform_role": "auditor", "gates": []}


def test_a_refused_change_writes_no_role_change_row_only_the_refusal(db_session, client_for, people):
    put(client_for(people["admin"]), people["admin"].id, "tax_publisher")
    kinds = [(a.metadata_ or {}).get("kind") for a in audit(db_session)]
    assert "platform_role_change" not in kinds                      # nothing was changed
    assert kinds.count("platform_role_self_assignment_refused") == 1  # the refusal itself is recorded (23 Dec 2026)


# ── MFA step-up ─────────────────────────────────────────────────────────

def test_step_up_is_required_for_the_sensitive_roles_not_for_others(db_session, client_for, people, monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)
    c = client_for(people["admin"])
    t = people["target"]
    for role in ("tenant_tax_approver", "tax_publisher", "release_signatory"):
        r = put(c, t.id, role)
        assert r.status_code == 400 and "TAX_REGISTRY_STEP_UP_REQUIRED" in r.text, (role, r.text)
        db_session.refresh(t)
        assert t.platform_role == PlatformRole.SUPPORT_OPERATOR
    assert put(c, t.id, "auditor").status_code == 200                    # other roles unchanged
    # removing a sensitive role needs it too
    s = people["tax_publisher"]
    r = put(c, s.id, "auditor")
    assert r.status_code == 400 and "TAX_REGISTRY_STEP_UP_REQUIRED" in r.text
    db_session.refresh(s)
    assert s.platform_role == PlatformRole.TAX_PUBLISHER


def test_a_valid_code_lets_the_change_through(db_session, client_for, people, monkeypatch):
    import app.modules.auth.mfa_service as mfa
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)
    monkeypatch.setattr(mfa, "verify_step_up", lambda *a, **k: None)
    monkeypatch.setattr(mfa, "refuse_new_factor_for_tax", lambda *a, **k: None)
    r = put(client_for(people["admin"]), people["target"].id, "tenant_tax_approver", {"code": "123456"})
    assert r.status_code == 200, r.text


# -- 23 Dec 2026: a Platform Administrator saved their OWN roles including Tax Reviewer on production -------------------
# Cause: the self-assignment guard only listed tenant_tax_approver, tax_publisher and release_signatory, so tax_reviewer (and
# platform_administrator, security_operator) passed. Both endpoints end in the same service call, so both are covered below.

URL_MANY = "/api/super-admin/users/{}/platform-roles"


def put_many(client, uid, roles, body=None):
    return client.put(URL_MANY.format(uid), json={"roles": roles, **(body or {})})


def refusals(db):
    return [a for a in audit(db) if (a.metadata_ or {}).get("kind") == "platform_role_self_assignment_refused"]


@pytest.mark.parametrize("role", ["tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory", "security_operator", "support_operator"])
def test_self_assignment_is_refused_on_the_single_role_endpoint(db_session, client_for, people, role):
    r = put(client_for(people["admin"]), people["admin"].id, role)
    assert r.status_code == 403 and f"cannot give yourself the {role} role" in r.text
    db_session.refresh(people["admin"])
    assert people["admin"].platform_role == PlatformRole.PLATFORM_ADMINISTRATOR


@pytest.mark.parametrize("role", ["tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory", "security_operator", "support_operator"])
def test_self_assignment_is_refused_on_the_roles_list_endpoint(db_session, client_for, people, role):
    # the exact production case: the person saves their FULL list, which now includes a new sensitive role
    r = put_many(client_for(people["admin"]), people["admin"].id, ["platform_administrator", role])
    assert r.status_code == 403 and f"cannot give yourself the {role} role" in r.text
    db_session.refresh(people["admin"])
    assert people["admin"].platform_roles == frozenset({PlatformRole.PLATFORM_ADMINISTRATOR})


def test_the_whole_list_is_refused_when_one_role_in_it_is_sensitive(db_session, client_for, people):
    r = put_many(client_for(people["admin"]), people["admin"].id, ["platform_administrator", "auditor", "tax_reviewer"])
    assert r.status_code == 403
    db_session.refresh(people["admin"])
    assert PlatformRole.AUDITOR not in people["admin"].platform_roles          # nothing partial was saved


def test_platform_administrator_cannot_be_self_granted(db_session, people):
    # service level: a lower role cannot reach the endpoint at all (platform_role.manage), but the rule must not depend on that
    from app.core.exceptions import ForbiddenException
    from app.modules.super_admin import platform_role_service as prs

    with pytest.raises(ForbiddenException, match="platform_administrator"):
        prs.assign_roles(db_session, people["auditor"], people["auditor"], [PlatformRole.AUDITOR, PlatformRole.PLATFORM_ADMINISTRATOR])


def test_keeping_a_role_you_already_hold_and_adding_a_plain_one_still_works(db_session, client_for, people):
    c = client_for(people["admin"])
    assert put_many(c, people["admin"].id, ["platform_administrator", "auditor"]).status_code == 200      # keeps admin, adds auditor
    assert put_many(c, people["admin"].id, ["platform_administrator"]).status_code == 200                 # removes auditor again


def test_an_account_with_no_platform_role_is_an_administrator_and_may_save_that_role(db_session):
    from app.modules.super_admin import platform_role_service as prs

    legacy = make_super_admin(db_session, "legacy@r21.example", None)
    prs.assign_roles(db_session, legacy, legacy, [PlatformRole.PLATFORM_ADMINISTRATOR, PlatformRole.AUDITOR])   # not "new" for it
    assert legacy.platform_roles == frozenset({PlatformRole.PLATFORM_ADMINISTRATOR, PlatformRole.AUDITOR})


@pytest.mark.parametrize("role", ["tax_reviewer", "security_operator"])
def test_assigning_the_same_roles_to_another_user_still_works(db_session, client_for, people, role):
    third = make_super_admin(db_session, "adm3@r21.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    r = put(client_for(people["admin"]), people["target"].id, role)
    assert r.status_code == 200
    approve_held(client_for, people["admin2"], r)
    r = put_many(client_for(people["admin"]), people["admin2"].id, ["platform_administrator", role])
    assert r.status_code == 200
    approve_held(client_for, third, r)                     # not the proposer, not admin2 who gets the role
    db_session.refresh(people["admin2"])
    assert PlatformRole(role) in people["admin2"].platform_roles


def test_a_refused_self_assignment_is_in_the_audit_log(db_session, client_for, people):
    assert refusals(db_session) == []
    put_many(client_for(people["admin"]), people["admin"].id, ["platform_administrator", "tax_reviewer"])
    put(client_for(people["admin"]), people["admin"].id, "tax_reviewer")
    rows = refusals(db_session)
    assert len(rows) == 2
    meta = rows[0].metadata_
    assert rows[0].action == PlatformAuditAction.REJECT and rows[0].actor_id == people["admin"].id
    assert meta["refused"] == ["tax_reviewer"] and meta["actor_user_id"] == meta["target_user_id"] == people["admin"].id
