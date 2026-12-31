"""Registration (316) and invitations (317) never tell whether an email has an account elsewhere. Every call goes through the API."""
import re
from datetime import datetime, timedelta

import pytest

from app.core.rate_limiter import limiter
from app.core.time_utils import utc_now_naive
from app.modules.auth import held_invites, service, signup
from app.modules.auth.models import User, UserRole
from app.modules.organizations.models import Organization
from app.modules.super_admin.user_admin_service import UserAdminService
from tests.conftest import count_queries
from tests.privacy.test_org_users_282_293 import USERS, place  # noqa: F401 - the two-organization fixture

PASSWORD = "Zebra8Kite!Moon"
KNOWN = "person@theirs.example"


@pytest.fixture()
def mails(monkeypatch):
    limiter.reset()                                 # the other tests of this minute count too
    out = []
    monkeypatch.setattr("app.modules.notifications.service.dispatch_email", lambda **kw: out.append(kw))
    monkeypatch.setattr(service, "_send_registration_emails", lambda *a: None)
    return out


def register(place, email, **over):  # noqa: F811
    return place.client.post("/api/auth/register", json={"organization": "New Co", "name": "Nia New", "email": email, "password": PASSWORD,
                                                         "country": "United Kingdom", "intended_plan": "essentials", **over})


def link_token(mail):
    return mail["context"]["verify_url"].split("#token=")[1]


# ── 316 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_316_a_new_and_a_known_email_get_one_reply_after_the_same_work(place, mails, monkeypatch):  # noqa: F811
    hashed = []
    real = signup.hash_password
    monkeypatch.setattr(signup, "hash_password", lambda p: hashed.append(1) or real(p))
    place.user("closed@theirs.example", UserRole.AUDITOR, place.other, active=False)
    seen = {}
    for email in ("fresh@new.example", KNOWN, "PERSON@Theirs.example", "closed@theirs.example"):
        hashed.clear()
        with count_queries(place.db) as n:
            r = register(place, email)
        seen[email] = (r.status_code, r.text, n["n"], len(hashed))
    assert len(set(seen.values())) == 1 and seen[KNOWN][0] == 200 and seen[KNOWN][3] == 1, seen
    assert r.json() == {"message": "Check your email to continue."}
    assert place.db.query(Organization).count() == 2 and place.db.query(User).filter(User.email == "fresh@new.example").count() == 0
    assert [m["template_id"] for m in mails] == ["ZB-SEC-001", "ZB-SEC-021", "ZB-SEC-021", "ZB-SEC-021"]


def test_316_the_link_creates_the_organization_once(place, mails):  # noqa: F811
    register(place, "Fresh@New.example", currency="GBP")
    token = link_token(mails[0])
    assert PASSWORD not in token and "New Co" not in token
    r = place.client.post("/api/auth/register/confirm", json={"token": token})
    assert r.status_code == 200, r.text
    assert r.json()["organization_name"] == "New Co" and r.json()["user"]["role"].lower() == "org_admin" and r.json()["access_token"]
    admin = place.db.query(User).filter(User.email == "fresh@new.example").one()
    org = place.db.get(Organization, admin.organization_id)
    assert (org.currency, org.timezone) == ("GBP", "Europe/London")                # what was not filled in still follows the country
    assert place.client.post("/api/auth/login", json={"email": "fresh@new.example", "password": PASSWORD}).status_code == 200
    again = place.client.post("/api/auth/register/confirm", json={"token": token})
    assert again.status_code == 400 and "already have an account" in again.text
    assert place.db.query(Organization).count() == 3


@pytest.mark.parametrize("country,state,city,postcode,phone", [
    ("United Kingdom", "Scotland", "Glasgow", "G2 1AL", "+44 7400 123456"), ("India", "Karnataka", "Bengaluru", "560001", "+91 98765 43210"),
    ("Australia", "Victoria", "Geelong", "3220", "+61 412 345 678")])
def test_375_the_address_of_the_form_reaches_the_organization(place, mails, country, state, city, postcode, phone):  # noqa: F811
    register(place, "fresh@new.example", country=country, state=state, city=city, postal_code=postcode, phone=phone, address="1 High Street")
    assert place.client.post("/api/auth/register/confirm", json={"token": link_token(mails[0])}).status_code == 200
    admin = place.db.query(User).filter(User.email == "fresh@new.example").one()
    org = place.db.get(Organization, admin.organization_id)
    assert (org.country, org.state, org.city, org.postal_code, org.phone) == (country, state, city, postcode, phone)


def test_316_a_changed_or_old_link_does_nothing(place, mails, monkeypatch):  # noqa: F811
    register(place, "fresh@new.example")
    token = link_token(mails[0])
    for bad in ("x", token[:-4] + "AAAA"):
        r = place.client.post("/api/auth/register/confirm", json={"token": bad})
        assert r.status_code == 400 and "not valid or has expired" in r.text
    monkeypatch.setattr(signup, "LINK_SECONDS", -1)
    assert place.client.post("/api/auth/register/confirm", json={"token": token}).status_code == 400
    assert place.db.query(Organization).count() == 2


def test_316_the_owner_is_told_and_the_text_a_stranger_typed_is_not_mailed():
    from app.modules.notifications.service import render_notification
    from app.modules.notifications.template_registry import get_template_meta

    subject, html = render_notification(get_template_meta("ZB-SEC-021"), {"recipient_first_name": "Pia", "signin_url": "https://x.test/login"})
    assert subject == "Someone tried to register with your email" and "Pia" in html and "nothing has changed" in html
    subject, html = render_notification(get_template_meta("ZB-SEC-001"), {"recipient_first_name": "there", "verify_url": "https://x.test/r#token=abc"})
    assert "Confirm this email address" in html and "https://x.test/r#token=abc" in html


def test_316_a_typed_name_never_reaches_a_stranger(place, mails):  # noqa: F811
    register(place, "fresh@new.example", name="Win a prize at evil.example", organization="Cheap Pills")
    said = " ".join(str(v) for k, v in mails[0]["context"].items() if k != "verify_url")
    assert "prize" not in said and "Pills" not in said


def test_316_the_rate_limit_stays(place, mails, monkeypatch):  # noqa: F811
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    codes = [register(place, KNOWN if i % 2 else f"n{i}@new.example").status_code for i in range(6)]
    limiter.reset()
    assert codes == [200] * 5 + [429]


# ── 317 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def shape(body, *drop):
    """What an admin can compare between two emails. Two invitations are never sent at the same instant, so the time of sending
    (item 337) becomes "just now": it has to be there, and fresh, for every email alike."""
    out = {k: v for k, v in body.items() if k not in ("id", "email", "created_at", *drop)}
    if out.get("invite_sent_at"):
        age = (utc_now_naive() - datetime.fromisoformat(out["invite_sent_at"])).total_seconds()
        out["invite_sent_at"] = "just now" if 0 <= age < 60 else out["invite_sent_at"]
    return out


@pytest.fixture()
def own_minute():
    """The invitations of this test and of the tests around it don't share one per-minute limit."""
    limiter.reset()
    yield
    limiter.reset()


def test_337_the_time_of_sending_says_nothing_about_the_email(own_minute, place):  # noqa: F811
    from app.modules.auth.models import SecurityActionToken

    for email in ("free@new.example", KNOWN, "boss@staff.example"):
        user_id = place.invite(email).json()["id"]

        def sent():
            place.db.expire_all()
            return next(shape(u) for u in place.call(place.admin, "GET", USERS).json()["users"] if u["id"] == user_id)["invite_sent_at"]

        assert sent() == "just now", email
        place.db.query(SecurityActionToken).filter_by(user_id=user_id).update({"created_at": utc_now_naive() - timedelta(days=2)})
        place.db.commit()
        assert sent() != "just now", email
        assert place.call(place.admin, "POST", f"{USERS}/{user_id}/resend-invite").status_code == 200
        assert sent() == "just now", email                       # Resend moves it for every email


def test_317_the_reply_the_list_and_the_counts_are_the_same_for_every_email(place):  # noqa: F811
    seen = {}
    for email in ("free@new.example", KNOWN, "boss@staff.example"):
        with count_queries(place.db) as n:
            r = place.invite(email)
        assert r.status_code == 200 and r.json()["email"] == email, r.text
        assert "held" not in r.text and "invalid" not in r.text
        row = next(u for u in place.call(place.admin, "GET", USERS).json()["users"] if u["id"] == r.json()["id"])
        assert row["email"] == email
        seen[email] = (str(shape(r.json())), str(shape(row)), n["n"])
    assert len(set(seen.values())) == 1, seen
    assert [m["email"] for m in place.mails] == ["free@new.example"]                              # only the one that can be invited
    assert place.call(place.admin, "GET", f"{USERS}/summary").json()["invited"] == 3
    again = [place.invite(e) for e in ("free@new.example", KNOWN, "boss@staff.example")]
    assert {(r.status_code, r.json()["message"]) for r in again} == {(400, "This person is already in your organization.")}


def test_317_search_revoke_resend_and_edit_are_the_same_too(place):  # noqa: F811
    ids = {e: place.invite(e).json()["id"] for e in ("free@new.example", KNOWN)}
    find = lambda text: {u["email"] for u in place.call(place.admin, "GET", f"{USERS}?search={text}").json()["users"]}  # noqa: E731
    assert find("person@th") == {KNOWN} and find("free@") == {"free@new.example"}
    assert find("held") == find("zoikobilling") == set()                                          # the stored address is never found
    for step, body in (("resend-invite", None), ("", {"first_name": "Nia"}), ("revoke-invite", None), ("resend-invite", None)):
        out = [place.call(place.admin, "PUT" if body else "POST", f"{USERS}/{i}{'/' + step if step else ''}", body) for i in ids.values()]
        got = {(r.status_code, str({k: v for k, v in r.json().items() if k not in ("id", "email", "created_at", "request_id", "correlation_id", "timestamp", "path")})) for r in out}
        assert len(got) == 1, (step, got)
        if step == "resend-invite" and body is None and out[0].status_code == 200:
            assert out[0].json()["message"] == held_invites.INVITE_RECORDED
    assert place.invite(KNOWN).json()["id"] == ids[KNOWN]                                         # invited again after a revoke
    assert {m["email"] for m in place.mails} == {"free@new.example"}


def test_317_zoiko_sees_it_and_resend_works_once_the_email_is_free(place):  # noqa: F811
    invited = place.invite(KNOWN).json()["id"]
    entry = place.audit("user_created")[-1]
    assert entry.metadata_["held"] is True and entry.new_values["email"] == KNOWN
    place.theirs.is_active = False
    place.db.commit()
    rows = place.call(place.staff, "GET", "/api/super-admin/users?tenant_only=true").json()["users"]
    assert {(u["id"], u["email"], u["invite_held"]) for u in rows if u["email"] == KNOWN} == {(invited, KNOWN, True), (place.theirs.id, KNOWN, False)}
    UserAdminService(place.db).release_email(actor=place.staff, user_id=place.theirs.id, reason="moved to another company")
    place.db.commit()
    assert place.call(place.admin, "POST", f"{USERS}/{invited}/resend-invite").json()["message"] == held_invites.INVITE_RECORDED
    place.db.expire_all()
    assert place.db.get(User, invited).email == KNOWN and place.mails[-1]["email"] == KNOWN and place.link_works()


def test_317_nothing_is_ever_mailed_to_a_held_address(place, monkeypatch):  # noqa: F811
    from app.modules.notifications.service import check_send_allowed
    from app.services.email_service import send_approval_email

    held = held_invites.held_email(place.org.id, KNOWN)
    assert held_invites.shown_email(held) == KNOWN and held_invites.shown_email("a@b.example") == "a@b.example"
    assert check_send_allowed(place.db, held, None, None).allowed is False
    assert send_approval_email(held, None, {"subject": "x"}, db=place.db) is False
    longest = "a" * (held_invites.MAX_INVITE_EMAIL - 12) + "@abc.example"
    assert len(longest) == held_invites.MAX_INVITE_EMAIL and len(held_invites.held_email(9_999_999, longest)) <= User.email.type.length
    assert re.fullmatch(r"[a-z0-9+.@]+", held)
