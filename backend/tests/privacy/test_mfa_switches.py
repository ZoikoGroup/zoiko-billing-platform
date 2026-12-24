"""MFA switches (23 Dec 2026): TENANT_MFA_ENABLED and SUPER_ADMIN_MFA_REQUIRED, both default true. false turns that kind of MFA off
WITHOUT deleting anything; each skipped step-up is audited. maker != checker, role rules, owner bootstrap, lockout and the
no-enumeration rule are never switched off. A release is not signed while either setting is false."""
import pytest
from cryptography.fernet import Fernet

from app.config import settings, step_up_required
from app.core import auth_cache
from app.core.exceptions import ZoikoException
from app.modules.auth import mfa_switch
from app.modules.auth.models import PlatformRole as R, SuperAdminMFA
from app.modules.auth.mfa_service import MfaNotEnrolled, verify_step_up
from app.modules.super_admin import platform_role_service as prs
from app.modules.super_admin import staff_invite_service as svc
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax.tenant_step_up import require_tenant_tax_step_up
from tests.conftest import make_org_admin, make_organization
from tests.privacy.conftest import client_for, make_super_admin  # noqa: F401

INVITE = {"first_name": "Asha", "last_name": "Rao", "email": "asha@zoikogroup.com", "roles": ["auditor"], "reason": "New auditor joins"}


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "zoikogroup.com", raising=False)
    monkeypatch.setattr(settings, "MFA_ENCRYPTION_KEY", Fernet.generate_key().decode(), raising=False)
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)
    monkeypatch.setattr(settings, "PLATFORM_OWNER_EMAIL", "", raising=False)
    from app.modules.auth import service as auth_service
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda db, user, actor, link: True)


def off(monkeypatch, tenant=None, staff=None):
    if tenant is not None:
        monkeypatch.setattr(settings, "TENANT_MFA_ENABLED", tenant, raising=False)
    if staff is not None:
        monkeypatch.setattr(settings, "SUPER_ADMIN_MFA_REQUIRED", staff, raising=False)


def _tenant(db):
    org = make_organization(db, code="MFS", name="Switch Org")
    return make_org_admin(db, org.id, email="approver@customer.example")


def _events(db, event):
    return [r for r in db.query(PlatformAuditLog).all() if (r.metadata_ or {}).get("event") == event]


def _enrol(db, user):
    row = SuperAdminMFA(user_id=user.id, secret_encrypted="not-a-real-secret", is_enabled=True)
    db.add(row)
    db.commit()
    return row.id


# ── defaults: as today ───────────────────────────────────────────────────────────────────────────────────────────

def test_both_settings_default_to_false_in_the_product():
    """From 23 Dec 2026 MFA is off unless the server .env says true. (The test session itself starts with both on, see conftest.)"""
    from app.config import Settings

    assert Settings.model_fields["TENANT_MFA_ENABLED"].default is False
    assert Settings.model_fields["SUPER_ADMIN_MFA_REQUIRED"].default is False


def test_test_session_starts_with_mfa_on():
    assert settings.TENANT_MFA_ENABLED is True and settings.SUPER_ADMIN_MFA_REQUIRED is True
    assert mfa_switch.any_mfa_off() is False


def test_with_the_new_defaults_nothing_asks_for_a_code_and_go_live_fails(db_session, monkeypatch):
    """The shipped defaults (both false): step-ups are skipped and audited, and the go-live check SEC-MFA-00 fails."""
    from app.config import Settings

    monkeypatch.setattr(settings, "TENANT_MFA_ENABLED", Settings.model_fields["TENANT_MFA_ENABLED"].default, raising=False)
    monkeypatch.setattr(settings, "SUPER_ADMIN_MFA_REQUIRED", Settings.model_fields["SUPER_ADMIN_MFA_REQUIRED"].default, raising=False)
    assert mfa_switch.any_mfa_off() is True
    assert require_tenant_tax_step_up(db_session, _tenant(db_session)) == "skipped_by_setting"
    from app.modules.tax.certification_service import mfa_off_problem
    assert mfa_off_problem()


def test_default_step_up_is_asked_for_staff_and_tenant(db_session):
    staff = make_super_admin(db_session, "a@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    with pytest.raises(MfaNotEnrolled):
        verify_step_up(db_session, staff, None, None, enforce_when_retired=True)
    with pytest.raises(ZoikoException) as e:
        require_tenant_tax_step_up(db_session, _tenant(db_session))
    assert e.value.error_code == "TAX_MFA_ENROLMENT_REQUIRED"
    assert not _events(db_session, mfa_switch.STAFF_EVENT) and not _events(db_session, mfa_switch.TENANT_EVENT)


# ── TENANT_MFA_ENABLED=false ─────────────────────────────────────────────────────────────────────────────────────

def test_tenant_off_skips_the_tenant_step_up_and_audits_action_and_actor(db_session, monkeypatch):
    off(monkeypatch, tenant=False)
    tenant = _tenant(db_session)
    assert require_tenant_tax_step_up(db_session, tenant) == "skipped_by_setting"
    (row,) = _events(db_session, mfa_switch.TENANT_EVENT)
    assert row.actor_id == tenant.id and row.metadata_["step_up_action"] == "tenant_tax_approval"
    assert row.organization_id == tenant.organization_id


def test_tenant_off_does_not_switch_off_staff_mfa(db_session, monkeypatch):
    off(monkeypatch, tenant=False)
    staff = make_super_admin(db_session, "a@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    with pytest.raises(MfaNotEnrolled):
        verify_step_up(db_session, staff, None, None, enforce_when_retired=True)


def test_tenant_off_enrolment_and_reset_return_mfa_disabled_and_keep_the_data(db_session, monkeypatch, client_for):   # noqa: F811
    tenant = _tenant(db_session)
    mfa_id = _enrol(db_session, tenant)
    off(monkeypatch, tenant=False)
    client = client_for(tenant)
    for method, path in (("post", "/api/auth/mfa/setup/start"), ("post", "/api/auth/mfa/disable")):
        r = getattr(client, method)(path, json={"current_password": "x"} if "disable" in path else None)
        assert r.status_code == 400 and (r.json().get("code") or r.json().get("error_code")) == "MFA_DISABLED", (path, r.text)
        assert "MFA is turned off for this platform." in r.text
    r = client.post("/api/auth/mfa/setup/verify", json={"code": "123456"})
    assert (r.json().get("code") or r.json().get("error_code")) == "MFA_DISABLED"
    db_session.expire_all()
    row = db_session.get(SuperAdminMFA, mfa_id)
    assert row is not None and row.is_enabled is True and row.secret_encrypted == "not-a-real-secret"       # kept
    admin = make_super_admin(db_session, "adm@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    r = client_for(admin).put(f"/api/super-admin/users/{tenant.id}/mfa/reset", json={})
    assert (r.json().get("code") or r.json().get("error_code")) == "MFA_DISABLED"
    assert db_session.get(SuperAdminMFA, mfa_id).is_enabled is True


def test_tenant_off_status_reports_the_switches_and_keeps_existing_enrolment(db_session, monkeypatch, client_for):   # noqa: F811
    tenant = _tenant(db_session)
    _enrol(db_session, tenant)
    off(monkeypatch, tenant=False)
    body = client_for(tenant).get("/api/auth/mfa/status").json()
    assert body["tenant_mfa_enabled"] is False and body["staff_mfa_required"] is True and body["enrolled"] is True


def test_turning_it_back_on_restores_the_control_with_no_other_change(db_session, monkeypatch):
    tenant = _tenant(db_session)
    off(monkeypatch, tenant=False)
    assert require_tenant_tax_step_up(db_session, tenant) == "skipped_by_setting"
    off(monkeypatch, tenant=True)
    with pytest.raises(ZoikoException):
        require_tenant_tax_step_up(db_session, tenant)


# ── SUPER_ADMIN_MFA_REQUIRED=false ───────────────────────────────────────────────────────────────────────────────

def test_staff_off_skips_the_staff_step_up_and_audits(db_session, monkeypatch):
    off(monkeypatch, staff=False)
    staff = make_super_admin(db_session, "a@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    assert verify_step_up(db_session, staff, None, None, enforce_when_retired=True) is None
    (row,) = _events(db_session, mfa_switch.STAFF_EVENT)
    assert row.actor_id == staff.id and row.metadata_["step_up_action"] == "test_staff_off_skips_the_staff_step_up_and_audits"
    assert step_up_required() is False


def test_staff_off_does_not_switch_off_tenant_mfa(db_session, monkeypatch):
    off(monkeypatch, staff=False)
    with pytest.raises(ZoikoException) as e:
        require_tenant_tax_step_up(db_session, _tenant(db_session))
    assert e.value.error_code == "TAX_MFA_ENROLMENT_REQUIRED"


def test_staff_off_readiness_shows_mfa_as_off_not_a_blocker(db_session, monkeypatch, client_for):   # noqa: F811
    off(monkeypatch, staff=False)
    monkeypatch.setattr(settings, "PLATFORM_OWNER_EMAIL", "owner@zoikogroup.com", raising=False)
    owner = make_super_admin(db_session, "owner@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    body = client_for(owner).get("/api/super-admin/approvals/readiness").json()
    mfa = next(c for c in body["checks"] if c["key"] == "mfa_enrolled")
    assert mfa["ok"] is True and mfa["off_by_setting"] is True and mfa["message"] == "Off (server setting)."
    assert body["mfa_off_by_setting"] is True and body["can_approve_own_items"] is True
    body = client_for(owner).get("/api/auth/mfa/status").json()
    assert body["staff_mfa_required"] is False


def test_staff_off_invited_staff_are_not_held_at_mfa_setup(db_session, monkeypatch):
    from app.modules.auth.models import User, UserRole
    u = User(email="new@zoikogroup.com", hashed_password="x", role=UserRole.SUPER_ADMIN, first_name="N", last_name="S",
             is_active=True, is_verified=False, platform_role=R.AUDITOR)
    db_session.add(u)
    db_session.commit()
    monkeypatch.setattr("app.modules.super_admin.staff_invite_models.is_invited_staff", lambda db, uid: True)
    assert u.mfa_enrolment_required is True
    off(monkeypatch, staff=False)
    assert u.mfa_enrolment_required is False


# ── never skipped, in either mode ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tenant,staff", [(True, True), (False, False)])
def test_maker_checker_and_role_rules_still_refuse(db_session, monkeypatch, tenant, staff):
    off(monkeypatch, tenant=tenant, staff=staff)
    a = make_super_admin(db_session, "a@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    make_super_admin(db_session, "b@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    inv = svc.request_invite(db_session, a, **INVITE)["id"]
    with pytest.raises(ZoikoException) as e:                                          # maker != checker
        svc.approve(db_session, a, inv, step_up=lambda: None)
    assert e.value.status_code == 403 and "own invitation" in e.value.message
    with pytest.raises(ZoikoException):                                               # a tax role is never self-granted
        prs.assign_roles(db_session, a, a, [R.PLATFORM_ADMINISTRATOR, R.TAX_PUBLISHER], reason="giving myself a tax role", step_up=lambda: None)
    with pytest.raises(ZoikoException):                                               # Tax Reviewer + Tax Publisher conflict
        prs.assign_roles(db_session, a, make_super_admin(db_session, "c@zoikogroup.com", R.AUDITOR),
                         [R.TAX_REVIEWER, R.TAX_PUBLISHER], reason="conflicting pair", step_up=lambda: None)


# ── release gate ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tenant,staff,expected", [(True, True, "PASS"), (False, True, "FAIL"), (True, False, "FAIL"), (False, False, "FAIL")])
def test_the_go_live_check_fails_when_either_setting_is_false(db_session, monkeypatch, tenant, staff, expected):
    from app.modules.super_admin.launch_readiness_service import LaunchReadinessService
    off(monkeypatch, tenant=tenant, staff=staff)
    report = LaunchReadinessService(db_session).evaluate()
    items = [i for i in report["items"] if i["id"] == "SEC-MFA-00"]
    if expected == "PASS":
        assert items == []                                   # both on: the list is exactly as before
    else:
        assert items[0]["status"] == "FAIL" and "Turn it back on before go-live" in items[0]["evidence"]
        assert report["overall_status"] == "FAIL"


def test_the_release_evidence_bundle_and_gate_signing_fail_while_mfa_is_off(monkeypatch):
    from app.core.exceptions import BadRequestException
    from app.modules.tax import certification_service as cs
    from app.modules.tax import release_evidence_bundle as reb
    assert reb._mfa_check()["status"] == "PASS" and cs.mfa_off_problem() is None
    off(monkeypatch, staff=False)
    assert reb._mfa_check()["status"] == "FAIL" and "before a governed tax release is signed" in reb._mfa_check()["detail"]
    assert cs.mfa_off_problem()
    off(monkeypatch, staff=True, tenant=False)
    assert reb._mfa_check()["status"] == "FAIL"


# ── UK Part C, C5: which privileged actions ask for a code, under the three settings states ──────────────────────
# S1 "all off" (the shipped defaults), S2 TENANT_MFA_ENABLED + SUPER_ADMIN_MFA_REQUIRED on, S3 those two plus
# MFA_STEP_UP_ENABLED. Each row of the table in PROGRESS.md (D-UKC) is proved here; nothing above is changed.

STATES = {
    "S1_all_off": dict(TENANT_MFA_ENABLED=False, SUPER_ADMIN_MFA_REQUIRED=False, MFA_STEP_UP_ENABLED=False),
    "S2_tenant_and_staff_on": dict(TENANT_MFA_ENABLED=True, SUPER_ADMIN_MFA_REQUIRED=True, MFA_STEP_UP_ENABLED=False),
    "S3_all_on": dict(TENANT_MFA_ENABLED=True, SUPER_ADMIN_MFA_REQUIRED=True, MFA_STEP_UP_ENABLED=True),
}


def _state(monkeypatch, name):
    for key, value in STATES[name].items():
        monkeypatch.setattr(settings, key, value, raising=False)
    monkeypatch.setattr(settings, "MFA_STEP_UP_BYPASS", False, raising=False)


def _outcome(db, fn):
    """'no code (audited)', 'no code (silent)' or 'code asked' for a step-up call made without a code."""
    before = len(_events(db, mfa_switch.STAFF_EVENT)) + len(_events(db, mfa_switch.TENANT_EVENT))
    try:
        fn()
    except ZoikoException:
        return "code asked"
    after = len(_events(db, mfa_switch.STAFF_EVENT)) + len(_events(db, mfa_switch.TENANT_EVENT))
    return "no code (audited)" if after > before else "no code (silent)"


def _tax_step_up(db, user):
    from app.modules.tax.registry_router import require_tax_step_up
    from app.modules.tax.registry_schemas import StepUpRequest

    return lambda: require_tax_step_up(db, user, StepUpRequest())


# Tax rate and rule publishing, staff invitation approval, platform role changes, owner approval (role grant),
# release gates (certification) and rollout controls all call require_tax_step_up.
ROUTED_THROUGH_TAX_STEP_UP = [
    ("tax rate / rule publishing", "app.modules.tax.registry_router"),
    ("staff invitation approval", "app.modules.super_admin.staff_invite_router"),
    ("platform role change / owner approval", "app.modules.super_admin.router"),
    ("release gates", "app.modules.tax.certification_router"),
    ("rollout controls", "app.modules.super_admin.rollout_router"),
]


@pytest.mark.parametrize("action,module", ROUTED_THROUGH_TAX_STEP_UP)
def test_c5_these_actions_use_the_tax_step_up(action, module):
    import importlib
    import inspect

    assert "require_tax_step_up(" in inspect.getsource(importlib.import_module(module)), action


@pytest.mark.parametrize("state,expected", [("S1_all_off", "no code (audited)"), ("S2_tenant_and_staff_on", "code asked"),
                                            ("S3_all_on", "code asked")])
def test_c5_tax_publishing_roles_invites_gates_and_rollout(db_session, monkeypatch, state, expected):
    _state(monkeypatch, state)
    staff = make_super_admin(db_session, "pub@zoikogroup.com", R.TAX_PUBLISHER)
    assert _outcome(db_session, _tax_step_up(db_session, staff)) == expected


def test_c5_tax_publishing_asks_for_the_code_itself_when_enrolled(db_session, monkeypatch):
    """Mutation target: the 'provide a code' refusal in require_tax_step_up (not a later enrolment error)."""
    from app.modules.auth import mfa_service
    from app.modules.tax.registry_router import TaxStepUpRequired

    _state(monkeypatch, "S2_tenant_and_staff_on")
    monkeypatch.setattr(mfa_service, "tax_step_up_usable_at", lambda db, uid: None)      # past the cooling-off
    staff = make_super_admin(db_session, "pub2@zoikogroup.com", R.TAX_PUBLISHER)
    _enrol(db_session, staff)
    with pytest.raises(TaxStepUpRequired):
        _tax_step_up(db_session, staff)()


@pytest.mark.parametrize("state,expected", [("S1_all_off", "no code (silent)"), ("S2_tenant_and_staff_on", "no code (silent)"),
                                            ("S3_all_on", "code asked")])
def test_c5_break_glass_and_circuit_breakers(db_session, monkeypatch, state, expected):
    """verify_step_up without enforce_when_retired: only MFA_STEP_UP_ENABLED switches it on. The request schemas agree."""
    from app.modules.super_admin.schemas import BreakGlassRequest, CircuitBreakerToggleRequest

    _state(monkeypatch, state)
    staff = make_super_admin(db_session, "ops@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    assert _outcome(db_session, lambda: verify_step_up(db_session, staff, None, None)) == expected
    for schema in (BreakGlassRequest, CircuitBreakerToggleRequest):
        fields = {k: "x" * 20 for k, f in schema.model_fields.items()
                  if f.is_required() and f.annotation is str}
        if "organization_id" in schema.model_fields:
            fields["organization_id"] = 1
        if "enabled" in schema.model_fields:
            fields["enabled"] = True
        try:
            schema(**fields)
            asked = False
        except Exception as exc:                                       # pydantic ValidationError
            asked = "code" in str(exc).lower()
        assert asked is (expected == "code asked"), schema.__name__


@pytest.mark.parametrize("state,expected", [("S1_all_off", "no code (audited)"), ("S2_tenant_and_staff_on", "code asked"),
                                            ("S3_all_on", "code asked")])
def test_c5_webhook_replay_and_period_overrides(db_session, monkeypatch, state, expected):
    """verify_step_up(enforce_when_retired=True): webhook replay, reconciliation and tenant period-close overrides."""
    _state(monkeypatch, state)
    staff = make_super_admin(db_session, "rec@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    assert _outcome(db_session, lambda: verify_step_up(db_session, staff, None, None, enforce_when_retired=True)) == expected


def test_c5_webhook_replay_router_wants_a_code_even_with_staff_mfa_off():
    """Finding, reported not changed: the replay and period-override routes refuse a request with no code before
    verify_step_up can apply SUPER_ADMIN_MFA_REQUIRED=false. Any code text then passes (the skip is audited)."""
    import inspect

    from app.modules.super_admin import reconciliation_period_router, webhook_inbox_router
    from app.modules.tax import tenant_period_close

    for module in (webhook_inbox_router, reconciliation_period_router, tenant_period_close):
        src = inspect.getsource(module)
        assert "not step_up_bypass_active()" in src and "record_skip" not in src, module.__name__


@pytest.mark.parametrize("state,expected", [("S1_all_off", "no code (audited)"), ("S2_tenant_and_staff_on", "code asked"),
                                            ("S3_all_on", "code asked")])
def test_c5_tenant_tax_approvals(db_session, monkeypatch, state, expected):
    _state(monkeypatch, state)
    tenant = _tenant(db_session)
    assert _outcome(db_session, lambda: require_tenant_tax_step_up(db_session, tenant)) == expected


@pytest.mark.parametrize("state", ["S1_all_off", "S2_tenant_and_staff_on", "S3_all_on"])
def test_c5_tenant_role_change_never_asks_for_a_code(state):
    """Changing a customer user's role (PUT /super-admin/users/{id}/role) has no step-up in any state."""
    import inspect

    from app.modules.super_admin import router

    body = inspect.getsource(router.change_super_admin_user_role)
    assert "step_up" not in body


@pytest.mark.parametrize("state", ["S2_tenant_and_staff_on", "S3_all_on"])
def test_c5_people_not_yet_enrolled_can_sign_in_and_enrol(db_session, monkeypatch, client_for, state):   # noqa: F811
    _state(monkeypatch, state)
    tenant = _tenant(db_session)
    r = client_for(tenant).post("/api/auth/mfa/setup/start")
    assert r.status_code == 200, r.text
    staff = make_super_admin(db_session, "fresh@zoikogroup.com", R.AUDITOR)
    assert client_for(staff).post("/api/auth/mfa/setup/start").status_code == 200
    assert client_for(staff).get("/api/auth/mfa/status").status_code == 200


def test_c5_mfa_encryption_key_is_required_outside_debug(monkeypatch):
    from app.core import mfa_crypto

    monkeypatch.setattr(mfa_crypto, "_fernet", None)
    monkeypatch.setattr(settings, "MFA_ENCRYPTION_KEY", "", raising=False)
    monkeypatch.setattr(settings, "DEBUG", False, raising=False)
    with pytest.raises(RuntimeError, match="MFA_ENCRYPTION_KEY is not configured"):
        mfa_crypto.get_fernet()
    monkeypatch.setattr(mfa_crypto, "_fernet", None)
