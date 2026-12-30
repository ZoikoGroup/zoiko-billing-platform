"""Users of an organization (30 Dec 2026): own profile (282), look-alike domains (284), revoke and invite again (285), no
cross-organization enumeration (286) and Release email (293). Every call goes through the API with a real sign-in token."""
import pytest
from fastapi.testclient import TestClient

from app.core import auth_cache
from app.core.security import create_access_token, create_refresh_token
from app.database import get_db
from app.main import app
from app.modules.auth import service
from app.modules.auth.models import PlatformRole, SecurityActionPurpose, User, UserRole
from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService
from app.modules.super_admin.models import PlatformAuditLog
from tests.conftest import count_queries, make_organization

USERS = "/api/auth/admin/users"
NEUTRAL = "We can't invite this email. Contact Zoiko support."


class Place:
    def __init__(self, db, client, mails):
        self.db, self.client, self.mails = db, client, mails
        self.org, self.other = make_organization(db, code="MINE", name="Mine"), make_organization(db, code="THEIRS", name="Theirs")
        self.org.email = "office@mine.example"
        self.admin = self.user("admin@group.example", UserRole.ORG_ADMIN, self.org)
        self.theirs = self.user("person@theirs.example", UserRole.AUDITOR, self.other)
        self.staff = self.user("boss@staff.example", UserRole.SUPER_ADMIN, None, platform_role=PlatformRole.PLATFORM_ADMINISTRATOR)

    def user(self, email, role, org, active=True, verified=True, **kw):
        u = User(email=email, hashed_password="x", role=role, organization_id=org.id if org else None, first_name="Test", last_name="User",
                 phone="", is_active=active, is_verified=verified, **kw)
        self.db.add(u)
        self.db.commit()
        return u

    def call(self, who, method, path, body=None):
        headers = {"Authorization": f"Bearer {create_access_token(data=service._token_claims(who))}"}
        return self.client.request(method, path, json=body, headers=headers)

    def invite(self, email, who=None, **over):
        return self.call(who or self.admin, "POST", USERS, {"email": email, "first_name": "New", "last_name": "Person", "role": "auditor", **over})

    def audit(self, field):
        self.db.expire_all()
        return [r for r in self.db.query(PlatformAuditLog).order_by(PlatformAuditLog.id) if (r.metadata_ or {}).get("field") == field]

    def link_works(self, n=-1):
        token = self.mails[n]["invite_link"].split("token=")[1]
        return service.validate_action_token(self.db, token, SecurityActionPurpose.INVITE) is not None


@pytest.fixture()
def place(db_session, monkeypatch):
    mails = []
    monkeypatch.setattr("app.services.email_service.send_user_invite_email", lambda **kw: mails.append(kw) or True)
    monkeypatch.setattr(EntitlementEnforcementService, "assert_seat_available", lambda self, **kw: None)
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)
    app.dependency_overrides[get_db] = lambda: db_session
    yield Place(db_session, TestClient(app), mails)
    app.dependency_overrides.clear()


# ── 286. no enumeration ──────────────────────────────────────────────────────────────────────────────────────────

def test_286_other_organizations_and_zoiko_staff_get_one_neutral_reply(place):
    place.user("closed@theirs.example", UserRole.AUDITOR, place.other, active=False)
    replies = [place.invite(e) for e in ("person@theirs.example", "PERSON@Theirs.example", "closed@theirs.example", "boss@staff.example")]
    for r in replies:
        assert r.status_code == 400 and NEUTRAL in r.text and "exist" not in r.text.lower() and "Theirs" not in r.text, r.text
    shape = {tuple(sorted((k, str(v)) for k, v in r.json().items() if k not in ("request_id", "correlation_id", "timestamp"))) for r in replies}
    assert len(shape) == 1, shape
    assert place.mails == [] and place.audit("user_created") == []


def test_286_your_own_organization_gets_the_friendly_reply_after_the_same_work(place):
    colleague = place.user("colleague@mine.example", UserRole.AUDITOR, place.org)
    counts = {}
    for email in (colleague.email, "person@theirs.example", "boss@staff.example"):
        with count_queries(place.db) as n:
            r = place.invite(email)
        counts[email] = n["n"]
        assert r.status_code == 400 and ("already in your organization" in r.text) is (email == colleague.email), r.text
    assert len(set(counts.values())) == 1, counts                                # the same queries, so no difference in time


# ── 285. revoke, resend, correct the email ───────────────────────────────────────────────────────────────────────

def test_285_a_revoked_invitation_ends_at_once_and_a_corrected_one_works(place):
    wrong = place.invite("venu@gorup.example").json()
    assert place.link_works()
    r = place.call(place.admin, "POST", f"{USERS}/{wrong['id']}/revoke-invite")
    assert r.status_code == 200 and r.json()["is_active"] is False, r.text
    assert not place.link_works()
    assert place.db.get(User, wrong["id"]).email == "venu@gorup.example"         # kept as history
    assert place.invite("venu@group.example").status_code == 200 and place.link_works()
    for path in ("revoke-invite", "resend-invite"):
        r = place.call(place.admin, "POST", f"{USERS}/{wrong['id']}/{path}")
        assert r.status_code == 400 and "revoked" in r.text, r.text
    entry = place.audit("invitation_revoked")[-1]
    assert entry.new_values["email"] == "venu@gorup.example" and entry.actor_id == place.admin.id
    assert [e.new_values["email"] for e in place.audit("user_created")] == ["venu@gorup.example", "venu@group.example"]


def test_285_the_same_email_can_be_invited_again_after_a_revoke(place):
    first = place.invite("back@group.example").json()
    place.call(place.admin, "POST", f"{USERS}/{first['id']}/revoke-invite")
    again = place.invite("back@group.example", role="billing_admin", first_name="Bea")
    assert again.status_code == 200, again.text
    body = again.json()
    assert (body["id"], body["role"], body["first_name"], body["is_active"]) == (first["id"], "billing_admin", "Bea", True)
    assert place.link_works() and not place.link_works(0)
    assert len(place.audit("invited_again")) == 1
    assert place.invite("back@group.example").status_code == 400


def test_285_only_a_pending_invitation_of_your_own_organization_can_be_revoked(place):
    colleague = place.user("colleague@mine.example", UserRole.AUDITOR, place.org)
    assert "already set up" in place.call(place.admin, "POST", f"{USERS}/{colleague.id}/revoke-invite").text
    pending = place.user("pending@theirs.example", UserRole.AUDITOR, place.other, verified=False)
    assert place.call(place.admin, "POST", f"{USERS}/{pending.id}/revoke-invite").status_code == 404
    assert place.call(colleague, "POST", f"{USERS}/{pending.id}/revoke-invite").status_code == 403
    assert place.db.get(User, pending.id).is_active


# ── 284. the organization's own domains ──────────────────────────────────────────────────────────────────────────

def test_284_the_screen_gets_the_domains_to_compare_with(place):
    assert place.call(place.admin, "GET", f"{USERS}/approver-status").json()["email_domains"] == ["group.example", "mine.example"]
    place.org.email = "someone@gmail.com"
    place.db.commit()
    assert place.call(place.admin, "GET", f"{USERS}/approver-status").json()["email_domains"] == ["group.example"]


# ── 282. your own profile ────────────────────────────────────────────────────────────────────────────────────────

def test_282_a_person_changes_their_own_name_and_phone_only(place):
    me = "/api/auth/me/profile"
    r = place.call(place.theirs, "PATCH", me, {"first_name": "Ana", "phone": "+61 2 9374 4000"})
    assert r.status_code == 200 and r.json()["first_name"] == "Ana" and r.json()["last_name"] == "User" and "9374" in r.json()["phone"], r.text
    entry = place.audit("own_profile")[-1]
    assert entry.old_values["first_name"] == "Test" and entry.new_values["first_name"] == "Ana" and entry.organization_id == place.other.id
    for extra in ({"role": "org_admin"}, {"email": "x@group.example"}, {"organization_id": place.org.id}, {"is_active": True}):
        assert place.call(place.theirs, "PATCH", me, {"first_name": "Eve", **extra}).status_code == 422, extra
    assert place.call(place.theirs, "PATCH", me, {"first_name": None}).status_code == 422
    assert place.call(place.theirs, "PATCH", me, {"first_name": "@@##"}).status_code == 422
    place.db.expire_all()
    assert (place.theirs.first_name, place.theirs.role, place.theirs.email) == ("Ana", UserRole.AUDITOR, "person@theirs.example")
    assert place.call(place.staff, "PATCH", me, {"first_name": "Zoe"}).status_code == 403


# ── 293. release email ───────────────────────────────────────────────────────────────────────────────────────────

def release(place, user, who=None, **body):
    return place.call(who or place.staff, "POST", f"/api/super-admin/users/{user.id}/release-email",
                      {"reason": "Moved to another company", "confirm": True, **body})


def test_293_a_released_email_can_be_invited_anywhere_and_the_old_account_stays_closed(place):
    old = place.theirs
    raw, _ = service._issue_action_token(place.db, old.email, old.organization_id, SecurityActionPurpose.RESET, user_id=old.id)
    no_id, _ = service._issue_action_token(place.db, old.email, old.organization_id, SecurityActionPurpose.RESET)      # a link from before ids
    refresh = create_refresh_token(data=service._token_claims(old))
    old.is_active = False
    place.db.commit()
    assert NEUTRAL in place.invite("person@theirs.example").text
    r = release(place, old)
    assert r.status_code == 200 and "person@theirs.example is free" in r.text, r.text
    place.db.expire_all()
    assert old.email == f"released+{old.id}@zoikobilling.invalid" and not old.is_active and old.organization_id == place.other.id
    entry = place.audit("email_released")[-1]
    assert (entry.old_values["email"], entry.new_values["email"], entry.reason) == ("person@theirs.example", old.email, "Moved to another company")
    assert entry.new_values["links_ended"] == 2
    new = place.invite("person@theirs.example")
    assert new.status_code == 200 and new.json()["id"] != old.id and new.json()["organization_id"] == place.org.id, new.text
    for token in (raw, no_id):                                                   # an old link never opens the new account
        assert service.validate_action_token(place.db, token, SecurityActionPurpose.RESET) is None
    assert place.client.post("/api/auth/refresh", json={"refresh_token": refresh}).status_code == 401
    assert place.call(old, "GET", "/api/auth/me").status_code == 401
    for method, path, body in (("PUT", f"/api/super-admin/users/{old.id}/status", {"is_active": True, "reason": "Open it again"}),
                               ("PUT", f"/api/super-admin/users/{old.id}/reset-password", None)):
        r = place.call(place.staff, method, path, body)
        assert r.status_code == 400 and "released" in r.text, r.text
    their_admin = place.user("admin@theirs.example", UserRole.ORG_ADMIN, place.other)
    r = place.call(their_admin, "PUT", f"{USERS}/{old.id}", {"is_active": True})
    assert r.status_code == 400 and "released" in r.text, r.text
    assert "already released" in release(place, old).text
    row = [u for u in place.call(place.staff, "GET", "/api/super-admin/users?derived_status=suspended&tenant_only=true").json()["users"] if u["id"] == old.id]
    assert row and row[0]["email_released"] is True


def test_293_what_is_refused(place):
    assert "still active" in release(place, place.theirs).text
    gone = place.user("gone@staff.example", UserRole.SUPER_ADMIN, None, active=False)
    assert release(place, gone).status_code == 403
    only = place.user("only@theirs.example", UserRole.ORG_ADMIN, place.other, active=False)
    assert "only Org Admin" in release(place, only).text
    place.user("second@theirs.example", UserRole.ORG_ADMIN, place.other)
    assert release(place, only, reason=" ").status_code in (400, 422) and release(place, only, confirm=False).status_code == 422
    assert release(place, only, who=place.admin).status_code == 403
    place.db.expire_all()
    assert [u.email for u in (place.theirs, gone, only)] == ["person@theirs.example", "gone@staff.example", "only@theirs.example"]
    assert release(place, only).status_code == 200


def test_293_the_deactivated_list_can_leave_out_zoiko_staff(place):
    place.user("gone@staff.example", UserRole.SUPER_ADMIN, None, active=False)
    closed = place.user("closed@theirs.example", UserRole.AUDITOR, place.other, active=False)
    got = place.call(place.staff, "GET", "/api/super-admin/users?derived_status=suspended&tenant_only=true").json()
    assert [u["id"] for u in got["users"]] == [closed.id] and got["total"] == 1
