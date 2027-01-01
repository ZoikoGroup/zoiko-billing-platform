"""P0-9: Tenant Tax Approver (Super Admin platform role tenant_tax_approver).

Activations and regime changes are decided by Zoiko's approver from a redacted
view; the organization comes from the proposal record; the tenant Finance
Approver, a general Super Admin and the tax publisher are refused; the approver
cannot decide their own proposal or one for a market they authored or
published; decisions are audited; the compliance dashboard is counts only."""
import json
from datetime import date

import pytest

from app.config import settings
from app.core.dependencies import get_current_finance_approver
from app.core.exceptions import ForbiddenException
from app.modules.auth.models import PlatformRole, UserRole
from app.modules.billing.models import BillingAuditLog
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from app.modules.tax.enums import EntityTaxRegime, TaxOperatingMode, TenantApprovalStatus, TransactionClass
from app.modules.tax.models import EntityTaxActivation, EntityTaxRegistration
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_tax_phase3a_reports_access import _tenant_user
from tests.test_tax_phase3a_governed import build_world

T = "/api/v1/tax"
SA = "/api/v1/super-admin"


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    """Step-up itself is covered in test_tax_phase5d2_tenant_mfa.py."""
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


@pytest.fixture()
def w(db_session):
    w = build_world(db_session, org_code="P09")
    w["tta"] = make_super_admin(db_session, "tta@p09.example", PlatformRole.TENANT_TAX_APPROVER)
    w["admin"] = _tenant_user(db_session, w["org"], UserRole.ORG_ADMIN, "admin@p09.example")
    return w


def _activation(w, cls=TransactionClass.B2B_SERVICES):
    reg = w["db"].query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == w["org"].id).first()
    return TenantTaxService(w["db"]).propose_activation(
        w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, jurisdiction_id=w["gb"].id,
        tax_type_id=w["vat"].id, transaction_class=cls, mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED,
        effective_from=date(2027, 1, 1), registration_id=reg.id)


def _regime(w):
    return TenantTaxService(w["db"]).request_regime(w["org"].id, w["maker"].id, w["entity"].id,
                                                    EntityTaxRegime.LEGACY_MANUAL, "pilot ended")


# ── who may decide ──────────────────────────────────────────────────────

def test_the_tenant_tax_approver_decides_and_the_org_comes_from_the_record(db_session, client_for, w):
    act = _activation(w)
    assert w["tta"].organization_id is None                      # a Super Admin has no organization
    ok = client_for(w["tta"]).post(f"{T}/activations/{act.id}/approve", json={"reason": "checked and agreed"})
    assert ok.status_code == 200, ok.text
    db_session.refresh(act)
    assert act.status == TenantApprovalStatus.APPROVED and act.approved_by == w["tta"].id
    change = _regime(w)
    ok = client_for(w["tta"]).post(f"{T}/regime-changes/{change.id}/reject", json={"reason": "not ready for this yet"})
    assert ok.status_code == 200 and ok.json()["status"] == "REJECTED"


@pytest.mark.parametrize("who", ["finance_approver", "org_admin", "platform_administrator", "tax_publisher",
                                 "tax_reviewer", "auditor", "release_signatory"])
def test_everyone_else_is_refused_and_nothing_changes(db_session, client_for, w, who):
    act, change = _activation(w), _regime(w)
    if who in ("finance_approver", "org_admin"):
        user = w["checker"] if who == "finance_approver" else w["admin"]
    else:
        user = make_super_admin(db_session, f"{who}@p09.example", PlatformRole(who))
    c = client_for(user)
    for url in (f"{T}/activations/{act.id}/approve", f"{T}/activations/{act.id}/reject",
                f"{T}/regime-changes/{change.id}/approve", f"{T}/regime-changes/{change.id}/reject"):
        assert c.post(url, json={}).status_code == 403, (who, url)
    for url in (f"{SA}/tenant-tax-approvals", f"{SA}/tenant-tax-approvals/activation/{act.id}"):
        assert c.get(url).status_code == 403, (who, url)
    db_session.refresh(act), db_session.refresh(change)
    assert act.status == TenantApprovalStatus.PROPOSED and change.status == TenantApprovalStatus.PROPOSED


def test_a_general_super_admin_is_no_longer_a_finance_approver(db_session):
    sa = make_super_admin(db_session, "gen@p09.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    with pytest.raises(ForbiddenException):
        get_current_finance_approver(sa)
    fa = _tenant_user(db_session, make_org(db_session), UserRole.FINANCE_APPROVER, "fa@p09.example")
    assert get_current_finance_approver(fa) is fa


def make_org(db):
    from tests.conftest import make_organization
    return make_organization(db, code="P09X", name="Other")


def test_the_role_is_explicit_only_a_platform_administrator_does_not_hold_it():
    from app.core.capabilities import EXPLICIT_ONLY_CAPABILITIES, has_capability

    class U:
        platform_role = PlatformRole.PLATFORM_ADMINISTRATOR
        email = "x"
    for cap in ("tenant_tax.read", "tenant_tax.decide", "tax_compliance.read"):
        assert cap in EXPLICIT_ONLY_CAPABILITIES and not has_capability(U(), cap)


# ── safeguards ──────────────────────────────────────────────────────────

def test_the_approver_cannot_decide_their_own_proposal(db_session, client_for, w):
    act = _activation(w)
    act.proposed_by = w["tta"].id
    db_session.commit()
    r = client_for(w["tta"]).post(f"{T}/activations/{act.id}/approve", json={"reason": "checked and agreed"})
    assert r.status_code == 403 and "requested or approved step 1" in r.text      # item 391: the same sentence for every such case
    db_session.refresh(act)
    assert act.status == TenantApprovalStatus.PROPOSED
    listed = client_for(w["tta"]).get(f"{SA}/tenant-tax-approvals").json()["items"]
    assert listed[0]["can_decide"] is False and listed[0]["reason_if_not"]


def test_the_approver_cannot_decide_for_a_market_they_authored_or_published(db_session, client_for, w):
    act = _activation(w)
    query = db_session.query(TaxMarketAvailabilityVersion).filter(
        TaxMarketAvailabilityVersion.transaction_class == TransactionClass.B2B_SERVICES,
        TaxMarketAvailabilityVersion.status == "ACTIVE")
    original = {c: getattr(query.one(), c) for c in ("maker_user_id", "checker_user_id", "created_by_user_id",
                                                      "publisher_user_id")}
    for column in original:
        query.update({column: w["tta"].id}, synchronize_session=False)   # bulk update: the ORM freeze guard is not the point here
        db_session.commit()
        db_session.expire_all()
        r = client_for(w["tta"]).post(f"{T}/activations/{act.id}/approve", json={"reason": "checked and agreed"})
        assert r.status_code == 403, column
        db_session.refresh(act)
        assert act.status == TenantApprovalStatus.PROPOSED
        query.update({column: original[column]}, synchronize_session=False)
        db_session.commit()
        db_session.expire_all()
    assert client_for(w["tta"]).post(f"{T}/activations/{act.id}/approve", json={"reason": "checked and agreed"}).status_code == 200


def test_every_decision_is_audited_for_the_org_and_the_platform(db_session, client_for, w):
    act = _activation(w)
    client_for(w["tta"]).post(f"{T}/activations/{act.id}/reject", json={"reason": "registration unclear"})
    tenant = db_session.query(BillingAuditLog).filter(
        BillingAuditLog.organization_id == w["org"].id, BillingAuditLog.actor_id == w["tta"].id,
        BillingAuditLog.entity_type == "EntityTaxActivation").all()
    assert tenant, "the organization's own audit log records the decision"
    platform = db_session.query(PlatformAuditLog).filter(
        PlatformAuditLog.action == PlatformAuditAction.TENANT_TAX_DECISION, PlatformAuditLog.actor_id == w["tta"].id).one()
    assert platform.organization_id == w["org"].id and platform.reason == "registration unclear"
    # The org's own admins see the decision and its reason.
    seen = client_for(w["admin"]).get(f"{T}/activations").json()["items"]
    assert seen[-1]["status"] == "REJECTED" or any(i["id"] == act.id and i["decision_reason"] == "registration unclear"
                                                   for i in seen)


# ── what the approver can see ───────────────────────────────────────────

def _without_the_named_people(body):
    """Item 55 (28 December 2026): a card names the person who asked and the staff who can decide it, for staff only. Those
    are the only places an email may be; everything else is still redacted."""
    import json

    return json.dumps([{k: v for k, v in i.items() if k not in ("proposed_by_label", "who_can_decide", "market_people")}
                       for i in body["items"]])


def test_the_redacted_view_has_only_the_allowed_fields_and_a_masked_number(db_session, client_for, w):
    act = _activation(w)
    _regime(w)
    c = client_for(w["tta"])
    body = c.get(f"{SA}/tenant-tax-approvals")
    assert body.status_code == 200
    raw = _without_the_named_people(body.json())
    for secret in ("GB123456789", "buyer.example", "INV-", "@p09.example", "value_raw", "evidence_file", "invoice",
                   "customer", "amount", "exemption"):
        assert secret.lower() not in raw.lower(), secret
    item = next(i for i in body.json()["items"] if i["kind"] == "activation" and i["id"] == act.id)
    assert item["organization_name"] and item["seller_entity"]["legal_name"]
    assert item["registration"]["registration_number"].startswith("•")
    assert item["registration"]["registration_number"].endswith("6789")
    assert set(item) == {"kind", "id", "status", "organization_name", "seller_entity", "market", "registration", "registrations",
                         "legal_basis", "market_published", "market_gates", "proposed_by", "proposed_at",
                         "decision_reason", "decided_at", "can_decide", "reason_if_not", "not_you", "proposed_by_label", "who_can_decide",
                         "market_people", "market_gate_details"}
    assert item["market_published"] is True
    one = c.get(f"{SA}/tenant-tax-approvals/activation/{act.id}")
    assert one.status_code == 200 and "GB123456789" not in one.text
    assert c.get(f"{SA}/tenant-tax-approvals/nonsense/1").status_code == 404


def test_the_approver_cannot_reach_tenant_tax_data(db_session, client_for, w):
    c = client_for(w["tta"])
    for url in (f"{T}/registrations", f"{T}/legal-entities", f"{T}/activations", f"{T}/regime-changes",
                f"{T}/legal-bases", f"{T}/customers/1/tax-ids"):
        assert c.get(url).status_code in (403, 404, 405), url
        assert c.get(url).status_code != 200, url


def test_tenant_screens_stay_with_the_tenants_own_admins(db_session, client_for, w):
    other = make_org(db_session)
    stranger = _tenant_user(db_session, other, UserRole.ORG_ADMIN, "stranger@p09.example")
    assert client_for(stranger).get(f"{T}/activations").json()["items"] == []
    assert client_for(w["admin"]).get(f"{T}/activations").status_code == 200
    assert client_for(w["admin"]).get(f"{SA}/tenant-tax-approvals").status_code in (401, 403)


# ── compliance dashboard: counts only ───────────────────────────────────

def test_the_dashboard_is_counts_only_and_role_limited(db_session, client_for, w):
    _activation(w)
    _regime(w)
    reg = db_session.query(EntityTaxRegistration).first()
    from datetime import timedelta
    reg.valid_to = date.today() + timedelta(days=10)
    db_session.commit()
    allowed = {"tenant_tax_approver": w["tta"]}
    for role in (PlatformRole.TAX_PUBLISHER, PlatformRole.AUDITOR):
        allowed[role.value] = make_super_admin(db_session, f"{role.value}@p09d.example", role)
    for role, user in allowed.items():
        r = client_for(user).get(f"{SA}/tax-compliance/dashboard")
        assert r.status_code == 200, role
    data = client_for(w["tta"]).get(f"{SA}/tax-compliance/dashboard").json()
    row = next(i for i in data["items"] if i["organization_id"] == w["org"].id)
    assert row["pending_approvals"] == 2 and row["registrations_expiring"] == 1 and row["invoices_blocked"] == 0
    assert set(row) == {"organization_id", "organization_name", "pending_approvals", "registrations_expiring",
                        "invoices_blocked"}
    raw = json.dumps(data)
    for secret in ("GB123456789", "legal_name", "registration_number", "email", "amount", "customer"):
        assert secret not in raw
    for role in ("platform_administrator", "reliability_operator", "support_operator", "security_operator",
                 "finance_readonly", "tax_reviewer", "release_signatory"):
        user = make_super_admin(db_session, f"{role}@p09d.example", PlatformRole(role))
        assert client_for(user).get(f"{SA}/tax-compliance/dashboard").status_code == 403, role
    assert client_for(w["admin"]).get(f"{SA}/tax-compliance/dashboard").status_code in (401, 403)
