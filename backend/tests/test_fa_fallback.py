"""No Finance Approver: who decides (16 Dec 2026 afternoon, decisions 1, 2 and 5).

Credit notes, refunds, write-offs, debit notes, tax adjustments, export setup changes and held registrations can always be
decided: another Org Admin (not the maker) approves; a sole Org Admin may approve their own entry after confirming, recorded
in the audit as SINGLE_USER_SELF_APPROVED. Activations keep Zoiko's tenant tax approver. When the last Finance Approver
leaves, what waits is re-routed and the Org Admins are told. The direct assistant draft route never returns a 500."""
from datetime import date

import pytest

from app.config import settings
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException
from app.modules.auth.models import User, UserRole
from app.modules.auth.router import deactivate_user, update_user
from app.modules.auth.schemas import UserUpdateRequest
from app.modules.billing.models import BillingAuditLog, CreditNoteStatus, RefundStatus, WriteOffStatus
from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService
from app.modules.tax import approval_fallback as fb
from app.modules.tax import finance_approvals_inbox as inbox
from app.modules.tax.finance_approvals import FinanceApprovalService
from tests.test_fa_inbox import _credit_note, _held, _notes, _refund, _write_off, world  # noqa: F401
from tests.test_finance_checker import _propose, mode
from tests.test_tax_phase2_policy import _user, registration, w  # noqa: F401

MONEY = ["credit_note", "refund", "write_off"]


@pytest.fixture()
def nofa(world, monkeypatch):
    """The organization has no active Finance Approver, a billing admin who makes things and one Org Admin besides."""
    world["approver"].is_active = False
    world["fa2"].is_active = False
    world["db"].commit()
    monkeypatch.setattr(EntitlementEnforcementService, "assert_boolean", lambda self, **kw: None)
    return world


def _make(world, kind, creator="proposer"):
    return {"credit_note": lambda: _credit_note(world, creator=creator), "refund": lambda: _refund(world, creator=creator),
            "write_off": lambda: _write_off(world, creator=creator)}[kind]()


def _self_audit(world, entity_type, entity_id):
    rows = world["db"].query(BillingAuditLog).filter(BillingAuditLog.organization_id == world["org"].id,
                                                     BillingAuditLog.entity_type == entity_type,
                                                     BillingAuditLog.entity_id == entity_id).all()
    return [r for r in rows if (r.changes or {}).get("event") == fb.SELF_APPROVED]


# ── 1. another Org Admin approves ──

@pytest.mark.parametrize("kind", MONEY)
def test_another_org_admin_approves_money_items_when_there_is_no_finance_approver(nofa, kind):
    item = _make(nofa, kind)
    out = inbox.decide(nofa["db"], nofa["org"].id, nofa["admin"], kind, item.id, approve=True, reason="Checked and agreed")
    assert out["state"] == "approved"
    nofa["db"].refresh(item)
    assert item.status in (CreditNoteStatus.APPROVED, RefundStatus.APPROVED, WriteOffStatus.APPROVED)
    assert _self_audit(nofa, type(item).__name__, item.id) == []                 # a different person: no self-approval mark


@pytest.mark.parametrize("kind", ["debit_note", "tax_adjustment", "export_setup"])
def test_another_org_admin_decides_held_actions(nofa, kind):
    held = _held(nofa, kind)
    out = inbox.decide(nofa["db"], nofa["org"].id, nofa["admin"], kind, held.id, approve=False, reason="Not needed")
    assert out["state"] == "rejected"
    assert any("rejected" in n.title for n in _notes(nofa, nofa["proposer"], "approval_decided"))


def test_another_org_admin_decides_a_held_registration(nofa):
    nofa["approver"].is_active = True                      # made while a Finance Approver existed
    nofa["db"].commit()
    reg = registration(nofa, held=True)
    nofa["approver"].is_active = False
    nofa["db"].commit()
    out = inbox.decide(nofa["db"], nofa["org"].id, nofa["admin"], "registration", reg.id, approve=True, reason="Checked and agreed")
    assert out["state"] == "approved"


def test_only_an_org_admin_may_use_the_fallback_and_never_when_a_finance_approver_exists(nofa):
    org = nofa["org"].id
    fb.get_approver(nofa["db"], org, nofa["admin"])                                    # allowed
    for who in (nofa["proposer"],):
        with pytest.raises(ForbiddenException):
            fb.get_approver(nofa["db"], org, who)
    with pytest.raises(ForbiddenException):                                           # billing admin, even though not the maker
        inbox.decide(nofa["db"], org, nofa["proposer"], "refund", _make(nofa, "refund").id, approve=True, reason="Checked and agreed")
    nofa["approver"].is_active = True
    nofa["db"].commit()
    with pytest.raises(ForbiddenException):
        fb.get_approver(nofa["db"], org, nofa["admin"])                                # a Finance Approver exists: only they decide


def test_activations_and_period_items_are_not_decidable_by_the_fallback(nofa):
    r = fb.resolve(nofa["db"], nofa["org"].id, nofa["admin"], "activation", nofa["proposer"].id)
    assert r["can"] is False and "Zoiko's tax approver" in r["reason"]
    assert fb.resolve(nofa["db"], nofa["org"].id, nofa["admin"], "period_close", nofa["proposer"].id)["can"] is False


# ── the maker may not decide their own entry, unless they are the only admin ──

def test_an_org_admin_who_made_it_cannot_decide_it_when_another_admin_exists(nofa):
    _user(nofa["db"], "admin2@p2a.example", UserRole.ORG_ADMIN, nofa["org"].id)
    nofa["db"].commit()
    assert fb.active_org_admins(nofa["db"], nofa["org"].id) == 2
    cn = _credit_note(nofa, creator="admin")
    with pytest.raises(ForbiddenException):
        inbox.decide(nofa["db"], nofa["org"].id, nofa["admin"], "credit_note", cn.id, approve=True, reason="Checked and agreed", confirm_self=True)
    other = nofa["db"].query(User).filter_by(email="admin2@p2a.example").one()
    assert inbox.decide(nofa["db"], nofa["org"].id, other, "credit_note", cn.id, approve=True, reason="Checked and agreed")["state"] == "approved"


@pytest.fixture()
def single(nofa):
    """One Org Admin only (a second one, if present, is deactivated)."""
    for u in nofa["db"].query(User).filter(User.organization_id == nofa["org"].id, User.role == UserRole.ORG_ADMIN).all():
        u.is_active = u.id == nofa["admin"].id
    nofa["db"].commit()
    assert fb.active_org_admins(nofa["db"], nofa["org"].id) == 1
    return nofa


@pytest.mark.parametrize("kind", MONEY)
def test_the_only_admin_must_confirm_then_may_approve_their_own_entry_and_it_is_audited(single, kind):
    item = _make(single, kind, creator="admin")
    org, admin = single["org"].id, single["admin"]
    with pytest.raises(ConflictException) as e:
        inbox.decide(single["db"], org, admin, kind, item.id, approve=True, reason="Checked and agreed")
    assert e.value.error_code == "SELF_APPROVAL_CONFIRMATION_REQUIRED" and "You are the only admin. Approve your own entry?" in str(e.value)
    assert _self_audit(single, type(item).__name__, item.id) == []                     # nothing happened without the confirmation
    out = inbox.decide(single["db"], org, admin, kind, item.id, approve=True, reason="Checked and agreed", confirm_self=True)
    assert out["state"] == "approved"
    assert len(_self_audit(single, type(item).__name__, item.id)) == 1


def test_a_billing_admin_is_never_the_sole_admin_and_cannot_self_approve(single):
    item = _refund(single)                                                             # made by the billing admin
    with pytest.raises(ForbiddenException):
        inbox.decide(single["db"], single["org"].id, single["proposer"], "refund", item.id, approve=True, reason="Checked and agreed", confirm_self=True)


@pytest.mark.parametrize("kind", ["debit_note", "tax_adjustment", "export_setup"])
def test_the_only_admin_can_approve_a_held_action_of_their_own_after_confirming(single, kind):
    held = _held(single, kind, creator="admin")
    svc, org, admin = FinanceApprovalService(single["db"]), single["org"].id, single["admin"]
    ok = {kind: (lambda row: "done")}
    with pytest.raises(ConflictException):
        svc.decide(org, admin.id, held.id, approve=True, reason="Checked and agreed", executors=ok)
    row = svc.decide(org, admin.id, held.id, approve=True, reason="Checked and agreed", executors=ok, confirm_self=True)
    assert row.state == "approved" and row.result_ref == "done"
    assert len(_self_audit(single, "FinanceApprovalRequest", held.id)) == 1


def test_the_only_admin_can_reject_their_own_entry_so_a_correction_is_never_impossible(single):
    cn = _credit_note(single, creator="admin")
    out = inbox.decide(single["db"], single["org"].id, single["admin"], "credit_note", cn.id, approve=False, reason="Wrong amount")
    assert out["state"] == "rejected"


def test_the_inbox_tells_each_viewer_what_they_may_do_and_shows_the_banner(single):
    _make(single, "refund")                                                            # made by the billing admin
    own = _make(single, "credit_note", creator="admin")
    items = inbox.collect(single["db"], single["org"].id)
    shown = {i["type"]: i for i in inbox.view_for(items, single["admin"], single["db"], single["org"].id)}
    assert shown["refund"]["can_decide"] and shown["refund"]["decision_mode"] == "org_admin_fallback" and not shown["refund"]["needs_confirmation"]
    assert shown["credit_note"]["can_decide"] and shown["credit_note"]["needs_confirmation"]
    assert shown["credit_note"]["confirmation_question"] == "You are the only admin. Approve your own entry?"
    as_maker = {i["type"]: i for i in inbox.view_for(items, single["proposer"], single["db"], single["org"].id)}
    assert not as_maker["refund"]["can_decide"] and own
    banner = fb.banner_for(single["db"], single["org"].id, single["admin"], items)
    assert banner and "Add a Finance Approver" in banner["message"] and banner["sole_admin"] is True
    single["approver"].is_active = True
    single["db"].commit()
    assert fb.banner_for(single["db"], single["org"].id, single["admin"], items) is None
    again = {i["type"]: i for i in inbox.view_for(items, single["admin"], single["db"], single["org"].id)}
    assert not again["refund"]["can_decide"]                                           # a Finance Approver exists: only they decide


def test_org_admins_are_told_there_is_something_to_decide_when_there_is_no_finance_approver(nofa):
    _held(nofa, "debit_note")
    assert any("Needs your approval" in n.title for n in _notes(nofa, nofa["admin"], "approval_requested"))


# ── 2. the last Finance Approver leaves: what waits is re-routed and the Org Admins are told ──

def test_removing_the_last_finance_approver_reroutes_and_notifies(world, monkeypatch):
    monkeypatch.setattr(EntitlementEnforcementService, "assert_boolean", lambda self, **kw: None)
    db, org = world["db"], world["org"].id
    cn, rf, wo = _credit_note(world), _refund(world), _write_off(world)
    held = _held(world, "debit_note")
    mode(monkeypatch, "tax_activation.checker", "enforce")
    act = _propose(world)
    assert act.tenant_check_state == "pending"
    deactivate_user(world["fa2"].id, request=None, current_user=world["admin"], db=db)           # one left: nothing changes
    assert act.tenant_check_state == "pending" and _notes(world, world["admin"], "approval_requested") == []
    deactivate_user(world["approver"].id, request=None, current_user=world["admin"], db=db)      # the last one
    db.refresh(act)
    assert act.tenant_check_state is None                                                         # Zoiko's tenant tax approver now
    left = {i["type"] for i in inbox.collect(db, org)}
    assert {"credit_note", "refund", "write_off", "debit_note"} <= left                           # nothing lost
    told = [n for n in _notes(world, world["admin"], "approval_requested") if "last Finance Approver was removed" in n.title]
    assert len(told) == 1 and "only Org Admin" in told[0].body and "Zoiko's tax approver" in told[0].body
    assert any(r.changes and r.changes.get("event") == "REROUTED_NO_FINANCE_APPROVER"
               for r in db.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "EntityTaxActivation").all())
    assert inbox.decide(db, org, world["admin"], "credit_note", cn.id, approve=True, reason="Checked and agreed")["state"] == "approved"
    assert inbox.decide(db, org, world["admin"], "refund", rf.id, approve=False, reason="Not needed")["state"] == "rejected"
    assert inbox.decide(db, org, world["admin"], "debit_note", held.id, approve=False, reason="Not needed")["state"] == "rejected"


def test_moving_the_last_finance_approver_to_another_role_reroutes_too(world, monkeypatch):
    monkeypatch.setattr(EntitlementEnforcementService, "assert_boolean", lambda self, **kw: None)
    world["fa2"].is_active = False
    world["db"].commit()
    _refund(world)
    update_user(world["approver"].id, UserUpdateRequest(role=UserRole.BILLING_ADMIN), request=None, current_user=world["admin"], db=world["db"])
    assert any("last Finance Approver was removed" in n.title for n in _notes(world, world["admin"]))


def test_the_notice_names_another_org_admin_when_there_is_one(world, monkeypatch):
    monkeypatch.setattr(EntitlementEnforcementService, "assert_boolean", lambda self, **kw: None)
    world["fa2"].is_active = False
    world["db"].commit()
    second = _user(world["db"], "admin2@p2a.example", UserRole.ORG_ADMIN, world["org"].id)
    world["db"].commit()
    deactivate_user(world["approver"].id, request=None, current_user=world["admin"], db=world["db"])
    told = [n for n in _notes(world, second) if "last Finance Approver was removed" in n.title]
    assert told and "another Org Admin who did not request them" in told[0].body




# ── the activation review screen shows each registration and who approved it ──

def _held_registration(world):
    world["approver"].is_active = True
    world["db"].commit()
    reg = registration(world, held=True)
    assert reg.check_state == "pending"
    return reg


def test_activation_review_shows_the_registrations_and_who_approved_each(nofa, monkeypatch):
    from app.modules.tax.tenant_approvals import activation_view, registration_approved_by
    from app.modules.tax.tenant_tax_service import TenantTaxService

    db, org = nofa["db"], nofa["org"].id
    svc = TenantTaxService(db)
    r_fa = _held_registration(nofa)
    assert registration_approved_by(r_fa)["how"] == "waiting"
    svc.decide_registration_check(org, nofa["approver"].id, r_fa.id, approve=True, reason="checked by a second person")                 # by a Finance Approver
    assert registration_approved_by(r_fa)["how"] == "finance_approver"
    r_admin = _held_registration(nofa)
    nofa["approver"].is_active = False
    db.commit()
    svc.decide_registration_check(org, nofa["admin"].id, r_admin.id, approve=True, reason="checked by a second person")                 # no FA now: another Org Admin
    assert registration_approved_by(r_admin)["how"] == "org_admin"
    assert "Another Org Admin" in registration_approved_by(r_admin)["label"]
    nofa["approver"].is_active = True
    db.commit()
    r_self = svc.create_registration(org, nofa["admin"].id, seller_entity_id=nofa["entity"].id, jurisdiction_id=nofa["gb"].id,
                                     tax_type_id=nofa["vat"].id, registration_number="GB987654321", valid_from=date(2020, 1, 1))
    assert r_self.check_state == "pending"                                                         # the only admin made it
    nofa["approver"].is_active = False
    db.commit()
    with pytest.raises(ConflictException):
        svc.decide_registration_check(org, nofa["admin"].id, r_self.id, approve=True, reason="checked by a second person")
    svc.decide_registration_check(org, nofa["admin"].id, r_self.id, approve=True, confirm_self=True, reason="checked by a second person")
    assert registration_approved_by(r_self)["how"] == "single_user_self_approved"
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    r_none = registration(nofa)                                                                    # no check was applied
    assert registration_approved_by(r_none)["how"] == "no_check"

    mode(monkeypatch, "tax_activation.checker", "off")
    act = _propose(nofa)
    view = activation_view(db, act)
    labels = {v["approved_by"]["how"] for v in view["registrations"]}
    assert {"finance_approver", "org_admin", "single_user_self_approved", "no_check"} <= labels
    assert all("label" in v["approved_by"] for v in view["registrations"])


# ── the Approvals page says who decides, by situation (shown even when nothing waits) ──

def test_the_situation_names_who_decides_in_each_of_the_three_cases(nofa):
    db, org = nofa["db"], nofa["org"].id
    _user(db, "admin2-sit@p2a.example", UserRole.ORG_ADMIN, org)
    db.commit()
    assert fb.active_org_admins(db, org) == 2
    two = fb.situation_for(db, org, nofa["admin"])
    assert two["mode"] == "org_admins" and not two["has_finance_approver"] and two["link"] == "/organization-admin/users"
    for u in db.query(User).filter(User.organization_id == org, User.role == UserRole.ORG_ADMIN).all():
        u.is_active = u.id == nofa["admin"].id
    db.commit()
    assert fb.situation_for(db, org, nofa["admin"])["mode"] == "sole_admin"
    nofa["approver"].is_active = True
    db.commit()
    with_fa = fb.situation_for(db, org, nofa["admin"])
    assert with_fa["mode"] == "finance_approver" and with_fa["has_finance_approver"]
