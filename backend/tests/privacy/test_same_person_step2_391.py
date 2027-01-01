"""Item 391 (1 Jan 2027): whoever asked for or approved step 1 in the organization can't decide step 2 for Zoiko, also not with a
second login. Every request here goes through the real request, Finance Approver and Zoiko routes."""
from datetime import timedelta
from types import SimpleNamespace as N

import pytest

from app.core.time_utils import utc_now_naive
from app.modules.auth.models import LoginChoiceToken, PlatformRole, UserRole
from app.modules.billing.models import BillingAuditLog
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import same_person, tenant_migration as tm
from app.modules.tax.models import EntityTaxActivation
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_less_manual_work_203_235 import (  # noqa: F401
    SA, STAFF, WHY, _ask_move, _bundle, _get, _ready_company, _states, w,
)
from tests.test_tax_phase3b_packs import _user

MOVES = "/api/v1/tax/regime-migrations"
SAME = "Someone who requested or approved step 1 can't confirm step 2"


@pytest.mark.parametrize("a, b, one", [
    ("Ada@Example.com", "ada@example.com", True), ("ada+zoiko@example.com", "ada@example.com", True),
    ("a.da.l@gmail.com", "adal+x@googlemail.com", True), ("a.da@example.com", "ada@example.com", False),
    ("ada@example.com", "ada@example.org", False), ("+x@example.com", "+y@example.com", False), ("", "", False), (None, None, False)])
def test_which_addresses_lead_to_one_mailbox(a, b, one):
    left, right = same_person.mailbox(a), same_person.mailbox(b)
    assert (left is not None and left == right) is one


def _log(w):
    w["db"].rollback()                                                  # only what was really saved counts
    return (w["db"].query(PlatformAuditLog).filter(PlatformAuditLog.reason == SAME).order_by(PlatformAuditLog.id).all())


def _org_log(w):
    return w["db"].query(BillingAuditLog).filter_by(organization_id=w["org"].id).count()


def _rename(w, who, email):
    w[who].email = email
    w["db"].commit()


def _link(w, tenant):
    """What a login leaves behind when one password opened both accounts. It is long expired: who it was doesn't expire."""
    w["db"].add(LoginChoiceToken(token_hash="h" * 64, staff_user_id=w["tta"].id, tenant_user_id=w[tenant].id,
                                 expires_at=utc_now_naive() - timedelta(days=90)))
    w["db"].commit()


WAYS = [pytest.param(lambda w, who: _rename(w, who, "TTA+org@zoiko.example"), id="email"),
        pytest.param(lambda w, who: _link(w, who), id="one password")]


def _approved_move(w, client_for, sale_types_first=True):
    eid = _ready_company(w, client_for(w["admin"]))
    if sale_types_first:
        other = make_super_admin(w["db"], "first@zoiko.example", PlatformRole.TENANT_TAX_APPROVER)
        w["db"].commit()
        parts = [{"kind": p["kind"], "id": p["id"]} for p in _bundle(client_for(other), eid)["parts"]]
        r = client_for(other).post(f"{SA}/bundles/{eid}/decide", json={"parts": parts, "approve": True, "reason": WHY})
        assert {i["result"] for i in r.json()["items"]} == {"approved"}, r.text
        other.is_active = False
        w["db"].commit()
    row = _ask_move(w, eid)
    r = client_for(w["checker"]).post(f"{MOVES}/{row.id}/approve", json={"reason": WHY})
    assert r.status_code == 200, r.text
    return eid, row


# ── the move ─────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("who", ["admin", "checker"])
@pytest.mark.parametrize("join", WAYS)
@pytest.mark.parametrize("verb", ["confirm", "decline"])
def test_the_requester_or_approver_cannot_decide_the_move_with_a_second_login(w, client_for, who, join, verb):
    _eid, row = _approved_move(w, client_for)
    join(w, who)
    before = _org_log(w)
    r = client_for(w["tta"]).post(f"{MOVES}/{row.id}/{verb}", json={"reason": WHY})
    assert r.status_code == 403 and SAME in r.text and "@" not in r.text
    w["db"].expire_all()
    assert row.status == "APPROVED" and row.confirmed_by is None
    entry, = _log(w)                                                    # kept, though the decision was refused
    assert (entry.actor_id, entry.entity_id, entry.organization_id) == (w["tta"].id, row.id, w["org"].id)
    assert _org_log(w) == before                                        # and only Zoiko has it


def test_one_account_that_is_both_is_one_person(w):
    move = N(requested_by=w["tta"].id, approver_id=w["checker"].id, status="APPROVED")
    assert same_person.problem(w["db"], "regime_migration", move, w["tta"]) == SAME
    assert same_person.same(w["db"], N(id=7, email=None), N(id=7, email=None))             # also without an email to compare


def test_somebody_else_confirms_and_the_record_shows_who_did_what(w, client_for):
    _eid, row = _approved_move(w, client_for)
    assert client_for(w["tta"]).post(f"{MOVES}/{row.id}/confirm", json={"reason": WHY}).status_code == 200
    card, = tm.pending_confirmations(w["db"], w["tta"])["recent_confirmed"]
    assert [w[k].email in c["person"] for k, c in zip(("admin", "checker", "tta"), card["chain"])] == [True] * 3
    assert not any(c["same_person_as"] for c in card["chain"]) and not _log(w)


def test_a_missing_account_is_refused_and_has_to_be_asked_again(w, client_for):
    _eid, row = _approved_move(w, client_for)
    row.approver_id = 10 ** 8
    w["db"].commit()
    r = client_for(w["tta"]).post(f"{MOVES}/{row.id}/confirm", json={"reason": WHY})
    assert r.status_code == 403 and "ask again" in r.text
    assert w["db"].query(PlatformAuditLog).filter(PlatformAuditLog.reason == same_person.GONE).count() == 1


def test_looking_is_not_an_attempt_and_a_free_approver_is_named_to_zoiko_only(w, client_for):
    eid, row = _approved_move(w, client_for)
    _rename(w, "admin", "tta@zoiko.example")
    zoiko = client_for(w["tta"])
    card, = tm.pending_confirmations(w["db"], w["tta"])["items"]
    assert card["can_decide"] is False and card["reason_if_not"] == SAME and card["who_can_decide"] == []
    assert f"regime_migration:{row.id}" in {r["key"] for r in zoiko.get(STAFF).json()["items"] if r["group"] == "waiting"}
    assert not _log(w)
    seen = client_for(w["checker"]).get(MOVES, params={"seller_entity_id": eid}).json()["items"][0]
    assert "no Tenant Tax Approver free" in seen["waits_for"]["text"] and "market" not in seen["waits_for"]["advice"]
    make_super_admin(w["db"], "free@zoiko.example", PlatformRole.TENANT_TAX_APPROVER)
    w["db"].commit()
    assert tm.pending_confirmations(w["db"], w["tta"])["items"][0]["who_can_decide"] == ["free@zoiko.example"]
    seen = client_for(w["checker"]).get(MOVES, params={"seller_entity_id": eid}).json()["items"][0]
    assert seen["waits_for"]["text"] == "Zoiko's Tenant Tax Approver"


def test_the_organization_sees_the_role_for_every_step(w, client_for):
    eid, row = _approved_move(w, client_for)
    assert client_for(w["tta"]).post(f"{MOVES}/{row.id}/confirm", json={"reason": WHY}).status_code == 200
    steps = client_for(w["admin"]).get(MOVES, params={"seller_entity_id": eid}).json()["items"][0]["steps"]
    assert [(s["step"], s["by"]) for s in steps] == [("Requested", "Org Admin"), ("Approved", "The organization's Finance Approver"),
                                                     ("Zoiko confirmation", "Tenant Tax Approver (MFA)")]
    assert not any("person" in s or "same_person_as" in s for s in steps) and "@" not in str(steps)


def test_the_only_admin_still_approves_step_1_and_zoiko_sees_it_was_one_person(w, client_for):
    eid = _ready_company(w, client_for(w["admin"]))
    w["checker"].is_active = False
    w["db"].commit()
    row = _ask_move(w, eid)
    r = client_for(w["admin"]).post(f"{MOVES}/{row.id}/approve", json={"reason": WHY, "confirm_self_approval": True})
    assert r.status_code == 200, r.text
    assert r.json()["steps"][1]["by"] == "The only Org Admin, for their own request"
    chain = tm.pending_confirmations(w["db"], w["tta"])["items"][0]["chain"]
    assert [c["same_person_as"] for c in chain] == [None, "Requested", None]


# ── the sale types ───────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("join", WAYS)
@pytest.mark.parametrize("verb", ["approve", "reject"])
def test_the_person_who_asked_for_a_sale_type_cannot_decide_it_for_zoiko(w, client_for, join, verb):
    eid = _ready_company(w, client_for(w["admin"]))
    act = w["db"].query(EntityTaxActivation).filter_by(seller_entity_id=eid).first()
    join(w, "admin")
    client = client_for(w["tta"])
    item = next(i for i in client.get(SA).json()["items"] if i["id"] == act.id and i["kind"] == "activation")
    assert item["can_decide"] is False and item["reason_if_not"] == SAME and item["who_can_decide"]["emails"] == []
    assert not _log(w)
    r = client.post(f"/api/v1/tax/activations/{act.id}/{verb}", json={"reason": WHY})
    assert r.status_code == 403 and SAME in r.text
    assert set(_states(w, eid).values()) == {"PROPOSED"} and len(_log(w)) == 1


def test_the_finance_approver_who_checked_a_sale_type_cannot_decide_it_for_zoiko(w):
    act = N(proposed_by=w["admin"].id, tenant_checked_by=w["checker"].id, tenant_check_state="approved")
    assert same_person.problem(w["db"], "activation", act, w["tta"]) is None
    _rename(w, "checker", "tta@zoiko.example")
    assert same_person.problem(w["db"], "activation", act, w["tta"]) == SAME


# ── the screen with everything together ──────────────────────────────────────────────────────────────────────────

def test_the_setup_screen_refuses_the_same_person_and_keeps_each_attempt(w, client_for):
    eid, row = _approved_move(w, client_for, sale_types_first=False)
    _rename(w, "admin", "tta@zoiko.example")
    client = client_for(w["tta"])
    b = _bundle(client, eid)
    assert b["can_decide"] is False and {p["reason_if_not"] for p in b["parts"]} == {SAME} and len(b["move_chain"]) == 3
    parts = [{"kind": p["kind"], "id": p["id"]} for p in b["parts"]]
    r = client.post(f"{SA}/bundles/{eid}/decide", json={"parts": parts, "approve": True, "reason": WHY})
    assert r.status_code == 403 and SAME in r.text
    assert len(_log(w)) == len(parts) == 5
    w["db"].expire_all()
    assert row.status == "APPROVED" and set(_states(w, eid).values()) == {"PROPOSED"}


def test_in_the_setup_screen_only_their_own_part_is_refused(w, client_for):
    """The Finance Approver approved the move but had no part in the sale types, which had no check of their own."""
    eid, row = _approved_move(w, client_for, sale_types_first=False)
    _rename(w, "checker", "tta@zoiko.example")
    client = client_for(w["tta"])
    parts = [{"kind": p["kind"], "id": p["id"]} for p in _bundle(client, eid)["parts"]]
    r = client.post(f"{SA}/bundles/{eid}/decide", json={"parts": parts, "approve": True, "reason": WHY}).json()["items"]
    assert [(i["result"], i.get("message")) for i in r if i["key"].startswith("regime")] == [("refused", SAME)]
    assert {i["result"] for i in r if i["key"].startswith("activation")} == {"approved"}
    w["db"].expire_all()
    assert row.status == "APPROVED" and len(_log(w)) == 1
