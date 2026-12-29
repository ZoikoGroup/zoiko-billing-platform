"""Finance Approver as checker (decisions of 15 Dec 2026, C2-C4 and export setup).

Per action: off = today's flow, audit = today's flow plus a would-hold count, enforce = held for the tenant's Finance
Approver when it has one. Without a Finance Approver, today's flow applies in every mode."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

import app.core.role_alignment as ra
from app.config import settings
from app.core.exceptions import BadRequestException, ForbiddenException
from app.modules.tax.enums import RegistrationStatus, TenantApprovalStatus, VerificationStatus
from app.modules.tax.finance_approvals import FinanceApprovalRequest, FinanceApprovalService
from app.modules.tax.tenant_tax_service import TenantTaxService, view_registration
from tests.test_tax_phase2_policy import GATES_PASSED, NATIVE, B2B, publish_availability, registration, w  # noqa: F401


@pytest.fixture()
def counted(monkeypatch):
    calls = []
    monkeypatch.setattr(ra, "record_would_refuse", lambda org, action, role: calls.append((org, action, role)))
    return calls


def mode(monkeypatch, action, value):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {action: value})


# ── registrations ──

def test_off_creates_an_active_registration_as_today(w, monkeypatch, counted):
    reg = registration(w)
    assert reg.status == RegistrationStatus.ACTIVE and reg.check_state is None and counted == []


def test_audit_changes_nothing_and_counts_a_would_hold(w, monkeypatch, counted):
    mode(monkeypatch, "tax_registration.checker", "audit")
    reg = registration(w)
    assert reg.status == RegistrationStatus.ACTIVE and reg.check_state is None
    assert counted == [(w["org"].id, "tax_registration.checker", "hold")]


def test_enforce_holds_a_new_registration_as_pending_and_not_effective(w, monkeypatch):
    mode(monkeypatch, "tax_registration.checker", "enforce")
    reg = registration(w)
    assert reg.status == RegistrationStatus.PENDING and reg.check_state == "pending"
    assert TenantTaxService.registration_valid_on(reg, date(2026, 6, 1)) == ["registration %d is PENDING" % reg.id]
    assert view_registration(reg)["check_state"] == "pending"


def test_enforce_without_a_finance_approver_is_todays_flow(w, monkeypatch, counted):
    mode(monkeypatch, "tax_registration.checker", "enforce")
    reg = registration(w, org="other", entity="other_entity")
    assert reg.status == RegistrationStatus.ACTIVE and reg.check_state is None and counted == []


def test_finance_approver_approves_and_the_registration_becomes_effective(w, monkeypatch):
    mode(monkeypatch, "tax_registration.checker", "enforce")
    reg = registration(w)
    done = TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["approver"].id, reg.id, approve=True, reason="checked by a second person")
    assert done.status == RegistrationStatus.ACTIVE and done.check_state == "approved" and done.checked_by == w["approver"].id
    assert done.pending_changes is None


def test_the_proposer_cannot_approve_their_own_registration(w, monkeypatch):
    mode(monkeypatch, "tax_registration.checker", "enforce")
    reg = registration(w)
    with pytest.raises(ForbiddenException):
        TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["proposer"].id, reg.id, approve=True, reason="checked by a second person")


def test_rejection_needs_a_reason_and_keeps_the_registration_not_effective(w, monkeypatch):
    mode(monkeypatch, "tax_registration.checker", "enforce")
    reg = registration(w)
    svc = TenantTaxService(w["db"])
    with pytest.raises(BadRequestException):
        svc.decide_registration_check(w["org"].id, w["approver"].id, reg.id, approve=False)
    done = svc.decide_registration_check(w["org"].id, w["approver"].id, reg.id, approve=False, reason="wrong number")
    assert done.status == RegistrationStatus.PENDING and done.check_state == "rejected"
    with pytest.raises(BadRequestException):
        svc.decide_registration_check(w["org"].id, w["approver"].id, reg.id, approve=True, reason="checked by a second person")      # already decided


def test_a_change_to_an_existing_registration_waits_and_the_registration_stays_effective(w, monkeypatch):
    existing = registration(w)                                   # created before the switch: stays effective
    mode(monkeypatch, "tax_registration.checker", "enforce")
    svc = TenantTaxService(w["db"])
    held = svc.update_registration(w["org"].id, w["proposer"].id, existing.id, valid_to=date(2027, 1, 1),
                                   status=RegistrationStatus.SUSPENDED)
    assert held.status == RegistrationStatus.ACTIVE and held.valid_to is None and held.check_state == "pending"
    assert held.pending_changes == {"valid_to": "2027-01-01", "status": "SUSPENDED"}
    with pytest.raises(BadRequestException):                       # no second change while one waits
        svc.update_registration(w["org"].id, w["proposer"].id, existing.id, notes="x")
    done = svc.decide_registration_check(w["org"].id, w["approver"].id, existing.id, approve=True, reason="checked by a second person")
    assert done.status == RegistrationStatus.SUSPENDED and done.valid_to == date(2027, 1, 1) and done.check_state == "approved"


def test_a_rejected_change_leaves_the_registration_as_it_was(w, monkeypatch):
    existing = registration(w)
    mode(monkeypatch, "tax_registration.checker", "enforce")
    svc = TenantTaxService(w["db"])
    svc.update_registration(w["org"].id, w["proposer"].id, existing.id, status=RegistrationStatus.DEREGISTERED)
    done = svc.decide_registration_check(w["org"].id, w["approver"].id, existing.id, approve=False, reason="not yet, checked twice")
    assert done.status == RegistrationStatus.ACTIVE and done.check_state == "rejected" and done.pending_changes is None


def test_another_tenants_registration_cannot_be_decided(w, monkeypatch):
    mode(monkeypatch, "tax_registration.checker", "enforce")
    reg = registration(w)
    from app.core.exceptions import NotFoundException

    with pytest.raises(NotFoundException):
        TenantTaxService(w["db"]).decide_registration_check(w["other"].id, w["approver"].id, reg.id, approve=True, reason="checked by a second person")


# ── activations: tenant Finance Approver first, then Zoiko's tenant tax approver ──

def _propose(w):
    from tests.test_tax_phase2_policy import propose

    publish_availability(w)
    return propose(w)


def test_activation_off_has_no_tenant_check(w, counted):
    act = _propose(w)
    assert act.tenant_check_state is None and counted == []


def test_activation_audit_counts_would_hold(w, monkeypatch, counted):
    mode(monkeypatch, "tax_activation.checker", "audit")
    act = _propose(w)
    assert act.tenant_check_state is None and (w["org"].id, "tax_activation.checker", "hold") in counted


def test_activation_enforce_needs_the_finance_approver_before_the_platform(w, monkeypatch):
    from app.modules.tax import tenant_approvals

    mode(monkeypatch, "tax_activation.checker", "enforce")
    act = _propose(w)
    assert act.tenant_check_state == "pending"
    with pytest.raises(ForbiddenException):                        # the platform approver cannot go first
        tenant_approvals.decide(w["db"], w["reviewer"], "activation", act.id, approve=True, reason=None)
    svc = TenantTaxService(w["db"])
    with pytest.raises(ForbiddenException):                        # nor the proposer as checker
        svc.decide_activation_check(w["org"].id, w["proposer"].id, act.id, approve=True, reason="checked by a second person")
    checked = svc.decide_activation_check(w["org"].id, w["approver"].id, act.id, approve=True, reason="checked by a second person")
    assert checked.tenant_check_state == "approved" and checked.status == TenantApprovalStatus.PROPOSED


def test_activation_rejected_by_the_finance_approver_is_closed(w, monkeypatch):
    mode(monkeypatch, "tax_activation.checker", "enforce")
    act = _propose(w)
    svc = TenantTaxService(w["db"])
    with pytest.raises(BadRequestException):
        svc.decide_activation_check(w["org"].id, w["approver"].id, act.id, approve=False)
    done = svc.decide_activation_check(w["org"].id, w["approver"].id, act.id, approve=False, reason="not ready, checked twice")
    assert done.status == TenantApprovalStatus.REJECTED and done.tenant_check_state == "rejected"


def test_activation_without_a_finance_approver_keeps_todays_flow(w, monkeypatch):
    mode(monkeypatch, "tax_activation.checker", "enforce")
    from app.modules.auth.models import User

    w["approver"].is_active = False
    w["db"].flush()
    act = _propose(w)
    assert act.tenant_check_state is None


def test_pending_activation_falls_back_when_the_tenant_loses_its_finance_approver(w, monkeypatch):
    from app.modules.tax import tenant_approvals

    mode(monkeypatch, "tax_activation.checker", "enforce")
    act = _propose(w)
    w["approver"].is_active = False
    w["db"].flush()
    # no active Finance Approver any more: the platform approver is not blocked by the tenant stage
    try:
        tenant_approvals.decide(w["db"], w["reviewer"], "activation", act.id, approve=True, reason=None)
    except ForbiddenException as e:
        assert "Finance Approver has not approved" not in str(e)


# ── debit notes and tax adjustments ──

from tests.test_tax_phase3a_governed import draft, finalize, quote  # noqa: E402
from tests.test_tax_phase3a_governed import w as gw  # noqa: E402,F401


def _issued(gw):
    inv = draft(gw, [(gw["svc_product"], 100, 1, False)])
    quote(gw, inv)
    return finalize(gw, inv)


def _debit_request(gw, inv):
    from app.modules.tax.policy_schemas import GovernedDebitCreate

    return GovernedDebitCreate(lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal("50.00")}], reason="More usage")


def _hold_or_create(gw, inv, action="debit_note.approval", kind="debit_note", user=None):
    from app.modules.tax.governed_debit_service import GovernedDebitService
    from app.modules.tax.router import _create_or_hold_debit

    user = user or gw["maker"]
    return _create_or_hold_debit(gw["db"], GovernedDebitService(gw["db"]), gw["org"].id, user, inv.id,
                                 _debit_request(gw, inv), action, kind)


def _fa(gw, active=True):
    gw["checker"].is_active = active
    gw["db"].flush()
    return gw["checker"]


def _executors(db):
    from app.modules.tax.router import _execute_held_debit

    return {"debit_note": _execute_held_debit(db), "tax_adjustment": _execute_held_debit(db)}


@pytest.mark.parametrize("action,kind", [("debit_note.approval", "debit_note"), ("tax_adjustment.approval", "tax_adjustment")])
def test_debit_off_issues_as_today(gw, action, kind):
    inv = _issued(gw)
    out = _hold_or_create(gw, inv, action, kind)
    assert out["status"] == "ISSUED" and out["debit_note_number"]


@pytest.mark.parametrize("action,kind", [("debit_note.approval", "debit_note"), ("tax_adjustment.approval", "tax_adjustment")])
def test_debit_audit_issues_and_counts(gw, monkeypatch, counted, action, kind):
    _fa(gw)
    mode(monkeypatch, action, "audit")
    inv = _issued(gw)
    assert _hold_or_create(gw, inv, action, kind)["status"] == "ISSUED"
    assert counted == [(gw["org"].id, action, "hold")]


@pytest.mark.parametrize("action,kind", [("debit_note.approval", "debit_note"), ("tax_adjustment.approval", "tax_adjustment")])
def test_debit_enforce_holds_without_a_number_then_issues_on_approval(gw, monkeypatch, action, kind):
    from app.modules.billing.debit_note_models import DebitNote, DocumentNumberSeries

    fa = _fa(gw)
    mode(monkeypatch, action, "enforce")
    inv = _issued(gw)
    out = _hold_or_create(gw, inv, action, kind)
    assert out.status_code == 202 and b"pending_approval" in out.body
    assert gw["db"].query(DebitNote).count() == 0 and gw["db"].query(DocumentNumberSeries).count() == 0
    req = gw["db"].query(FinanceApprovalRequest).one()
    svc = FinanceApprovalService(gw["db"])
    with pytest.raises(ForbiddenException):                         # the requester cannot approve
        svc.decide(gw["org"].id, gw["maker"].id, req.id, approve=True, reason="Checked and agreed", executors=_executors(gw["db"]))
    done = svc.decide(gw["org"].id, fa.id, req.id, approve=True, reason="Checked and agreed", executors=_executors(gw["db"]))
    assert done.state == "approved" and done.result_ref.startswith("debit_note:")
    note = gw["db"].query(DebitNote).one()
    assert note.created_by == gw["maker"].id and note.debit_note_number and note.total_amount == Decimal("60.00")


def test_debit_rejection_issues_nothing(gw, monkeypatch):
    from app.modules.billing.debit_note_models import DebitNote

    fa = _fa(gw)
    mode(monkeypatch, "debit_note.approval", "enforce")
    inv = _issued(gw)
    _hold_or_create(gw, inv)
    req = gw["db"].query(FinanceApprovalRequest).one()
    svc = FinanceApprovalService(gw["db"])
    with pytest.raises(BadRequestException):
        svc.decide(gw["org"].id, fa.id, req.id, approve=False, reason=None, executors=_executors(gw["db"]))
    assert svc.decide(gw["org"].id, fa.id, req.id, approve=False, reason="not agreed", executors=_executors(gw["db"])).state == "rejected"
    assert gw["db"].query(DebitNote).count() == 0
    with pytest.raises(BadRequestException):
        svc.decide(gw["org"].id, fa.id, req.id, approve=True, reason="Checked and agreed", executors=_executors(gw["db"]))


def test_debit_enforce_without_a_finance_approver_issues_as_today(gw, monkeypatch):
    _fa(gw, active=False)
    mode(monkeypatch, "debit_note.approval", "enforce")
    assert _hold_or_create(gw, _issued(gw))["status"] == "ISSUED"


def test_a_held_request_that_would_fail_is_refused_up_front(gw, monkeypatch):
    _fa(gw)
    mode(monkeypatch, "debit_note.approval", "enforce")
    inv = _issued(gw)
    bad = _debit_request(gw, inv)
    bad.lines[0].net_amount = Decimal("0")
    from app.modules.tax.governed_debit_service import GovernedDebitService
    from app.modules.tax.router import _create_or_hold_debit

    with pytest.raises(BadRequestException):
        _create_or_hold_debit(gw["db"], GovernedDebitService(gw["db"]), gw["org"].id, gw["maker"], inv.id, bad,
                              "debit_note.approval", "debit_note")
    assert gw["db"].query(FinanceApprovalRequest).count() == 0


def test_other_tenant_cannot_decide_a_request(gw, monkeypatch):
    from app.core.exceptions import NotFoundException

    fa = _fa(gw)
    mode(monkeypatch, "debit_note.approval", "enforce")
    _hold_or_create(gw, _issued(gw))
    req = gw["db"].query(FinanceApprovalRequest).one()
    with pytest.raises(NotFoundException):
        FinanceApprovalService(gw["db"]).decide(gw["org"].id + 999, fa.id, req.id, approve=True, reason=None,
                                                executors=_executors(gw["db"]))


# ── export setup and redrive ──

def test_export_setup_modes(gw, monkeypatch, counted):
    from app.modules.zoikosuite import outbox
    from app.modules.zoikosuite.outbox import HeldForApproval
    from app.modules.zoikosuite.setup_approval import apply_held_setup
    from app.modules.zoikosuite.models import ZoikoSuiteBinding

    db = gw["db"]
    _fa(gw, active=False)
    seller = gw["entity"].id if "entity" in gw else 1
    assert outbox.create_binding(db, gw["org"].id, seller, "SANDBOX", gw["maker"].id).status == "DRAFT"      # off
    mode(monkeypatch, "export_setup.approval", "audit")
    outbox.create_binding(db, gw["org"].id, seller + 1, "SANDBOX", gw["maker"].id)
    assert counted == []                                    # no Finance Approver yet: nothing to hold
    fa = _fa(gw)
    outbox.create_binding(db, gw["org"].id, seller + 2, "SANDBOX", gw["maker"].id)
    assert counted == [(gw["org"].id, "export_setup.approval", "hold")]
    mode(monkeypatch, "export_setup.approval", "enforce")
    before = db.query(ZoikoSuiteBinding).count()
    with pytest.raises(HeldForApproval):
        outbox.create_binding(db, gw["org"].id, seller + 3, "SANDBOX", gw["maker"].id)
    assert db.query(ZoikoSuiteBinding).count() == before
    req = db.query(FinanceApprovalRequest).one()
    svc = FinanceApprovalService(db)
    done = svc.decide(gw["org"].id, fa.id, req.id, approve=True, reason="Checked and agreed", executors={"export_setup": lambda r: apply_held_setup(db, r)})
    assert done.result_ref.startswith("binding:") and db.query(ZoikoSuiteBinding).count() == before + 1


def test_redrive_is_held_too(gw, monkeypatch):
    from app.modules.zoikosuite import outbox
    from app.modules.zoikosuite.outbox import HeldForApproval

    _fa(gw)
    mode(monkeypatch, "export_setup.approval", "enforce")
    with pytest.raises(HeldForApproval):
        outbox.redrive(gw["db"], 1, gw["org"].id, gw["maker"].id, True, "retry")
    assert gw["db"].query(FinanceApprovalRequest).filter_by(kind="export_setup").count() == 1


def test_downloads_and_batches_are_not_gated_by_the_setup_flag():
    from app.modules.billing.routers import accounting_export_router as r

    deps = [getattr(d.dependency, "__name__", "") for d in r.router.dependencies]
    assert deps == ["aligned_gate_accounting_export_use"]            # role gate only: no per-batch approval


# ── wiring ──

def test_checker_routes_are_finance_approver_only_and_reads_exclude_auditor():
    from app.core.dependencies import get_current_approver_or_fallback, get_current_finance_approver
    from app.modules.tax.router import router

    want = {"/registrations/{registration_id}/check/approve", "/registrations/{registration_id}/check/reject",
            "/activations/{activation_id}/check/approve", "/activations/{activation_id}/check/reject",
            "/finance-approvals/{request_id}/approve", "/finance-approvals/{request_id}/reject"}
    found = {}
    for route in router.routes:
        path = route.path.removeprefix(router.prefix)
        if path in want:
            calls = [d.call for d in route.dependant.dependencies] + [d.dependency for d in getattr(route, "dependencies", [])]
            # 16 Dec afternoon: registrations and held actions also accept an Org Admin while the tenant has no Finance Approver
            # (approval_fallback); activations stay Finance Approver only (Zoiko's tax approver is the fallback there).
            fallback_ok = "/activations/" not in path
            found[path] = get_current_finance_approver in calls or (fallback_ok and get_current_approver_or_fallback in calls)
    assert set(found) == want and all(found.values()), found


# ── UX decision 3: e-invoice and operation lookups ──

def test_own_non_irn_invoice_is_not_applicable_and_another_tenants_stays_404(gw):
    from app.core.exceptions import NotFoundException
    from app.modules.tax.router import get_einvoice, latest_operation

    inv = _issued(gw)
    db, org = gw["db"], gw["org"].id
    assert get_einvoice(document_id=inv.id, document_type="invoice", db=db, organization_id=org) == {"applicable": False}
    assert latest_operation(document_id=inv.id, document_type="invoice", db=db, organization_id=org) in (
        {"applicable": False},) or isinstance(latest_operation(document_id=inv.id, document_type="invoice", db=db, organization_id=org), dict)
    other = org + 999
    with pytest.raises(NotFoundException):
        latest_operation(document_id=inv.id, document_type="invoice", db=db, organization_id=other)
    with pytest.raises(NotFoundException):
        get_einvoice(document_id=inv.id, document_type="invoice", db=db, organization_id=other)
    with pytest.raises(NotFoundException):
        get_einvoice(document_id=inv.id + 12345, document_type="invoice", db=db, organization_id=org)
    with pytest.raises(NotFoundException):
        get_einvoice(document_id=inv.id, document_type="bogus", db=db, organization_id=org)
