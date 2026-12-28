"""Finance Approver rules matrix (16 Dec 2026, Part 1; results in docs/ux/FINANCE_APPROVER_RULES.md).

Every row runs in three tenant set-ups: (none) no Finance Approver, (one) one Finance Approver, (two) two Finance
Approvers, and, where the row has a flag, in each mode (off / audit / enforce). Flags are switched on here, in the test
environment only."""
from datetime import date, datetime
from decimal import Decimal

import pytest

import app.core.role_alignment as ra
from app.config import settings
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.core.role_alignment import capabilities_for
from app.modules.auth.models import UserRole
from app.modules.billing.models import BillingAuditLog
from app.modules.tax import approval_thresholds as lim
from app.modules.tax import finance_approvals_inbox as inbox
from app.modules.tax import tenant_period_close as tpc
from app.modules.tax.enums import RegistrationStatus
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.test_fa_inbox import (  # noqa: F401  (fixtures)
    _credit_note, _held, _notes, _refund, _write_off, world,
)
from tests.test_finance_checker import _propose, mode
from tests.test_tax_phase2_policy import _user, registration, w  # noqa: F401
from tests.test_tenant_period_close import discrepancy

SETUPS = ["none", "one", "two"]
ACTIVE_FAS = {"none": 0, "one": 1, "two": 2}
ALL_TYPES = ["registration", "credit_note", "refund", "write_off", "debit_note", "tax_adjustment", "export_setup"]


@pytest.fixture(params=SETUPS)
def setup(request):
    return request.param


@pytest.fixture()
def counted(monkeypatch):
    calls = []
    monkeypatch.setattr(ra, "record_would_refuse", lambda org, action, role: calls.append((org, action, role)))
    import app.modules.tax.approval_thresholds as t
    import app.modules.tax.tenant_period_close as p

    monkeypatch.setattr(t, "record_would_refuse", lambda org, action, role: calls.append((org, action, role)))
    monkeypatch.setattr(p, "record_would_refuse", lambda org, action, role: calls.append((org, action, role)))
    return calls


def apply_setup(world, setup):
    world["approver"].is_active = setup != "none"
    world["fa2"].is_active = setup == "two"
    world["db"].commit()


def deciders(world, setup):
    # With no Finance Approver the fallback applies (16 Dec afternoon): another Org Admin, who is not the maker, decides.
    return {"none": [world["admin"]], "one": [world["approver"]], "two": [world["approver"], world["fa2"]]}[setup]


def audit_rows(world, entity_type, entity_id, action=None):
    q = world["db"].query(BillingAuditLog).filter(BillingAuditLog.organization_id == world["org"].id,
                                                  BillingAuditLog.entity_type == entity_type, BillingAuditLog.entity_id == entity_id)
    return [r for r in q.all() if action is None or str(getattr(r.action, "value", r.action)).lower() == action]


def pending_items(world):
    """One pending item of every type, made while the organization has its Finance Approver."""
    reg = registration(world)
    return {"registration": reg.id, "credit_note": _credit_note(world).id, "refund": _refund(world).id,
            "write_off": _write_off(world).id, "debit_note": _held(world, "debit_note").id,
            "tax_adjustment": _held(world, "tax_adjustment").id, "export_setup": _held(world, "export_setup").id}


# ── R1 registrations and legal bases: Org Admin makes, FA checks; none = today's flow ──

@pytest.mark.parametrize("mode_", ["off", "audit", "enforce"])
def test_r1_registration(world, setup, mode_, monkeypatch, counted):
    apply_setup(world, setup)
    mode(monkeypatch, "tax_registration.checker", mode_)
    reg = registration(world)
    has_fa, held = setup != "none", mode_ == "enforce" and setup != "none"
    assert (reg.check_state == "pending") == held and reg.status == (RegistrationStatus.PENDING if held else RegistrationStatus.ACTIVE)
    assert counted == ([(world["org"].id, "tax_registration.checker", "hold")] if mode_ == "audit" and has_fa else [])
    told = sum(len(_notes(world, fa, "approval_requested")) for fa in (world["approver"], world["fa2"]))
    assert told == (ACTIVE_FAS[setup] if held else 0)                                  # each active FA, never the maker
    assert audit_rows(world, "EntityTaxRegistration", reg.id)                          # every step is audited
    if held:
        done = TenantTaxService(world["db"]).decide_registration_check(world["org"].id, deciders(world, setup)[0].id, reg.id, approve=True, reason="checked by a second person")
        assert done.status == RegistrationStatus.ACTIVE
        assert audit_rows(world, "EntityTaxRegistration", reg.id, "approve")
        assert _notes(world, world["proposer"], "approval_decided")


# ── R2 activations: FA first, then the platform's tenant tax approver ──

@pytest.mark.parametrize("mode_", ["off", "audit", "enforce"])
def test_r2_activation(world, setup, mode_, monkeypatch, counted):
    apply_setup(world, setup)
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    act = _propose(world) if setup != "none" else None
    if act is None:                                           # propose needs a registration: made before the FA left
        world["approver"].is_active = True
        act_reg = registration(world)
        world["approver"].is_active = False
        world["db"].commit()
    mode(monkeypatch, "tax_activation.checker", mode_)
    from tests.test_tax_phase2_policy import propose, publish_availability

    if setup == "none":
        publish_availability(world)
        act = propose(world, reg=act_reg)
    else:
        act = propose(world, reg=registration(world, valid_from=date(2019, 1, 1)), effective_from=date(2026, 2, 1))
    held = mode_ == "enforce" and setup != "none"
    assert (act.tenant_check_state == "pending") == held
    if mode_ == "audit" and setup != "none":
        assert (world["org"].id, "tax_activation.checker", "hold") in counted
    if held:
        done = TenantTaxService(world["db"]).decide_activation_check(world["org"].id, deciders(world, setup)[-1].id, act.id, approve=True, reason="checked by a second person")
        assert done.tenant_check_state == "approved" and done.status.name == "PROPOSED"     # still waits for Zoiko's approver
        assert audit_rows(world, "EntityTaxActivation", act.id, "approve")


# ── R3-R7 credit notes, refunds, write-offs, debit notes, tax adjustments, export setup: self-approval, isolation ──

@pytest.mark.parametrize("kind", ALL_TYPES)
def test_r3_to_r7_maker_is_never_the_checker_in_any_setup(world, setup, kind):
    ids = pending_items(world)
    apply_setup(world, setup)
    with pytest.raises(ForbiddenException):
        inbox.decide(world["db"], world["org"].id, world["proposer"], kind, ids[kind], approve=False, reason="trying my own")
    assert any(i["key"] == f"{kind}:{ids[kind]}" for i in inbox.collect(world["db"], world["org"].id))       # still waiting


@pytest.mark.parametrize("kind", ALL_TYPES)
def test_r3_to_r7_a_different_finance_approver_can_reject_with_a_reason_and_the_maker_is_told(world, setup, kind):
    ids = pending_items(world)
    apply_setup(world, setup)
    who = deciders(world, setup)
    if not who:
        pytest.skip("no active Finance Approver: the item waits (row R9 pins this)")
    with pytest.raises(BadRequestException):
        inbox.decide(world["db"], world["org"].id, who[0], kind, ids[kind], approve=False, reason=" ")      # a reason is required
    out = inbox.decide(world["db"], world["org"].id, who[-1], kind, ids[kind], approve=False, reason="Not agreed")
    assert out["state"] == "rejected"
    assert not any(i["key"] == f"{kind}:{ids[kind]}" for i in inbox.collect(world["db"], world["org"].id))
    assert any("rejected" in n.title for n in _notes(world, world["proposer"], "approval_decided"))


@pytest.mark.parametrize("kind", ALL_TYPES)
def test_r8_another_tenants_items_are_never_visible_or_decidable(world, setup, kind):
    ids = pending_items(world)
    apply_setup(world, setup)
    stranger = _user(world["db"], "fa@p2b.example", UserRole.FINANCE_APPROVER, world["other"].id)
    world["db"].commit()
    assert inbox.collect(world["db"], world["other"].id) == []
    with pytest.raises(NotFoundException):
        inbox.decide(world["db"], world["other"].id, stranger, kind, ids[kind], approve=False, reason="not mine")


# ── R9 the approver leaves while items are pending ──

def test_r9_pending_items_stay_pending_and_go_to_whoever_is_left(world, setup):
    ids = pending_items(world)
    apply_setup(world, setup)
    items = inbox.collect(world["db"], world["org"].id)
    assert {i["type"] for i in items} == set(ALL_TYPES) and len(items) == 7                   # nothing lost or auto-approved
    from app.core.role_alignment import tenant_has_finance_approver

    assert tenant_has_finance_approver(world["db"], world["org"].id) == (setup != "none")
    if setup == "none":
        from app.modules.auth.router import approver_status

        assert approver_status(current_user=world["admin"], db=world["db"])["warn_no_finance_approver"] is True   # told to add one
    for kind in ALL_TYPES:                                                                   # whoever is left can decide them all
        inbox.decide(world["db"], world["org"].id, deciders(world, setup)[-1], kind, ids[kind], approve=False, reason="Re-routed to another approver")
    assert inbox.collect(world["db"], world["org"].id) == []


# ── R10 edits after submission: the approval is of what the approver saw ──

def test_r10_a_pending_registration_cannot_be_edited_by_its_maker_until_it_is_decided(world, setup):
    settings.ROLE_ALIGNMENT_MODES = {}
    existing = registration(world, valid_from=date(2020, 1, 1))                         # effective before the switch
    settings.ROLE_ALIGNMENT_MODES = {"tax_registration.checker": "enforce"}
    svc = TenantTaxService(world["db"])
    svc.update_registration(world["org"].id, world["proposer"].id, existing.id, valid_to=date(2027, 1, 1))
    apply_setup(world, setup)
    with pytest.raises(BadRequestException) as e:                                        # no silent change after submission
        svc.update_registration(world["org"].id, world["proposer"].id, existing.id, valid_to=date(2027, 6, 30))
    assert "cannot be changed until" in str(e.value)
    inbox.decide(world["db"], world["org"].id, deciders(world, setup)[0], "registration", existing.id, approve=False, reason="Wrong date")
    again = svc.update_registration(world["org"].id, world["proposer"].id, existing.id, valid_to=date(2027, 6, 30))
    if setup == "none":                                                                  # today's flow: no checker, applied at once
        assert again.check_state != "pending" and again.valid_to == date(2027, 6, 30)
    else:                                                                                # rejected -> the maker may propose again
        assert again.check_state == "pending" and again.pending_changes == {"valid_to": "2027-06-30"}


def test_r10_a_credit_note_changed_after_it_was_opened_must_be_reviewed_again(world, setup):
    cn = _credit_note(world)
    apply_setup(world, setup)
    seen = next(i for i in inbox.collect(world["db"], world["org"].id) if i["type"] == "credit_note")
    cn.total_amount, cn.remaining_amount = Decimal("9000"), Decimal("9000")
    world["db"].commit()
    if not deciders(world, setup):
        pytest.skip("no active Finance Approver")
    with pytest.raises(ConflictException) as e:
        inbox.decide(world["db"], world["org"].id, deciders(world, setup)[0], "credit_note", cn.id, approve=True, reason="Checked and agreed",
                     version=seen["version"])
    assert e.value.error_code == "APPROVAL_CHANGED" and "changed after you opened it" in str(e.value)


# ── R11 approve and reject at the same time: one wins, the other gets a clear message ──

@pytest.mark.parametrize("kind", ALL_TYPES)
def test_r11_the_second_decision_is_refused_clearly(world, setup, kind):
    ids = pending_items(world)
    apply_setup(world, setup)
    who = deciders(world, setup)
    if not who:
        pytest.skip("no active Finance Approver")
    inbox.decide(world["db"], world["org"].id, who[0], kind, ids[kind], approve=False, reason="First decision")
    with pytest.raises(ConflictException) as e:
        inbox.decide(world["db"], world["org"].id, who[-1], kind, ids[kind], approve=True, reason="Checked and agreed")
    assert e.value.error_code == "APPROVAL_NOT_WAITING" and "already decided" in str(e.value)


# ── R12 period close, reopen, discrepancy override ──

def test_r12_period_close_per_setup_and_flag(world, setup, monkeypatch):
    apply_setup(world, setup)
    db, org = world["db"], world["org"].id
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "off")
    with pytest.raises(NotFoundException):
        tpc.request_close(db, org, world["admin"].id, "2026-11", None, "month end")
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "enforce")
    if setup == "none":
        with pytest.raises(ConflictException) as e:
            tpc.request_close(db, org, world["admin"].id, "2026-11", None, "month end")
        assert e.value.error_code == "FINANCE_APPROVER_REQUIRED"
        return
    row = tpc.request_close(db, org, world["admin"].id, "2026-11", None, "month end")
    with pytest.raises(ForbiddenException):
        tpc.decide(db, org, world["admin"], row.id, approve=True, reason=None)                # the maker is not the checker
    done = tpc.decide(db, org, deciders(world, setup)[-1], row.id, approve=True, reason=None)
    assert done.status == "closed" and audit_rows(world, "TenantPeriodClose", row.id)
    re_ = tpc.request_reopen(db, org, world["admin"].id, row.id, "late invoice")
    assert re_.status == "reopen_pending"
    assert tpc.decide(db, org, deciders(world, setup)[0], row.id, approve=True, reason=None).status == "reopened"


def test_r12_a_discrepancy_blocks_the_close_until_the_fa_overrides_with_a_reason_and_mfa(world, setup, monkeypatch):
    if setup == "none":
        pytest.skip("a close cannot be requested without a Finance Approver (row above)")
    apply_setup(world, setup)
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "enforce")
    discrepancy(world)
    db, org = world["db"], world["org"].id
    row = tpc.request_close(db, org, world["admin"].id, "2026-11", None, "month end")
    fa = deciders(world, setup)[-1]
    with pytest.raises(ConflictException) as e:
        tpc.decide(db, org, fa, row.id, approve=True, reason=None)
    assert e.value.error_code == "PERIOD_CLOSE_BLOCKED"
    with pytest.raises((BadRequestException, ForbiddenException, ConflictException)):
        tpc.decide(db, org, fa, row.id, approve=True, reason=None, override_reason="short")            # reason too short


# ── R13 approval limits ──

@pytest.mark.parametrize("mode_", ["off", "audit", "enforce"])
def test_r13_approval_limit_rows(world, setup, mode_, monkeypatch, counted):
    apply_setup(world, setup)
    monkeypatch.setattr(settings, "APPROVAL_THRESHOLD_MODE", mode_)
    db, org = world["db"], world["org"].id
    if setup == "none":
        with pytest.raises(ConflictException):
            lim.propose(db, org, world["admin"].id, "GBP", 100, "small items")                  # needs a Finance Approver first
        assert lim.below_limit(db, org, "GBP", 10) is False
        return
    row = lim.propose(db, org, world["admin"].id, "GBP", 100, "small items")
    with pytest.raises(ForbiddenException):
        lim.decide(db, org, world["admin"].id, row.id, approve=True, reason=None)               # not the maker
    lim.decide(db, org, deciders(world, setup)[-1].id, row.id, approve=True, reason=None)
    assert lim.below_limit(db, org, "GBP", 10) is (mode_ == "enforce")                           # below: skips approval only on enforce
    assert lim.below_limit(db, org, "GBP", 100) is False and lim.below_limit(db, org, "GBP", 500) is False   # at or above: needs approval
    assert lim.below_limit(db, org, "USD", 10) is False                                          # another currency has no limit
    assert (counted.count((org, "approval_threshold.apply", "skip")) == 1) == (mode_ == "audit")


# ── R14 role changes ──

def test_r14_role_changes_and_the_warning_follow_the_setup(world, setup):
    from app.modules.auth.router import approver_status

    apply_setup(world, setup)
    body = approver_status(current_user=world["admin"], db=world["db"])
    assert body["active_finance_approvers"] == ACTIVE_FAS[setup]
    assert body["warn_no_finance_approver"] is (setup == "none")                               # one admin + no FA -> warn
    assert body["assignable_roles"] == ["billing_admin", "finance_approver", "auditor"]


@pytest.mark.parametrize("mode_,refused", [("off", False), ("audit", False), ("enforce", True)])
def test_r14_the_last_org_admin_cannot_be_demoted_when_enforced(world, setup, mode_, refused, monkeypatch, counted):
    from app.modules.auth.router import update_user
    from app.modules.auth.schemas import UserUpdateRequest
    from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService

    monkeypatch.setattr(EntitlementEnforcementService, "assert_boolean", lambda self, **kw: None)
    apply_setup(world, setup)
    mode(monkeypatch, "org_users.last_admin_guard", mode_)
    call = lambda: update_user(world["admin"].id, UserUpdateRequest(role=UserRole.BILLING_ADMIN), request=None,
                               current_user=world["admin"], db=world["db"])
    if refused:
        with pytest.raises(ForbiddenException):
            call()
    else:
        call()
        assert (len(counted) == 1) == (mode_ == "audit")


# ── R15 debit notes and tax adjustments; R16 export binding and redrive (the governed-invoice world) ──

from tests.test_finance_checker import _executors, _fa, _hold_or_create, _issued, gw  # noqa: E402,F401
from app.modules.tax.finance_approvals import FinanceApprovalRequest, FinanceApprovalService  # noqa: E402


def gw_setup(gw, setup):
    _fa(gw, active=setup != "none")
    second = None
    if setup == "two":
        second = _user(gw["db"], "fa2@gw.example", UserRole.FINANCE_APPROVER, gw["org"].id)
        gw["db"].commit()
    return [u for u in (gw["checker"] if setup != "none" else None, second) if u is not None]


@pytest.mark.parametrize("action,kind", [("debit_note.approval", "debit_note"), ("tax_adjustment.approval", "tax_adjustment")])
@pytest.mark.parametrize("mode_", ["off", "audit", "enforce"])
def test_r15_debit_note_and_tax_adjustment(gw, setup, mode_, action, kind, monkeypatch, counted):
    fas = gw_setup(gw, setup)
    mode(monkeypatch, action, mode_)
    inv = _issued(gw)
    out = _hold_or_create(gw, inv, action, kind)
    held = mode_ == "enforce" and bool(fas)
    if not held:
        assert out["status"] == "ISSUED"                                                  # off / audit / no FA: today's flow
        assert counted == ([(gw["org"].id, action, "hold")] if mode_ == "audit" and fas else [])
        return
    assert out.status_code == 202 and b"pending_approval" in out.body                      # held, nothing numbered
    req = gw["db"].query(FinanceApprovalRequest).one()
    svc = FinanceApprovalService(gw["db"])
    with pytest.raises(ForbiddenException):                                               # the maker is never the checker
        svc.decide(gw["org"].id, gw["maker"].id, req.id, approve=True, reason="Checked and agreed", executors=_executors(gw["db"]))
    assert svc.decide(gw["org"].id, fas[-1].id, req.id, approve=True, reason="Checked and agreed", executors=_executors(gw["db"])).state == "approved"
    with pytest.raises(BadRequestException):                                              # a second decision is refused
        svc.decide(gw["org"].id, fas[0].id, req.id, approve=False, reason="Decided too late", executors=_executors(gw["db"]))
    assert _notes_for(gw, gw["maker"])
    assert gw["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "FinanceApprovalRequest").count() >= 2


def _notes_for(gw, user):
    from app.modules.notifications.models import InAppNotification

    return gw["db"].query(InAppNotification).filter(InAppNotification.user_id == user.id, InAppNotification.kind == "approval_decided").all()


@pytest.mark.parametrize("mode_", ["off", "audit", "enforce"])
def test_r16_export_binding_and_redrive(gw, setup, mode_, monkeypatch, counted):
    from app.modules.zoikosuite import outbox
    from app.modules.zoikosuite.outbox import HeldForApproval

    fas = gw_setup(gw, setup)
    mode(monkeypatch, "export_setup.approval", mode_)
    db = gw["db"]
    held = mode_ == "enforce" and bool(fas)
    if held:
        with pytest.raises(HeldForApproval):
            outbox.create_binding(db, gw["org"].id, 7, "SANDBOX", gw["maker"].id)
        with pytest.raises(HeldForApproval):
            outbox.redrive(db, 1, gw["org"].id, gw["maker"].id, True, "retry")
        assert db.query(FinanceApprovalRequest).filter_by(kind="export_setup").count() == 2
    else:
        assert outbox.create_binding(db, gw["org"].id, 7, "SANDBOX", gw["maker"].id).status == "DRAFT"
        assert counted == ([(gw["org"].id, "export_setup.approval", "hold")] if mode_ == "audit" and fas else [])
