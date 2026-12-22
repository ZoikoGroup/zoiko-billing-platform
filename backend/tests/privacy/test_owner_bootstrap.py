"""Owner bootstrap for Zoiko staff approvals (22 Dec 2026): the owner (PLATFORM_OWNER_EMAIL), while the ONLY active Platform
Administrator, may approve their own staff invite and their own non-tax platform-role change after a confirmation, a reason and MFA.
Audited as OWNER_BOOTSTRAP_SELF_APPROVED. Two or more active administrators = the normal two-person rule again."""
import pytest
from cryptography.fernet import Fernet

from app.config import settings
from app.core import auth_cache
from app.core.exceptions import BadRequestException, ForbiddenException, ZoikoException
from app.modules.auth.models import PlatformRole as R, User
from app.modules.super_admin import owner_bootstrap as ob
from app.modules.super_admin import platform_role_service as prs
from app.modules.super_admin import staff_invite_service as svc
from app.modules.super_admin.models import PlatformAuditLog
from tests.privacy.conftest import client_for, make_super_admin  # noqa: F401

OWNER = "owner@zoikogroup.com"
INVITE = {"first_name": "Asha", "last_name": "Rao", "email": "asha@zoikogroup.com", "roles": ["auditor"], "reason": "New auditor joins"}


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "zoikogroup.com", raising=False)
    monkeypatch.setattr(settings, "PLATFORM_OWNER_EMAIL", OWNER, raising=False)
    monkeypatch.setattr(settings, "MFA_ENCRYPTION_KEY", Fernet.generate_key().decode(), raising=False)
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)
    from app.modules.auth import service as auth_service
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda db, user, actor, link: True)


@pytest.fixture()
def owner(db_session):
    return make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)


def _second_admin(db):
    return make_super_admin(db, "second@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)


def _events(db):
    return [(a.metadata_ or {}).get("event") for a in db.query(PlatformAuditLog).order_by(PlatformAuditLog.id).all()]


def _approve_own(db, owner, step_up=lambda: None, **over):
    inv = svc.request_invite(db, owner, **{**INVITE, **over.pop("invite", {})})
    return svc.approve(db, owner, inv["id"], step_up=step_up, **{"reason": "Bootstrapping the first colleague", "owner_self_approve": True, **over})


# ── the rule ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_owner_sole_admin_approves_own_invite_and_it_is_audited(db_session, owner):
    out = _approve_own(db_session, owner)
    assert out["status"] == "approved" and out["owner_self_approved"] is True
    assert db_session.query(User).filter(User.email == "asha@zoikogroup.com").count() == 1
    assert ob.EVENT in _events(db_session)
    row = [a for a in db_session.query(PlatformAuditLog).all() if (a.metadata_ or {}).get("event") == ob.EVENT][0]
    assert row.reason == "Bootstrapping the first colleague" and row.actor_id == owner.id


def test_a_normal_approval_is_not_marked_as_owner_self_approved(db_session, owner):
    other = _second_admin(db_session)
    inv = svc.request_invite(db_session, other, **INVITE)
    out = svc.approve(db_session, owner, inv["id"], step_up=lambda: None)
    assert out["owner_self_approved"] is False and ob.EVENT not in _events(db_session)


def test_the_confirmation_and_a_reason_are_required(db_session, owner):
    inv = svc.request_invite(db_session, owner, **INVITE)
    with pytest.raises(ZoikoException) as e:
        svc.approve(db_session, owner, inv["id"], step_up=lambda: None, reason="Bootstrapping")
    assert e.value.status_code == 409 and e.value.error_code == "OWNER_SELF_APPROVAL_CONFIRMATION_REQUIRED"
    assert "You are the only Platform Administrator. Approve this yourself?" in str(e.value.detail)
    with pytest.raises(BadRequestException):
        svc.approve(db_session, owner, inv["id"], step_up=lambda: None, owner_self_approve=True, reason=" ")
    assert db_session.query(User).filter(User.email == "asha@zoikogroup.com").count() == 0


def test_mfa_is_still_required(db_session, owner):
    inv = svc.request_invite(db_session, owner, **INVITE)

    def no_mfa():
        raise ForbiddenException("MFA code refused")

    with pytest.raises(ForbiddenException):
        svc.approve(db_session, owner, inv["id"], step_up=no_mfa, owner_self_approve=True, reason="Bootstrapping")
    assert db_session.query(User).filter(User.email == "asha@zoikogroup.com").count() == 0
    assert ob.EVENT not in _events(db_session)


def test_owner_while_another_admin_is_active_is_refused(db_session, owner):
    _second_admin(db_session)
    inv = svc.request_invite(db_session, owner, **INVITE)
    with pytest.raises(ForbiddenException, match="cannot approve your own"):
        svc.approve(db_session, owner, inv["id"], step_up=lambda: None, owner_self_approve=True, reason="Bootstrapping")
    assert db_session.query(User).filter(User.email == "asha@zoikogroup.com").count() == 0


def test_a_non_owner_sole_admin_is_refused(db_session):
    sole = make_super_admin(db_session, "notowner@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    inv = svc.request_invite(db_session, sole, **INVITE)
    with pytest.raises(ForbiddenException, match="cannot approve your own"):
        svc.approve(db_session, sole, inv["id"], step_up=lambda: None, owner_self_approve=True, reason="Bootstrapping")


def test_owner_email_match_ignores_case_and_spaces(db_session, monkeypatch, owner):
    monkeypatch.setattr(settings, "PLATFORM_OWNER_EMAIL", "  Owner@ZoikoGroup.COM ", raising=False)
    assert ob.applies(db_session, owner) is True


def test_setting_unset_means_the_feature_is_off(db_session, owner, monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_OWNER_EMAIL", "", raising=False)
    assert ob.applies(db_session, owner) is False
    inv = svc.request_invite(db_session, owner, **INVITE)
    with pytest.raises(ForbiddenException, match="cannot approve your own"):
        svc.approve(db_session, owner, inv["id"], step_up=lambda: None, owner_self_approve=True, reason="Bootstrapping")


def test_deactivating_the_second_admin_enables_it_and_reactivating_disables_it(db_session, owner):
    second = _second_admin(db_session)
    assert ob.applies(db_session, owner) is False
    second.is_active = False
    db_session.commit()
    assert ob.applies(db_session, owner) is True
    second.is_active = True
    db_session.commit()
    assert ob.applies(db_session, owner) is False
    inv = svc.request_invite(db_session, owner, **INVITE)
    with pytest.raises(ForbiddenException):
        svc.approve(db_session, owner, inv["id"], step_up=lambda: None, owner_self_approve=True, reason="Bootstrapping")


def test_other_active_roles_do_not_count_as_a_second_platform_administrator(db_session, owner):
    make_super_admin(db_session, "aud@zoikogroup.com", R.AUDITOR)
    assert ob.applies(db_session, owner) is True


# ── never bypassed ───────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("role", ["tax_reviewer", "tax_publisher", "tenant_tax_approver", "release_signatory"])
def test_the_owner_can_never_self_grant_a_tax_role(db_session, owner, role):
    with pytest.raises(ForbiddenException, match="cannot give yourself"):
        prs.assign_roles(db_session, owner, owner, [R.PLATFORM_ADMINISTRATOR, R(role)], reason="Bootstrapping",
                         step_up=lambda: None, owner_self_approve=True)
    assert owner.platform_roles == frozenset({R.PLATFORM_ADMINISTRATOR})
    assert ob.EVENT not in _events(db_session)


def test_a_tax_role_in_a_mixed_self_change_blocks_the_whole_change(db_session, owner):
    with pytest.raises(ForbiddenException):
        prs.assign_roles(db_session, owner, owner, [R.PLATFORM_ADMINISTRATOR, R.SECURITY_OPERATOR, R.TAX_REVIEWER],
                         reason="Bootstrapping", step_up=lambda: None, owner_self_approve=True)
    assert R.SECURITY_OPERATOR not in owner.platform_roles


def test_the_reviewer_publisher_conflict_still_applies_to_an_owner_approved_invite(db_session, owner):
    with pytest.raises(ZoikoException) as e:
        svc.request_invite(db_session, owner, **{**INVITE, "roles": ["tax_reviewer", "tax_publisher"]})
    assert e.value.error_code == "ROLE_CONFLICT"


def test_an_owner_approved_invite_can_carry_a_tax_role_for_the_invitee_but_not_for_the_owner(db_session, owner):
    out = _approve_own(db_session, owner, invite={"roles": ["tax_reviewer"]})
    invitee = db_session.query(User).filter(User.id == out["user_id"]).one()
    assert invitee.platform_roles == frozenset({R.TAX_REVIEWER}) and R.TAX_REVIEWER not in owner.platform_roles


# ── the owner's own non-tax role change ─────────────────────────────────────────────────────────────────────
def test_owner_sole_admin_changes_own_non_tax_roles_after_confirmation_mfa_and_reason(db_session, owner):
    calls = []
    prs.assign_roles(db_session, owner, owner, [R.PLATFORM_ADMINISTRATOR, R.SECURITY_OPERATOR], reason="Covering security while we hire",
                     step_up=lambda: calls.append("mfa"), owner_self_approve=True)
    assert calls == ["mfa"]                                                         # MFA is asked even for a non-tax role
    assert owner.platform_roles == frozenset({R.PLATFORM_ADMINISTRATOR, R.SECURITY_OPERATOR})
    assert ob.EVENT in _events(db_session)


def test_the_owner_may_self_grant_support_operator_because_it_is_not_a_tax_role(db_session, owner):
    prs.assign_roles(db_session, owner, owner, [R.PLATFORM_ADMINISTRATOR, R.SUPPORT_OPERATOR], reason="Covering support for now",
                     step_up=lambda: None, owner_self_approve=True)
    assert R.SUPPORT_OPERATOR in owner.platform_roles


def test_the_owner_role_change_needs_the_confirmation_a_reason_and_an_mfa_check(db_session, owner):
    roles = [R.PLATFORM_ADMINISTRATOR, R.SECURITY_OPERATOR]
    with pytest.raises(ZoikoException) as e:
        prs.assign_roles(db_session, owner, owner, roles, reason="Covering security", step_up=lambda: None)
    assert e.value.error_code == "OWNER_SELF_APPROVAL_CONFIRMATION_REQUIRED"
    with pytest.raises(BadRequestException):
        prs.assign_roles(db_session, owner, owner, roles, reason="", step_up=lambda: None, owner_self_approve=True)
    with pytest.raises(ForbiddenException):
        prs.assign_roles(db_session, owner, owner, roles, reason="Covering security", step_up=None, owner_self_approve=True)
    assert R.SECURITY_OPERATOR not in owner.platform_roles


def test_the_owner_role_change_is_refused_once_a_second_admin_is_active(db_session, owner):
    _second_admin(db_session)
    with pytest.raises(ForbiddenException, match="cannot give yourself"):
        prs.assign_roles(db_session, owner, owner, [R.PLATFORM_ADMINISTRATOR, R.SECURITY_OPERATOR], reason="Covering security",
                         step_up=lambda: None, owner_self_approve=True)


# ── over HTTP ───────────────────────────────────────────────────────────────────────────────────────────────
def test_the_endpoints_carry_the_confirmation_and_the_config_never_shows_the_email(db_session, owner, client_for, monkeypatch):
    monkeypatch.setattr("app.modules.tax.registry_router.require_tax_step_up", lambda *a, **k: None)
    c = client_for(owner)
    cfg = c.get("/api/super-admin/staff-invites/config").json()
    assert cfg["owner_bootstrap_available"] is True and OWNER not in str(cfg)
    r = c.put(f"/api/super-admin/users/{owner.id}/platform-roles", json={"roles": ["platform_administrator", "security_operator"], "reason": "Covering security"})
    assert r.status_code == 409 and r.json().get("code") == "OWNER_SELF_APPROVAL_CONFIRMATION_REQUIRED"
    r = c.put(f"/api/super-admin/users/{owner.id}/platform-roles",
              json={"roles": ["platform_administrator", "security_operator"], "reason": "Covering security", "owner_self_approve": True})
    assert r.status_code == 200, r.text
    r = c.put(f"/api/super-admin/users/{owner.id}/platform-roles",
              json={"roles": ["platform_administrator", "security_operator", "tax_reviewer"], "reason": "Nope", "owner_self_approve": True})
    assert r.status_code == 403
    _second_admin(db_session)
    assert c.get("/api/super-admin/staff-invites/config").json()["owner_bootstrap_available"] is False
