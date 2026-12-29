"""Item 115: a closed Super Admin page names who holds the roles that open it. Names of active Zoiko staff only."""
import pytest

from app.modules.auth.models import PlatformRole, User, UserPlatformRole, UserRole
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin

URL = "/api/super-admin/platform-role-holders"


def ask(client, roles):
    return client.get(URL, params={"roles": roles})


@pytest.fixture()
def staff(db_session):
    db = db_session
    ada = make_super_admin(db, "ada@zoiko.example", PlatformRole.RELEASE_SIGNATORY)
    ada.first_name, ada.last_name = "Ada", "Test"
    second = make_super_admin(db, "bo@zoiko.example", PlatformRole.SUPPORT_OPERATOR)      # the role as an extra one
    second.first_name = second.last_name = ""
    db.add(UserPlatformRole(user_id=second.id, platform_role=PlatformRole.RELEASE_SIGNATORY))
    gone = make_super_admin(db, "gone@zoiko.example", PlatformRole.RELEASE_SIGNATORY)
    gone.is_active = False
    db.commit()
    return {"ada": ada, "bo": second}


def test_names_active_holders_in_the_order_asked_and_nothing_else(db_session, client_for, staff):
    r = ask(client_for(staff["bo"]), "release_signatory,tax_publisher")
    assert r.status_code == 200, r.text
    assert r.json() == {"roles": [{"role": "release_signatory", "holders": ["Ada Test (ada@zoiko.example)", "bo@zoiko.example"]},
                                  {"role": "tax_publisher", "holders": []}]}


@pytest.mark.parametrize("role", [None, *PlatformRole])
def test_any_zoiko_staff_member_may_ask_whatever_their_role(db_session, client_for, staff, role):
    who = make_super_admin(db_session, "asker@zoiko.example", role or PlatformRole.AUDITOR)
    if role is None:
        who.platform_role = None
        db_session.commit()
    assert ask(client_for(who), "release_signatory").status_code == 200


@pytest.mark.parametrize("role", [UserRole.ORG_ADMIN, UserRole.BILLING_ADMIN, UserRole.FINANCE_APPROVER, UserRole.AUDITOR])
def test_tenant_users_are_refused(db_session, client_for, staff, role):
    org = make_organization(db_session, code="T115", name="Tenant 115")
    user = User(email="t@tenant.example", hashed_password="x", role=role, organization_id=org.id, is_active=True,
                first_name="Tea", last_name="Test")
    db_session.add(user)
    db_session.commit()
    r = ask(client_for(user), "release_signatory")
    assert r.status_code == 403 and "zoiko.example" not in r.text


def test_an_unknown_or_missing_role_is_refused(client_for, staff):
    c = client_for(staff["ada"])
    assert ask(c, "release_signatory,owner").status_code == 400
    assert c.get(URL).status_code == 422


def test_asking_does_not_open_the_page_or_the_role_editor(client_for, staff):
    """The access rules stay as they were: a support operator can read the names, not the roles screen."""
    from app.core.capabilities import has_capability

    c = client_for(staff["bo"])
    assert ask(c, "auditor").status_code == 200
    assert c.get(f"/api/super-admin/users/{staff['ada'].id}/platform-role").status_code == 403
    assert not has_capability(staff["bo"], "platform_role.manage")
