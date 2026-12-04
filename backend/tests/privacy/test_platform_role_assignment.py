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


def test_platform_administrator_assigns_every_role_with_a_description_target(db_session, client_for, people):
    c = client_for(people["admin"])
    for role in PlatformRole:
        if role == PlatformRole.PLATFORM_ADMINISTRATOR:
            continue
        r = put(c, people["target"].id, role.value)
        assert r.status_code == 200, (role, r.text)
        db_session.refresh(people["target"])
        assert people["target"].platform_role == role
    assert put(c, people["target"].id, "nonsense").status_code == 400


# ── self-assignment ─────────────────────────────────────────────────────

@pytest.mark.parametrize("role", ["tenant_tax_approver", "tax_publisher", "release_signatory"])
def test_self_assignment_of_tax_roles_is_refused(db_session, client_for, people, role):
    r = put(client_for(people["admin"]), people["admin"].id, role)
    assert r.status_code == 403 and "yourself" in r.text
    db_session.refresh(people["admin"])
    assert people["admin"].platform_role == PlatformRole.PLATFORM_ADMINISTRATOR
    assert put(client_for(people["admin"]), people["admin2"].id, role).status_code == 200  # another admin may


def test_self_change_of_other_roles_is_unchanged(db_session, client_for, people):
    assert put(client_for(people["admin"]), people["admin"].id, "support_operator").status_code == 200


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
    assert put(c, t.id, "release_signatory", {"gates": ["G2", "g5"]}).status_code == 200
    assert c.get(URL.format(t.id)).json()["gates"] == ["G2", "G5"]
    assert put(c, t.id, "release_signatory", {"gates": ["G9"]}).status_code == 400
    assert put(c, t.id, "auditor", {"gates": ["G1"]}).status_code == 400          # gates only for signatories
    assert put(c, t.id, "auditor").status_code == 200
    assert db_session.query(TaxReleaseSignatoryGate).filter_by(user_id=t.id).count() == 0


# ── audit ───────────────────────────────────────────────────────────────

def test_full_audit_entry_actor_target_old_new_role_and_gates(db_session, client_for, people):
    t = people["target"]
    put(client_for(people["admin"]), t.id, "release_signatory", {"gates": ["G1", "G8"], "reason": "go-live"})
    put(client_for(people["admin"]), t.id, "auditor")
    rows = [r for r in audit(db_session) if (r.new_values or {}).get("platform_role") in ("release_signatory", "auditor")
            and r.entity_id == t.id]
    grant, removal = rows[0], rows[1]
    assert grant.actor_id == people["admin"].id and grant.entity_id == t.id
    assert grant.old_values == {"platform_role": "support_operator", "gates": []}
    assert grant.new_values == {"platform_role": "release_signatory", "gates": ["G1", "G8"]}
    assert grant.action == PlatformAuditAction.UPDATE
    assert removal.old_values == {"platform_role": "release_signatory", "gates": ["G1", "G8"]}
    assert removal.new_values == {"platform_role": "auditor", "gates": []}


def test_a_refused_change_writes_no_audit_row(db_session, client_for, people):
    before = len(audit(db_session))
    put(client_for(people["admin"]), people["admin"].id, "tax_publisher")
    assert len(audit(db_session)) == before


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
