"""R2-8: the last-holder guard on EVERY path that can remove the last active tenant_tax_approver while tenant
tax proposals wait, or the last active release_signatory of a gate with a waiting sign-off.

Paths: role change (PUT /users/{id}/platform-role), user status (PUT /users/{id}/status) and the two tenant
user routes in the auth module (DELETE /users and PUT /users/{id} with is_active=false). There is no user
delete route and no suspend/lock endpoint (a login lock-out is temporary and automatic, not an admin action)."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax.certification_models import (
    GateResult, ReleaseGate, ScopeState, TaxCertificationGrandfather, TaxCertificationScope, TaxReleaseSignatoryGate)
from app.modules.tax.certification_service import create_scope
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_tenant_tax_approver import _activation, _regime
from tests.test_tax_phase3a_governed import build_world

ROLE_URL = "/api/super-admin/users/{}/platform-role"
STATUS_URL = "/api/super-admin/users/{}/status"


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


@pytest.fixture()
def people(db_session):
    return {
        "admin": make_super_admin(db_session, "adm@r28.example", PlatformRole.PLATFORM_ADMINISTRATOR),
        "tta": make_super_admin(db_session, "tta@r28.example", PlatformRole.TENANT_TAX_APPROVER),
        "sig": make_super_admin(db_session, "sig@r28.example", PlatformRole.RELEASE_SIGNATORY),
        "auditor": make_super_admin(db_session, "aud@r28.example", PlatformRole.AUDITOR),
    }


@pytest.fixture()
def world(db_session):
    return build_world(db_session, org_code="R28")


def _basis(w):
    return TenantTaxService(w["db"]).propose_legal_basis(
        w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, jurisdiction_id=w["gb"].id,
        tax_type_id=w["vat"].id, legal_basis="Non-established taxable person, VATA 1994 Sch 1A",
        evidence_ref="DMS-1", valid_from=date(2025, 1, 1))


PROPOSALS = {"activation": _activation, "regime_change": _regime, "legal_basis": _basis}


def _scope(db, actor, state=ScopeState.TESTED, tag="a"):
    from app.modules.tax.legal_entity_service import LegalEntityService
    from tests.conftest import make_organization

    org = make_organization(db, code=f"LH{tag}".upper()[:8], name=f"Scope org {tag}")
    seller = LegalEntityService(db).ensure_default_entity(org.id)
    s = create_scope(db, actor, title=f"scope {tag}", seller_ref="SELLER-" + tag, jurisdiction_code="GB",
                     scenario="b2b_services", tax_route="native_rule_pack", payment_model="stripe_direct_charge",
                     pack_version="v1", seller_entity_id=seller.id)
    s.state = state
    db.commit()
    return s


def _gates(db, user, *names):
    for n in names:
        db.add(TaxReleaseSignatoryGate(user_id=user.id, gate=ReleaseGate[n],
                                       assigned_at=datetime.now(timezone.utc)))
    db.commit()


# the four ways to remove an active holder; each returns the response
def via_role(client_for, people, user):
    return client_for(people["admin"]).put(ROLE_URL.format(user.id), params={"platform_role": "auditor"})


def via_status(client_for, people, user):
    return client_for(people["admin"]).put(STATUS_URL.format(user.id), json={"is_active": False, "reason": "left"})


def _tenant_path(kind):
    def go(client_for, people, user):
        # the tenant routes only see their own organization's users; a platform-role holder placed in the
        # organization proves the guard is wired into them as well
        org_admin = User(email=f"oa-{kind}@r28.example", hashed_password="x", role=UserRole.ORG_ADMIN,
                         organization_id=user.organization_id, first_name="O", last_name="A",
                         is_active=True, is_verified=True)
        people["_db"].add(org_admin)
        people["_db"].commit()
        c = client_for(org_admin)
        if kind == "delete":
            return c.delete(f"/api/auth/admin/users/{user.id}")
        return c.put(f"/api/auth/admin/users/{user.id}", json={"is_active": False})
    return go


PATHS = {"role_change": via_role, "status": via_status,
         "tenant_delete": _tenant_path("delete"), "tenant_update": _tenant_path("update")}


@pytest.fixture()
def put_in_org(db_session, people, world):
    """Tenant paths need the target inside the acting org admin's organization."""
    people["_db"] = db_session

    def _do(user, path):
        if path.startswith("tenant"):
            user.organization_id = world["org"].id
            db_session.commit()
    return _do


def _is_active(db, u):
    db.refresh(u)
    return u.is_active


# ── tenant_tax_approver ─────────────────────────────────────────────────

@pytest.mark.parametrize("path", list(PATHS))
@pytest.mark.parametrize("kind", list(PROPOSALS))
def test_last_approver_refused_on_every_path_for_every_proposal_kind(db_session, client_for, people, world,
                                                                    put_in_org, path, kind):
    PROPOSALS[kind](world)
    put_in_org(people["tta"], path)
    r = PATHS[path](client_for, people, people["tta"])
    assert r.status_code == 409 and "LAST_TENANT_TAX_APPROVER" in r.text, r.text
    db_session.refresh(people["tta"])
    assert people["tta"].is_active and people["tta"].platform_role == PlatformRole.TENANT_TAX_APPROVER
    assert db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_id == people["tta"].id,
                                                     PlatformAuditLog.entity_type == "User").count() == 0


@pytest.mark.parametrize("path", list(PATHS))
def test_last_approver_allowed_when_nothing_is_pending(db_session, client_for, people, world, put_in_org, path):
    put_in_org(people["tta"], path)
    r = PATHS[path](client_for, people, people["tta"])
    assert r.status_code in (200, 204), r.text


@pytest.mark.parametrize("path", list(PATHS))
def test_last_approver_allowed_when_another_active_approver_exists(db_session, client_for, people, world,
                                                                   put_in_org, path):
    _activation(world)
    make_super_admin(db_session, "tta2@r28.example", PlatformRole.TENANT_TAX_APPROVER)
    put_in_org(people["tta"], path)
    assert PATHS[path](client_for, people, people["tta"]).status_code in (200, 204)


def test_an_inactive_second_approver_does_not_count_for_status(db_session, client_for, people, world):
    _activation(world)
    other = make_super_admin(db_session, "tta3@r28.example", PlatformRole.TENANT_TAX_APPROVER)
    other.is_active = False
    db_session.commit()
    assert via_status(client_for, people, people["tta"]).status_code == 409


def test_allowed_status_change_keeps_its_audit(db_session, client_for, people, world):
    assert via_status(client_for, people, people["tta"]).status_code == 200
    rows = db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_id == people["tta"].id).all()
    assert rows and not _is_active(db_session, people["tta"])


# ── release_signatory ───────────────────────────────────────────────────

@pytest.mark.parametrize("path", list(PATHS))
def test_last_signatory_refused_when_a_gate_awaits_signature(db_session, client_for, people, world, put_in_org,
                                                            path):
    _gates(db_session, people["sig"], "G1", "G5")
    _scope(db_session, people["admin"])                  # TESTED scope, every gate NOT_RUN
    put_in_org(people["sig"], path)
    r = PATHS[path](client_for, people, people["sig"])
    assert r.status_code == 409 and "LAST_RELEASE_SIGNATORY" in r.text, r.text
    db_session.refresh(people["sig"])
    assert people["sig"].is_active and people["sig"].platform_role == PlatformRole.RELEASE_SIGNATORY
    assert db_session.query(TaxReleaseSignatoryGate).filter_by(user_id=people["sig"].id).count() == 2


@pytest.mark.parametrize("path", list(PATHS))
def test_signatory_allowed_when_no_signoff_is_pending(db_session, client_for, people, world, put_in_org, path):
    _gates(db_session, people["sig"], "G1")
    _scope(db_session, people["admin"], state=ScopeState.INVENTORY)       # not started: nothing waits
    put_in_org(people["sig"], path)
    assert PATHS[path](client_for, people, people["sig"]).status_code in (200, 204)


@pytest.mark.parametrize("path", list(PATHS))
def test_signatory_allowed_when_another_active_holder_has_the_gate(db_session, client_for, people, world,
                                                                  put_in_org, path):
    _gates(db_session, people["sig"], "G1")
    other = make_super_admin(db_session, "sig2@r28.example", PlatformRole.RELEASE_SIGNATORY)
    _gates(db_session, other, "G1")
    _scope(db_session, people["admin"])
    put_in_org(people["sig"], path)
    assert PATHS[path](client_for, people, people["sig"]).status_code in (200, 204)


def test_other_holder_of_a_different_gate_or_inactive_does_not_count(db_session, client_for, people, world):
    _gates(db_session, people["sig"], "G1")
    diff = make_super_admin(db_session, "sig3@r28.example", PlatformRole.RELEASE_SIGNATORY)
    _gates(db_session, diff, "G2")
    gone = make_super_admin(db_session, "sig4@r28.example", PlatformRole.RELEASE_SIGNATORY)
    _gates(db_session, gone, "G1")
    gone.is_active = False
    db_session.commit()
    _scope(db_session, people["admin"])
    assert via_status(client_for, people, people["sig"]).status_code == 409


def test_a_gate_already_signed_is_not_pending(db_session, client_for, people, world):
    _gates(db_session, people["sig"], "G1")
    s = _scope(db_session, people["admin"])
    for g in s.gates:
        g.result = GateResult.PASS
    db_session.commit()
    assert via_status(client_for, people, people["sig"]).status_code == 200


def test_a_signatory_whose_gates_have_nothing_waiting_is_allowed(db_session, client_for, people, world):
    _gates(db_session, people["sig"], "G1")
    s = _scope(db_session, people["admin"])
    for g in s.gates:
        if g.gate == ReleaseGate.G1:
            g.result = GateResult.PASS
    db_session.commit()
    assert via_status(client_for, people, people["sig"]).status_code == 200


def test_a_grandfather_exception_awaiting_the_g8_signature_blocks_the_g8_holder(db_session, client_for, people,
                                                                               world):
    _gates(db_session, people["sig"], "G8")
    s = _scope(db_session, people["admin"], state=ScopeState.INVENTORY)
    now = datetime.now(timezone.utc)
    db_session.add(TaxCertificationGrandfather(
        scope_id=s.id, flags=["PAYMENTS"], reason="legacy", expires_at=now + timedelta(days=30), created_by=1,
        created_at=now, publisher_signed_by=people["admin"].id, publisher_signed_at=now))
    db_session.commit()
    r = via_status(client_for, people, people["sig"])
    assert r.status_code == 409 and "LAST_RELEASE_SIGNATORY" in r.text and "G8" in r.text


# ── other roles unaffected ──────────────────────────────────────────────

def test_other_roles_are_unaffected_even_with_everything_pending(db_session, client_for, people, world):
    _activation(world)
    _gates(db_session, people["sig"], "G1")
    _scope(db_session, people["admin"])
    assert via_status(client_for, people, people["auditor"]).status_code == 200
    other = make_super_admin(db_session, "ops@r28.example", PlatformRole.SUPPORT_OPERATOR)
    assert via_role(client_for, people, other).status_code == 200
    tenant = User(email="t@r28.example", hashed_password="x", role=UserRole.BILLING_ADMIN,
                  organization_id=world["org"].id, first_name="T", last_name="U", is_active=True, is_verified=True)
    db_session.add(tenant)
    db_session.commit()
    assert via_status(client_for, people, tenant).status_code == 200


def test_reactivation_is_never_blocked(db_session, client_for, people, world):
    _activation(world)
    people["tta"].is_active = False
    db_session.commit()
    r = client_for(people["admin"]).put(STATUS_URL.format(people["tta"].id), json={"is_active": True, "reason": "back"})
    assert r.status_code == 200
