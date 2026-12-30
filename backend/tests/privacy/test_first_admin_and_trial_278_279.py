"""278: Zoiko makes an organization and invites its first Org Admin by email, without the checkout.
279: a registration only says the trial started when a trial is really attached."""
import pytest

from app.core.rate_limiter import limiter
from app.modules.auth import service as auth_service, signup
from app.modules.auth.models import User, UserRole
from app.modules.commercial.models import CommercialAccount, CommercialSubscription
from tests.test_plan_change_orchestration import _plan_with_published_version

INVITE = "/api/super-admin/users/invite"
PASSWORD = "StrongPass123!"


@pytest.fixture()
def links(monkeypatch):
    sent = []
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda db, user, actor, link: sent.append((user.email, link)) or True)
    return sent


@pytest.fixture(autouse=True)
def signup_mails(monkeypatch):
    """The sign-up email carries the link that creates the organization (item 316)."""
    sent = []
    limiter.reset()
    monkeypatch.setattr(signup, "send_signup_email", lambda email, token, first_name, known: sent.append(token))
    _register.sent = sent
    return sent


def _register(client, email, **over):
    r = client.post("/api/auth/register", json={"organization": "Acme Corp", "name": "Ada Admin", "email": email, "password": PASSWORD,
                                                   "country": "Australia", "intended_plan": "essentials", "start_mode": "trial", **over})
    assert r.status_code == 200 and "access_token" not in r.text, r.text
    return client.post("/api/auth/register/confirm", json={"token": _register.sent[-1]})


def test_278_an_internal_company_gets_its_first_admin_by_email_and_pays_nothing(db_session, client_for, platform_admin, links):
    _plan_with_published_version(db_session, "essentials", price_amount=49)
    db_session.commit()
    staff = client_for(platform_admin)
    r = staff.post("/api/organizations/", json={"organization_name": "Zoiko Group Services", "country": "Australia"})
    assert r.status_code in (200, 201), r.text
    org = r.json()["id"]
    assert staff.get(f"/api/super-admin/organizations/{org}/overview").json()["administrators"] == []
    body = {"organization_id": org, "email": "first@example.com", "first_name": "Mia", "last_name": "Chen", "role": "org_admin", "send_invite": True}
    r = staff.post(INVITE, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["invite_email_sent"] is True and links[0][1].split("token=")[1] not in r.text      # nobody at Zoiko gets the link
    shown = staff.get(f"/api/super-admin/organizations/{org}/overview").json()["administrators"]
    assert [(a["role"], a["is_verified"]) for a in shown] == [("org_admin", False)]
    assert staff.post(INVITE, json={**body, "email": "b@example.com", "role": "billing_admin"}).status_code == 403      # unchanged rule
    # the person sets their own password from the link, once
    token = links[0][1].split("token=")[1]
    assert staff.post("/api/auth/accept-invite", json={"token": token, "password": PASSWORD}).status_code == 200
    assert staff.post("/api/auth/accept-invite", json={"token": token, "password": "Another#Pass123"}).status_code in (400, 401, 404, 410)
    login = staff.post("/api/auth/login", json={"email": "first@example.com", "password": PASSWORD})
    assert login.status_code == 200 and login.json()["user"]["role"].lower() == "org_admin"


def test_278_only_staff_can_invite_into_another_organization(db_session, client_for, platform_admin, links):
    r = client_for(platform_admin).post("/api/organizations/", json={"organization_name": "Quiet Co", "country": "Australia"})
    _register(client_for(platform_admin), "own@example.com")
    owner = db_session.query(User).filter_by(email="own@example.com").one()
    r = client_for(owner).post(INVITE, json={"organization_id": r.json()["id"], "email": "x@example.com", "first_name": "X", "role": "org_admin"})
    assert r.status_code == 403 and links == []


def test_279_a_trial_registration_has_the_trial_the_page_speaks_of(db_session, client_for, platform_admin):
    _plan_with_published_version(db_session, "essentials", price_amount=49)
    db_session.commit()
    r = _register(client_for(platform_admin), "trial@example.com")
    assert r.status_code == 200, r.text
    ends = r.json()["trial_ends_at"]
    assert ends
    admin = db_session.query(User).filter_by(email="trial@example.com").one()
    assert admin.role == UserRole.ORG_ADMIN
    out = client_for(admin).get("/billing/workspace/zoiko-subscription").json()                  # what My Organization reads
    assert out["subscription"]["status"].lower() == "trialing" and out["subscription"]["trial_ends_at"][:10] == ends[:10]


def test_279_without_a_plan_it_does_not_say_a_trial_started_and_it_can_be_started_later(db_session, client_for, platform_admin):
    r = _register(client_for(platform_admin), "noplan@example.com")
    assert r.status_code == 200 and r.json()["trial_ends_at"] is None
    admin = db_session.query(User).filter_by(email="noplan@example.com").one()
    account = db_session.query(CommercialAccount).filter_by(organization_id=admin.organization_id).one()
    assert db_session.query(CommercialSubscription).filter_by(commercial_account_id=account.id).count() == 0
    _plan_with_published_version(db_session, "essentials", price_amount=49)
    db_session.commit()
    me = client_for(admin)
    assert me.post("/billing/workspace/start-trial").status_code == 200
    assert me.get("/billing/workspace/zoiko-subscription").json()["subscription"]["status"].lower() == "trialing"


def test_279_buying_now_reports_no_trial(db_session, client_for, platform_admin):
    _plan_with_published_version(db_session, "essentials", price_amount=49)
    db_session.commit()
    r = _register(client_for(platform_admin), "paid@example.com", start_mode="paid").json()
    assert r["trial_ends_at"] is None and r["payment_token"]
