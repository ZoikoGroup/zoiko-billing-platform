"""R2-14 (D-R2-a): e-invoice obligation approval (P1-5) moves to Zoiko's tenant_tax_approver.

Same pattern as legal bases (R2-3): the tenant proposes; the approver decides with MFA step-up; the organization
comes from the record; not the proposer; a redacted view; platform audit + tenant log; inbox + dashboard counts.
An obligation proposed before the change is just a PROPOSED row, so it stays decidable."""
import json
from datetime import date

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole, UserRole
from app.modules.billing.models import BillingAuditLog
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from app.modules.tax.einvoice_service import EInvoiceService
from app.modules.tax.enums import TenantApprovalStatus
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
    w = build_world(db_session, org_code="R14A")
    w["tta"] = make_super_admin(db_session, "tta@r14a.example", PlatformRole.TENANT_TAX_APPROVER)
    w["admin"] = _tenant_user(db_session, w["org"], UserRole.ORG_ADMIN, "admin@r14a.example")
    return w


def _obligation(w):
    return EInvoiceService(w["db"]).propose_obligation(
        w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, effective_from=date(2026, 4, 1),
        document_types=["invoice"], turnover_evidence_ref="SECRET-TURNOVER-REF-9")


def _status(db, row):
    db.refresh(row)
    return row.status


def test_the_approver_decides_and_the_org_comes_from_the_record(db_session, client_for, w):
    ob = _obligation(w)
    assert w["tta"].organization_id is None
    r = client_for(w["tta"]).post(f"{T}/einvoice-obligations/{ob.id}/approve", json={"reason": "checked and agreed"})
    assert r.status_code == 200, r.text
    assert _status(db_session, ob) == TenantApprovalStatus.APPROVED and ob.approved_by == w["tta"].id
    other = _obligation(w)
    r = client_for(w["tta"]).post(f"{T}/einvoice-obligations/{other.id}/reject", json={"reason": "no evidence"})
    assert r.status_code == 200 and r.json()["status"] == "REJECTED"


@pytest.mark.parametrize("who", ["finance_approver", "org_admin", "billing_admin", "platform_administrator",
                                 "tax_publisher", "tax_reviewer", "auditor", "release_signatory"])
def test_everyone_else_is_refused_and_nothing_changes(db_session, client_for, w, who):
    ob = _obligation(w)
    if who == "finance_approver":
        user = w["checker"]                                    # the old decider
    elif who in ("org_admin", "billing_admin"):
        user = w["admin"] if who == "org_admin" else w["maker"]
    else:
        user = make_super_admin(db_session, f"{who}@r14a.example", PlatformRole(who))
    c = client_for(user)
    for verb in ("approve", "reject"):
        assert c.post(f"{T}/einvoice-obligations/{ob.id}/{verb}", json={}).status_code == 403, (who, verb)
    assert c.get(f"{SA}/tenant-tax-approvals/einvoice_obligation/{ob.id}").status_code == 403
    assert _status(db_session, ob) == TenantApprovalStatus.PROPOSED


def test_the_approver_cannot_decide_their_own_proposal(db_session, client_for, w):
    ob = _obligation(w)
    ob.proposed_by = w["tta"].id
    db_session.commit()
    r = client_for(w["tta"]).post(f"{T}/einvoice-obligations/{ob.id}/approve", json={"reason": "checked and agreed"})
    assert r.status_code == 403 and "proposed" in r.text
    assert _status(db_session, ob) == TenantApprovalStatus.PROPOSED
    item = next(i for i in client_for(w["tta"]).get(f"{SA}/tenant-tax-approvals").json()["items"]
                if i["kind"] == "einvoice_obligation")
    assert item["can_decide"] is False and item["reason_if_not"]
    second = make_super_admin(db_session, "tta2@r14a.example", PlatformRole.TENANT_TAX_APPROVER)
    assert client_for(second).post(f"{T}/einvoice-obligations/{ob.id}/approve", json={"reason": "checked and agreed"}).status_code == 200


def test_other_tenants_cannot_decide_and_a_decided_obligation_is_not_decided_twice(db_session, client_for, w):
    ob = _obligation(w)
    other_org = make_organization(db_session, code="R14X", name="Other")
    stranger = _tenant_user(db_session, other_org, UserRole.FINANCE_APPROVER, "fa@r14x.example")
    assert client_for(stranger).post(f"{T}/einvoice-obligations/{ob.id}/approve", json={"reason": "checked and agreed"}).status_code == 403
    assert _status(db_session, ob) == TenantApprovalStatus.PROPOSED
    assert client_for(w["tta"]).post(f"{T}/einvoice-obligations/{ob.id}/approve", json={"reason": "checked and agreed"}).status_code == 200
    log = db_session.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "EInvoiceObligation",
                                                   BillingAuditLog.actor_id == w["tta"].id).all()
    assert log and {r.organization_id for r in log} == {w["org"].id}
    assert client_for(w["tta"]).post(f"{T}/einvoice-obligations/{ob.id}/reject", json={"reason": "not ready for this yet"}).status_code == 400
    assert client_for(w["tta"]).post(f"{T}/einvoice-obligations/999999/approve", json={}).status_code == 404


def test_an_obligation_pending_under_the_old_flow_stays_decidable(db_session, client_for, w):
    ob = _obligation(w)                      # proposed exactly as before this change
    assert ob.status == TenantApprovalStatus.PROPOSED
    listed = client_for(w["tta"]).get(f"{SA}/tenant-tax-approvals").json()["items"]
    assert [i["id"] for i in listed if i["kind"] == "einvoice_obligation"] == [ob.id]
    assert client_for(w["tta"]).post(f"{T}/einvoice-obligations/{ob.id}/approve", json={"reason": "checked and agreed"}).status_code == 200


def test_step_up_is_required_for_approve_and_reject(db_session, client_for, w):
    ob = _obligation(w)
    c = client_for(w["tta"])
    for verb in ("approve", "reject"):
        r = c.post(f"{T}/einvoice-obligations/{ob.id}/{verb}", json={"reason": "checked and agreed"})
        assert r.status_code == 400 and r.json()["error"] == "TAX_REGISTRY_STEP_UP_REQUIRED", (verb, r.text)
    assert _status(db_session, ob) == TenantApprovalStatus.PROPOSED


def test_the_decision_is_audited_in_the_tenant_log_and_the_platform_trail(db_session, client_for, w):
    ob = _obligation(w)
    client_for(w["tta"]).post(f"{T}/einvoice-obligations/{ob.id}/reject", json={"reason": "turnover unclear"})
    assert db_session.query(BillingAuditLog).filter(
        BillingAuditLog.organization_id == w["org"].id, BillingAuditLog.actor_id == w["tta"].id,
        BillingAuditLog.entity_type == "EInvoiceObligation").count() == 1
    platform = db_session.query(PlatformAuditLog).filter(
        PlatformAuditLog.action == PlatformAuditAction.TENANT_TAX_DECISION,
        PlatformAuditLog.actor_id == w["tta"].id).one()
    assert platform.entity_type == "tax_einvoice_obligation" and platform.organization_id == w["org"].id
    assert platform.reason == "turnover unclear"


def _without_the_named_people(body):
    """Item 55 (28 December 2026): a card names the person who asked and the staff who can decide it, for staff only. Those
    are the only places an email may be; everything else is still redacted."""
    import json

    return json.dumps([{k: v for k, v in i.items() if k not in ("proposed_by_label", "who_can_decide", "market_people")}
                       for i in body["items"]])


def test_the_inbox_view_is_redacted_and_the_dashboard_counts_it(db_session, client_for, w):
    _obligation(w)
    _obligation(w)
    c = client_for(w["tta"])
    body = c.get(f"{SA}/tenant-tax-approvals")
    raw = _without_the_named_people(body.json()).lower()
    for secret in ("secret-turnover-ref-9", "turnover_evidence_ref", "evidence_ref", "invoice_number", "customer",
                   "@r14a.example"):
        assert secret not in raw, secret
    item = next(i for i in body.json()["items"] if i["kind"] == "einvoice_obligation")
    assert set(item) == {"kind", "id", "status", "organization_name", "seller_entity", "effective_from",
                         "effective_to", "document_types", "evidence_attached", "proposed_by", "proposed_at",
                         "decision_reason", "decided_at", "can_decide", "reason_if_not", "not_you", "proposed_by_label", "who_can_decide",
                         "market_people", "market_gate_details"}
    assert item["evidence_attached"] is True and item["proposed_by"] == w["maker"].id
    data = c.get(f"{SA}/tax-compliance/dashboard").json()
    row = next(i for i in data["items"] if i["organization_id"] == w["org"].id)
    assert row["pending_approvals"] == 2
    assert "SECRET" not in json.dumps(data)
