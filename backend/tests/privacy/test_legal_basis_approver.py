"""R2-3: legal-basis approval moves to Zoiko's tenant_tax_approver (P1-5 follow-up).

Same pattern as activations and regime changes (P0-9): the tenant proposes; a
Super Admin tenant_tax_approver decides with MFA step-up; the organization comes
from the legal-basis record; the proposer cannot decide; a redacted view; audit
in the tenant log and the platform trail; counts on the compliance dashboard.
A basis proposed before the change is just a PROPOSED row, so it stays decidable."""
import json
from datetime import date

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole, UserRole
from app.modules.billing.models import BillingAuditLog
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from app.modules.tax.enums import TenantApprovalStatus
from app.modules.tax.models import EntityTaxLegalBasis
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_tax_phase3a_reports_access import _tenant_user
from tests.test_tax_phase3a_governed import build_world

T = "/api/v1/tax"
SA = "/api/v1/super-admin"


@pytest.fixture(autouse=True)
def _no_step_up(request, monkeypatch):
    if "step_up" not in request.node.name:
        monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


@pytest.fixture()
def w(db_session):
    w = build_world(db_session, org_code="R23")
    w["tta"] = make_super_admin(db_session, "tta@r23.example", PlatformRole.TENANT_TAX_APPROVER)
    w["admin"] = _tenant_user(db_session, w["org"], UserRole.ORG_ADMIN, "admin@r23.example")
    return w


def _basis(w, **kw):
    return TenantTaxService(w["db"]).propose_legal_basis(
        w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, jurisdiction_id=w["gb"].id,
        tax_type_id=w["vat"].id, legal_basis="Non-established taxable person, VATA 1994 Sch 1A",
        evidence_ref="SECRET-DMS-1", valid_from=date(2025, 1, 1), **kw)


def _status(db, basis):
    db.refresh(basis)
    return basis.status


# -- who may decide ---------------------------------------------------------

def test_the_tenant_tax_approver_decides_and_the_org_comes_from_the_record(db_session, client_for, w):
    basis = _basis(w)
    assert w["tta"].organization_id is None
    r = client_for(w["tta"]).post(f"{T}/legal-bases/{basis.id}/approve", json={"reason": "checked and agreed"})
    assert r.status_code == 200, r.text
    assert _status(db_session, basis) == TenantApprovalStatus.APPROVED and basis.approved_by == w["tta"].id
    other = _basis(w)
    r = client_for(w["tta"]).post(f"{T}/legal-bases/{other.id}/reject", json={"reason": "weak basis"})
    assert r.status_code == 200 and r.json()["status"] == "REJECTED"


@pytest.mark.parametrize("who", ["finance_approver", "org_admin", "billing_admin", "platform_administrator",
                                 "tax_publisher", "tax_reviewer", "auditor", "release_signatory"])
def test_everyone_else_is_refused_and_nothing_changes(db_session, client_for, w, who):
    basis = _basis(w)
    if who == "finance_approver":
        user = w["checker"]                                    # the old decider
    elif who in ("org_admin", "billing_admin"):
        user = w["admin"] if who == "org_admin" else w["maker"]
    else:
        user = make_super_admin(db_session, f"{who}@r23.example", PlatformRole(who))
    c = client_for(user)
    for verb in ("approve", "reject"):
        assert c.post(f"{T}/legal-bases/{basis.id}/{verb}", json={}).status_code == 403, (who, verb)
    assert c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}").status_code == 403
    assert _status(db_session, basis) == TenantApprovalStatus.PROPOSED


def test_the_approver_cannot_decide_their_own_proposal(db_session, client_for, w):
    basis = _basis(w)
    basis.recorded_by = w["tta"].id
    db_session.commit()
    r = client_for(w["tta"]).post(f"{T}/legal-bases/{basis.id}/approve", json={"reason": "checked and agreed"})
    assert r.status_code == 403 and "proposed" in r.text
    assert _status(db_session, basis) == TenantApprovalStatus.PROPOSED
    item = client_for(w["tta"]).get(f"{SA}/tenant-tax-approvals").json()["items"][0]
    assert item["kind"] == "legal_basis" and item["can_decide"] is False and item["reason_if_not"]


def test_a_different_approver_may_decide_it(db_session, client_for, w):
    basis = _basis(w)
    second = make_super_admin(db_session, "tta2@r23.example", PlatformRole.TENANT_TAX_APPROVER)
    assert client_for(second).post(f"{T}/legal-bases/{basis.id}/approve", json={"reason": "checked and agreed"}).status_code == 200


# -- tenant isolation -------------------------------------------------------

def test_other_tenants_cannot_see_or_decide_and_the_decision_stays_in_the_record_org(db_session, client_for, w):
    basis = _basis(w)
    other_org = make_organization(db_session, code="R23X", name="Other")
    stranger = _tenant_user(db_session, other_org, UserRole.FINANCE_APPROVER, "fa@r23x.example")
    c = client_for(stranger)
    assert c.get(f"{T}/legal-bases").json()["items"] == []
    assert c.post(f"{T}/legal-bases/{basis.id}/approve", json={"reason": "checked and agreed"}).status_code == 403
    assert c.post(f"{T}/legal-bases/{basis.id}/withdraw").status_code in (403, 404)
    assert _status(db_session, basis) == TenantApprovalStatus.PROPOSED
    assert client_for(w["tta"]).post(f"{T}/legal-bases/{basis.id}/approve", json={"reason": "checked and agreed"}).status_code == 200
    assert client_for(stranger).get(f"{T}/legal-bases").json()["items"] == []
    log = db_session.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "EntityTaxLegalBasis",
                                                   BillingAuditLog.actor_id == w["tta"].id).all()
    assert log and {r.organization_id for r in log} == {w["org"].id}


def test_no_tenant_role_can_decide(db_session, client_for, w):
    basis = _basis(w)
    for user in (w["admin"], w["maker"], w["checker"]):
        assert client_for(user).post(f"{T}/legal-bases/{basis.id}/approve", json={"reason": "checked and agreed"}).status_code == 403


# -- pending items from the old flow ----------------------------------------

def test_a_basis_pending_under_the_old_flow_stays_decidable_including_supersede(db_session, client_for, w):
    old = _basis(w)
    TenantTaxService(db_session).decide_legal_basis(w["org"].id, w["checker"].id, old.id, approve=True)  # old flow
    replacement = _basis(w, supersedes_id=old.id)             # pending, untouched by this change
    assert replacement.status == TenantApprovalStatus.PROPOSED
    listed = client_for(w["tta"]).get(f"{SA}/tenant-tax-approvals").json()["items"]
    assert [i["id"] for i in listed if i["kind"] == "legal_basis"] == [replacement.id]
    assert client_for(w["tta"]).post(f"{T}/legal-bases/{replacement.id}/approve", json={"reason": "checked and agreed"}).status_code == 200
    assert _status(db_session, replacement) == TenantApprovalStatus.APPROVED
    assert _status(db_session, old) == TenantApprovalStatus.SUPERSEDED
    # a decided basis is not decided twice; an unknown id is a 404
    assert client_for(w["tta"]).post(f"{T}/legal-bases/{replacement.id}/reject", json={"reason": "not ready for this yet"}).status_code == 400
    assert client_for(w["tta"]).post(f"{T}/legal-bases/999999/approve", json={}).status_code == 404


# -- MFA ----------------------------------------------------------------------

def test_step_up_is_required_for_approve_and_reject(db_session, client_for, w):
    basis = _basis(w)
    c = client_for(w["tta"])
    for verb in ("approve", "reject"):
        r = c.post(f"{T}/legal-bases/{basis.id}/{verb}", json={"reason": "checked and agreed"})
        assert r.status_code == 400 and r.json()["error"] == "TAX_REGISTRY_STEP_UP_REQUIRED", (verb, r.text)
    assert _status(db_session, basis) == TenantApprovalStatus.PROPOSED


# -- audit --------------------------------------------------------------------

def test_the_decision_is_audited_in_the_tenant_log_and_the_platform_trail(db_session, client_for, w):
    basis = _basis(w)
    client_for(w["tta"]).post(f"{T}/legal-bases/{basis.id}/reject", json={"reason": "basis unclear"})
    tenant = db_session.query(BillingAuditLog).filter(
        BillingAuditLog.organization_id == w["org"].id, BillingAuditLog.actor_id == w["tta"].id,
        BillingAuditLog.entity_type == "EntityTaxLegalBasis").all()
    assert tenant
    platform = db_session.query(PlatformAuditLog).filter(
        PlatformAuditLog.action == PlatformAuditAction.TENANT_TAX_DECISION,
        PlatformAuditLog.actor_id == w["tta"].id).one()
    assert platform.entity_type == "tax_legal_basis" and platform.organization_id == w["org"].id
    assert platform.reason == "basis unclear"
    seen = client_for(w["admin"]).get(f"{T}/legal-bases").json()["items"]
    assert any(i["id"] == basis.id and i["decision_reason"] == "basis unclear" for i in seen)


# -- redacted view and dashboard ----------------------------------------------

def _without_the_named_people(body):
    """Item 55 (28 December 2026): a card names the person who asked and the staff who can decide it, for staff only. Those
    are the only places an email may be; everything else is still redacted."""
    import json

    return json.dumps([{k: v for k, v in i.items() if k not in ("proposed_by_label", "who_can_decide", "market_people")}
                       for i in body["items"]])


def test_the_inbox_shows_the_basis_in_a_redacted_view(db_session, client_for, w):
    basis = _basis(w)
    c = client_for(w["tta"])
    body = c.get(f"{SA}/tenant-tax-approvals")
    assert body.status_code == 200
    raw = _without_the_named_people(body.json()).lower()
    for secret in ("secret-dms-1", "evidence_ref", "evidence_file", "buyer.example", "value_raw", "invoice",
                   "customer", "amount", "@r23.example", "registration_number"):
        assert secret not in raw, secret
    item = next(i for i in body.json()["items"] if i["kind"] == "legal_basis")
    assert set(item) == {"kind", "id", "status", "organization_name", "seller_entity", "market", "legal_basis",
                         "evidence_attached", "replaces_id", "proposed_by", "proposed_at", "decision_reason",
                         "decided_at", "can_decide", "reason_if_not", "not_you", "proposed_by_label", "who_can_decide",
                         "market_people", "market_gate_details"}
    assert item["organization_name"] and item["seller_entity"]["legal_name"] and item["proposed_by"] == w["maker"].id
    assert item["market"]["jurisdiction_code"] == "GB" and item["can_decide"] is True
    one = c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}")
    assert one.status_code == 200 and "secret-dms-1" not in one.text.lower()


def test_the_dashboard_counts_pending_legal_bases_and_nothing_more(db_session, client_for, w):
    _basis(w)
    _basis(w)
    data = client_for(w["tta"]).get(f"{SA}/tax-compliance/dashboard").json()
    row = next(i for i in data["items"] if i["organization_id"] == w["org"].id)
    assert row["pending_approvals"] == 2
    assert set(row) == {"organization_id", "organization_name", "pending_approvals", "registrations_expiring",
                        "invoices_blocked"}
    assert "Sch 1A" not in json.dumps(data)


def test_the_tenant_list_is_unchanged(db_session, client_for, w):
    basis = _basis(w)
    items = client_for(w["admin"]).get(f"{T}/legal-bases").json()["items"]
    assert [i["id"] for i in items] == [basis.id] and items[0]["status"] == "PROPOSED"
    assert db_session.query(EntityTaxLegalBasis).count() == 1
