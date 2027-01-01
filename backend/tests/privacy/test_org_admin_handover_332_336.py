"""332: Zoiko adds the new Org Admin, and the previous one can go once the new one has logged in; the last one can't.
336: Zoiko staff see that an email is taken before they invite; an Org Admin never does. 337: when an invitation was sent."""
import pytest

from app.core.rate_limiter import limiter
from app.modules.auth import service as auth_service
from app.modules.auth.models import User, UserRole
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from tests.conftest import make_organization
from tests.test_tax_phase3b_packs import _user

SA, ORG = "/api/super-admin", "/api/auth/admin/users"
PASSWORD = "StrongPass123!"
WHY = "The person left the company"


@pytest.fixture()
def h(db_session, client_for, platform_admin, monkeypatch):
    limiter.reset()
    links = []
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda db, user, actor, link: links.append(link) or True)
    monkeypatch.setattr(auth_service, "send_invite_later", lambda *a, **k: None)
    org, other = make_organization(db_session, code="HAND"), make_organization(db_session, code="ELSE")
    old = _user(db_session, "old@hand.example.com", UserRole.ORG_ADMIN, org.id)
    away = _user(db_session, "away@else.example.com", UserRole.ORG_ADMIN, other.id)
    for u in (old, away):
        u.is_verified = True
    old.first_name, old.last_name = "Lena", "Old"
    db_session.commit()
    return {"db": db_session, "org": org, "other": other, "old": old, "away": away, "links": links, "staff": lambda: client_for(platform_admin),
            "as": client_for, "admin": platform_admin}


def add(h, email="new@hand.example.com", **over):
    return h["staff"]().post(f"{SA}/users/invite", json={"organization_id": h["org"].id, "email": email, "first_name": "Nora", "last_name": "New",
                                                         "role": "org_admin", "send_invite": True, "handover_from": [h["old"].id], **over})


def overview(h):
    h["db"].expire_all()
    r = h["staff"]().get(f"{SA}/organizations/{h['org'].id}/overview")
    assert r.status_code == 200, r.text
    return r.json()


def off(h, user, reason=WHY, **headers):
    return h["staff"]().put(f"{SA}/users/{user.id}/status", json={"is_active": False, "reason": reason}, headers=headers)


def test_the_previous_admin_is_offered_only_after_the_new_one_logged_in(h):
    r = add(h)
    assert r.status_code == 200, r.text
    assert overview(h)["org_admin_handovers"] == []
    assert next(a for a in overview(h)["administrators"] if a["email"] == "new@hand.example.com")["invite_sent_at"]
    assert off(h, h["old"]).status_code == 409                                          # the new one hasn't accepted yet: still the last one
    client, token = h["staff"](), h["links"][0].split("token=")[1]
    assert client.post("/api/auth/accept-invite", json={"token": token, "password": PASSWORD}).status_code == 200
    assert client.post("/api/auth/login", json={"email": "new@hand.example.com", "password": PASSWORD}).status_code == 200
    (one,) = overview(h)["org_admin_handovers"]
    assert (one["previous"]["id"], one["previous"]["name"], one["new"]["name"]) == (h["old"].id, "Lena Old", "Nora New")
    # one click with a suggested reason; the audit says it was used, and the account stays as history
    said = client.get("/api/v1/super-admin/reason-help", params={"action": "deactivate", "type": "org_admin", "id": h["old"].id}).json()
    assert said["suggestion"].startswith("Handover: Nora New is now Org Admin") and "Lena Old no longer needs access" in said["suggestion"] and "@" not in said["suggestion"]
    assert off(h, h["old"], said["suggestion"], **{"X-Reason-Suggestion": said["token"] + ".1"}).status_code == 200
    h["db"].expire_all()
    assert h["db"].get(User, h["old"].id).is_active is False and h["db"].get(User, h["old"].id).email == "old@hand.example.com"
    row = h["db"].query(PlatformAuditLog).filter_by(entity_id=h["old"].id, action=PlatformAuditAction.DEACTIVATE).one()
    assert row.reason == said["suggestion"] and row.metadata_["reason_suggestion"]["use"] == "suggested, used as-is"
    assert overview(h)["org_admin_handovers"] == [] and PlatformAuditService(h["db"]).verify_chain() is None


def test_the_last_active_org_admin_cannot_be_deactivated_from_either_side(h):
    r = off(h, h["old"])
    assert r.status_code == 409 and "only active Org Admin" in r.text
    mine = h["as"](h["old"])
    assert mine.put(f"{ORG}/{h['old'].id}", json={"is_active": False}).status_code == 409
    assert mine.delete(f"{ORG}/{h['old'].id}").status_code in (400, 409)
    h["db"].expire_all()
    assert h["db"].get(User, h["old"].id).is_active is True
    second = _user(h["db"], "two@hand.example.com", UserRole.ORG_ADMIN, h["org"].id)
    second.is_verified = True
    h["db"].commit()
    assert off(h, h["old"]).status_code == 200 and off(h, second).status_code == 409


def test_an_invitation_to_a_wrong_address_can_still_be_taken_back(h):
    new = add(h).json()["id"]
    assert off(h, h["db"].get(User, new)).status_code == 200


def test_a_takeover_names_only_admins_of_this_organization(h):
    assert add(h, handover_from=[h["away"].id]).status_code == 400
    assert h["db"].query(User).filter_by(email="new@hand.example.com").count() == 0
    assert add(h, handover_from=[]).status_code == 200                                  # both stay: nothing is suggested


def test_an_org_admin_still_cannot_add_an_org_admin(h):
    r = h["as"](h["old"]).post(ORG, json={"email": "x@hand.example.com", "first_name": "X", "last_name": "Y", "role": "org_admin"})
    assert r.status_code == 403


@pytest.mark.parametrize("active", [True, False])
def test_staff_see_that_an_email_is_taken_before_sending(h, active):
    h["away"].is_active = active
    h["db"].commit()
    r = h["staff"]().post(f"{SA}/users/email-use", json={"email": " AWAY@else.example.com ", "organization_id": h["org"].id}).json()
    assert r["in_use"] and r["account"]["id"] == h["away"].id and r["account"]["is_active"] is active
    assert ("deactivate that account and release its email first" if active else "Release the email first") in r["message"]
    refused = add(h, email="away@else.example.com")
    assert refused.status_code == 409 and r["message"] in refused.text
    assert h["staff"]().post(f"{SA}/users/email-use", json={"email": "free@else.example.com"}).json() == {"in_use": False, "message": None, "account": None}


def test_only_staff_may_ask_and_an_org_admin_keeps_the_neutral_answer(h):
    mine = h["as"](h["old"])
    assert mine.post(f"{SA}/users/email-use", json={"email": "away@else.example.com"}).status_code == 403
    said = []
    for email in ("away@else.example.com", "nobody@else.example.com"):
        r = mine.post(ORG, json={"email": email, "first_name": "A", "last_name": "B", "role": "auditor"})
        assert r.status_code == 200, r.text
        said.append(set(r.json()))
    assert said[0] == said[1]
    rows = {u["email"]: u for u in mine.get(ORG).json()["users"]}
    assert rows["away@else.example.com"]["invite_sent_at"] and rows["nobody@else.example.com"]["invite_sent_at"]      # the same for both
    assert rows["old@hand.example.com"]["invite_sent_at"] is None
