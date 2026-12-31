"""Rollout controls (17 Dec 2026, Part 1): flag modes in the database, per tenant, with a second person for enforce.

Resolution order (tenant override > global database mode > environment > code default); nothing set = no behaviour change;
a move to enforce waits for a second platform administrator; loosening and the emergency back-to-audit never do; every
change is audited; only the platform administrator changes modes (release signatory and auditor read)."""
import pytest
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.core import rollout
from app.core.capabilities import has_capability
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.core.role_alignment import current_mode, must_hold
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.super_admin.models import PlatformAuditLog
from tests.conftest import make_organization

FLAG = "debit_note.approval"


def _admin(db, email, platform_role=PlatformRole.PLATFORM_ADMINISTRATOR):
    u = User(email=email, hashed_password="x", role=UserRole.SUPER_ADMIN, organization_id=None, first_name="P", last_name="A",
             is_active=True, is_verified=True, platform_role=platform_role)
    db.add(u)
    db.flush()
    return u


@pytest.fixture()
def world(db_session, monkeypatch):
    db = db_session
    factory = sessionmaker(bind=db.get_bind(), autoflush=False)
    monkeypatch.setattr(rollout, "session_factory", lambda: factory())
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", "off")
    rollout.invalidate()
    w = {"db": db, "a": make_organization(db, code="RLA", name="Rollout A"), "b": make_organization(db, code="RLB", name="Rollout B"),
         "p1": _admin(db, "p1@x.example"), "p2": _admin(db, "p2@x.example")}
    db.commit()
    yield w
    rollout.invalidate()


def _enforce(w, key=FLAG, org=None):
    """Two administrators move a flag to enforce."""
    to = "on" if "on" in rollout.REGISTRY[key]["modes"] else "enforce"
    out = rollout.request_change(w["db"], w["p1"], key, org, to, "Pilot tenant is ready")
    assert out["state"] == "pending_confirmation"
    return rollout.confirm_change(w["db"], w["p2"], out["change"]["id"], approve=True, reason=None)


# ── resolution order ──

def test_nothing_set_changes_nothing(world, monkeypatch):
    assert current_mode(FLAG) == "off" and current_mode(FLAG, world["a"].id) == "off"
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {FLAG: "audit"})
    assert current_mode(FLAG) == "audit" and current_mode(FLAG, world["a"].id) == "audit"      # the environment, exactly as before
    assert rollout.effective(world["db"], FLAG, world["a"].id) == ("audit", "env")


def test_order_is_tenant_then_global_then_environment_then_default(world, monkeypatch):
    db, a, b = world["db"], world["a"].id, world["b"].id
    assert rollout.effective(db, FLAG, a) == ("off", "default")
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {FLAG: "audit"})
    assert rollout.effective(db, FLAG, a) == ("audit", "env")
    rollout.request_change(db, world["p1"], FLAG, None, "off", "Global database mode wins over the environment")
    assert current_mode(FLAG, a) == "off" and rollout.effective(db, FLAG, a) == ("off", "global")
    rollout.request_change(db, world["p1"], FLAG, a, "audit", "Pilot tenant counts first")                  # a tenant override
    assert current_mode(FLAG, a) == "audit" and current_mode(FLAG, b) == "off" and current_mode(FLAG) == "off"
    assert rollout.effective(db, FLAG, a) == ("audit", "tenant")
    rollout.request_change(db, world["p1"], FLAG, a, "inherit", "Back to following the global mode")
    assert current_mode(FLAG, a) == "off" and rollout.effective(db, FLAG, a)[1] == "global"


def test_a_tenant_override_reaches_only_that_tenant(world):
    _enforce(world, org=world["a"].id)
    assert current_mode(FLAG, world["a"].id) == "enforce"
    assert current_mode(FLAG, world["b"].id) == "off" and current_mode(FLAG) == "off"


def test_must_hold_follows_the_tenant_override(world):
    from app.modules.auth.models import UserRole as R
    from tests.test_tax_phase2_policy import _user

    _user(world["db"], "fa@a.example", R.FINANCE_APPROVER, world["a"].id)
    _user(world["db"], "fa@b.example", R.FINANCE_APPROVER, world["b"].id)
    world["db"].commit()
    _enforce(world, org=world["a"].id)
    assert must_hold(world["db"], FLAG, world["a"].id) is True and must_hold(world["db"], FLAG, world["b"].id) is False


def test_a_change_is_seen_without_a_restart_after_the_short_cache(world, monkeypatch):
    from app.core.rollout import RolloutSetting
    from datetime import datetime, timezone

    assert current_mode(FLAG, world["a"].id) == "off"                        # cached
    other = sessionmaker(bind=world["db"].get_bind())()
    other.add(RolloutSetting(flag_key=FLAG, organization_id=world["a"].id, mode="audit", updated_at=datetime.now(timezone.utc)))
    other.commit()                                                           # another worker wrote it
    assert current_mode(FLAG, world["a"].id) == "off"                        # still inside the cache window
    monkeypatch.setattr(rollout, "CACHE_TTL_SECONDS", 0)
    assert current_mode(FLAG, world["a"].id) == "audit"                      # the next read after the TTL


def test_a_database_failure_never_changes_a_mode(world, monkeypatch):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {FLAG: "audit"})
    assert current_mode(FLAG, world["a"].id) == "audit"                      # read once: nothing stored, so the environment

    def boom():
        raise RuntimeError("database down")

    monkeypatch.setattr(rollout, "session_factory", boom)
    rollout.invalidate()
    assert current_mode(FLAG, world["a"].id) == "audit"                      # still the last known answer (more: test_rollout_fail_closed_384)


# ── maker-checker on enforce ──

def test_a_move_to_enforce_waits_for_a_second_administrator(world):
    out = rollout.request_change(world["db"], world["p1"], FLAG, world["a"].id, "enforce", "Pilot tenant is ready")
    assert out["state"] == "pending_confirmation" and out["change"]["status"] == "pending"
    assert current_mode(FLAG, world["a"].id) == "off"                        # nothing changed yet
    with pytest.raises(ForbiddenException):                                  # not the person who asked
        rollout.confirm_change(world["db"], world["p1"], out["change"]["id"], approve=True, reason=None)
    done = rollout.confirm_change(world["db"], world["p2"], out["change"]["id"], approve=True, reason=None)
    assert done["state"] == "applied" and current_mode(FLAG, world["a"].id) == "enforce"
    with pytest.raises(ConflictException):
        rollout.confirm_change(world["db"], world["p2"], out["change"]["id"], approve=True, reason=None)


def test_rejecting_needs_a_reason_and_changes_nothing(world):
    ch = rollout.request_change(world["db"], world["p1"], FLAG, None, "enforce", "Everyone is ready")["change"]
    with pytest.raises(BadRequestException):
        rollout.confirm_change(world["db"], world["p2"], ch["id"], approve=False, reason=" ")
    assert rollout.confirm_change(world["db"], world["p2"], ch["id"], approve=False, reason="Not yet")["state"] == "rejected"
    assert current_mode(FLAG) == "off"


def test_only_the_requester_withdraws_and_a_stale_request_expires(world):
    ch = rollout.request_change(world["db"], world["p1"], FLAG, None, "enforce", "Everyone is ready")["change"]
    with pytest.raises(NotFoundException if False else ForbiddenException):
        rollout.withdraw_change(world["db"], world["p2"], ch["id"])
    assert rollout.withdraw_change(world["db"], world["p1"], ch["id"])["state"] == "withdrawn"
    ch2 = rollout.request_change(world["db"], world["p1"], FLAG, None, "enforce", "Everyone is ready again")["change"]
    row = world["db"].get(rollout.RolloutChange, ch2["id"])
    from datetime import timedelta

    row.requested_at = row.requested_at - timedelta(days=rollout.CHANGE_EXPIRY_DAYS + 1)
    world["db"].commit()
    with pytest.raises(ConflictException) as e:
        rollout.confirm_change(world["db"], world["p2"], ch2["id"], approve=True, reason=None)
    assert e.value.error_code == "ROLLOUT_EXPIRED" and current_mode(FLAG) == "off"


def test_only_one_request_waits_at_a_time(world):
    rollout.request_change(world["db"], world["p1"], FLAG, None, "enforce", "First request")
    with pytest.raises(ConflictException) as e:
        rollout.request_change(world["db"], world["p2"], FLAG, None, "enforce", "Second request")
    assert e.value.error_code == "ROLLOUT_ALREADY_PENDING"


def test_off_to_audit_and_loosening_need_no_second_person(world):
    assert rollout.request_change(world["db"], world["p1"], FLAG, None, "audit", "Start counting")["state"] == "applied"
    assert current_mode(FLAG) == "audit"
    _enforce(world)
    assert rollout.request_change(world["db"], world["p1"], FLAG, None, "audit", "Too noisy, loosen")["state"] == "applied"
    assert current_mode(FLAG) == "audit"


def test_modes_are_validated(world):
    with pytest.raises(BadRequestException):
        rollout.request_change(world["db"], world["p1"], FLAG, None, "on", "Wrong kind of mode")
    with pytest.raises(BadRequestException):
        rollout.request_change(world["db"], world["p1"], FLAG, None, "enforce", "x")                       # reason too short
    with pytest.raises(NotFoundException):
        rollout.request_change(world["db"], world["p1"], "no.such.flag", None, "audit", "Unknown flag here")
    with pytest.raises(NotFoundException):
        rollout.request_change(world["db"], world["p1"], FLAG, 999999, "audit", "Unknown tenant here")
    with pytest.raises(ConflictException):
        rollout.request_change(world["db"], world["p1"], FLAG, None, "off", "Already off, no change")


def test_a_failed_second_factor_changes_nothing(world):
    def refuse():
        raise ForbiddenException("MFA code is wrong")

    with pytest.raises(ForbiddenException):
        rollout.request_change(world["db"], world["p1"], FLAG, None, "audit", "Start counting", before_change=refuse)
    assert current_mode(FLAG) == "off"
    assert world["db"].query(rollout.RolloutSetting).count() == 0


# ── emergency back to audit ──

def test_emergency_back_to_audit_is_immediate_for_everything_and_withdraws_what_waits(world):
    _enforce(world)
    _enforce(world, org=world["a"].id)
    rollout.request_change(world["db"], world["p1"], "tenant_period_close", None, "enforce", "Another flag waiting")
    pend = rollout.request_change(world["db"], world["p1"], FLAG, world["b"].id, "enforce", "Tenant B is next")
    assert current_mode(FLAG) == "enforce" and current_mode(FLAG, world["a"].id) == "enforce"
    out = rollout.back_to_audit(world["db"], world["p2"], FLAG, None, "Customers are being held wrongly")     # one person
    assert out["mode"] == "audit"
    assert current_mode(FLAG) == "audit" and current_mode(FLAG, world["a"].id) == "audit"
    assert world["db"].get(rollout.RolloutChange, pend["change"]["id"]).status == "withdrawn"
    assert current_mode("tenant_period_close") == "off"                                                      # other flags untouched


def test_emergency_back_to_audit_for_one_tenant_leaves_the_rest(world):
    _enforce(world)
    _enforce(world, org=world["a"].id)
    rollout.back_to_audit(world["db"], world["p1"], FLAG, world["a"].id, "Tenant A is being held wrongly")
    assert current_mode(FLAG, world["a"].id) == "audit" and current_mode(FLAG, world["b"].id) == "enforce"


def test_emergency_back_to_off_for_a_switch(world):
    _enforce(world, key="zoikosuite.outbox_recording")
    assert rollout.is_on("zoikosuite.outbox_recording", world["a"].id, False)
    assert rollout.back_to_audit(world["db"], world["p1"], "zoikosuite.outbox_recording", None, "Stop recording now")["mode"] == "off"
    assert not rollout.is_on("zoikosuite.outbox_recording", world["a"].id, False)


# ── switches (on/off) ──

def test_a_switch_uses_the_environment_until_the_database_says_otherwise(world):
    assert rollout.is_on("zoikosuite.outbox_recording", world["a"].id, False) is False
    assert rollout.is_on("zoikosuite.outbox_recording", world["a"].id, True) is True                          # environment fallback
    _enforce(world, key="zoikosuite.outbox_recording", org=world["a"].id)
    assert rollout.is_on("zoikosuite.outbox_recording", world["a"].id, False) is True
    assert rollout.is_on("zoikosuite.outbox_recording", world["b"].id, False) is False
    rollout.request_change(world["db"], world["p1"], "zoikosuite.outbox_recording", world["a"].id, "off", "Stop for tenant A")
    assert rollout.is_on("zoikosuite.outbox_recording", world["a"].id, True) is False                         # DB off beats env on


# ── audit ──

def test_every_step_is_audited_with_its_reason(world):
    ch = rollout.request_change(world["db"], world["p1"], FLAG, world["a"].id, "enforce", "Pilot tenant is ready")["change"]
    rollout.confirm_change(world["db"], world["p2"], ch["id"], approve=True, reason=None)
    rollout.back_to_audit(world["db"], world["p1"], FLAG, world["a"].id, "Pilot is being held wrongly")
    rows = world["db"].query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "rollout_flag").order_by(PlatformAuditLog.id).all()
    events = [(r.metadata_ or {}).get("event") for r in rows]
    assert events == ["requested", "confirmed", "emergency_back_to_audit"]
    assert rows[0].reason == "Pilot tenant is ready" and rows[1].actor_id == world["p2"].id
    assert rows[2].old_values == {"mode": "enforce"} and rows[2].new_values == {"mode": "audit"}
    assert all(r.organization_id == world["a"].id for r in rows)


# ── roles ──

def test_only_the_platform_administrator_changes_modes_and_signatory_and_auditor_read(world):
    db = world["db"]
    sig = _admin(db, "sig@x.example", PlatformRole.RELEASE_SIGNATORY)
    aud = _admin(db, "aud@x.example", PlatformRole.AUDITOR)
    pub = _admin(db, "pub@x.example", PlatformRole.TAX_PUBLISHER)
    ops = _admin(db, "ops@x.example", PlatformRole.SECURITY_OPERATOR)
    assert has_capability(world["p1"], "rollout.read") and has_capability(world["p1"], "rollout.manage")
    for u in (sig, aud):
        assert has_capability(u, "rollout.read") and not has_capability(u, "rollout.manage")
    for u in (pub, ops):
        assert not has_capability(u, "rollout.read") and not has_capability(u, "rollout.manage")
    tenant_admin = User(email="t@x.example", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=world["a"].id,
                        first_name="T", last_name="A", is_active=True, is_verified=True)
    assert not has_capability(tenant_admin, "rollout.read") and not has_capability(tenant_admin, "rollout.manage")


def test_233_several_organizations_are_one_change_each_and_still_need_a_second_administrator(world, monkeypatch):
    from app.modules.super_admin import rollout_router as r

    codes = []
    monkeypatch.setattr(r, "_step_up", lambda db, user, data: lambda: codes.append(data.code))
    db, a, b = world["db"], world["a"].id, world["b"].id
    ask = lambda **kw: r.set_flag("tenant_regime_migration", r.FlagSet(mode="on", reason="Both are ready", code="123456", **kw), db, world["p1"])  # noqa: E731
    out = ask(organization_ids=[a, b, a])
    assert codes == ["123456"] and out["state"] == "pending_confirmation" and [i["organization_id"] for i in out["items"]] == [a, b]
    assert rollout.stored_mode("tenant_regime_migration", a) is None                      # nothing is on yet
    first, second = (i["change"]["id"] for i in out["items"])
    with pytest.raises(ForbiddenException):
        rollout.confirm_change(db, world["p1"], first, approve=True, reason=None)
    rollout.confirm_change(db, world["p2"], first, approve=True, reason=None)
    rollout.confirm_change(db, world["p2"], second, approve=False, reason="Not ready yet")
    assert rollout.effective(db, "tenant_regime_migration", a)[0] == "on" and rollout.effective(db, "tenant_regime_migration", b)[0] == "off"
    again = ask(organization_ids=[a, b])                      # one is on already: the other one still goes ahead
    assert [i["state"] for i in again["items"]] == ["unchanged", "pending_confirmation"]
    with pytest.raises(BadRequestException):
        ask(organization_ids=[a], organization_id=b)


# ── console ──

def test_the_console_lists_every_flag_with_counts_and_overrides(world):
    from datetime import date

    from app.core.role_alignment import RoleAlignmentEvent

    db = world["db"]
    db.add(RoleAlignmentEvent(organization_id=world["a"].id, action=FLAG, role="hold", day=date.today(), would_refuse_count=4))
    db.commit()
    _enforce(world, org=world["a"].id)
    rollout.request_change(db, world["p1"], FLAG, None, "audit", "Count everywhere")
    pend = rollout.request_change(db, world["p1"], "approval_threshold.apply", None, "enforce", "Limits for everyone")
    out = rollout.console(db)
    flags = {f["key"]: f for f in out["flags"]}
    assert "tax_registration.checker" not in flags                     # always on where there is a Finance Approver (item 212)
    assert {"tenant_period_close", "approval_threshold.apply", "zoikosuite.outbox_recording",
            "tenant_regime_migration", "org_users.last_admin_guard"} <= set(flags)
    f = flags[FLAG]
    assert f["mode"] == "audit" and f["source"] == "global" and f["would_count"] == 4
    assert f["tenants"][0]["organization_id"] == world["a"].id and f["tenants"][0]["mode"] == "enforce" and f["tenants"][0]["would_count"] == 4
    assert flags["approval_threshold.apply"]["pending"][0]["id"] == pend["change"]["id"]
    assert flags["zoikosuite.outbox_recording"]["modes"] == ["off", "on"]
    assert all(f["default"] == "off" for f in out["flags"])                                       # every code default is OFF
    assert out["certification"] and all("managed_on" in c for c in out["certification"])          # linked, not changed here
    assert db.query(rollout.RolloutFlag).count() == len(rollout.REGISTRY)                         # the registry table is written


def test_the_registry_default_is_off_for_everything():
    assert all(d["default"] == "off" for d in rollout.REGISTRY.values())
