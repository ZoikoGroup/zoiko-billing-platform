"""Approvals inbox, 24 Dec 2026: a history of decided items, a separate customer field, and a server-side
"requested by me" filter.

- GET /api/v1/approvals/history lists approved / rejected (expired is reserved: no type expires today) with who decided,
  when and the reason, newest decision first, this organization only.
- Every approval about a customer carries {"id", "name"} in its own "customer" field (the Customer column); the summary
  is the reason alone.
- ?mine=true keeps only the viewer's own requests, on the pending list and on the history.
"""
import pytest

from app.core.exceptions import ForbiddenException
from app.modules.tax import finance_approvals_inbox as inbox
from app.modules.tax.approvals_router import approvals_history, get_approvals_viewer, list_approvals
from tests.test_fa_inbox import _credit_note, _held, _refund, _write_off, world  # noqa: F401
from tests.test_tax_phase2_policy import w  # noqa: F401


@pytest.fixture()
def db_session():
    """PostgreSQL when BILLING_DATABASE_URL points at one (one outer transaction, rolled back), else in-memory SQLite."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.config import settings
    from app.database import Base

    url = settings.BILLING_DATABASE_URL or ""
    if url.startswith("postgresql"):
        engine = create_engine(url)
        conn = engine.connect()
        outer = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint", autoflush=False)
        try:
            yield session
        finally:
            session.close()
            outer.rollback()
            conn.close()
            engine.dispose()
    else:
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=engine)
        session = Session(bind=engine, autoflush=False)
        try:
            yield session
        finally:
            session.close()
            engine.dispose()


def test_pending_items_carry_the_customer_as_its_own_field(world):
    cn, rf, wo = _credit_note(world), _refund(world), _write_off(world)
    debit = _held(world, "debit_note")
    by_key = {i["key"]: i for i in inbox.collect(world["db"], world["org"].id)}
    name = world["cust"].display_name or world["cust"].company_name
    for row, type_, reason in ((cn, "credit_note", "Goodwill"), (rf, "refund", "Duplicate"), (wo, "write_off", "Uncollectable")):
        item = by_key[f"{type_}:{row.id}"]
        assert item["customer"] == {"id": world["cust"].id, "name": name}
        assert item["summary"] == reason                           # no longer "Customer: reason"
    assert "customer" in by_key[f"debit_note:{debit.id}"]           # from the invoice when there is one


def test_history_lists_decisions_with_who_when_and_why(world):
    d, org, fa = world["db"], world["org"].id, world["approver"]
    a, b = _credit_note(world, number="CN-H1"), _credit_note(world, number="CN-H2")
    r = _refund(world, number="RF-H1")
    x = _write_off(world, number="WO-H1")
    held = _held(world, "debit_note")
    still_waiting = _refund(world, number="RF-WAIT")
    inbox.decide(d, org, fa, "credit_note", a.id, approve=True, reason="Checked and agreed")
    inbox.decide(d, org, fa, "credit_note", b.id, approve=False, reason="Wrong customer")
    inbox.decide(d, org, fa, "refund", r.id, approve=False, reason="It is not owed")
    inbox.decide(d, org, fa, "write_off", x.id, approve=True, reason="Checked and agreed")
    inbox.decide(d, org, fa, "debit_note", held.id, approve=False, reason="Duplicate request")

    items = inbox.history(d, org)
    by_key = {i["key"]: i for i in items}
    assert f"refund:{still_waiting.id}" not in by_key                                     # pending stays in the inbox
    assert by_key[f"credit_note:{a.id}"]["status"] == "approved"
    rej = by_key[f"credit_note:{b.id}"]
    assert rej["status"] == "rejected" and rej["decision_reason"] == "Wrong customer"
    assert rej["decided_by_id"] == fa.id and rej["decided_by"] and rej["decided_at"]
    assert rej["created_by_id"] == world["proposer"].id and rej["created_by"]
    assert rej["customer"]["id"] == world["cust"].id and rej["title"] == "Credit note CN-H2"
    assert by_key[f"refund:{r.id}"]["status"] == "rejected" and by_key[f"refund:{r.id}"]["decision_reason"] == "It is not owed"
    assert by_key[f"write_off:{x.id}"]["status"] == "approved"
    assert by_key[f"debit_note:{held.id}"]["status"] == "rejected"
    assert all(i["status"] in inbox.DECIDED_STATUSES for i in items)
    decided = [i["decided_at"] for i in items]
    assert decided == sorted(decided, reverse=True)                                         # newest decision first


def test_history_never_shows_another_organization(world):
    theirs = _credit_note(world, org="other", creator="other_user", number="CN-THEIRS", cust="cust_b")
    mine = _credit_note(world, number="CN-OURS")
    inbox.decide(world["db"], world["org"].id, world["approver"], "credit_note", mine.id, approve=True, reason="Checked and agreed")
    world["db"].refresh(theirs)
    keys = {i["key"] for i in inbox.history(world["db"], world["org"].id)}
    assert f"credit_note:{mine.id}" in keys and f"credit_note:{theirs.id}" not in keys
    assert inbox.history(world["db"], world["other"].id) == []


def test_requested_by_me_is_filtered_on_the_server_for_pending_and_history(world):
    d, org = world["db"], world["org"].id
    mine = _credit_note(world, creator="admin", number="CN-MINE")
    theirs = _refund(world, creator="proposer", number="RF-THEIRS")
    decided_mine = _write_off(world, creator="admin", number="WO-MINE")
    decided_theirs = _write_off(world, creator="proposer", number="WO-THEIRS")
    for x in (decided_mine, decided_theirs):
        inbox.decide(d, org, world["approver"], "write_off", x.id, approve=False, reason="Chase first")
    me = world["admin"]

    body = list_approvals(tab=None, mine=True, db=d, organization_id=org, viewer=me)
    keys = {i["key"] for i in body["items"]}
    assert keys == {f"credit_note:{mine.id}"} and f"refund:{theirs.id}" not in keys
    assert body["counts"]["mine"] == 1 and body["counts"]["total"] == 2               # counts still cover everything
    assert len(list_approvals(tab=None, mine=False, db=d, organization_id=org, viewer=me)["items"]) == 2

    hist = approvals_history(tab=None, mine=True, limit=200, db=d, organization_id=org, viewer=me)
    assert [i["key"] for i in hist["items"]] == [f"write_off:{decided_mine.id}"]
    assert hist["statuses"] == ["approved", "rejected", "expired"]
    every = approvals_history(tab=None, mine=False, limit=200, db=d, organization_id=org, viewer=me)["items"]
    assert {f"write_off:{decided_mine.id}", f"write_off:{decided_theirs.id}"} <= {i["key"] for i in every}
    assert approvals_history(tab="tax", mine=False, limit=200, db=d, organization_id=org, viewer=me)["items"] == []


def test_only_org_admins_and_finance_approvers_see_the_history(world):
    with pytest.raises(ForbiddenException):
        get_approvals_viewer(current_user=world["proposer"])                           # a billing admin
    assert get_approvals_viewer(current_user=world["approver"]) is world["approver"]
    assert get_approvals_viewer(current_user=world["admin"]) is world["admin"]


def test_approval_limit_decisions_are_in_the_history(world):
    from app.modules.tax import approval_thresholds as limits

    d, org = world["db"], world["org"].id
    ok = limits.propose(d, org, world["admin"].id, "GBP", "500", "Team limit")
    no = limits.propose(d, org, world["admin"].id, "EUR", "900", "Too high?")
    limits.decide(d, org, world["approver"].id, ok.id, approve=True, reason=None)
    limits.decide(d, org, world["approver"].id, no.id, approve=False, reason="Keep it lower")
    by_key = {i["key"]: i for i in inbox.history(d, org)}
    assert by_key[f"approval_threshold:{ok.id}"]["status"] == "approved"
    rej = by_key[f"approval_threshold:{no.id}"]
    assert rej["status"] == "rejected" and rej["decision_reason"] == "Keep it lower" and rej["created_by_id"] == world["admin"].id
