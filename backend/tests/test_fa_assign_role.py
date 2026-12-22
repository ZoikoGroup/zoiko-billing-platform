"""Finance Approver: assigning the role (16 Dec 2026, Part 1).

Org Admin invites a user as Finance Approver or moves a user to or from the role on the existing Org users screen; it is
audited; the picker has descriptions; the organization is warned (not blocked) when it has one admin and no Finance
Approver; the last Org Admin cannot be removed (own flag); a user who made a registration cannot approve it after being
moved to Finance Approver; another organization's users are never reachable."""
import pytest

import app.core.role_alignment as ra
from app.config import settings
from app.core.exceptions import ForbiddenException, NotFoundException
from app.modules.auth.models import User, UserRole
from app.modules.auth.router import ROLE_DESCRIPTIONS, approver_status, deactivate_user, update_user
from app.modules.auth.schemas import UserUpdateRequest
from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import finance_approvals  # noqa: F401  registers finance_approval_requests so the file runs alone
from tests.conftest import make_organization
from tests.test_org_user_management import _make_user


@pytest.fixture()
def org_a(db_session):
    return make_organization(db_session, code="FAA", name="FA Org A")


@pytest.fixture()
def org_b(db_session):
    return make_organization(db_session, code="FAB", name="FA Org B")


@pytest.fixture()
def entitlement_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(EntitlementEnforcementService, "assert_boolean", lambda self, **kw: calls.append(kw["key"]))
    return calls


def _put(db, actor, user, **fields):
    return update_user(user.id, UserUpdateRequest(**fields), request=None, current_user=actor, db=db)


def test_org_admin_moves_a_billing_admin_to_finance_approver_and_it_is_audited(db_session, org_a, entitlement_calls):
    admin = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    ba = _make_user(db_session, org_a, UserRole.BILLING_ADMIN, "ba@faa.com")
    done = _put(db_session, admin, ba, role=UserRole.FINANCE_APPROVER)
    assert done.role == UserRole.FINANCE_APPROVER
    entry = db_session.query(PlatformAuditLog).filter_by(entity_type="User", entity_id=ba.id).one()
    assert entry.organization_id == org_a.id and entry.actor_id == admin.id
    assert entry.old_values == {"role": "billing_admin"} and entry.new_values == {"role": "finance_approver"}
    assert entry.metadata_["field"] == "role_change" and entry.actor_role == "org_admin"


def test_a_finance_approver_can_be_moved_back_to_billing_admin(db_session, org_a, entitlement_calls):
    admin = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    fa = _make_user(db_session, org_a, UserRole.FINANCE_APPROVER, "fa@faa.com")
    assert _put(db_session, admin, fa, role=UserRole.BILLING_ADMIN).role == UserRole.BILLING_ADMIN


def test_moving_to_or_from_finance_approver_does_not_need_the_custom_roles_entitlement(db_session, org_a, entitlement_calls):
    admin = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    ba = _make_user(db_session, org_a, UserRole.BILLING_ADMIN, "ba@faa.com")
    au = _make_user(db_session, org_a, UserRole.AUDITOR, "au@faa.com")
    _put(db_session, admin, ba, role=UserRole.FINANCE_APPROVER)
    _put(db_session, admin, ba, role=UserRole.BILLING_ADMIN)
    assert entitlement_calls == []                                   # neither move touched the entitlement
    _put(db_session, admin, au, role=UserRole.BILLING_ADMIN)         # any other role change keeps its gate
    assert entitlement_calls == ["security.custom_roles"]


def test_billing_admin_and_finance_approver_cannot_change_roles(db_session, org_a, entitlement_calls):
    from app.core.dependencies import get_current_org_admin

    for role in (UserRole.BILLING_ADMIN, UserRole.FINANCE_APPROVER, UserRole.AUDITOR):
        user = _make_user(db_session, org_a, role, f"{role.value}@faa.com")
        with pytest.raises(ForbiddenException):
            get_current_org_admin(user)


def test_the_role_cannot_be_given_across_organizations(db_session, org_a, org_b, entitlement_calls):
    admin_a = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    other = _make_user(db_session, org_b, UserRole.BILLING_ADMIN, "ba@fab.com")
    with pytest.raises(NotFoundException):
        _put(db_session, admin_a, other, role=UserRole.FINANCE_APPROVER)
    assert db_session.get(User, other.id).role == UserRole.BILLING_ADMIN


def test_there_is_no_way_to_make_a_second_org_admin_or_a_super_admin_through_the_picker(db_session, org_a, entitlement_calls):
    admin = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    ba = _make_user(db_session, org_a, UserRole.BILLING_ADMIN, "ba@faa.com")
    for role in (UserRole.ORG_ADMIN, UserRole.SUPER_ADMIN):
        with pytest.raises(ForbiddenException):
            _put(db_session, admin, ba, role=role)


# ── picker descriptions and the warning ──

def test_the_picker_describes_every_role_the_org_admin_can_assign(db_session, org_a):
    admin = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    body = approver_status(current_user=admin, db=db_session)
    roles = {r["role"]: r["description"] for r in body["roles"]}
    assert set(roles) == {"org_admin", "billing_admin", "finance_approver", "auditor"}
    assert all(len(d) > 20 and d == ROLE_DESCRIPTIONS[r] for r, d in roles.items())
    assert "second pair of eyes" in roles["finance_approver"]


def test_warns_when_there_is_one_admin_and_no_finance_approver(db_session, org_a):
    admin = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    body = approver_status(current_user=admin, db=db_session)
    assert body["warn_no_finance_approver"] is True
    assert body["approval_situation"] == "sole_admin"
    assert body["message"].startswith("You're the only admin: you approve your own credit notes")
    assert (body["active_org_admins"], body["active_finance_approvers"]) == (1, 0)


def test_no_warning_once_there_is_a_finance_approver_or_several_admins(db_session, org_a, org_b):
    admin = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    _make_user(db_session, org_a, UserRole.FINANCE_APPROVER, "fa@faa.com")
    assert approver_status(current_user=admin, db=db_session)["warn_no_finance_approver"] is False
    two = _make_user(db_session, org_b, UserRole.ORG_ADMIN, "one@fab.com")
    _make_user(db_session, org_b, UserRole.ORG_ADMIN, "two@fab.com")
    body = approver_status(current_user=two, db=db_session)
    assert body["warn_no_finance_approver"] is False
    # 2+ admins and no Finance Approver: another Org Admin approves (never the requester); the message says so
    assert body["approval_situation"] == "org_admins" and "another Org Admin (never the requester) approves" in body["message"]
    fa_body = approver_status(current_user=admin, db=db_session)
    assert fa_body["approval_situation"] == "finance_approver" and fa_body["message"] is None


def test_an_inactive_or_foreign_finance_approver_does_not_count(db_session, org_a, org_b):
    admin = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    _make_user(db_session, org_a, UserRole.FINANCE_APPROVER, "off@faa.com", is_active=False)
    _make_user(db_session, org_b, UserRole.FINANCE_APPROVER, "fa@fab.com")
    assert approver_status(current_user=admin, db=db_session)["warn_no_finance_approver"] is True


# ── the last Org Admin (own flag: org_users.last_admin_guard) ──

@pytest.fixture()
def counted(monkeypatch):
    calls = []
    monkeypatch.setattr(ra, "record_would_refuse", lambda org, action, role: calls.append((org, action, role)))
    return calls


def _mode(monkeypatch, value):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"org_users.last_admin_guard": value})


@pytest.mark.parametrize("mode,refused,counts", [("off", False, 0), ("audit", False, 1), ("enforce", True, 0)])
def test_last_org_admin_guard_per_mode(db_session, org_a, monkeypatch, counted, entitlement_calls, mode, refused, counts):
    _mode(monkeypatch, mode)
    only = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "only@faa.com")
    actor = only                                              # the admin acts on themselves: the only admin leaving
    if refused:
        with pytest.raises(ForbiddenException):
            _put(db_session, actor, only, role=UserRole.BILLING_ADMIN)
        assert db_session.get(User, only.id).role == UserRole.ORG_ADMIN
    else:
        # ROLE_CREATION_RULES lets an Org Admin assign billing_admin, so this is the "demote yourself" case
        _put(db_session, actor, only, role=UserRole.BILLING_ADMIN)
    assert len(counted) == counts and all(c[1] == "org_users.last_admin_guard" for c in counted)


def test_a_second_org_admin_makes_the_change_fine_even_when_enforced(db_session, org_a, monkeypatch, counted, entitlement_calls):
    _mode(monkeypatch, "enforce")
    one = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "one@faa.com")
    _make_user(db_session, org_a, UserRole.ORG_ADMIN, "two@faa.com")
    assert _put(db_session, one, one, role=UserRole.FINANCE_APPROVER).role == UserRole.FINANCE_APPROVER


def test_enforce_also_stops_deactivating_the_last_org_admin_but_never_a_finance_approver(db_session, org_a, org_b, monkeypatch, counted):
    _mode(monkeypatch, "enforce")
    admin_a = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    fa = _make_user(db_session, org_a, UserRole.FINANCE_APPROVER, "fa@faa.com")
    assert deactivate_user(fa.id, request=None, current_user=admin_a, db=db_session)["message"]
    admin_b1 = _make_user(db_session, org_b, UserRole.ORG_ADMIN, "b1@fab.com")
    only_b = _make_user(db_session, org_b, UserRole.ORG_ADMIN, "b2@fab.com")
    # two admins in B: one may be deactivated (the other stays); then the remaining one may not be
    assert deactivate_user(only_b.id, request=None, current_user=admin_b1, db=db_session)["message"]
    assert db_session.get(User, only_b.id).is_active is False
    # admin_b1 is now the last active Org Admin of B. Another Org Admin would have to act to deactivate them; with only
    # one left nobody else can, and acting on yourself is refused already.
    from app.core.exceptions import BadRequestException

    with pytest.raises(BadRequestException):
        deactivate_user(admin_b1.id, request=None, current_user=admin_b1, db=db_session)


def test_the_server_lists_exactly_the_roles_the_org_admin_may_assign(db_session, org_a):
    admin = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "admin@faa.com")
    body = approver_status(current_user=admin, db=db_session)
    assert body["assignable_roles"] == ["billing_admin", "finance_approver", "auditor"]
    assert "org_admin" not in body["assignable_roles"] and "super_admin" not in body["assignable_roles"]


def test_users_page_and_approvals_page_get_the_same_text(db_session, org_a, org_b):
    """One source of truth: /users/approver-status and the Approvals page situation carry the same message."""
    from app.modules.tax import approval_fallback

    sole = _make_user(db_session, org_a, UserRole.ORG_ADMIN, "sole@faa.com")
    a = approver_status(current_user=sole, db=db_session)
    b = approval_fallback.situation_for(db_session, org_a.id, sole)
    assert b["mode"] == a["approval_situation"] == "sole_admin" and b["message"] == a["message"]
    assert "Tax activations are approved by Zoiko" in a["message"] and "Period close needs a Finance Approver" in a["message"]
    first = _make_user(db_session, org_b, UserRole.ORG_ADMIN, "one@fab.com")
    _make_user(db_session, org_b, UserRole.ORG_ADMIN, "two@fab.com")
    a2, b2 = approver_status(current_user=first, db=db_session), approval_fallback.situation_for(db_session, org_b.id, first)
    assert b2["mode"] == a2["approval_situation"] == "org_admins" and b2["message"] == a2["message"]
    _make_user(db_session, org_b, UserRole.FINANCE_APPROVER, "fa@fab.com")
    a3, b3 = approver_status(current_user=first, db=db_session), approval_fallback.situation_for(db_session, org_b.id, first)
    assert a3["message"] is None and b3["message"] is None and a3["approval_situation"] == b3["mode"] == "finance_approver"
