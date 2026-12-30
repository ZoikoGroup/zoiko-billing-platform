"""Items 294, 298, 299, 300, 302 and 305 (30 Dec 2026): the advice on a waiting request, My work and approving routine requests
together. Advice never refuses a single decision; a flagged or own request is refused in a joint one; every request keeps its own
audit row; another organization's records are never read, listed or decided."""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import settings
from app.core.exceptions import BadRequestException, ForbiddenException
from app.modules.auth.models import UserRole
from app.modules.billing.models import BillingAuditLog, CreditNote, CreditNoteStatus, Invoice, InvoiceStatus, RefundStatus, WriteOffStatus
from app.modules.tax import approval_advice as advice, approval_thresholds, country_setup, finance_approvals_inbox as inbox, my_work
from app.modules.tax.approvals_router import approve_together as route, TogetherBody, get_approvals_viewer
from app.modules.tax.tenant_period_close import TenantPeriodClose
from tests.test_fa_inbox import _credit_note, _refund, _write_off, world  # noqa: F401
from tests.test_tax_phase2_policy import _user, registration, w  # noqa: F401

WHY = "The December clean was cut short by a public holiday"
OK = "Checked against the delivery log"


def _invoice(world, total="500", tax="100", org="org", cust="cust", number="INV-A-1", **over):  # noqa: F811
    v = Invoice(**{**dict(organization_id=world[org].id, customer_id=world[cust].id, invoice_number=number, status=InvoiceStatus.SENT,
                          issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31), subtotal=Decimal(total) - Decimal(tax), tax_amount=Decimal(tax),
                          total_amount=Decimal(total), paid_amount=0, balance_due=Decimal(total), currency="GBP"), **over})
    world["db"].add(v)
    world["db"].commit()
    return v


def _cn(world, number="CN-1", invoice=None, total="100", tax="20", reason=WHY, **over):  # noqa: F811
    c = _credit_note(world, number=number, **{k: over.pop(k) for k in ("org", "creator", "status", "cust") if k in over})
    c.reason, c.total_amount, c.tax_amount, c.subtotal = reason, Decimal(total), Decimal(tax), Decimal(total) - Decimal(tax)
    c.invoice_id = invoice.id if invoice is not None else None
    for k, v in over.items():
        setattr(c, k, v)
    world["db"].commit()
    return c


def _items(world, viewer="approver"):  # noqa: F811
    db, org = world["db"], world["org"].id
    return {i["key"]: i for i in inbox.view_for(advice.advise(db, org, inbox.collect(db, org)), world[viewer], db, org)}


def _keys(world, item):  # noqa: F811
    return [f["key"] for f in _items(world)[item]["advice"]["flags"]]


def test_an_ordinary_credit_looks_routine_and_carries_no_flag(world):  # noqa: F811
    cn = _cn(world, invoice=_invoice(world))
    assert _items(world)[f"credit_note:{cn.id}"]["advice"] == {"routine": True, "flags": []}


def test_a_credit_above_what_is_left_counts_the_credits_already_approved(world):  # noqa: F811
    inv = _invoice(world, total="120", tax="24")
    _cn(world, number="CN-0", invoice=inv, total="60", tax="12", status=CreditNoteStatus.APPROVED)
    cn = _cn(world, invoice=inv, total="100", tax="20")
    flag, = _items(world)[f"credit_note:{cn.id}"]["advice"]["flags"]
    assert flag == {"key": "over_invoice", "text": "The credit is more than what's left on INV-A-1 (GBP 60.00)."}


def test_a_refund_and_a_write_off_are_compared_with_what_was_paid_and_owed(world):  # noqa: F811
    inv = _invoice(world, total="40", tax="0", paid_amount=Decimal("20"), balance_due=Decimal("20"))
    r, x = _refund(world), _write_off(world)
    for rec in (r, x):
        rec.invoice_id, rec.reason = inv.id, WHY
    world["db"].commit()
    assert _keys(world, f"refund:{r.id}") == ["over_invoice"]
    assert _keys(world, f"write_off:{x.id}") == ["over_invoice"]


def test_three_credits_in_thirty_days_are_named_and_older_or_voided_ones_are_not(world):  # noqa: F811
    old = datetime.utcnow() - timedelta(days=45)
    _cn(world, number="OLD", status=CreditNoteStatus.APPROVED, created_at=old)
    _cn(world, number="VOID", status=CreditNoteStatus.VOIDED)
    for n in range(2):
        _cn(world, number=f"P{n}", status=CreditNoteStatus.APPROVED)
    cn = _cn(world)
    assert _keys(world, f"credit_note:{cn.id}") == []
    _cn(world, number="P3", status=CreditNoteStatus.ISSUED)
    assert _items(world)[f"credit_note:{cn.id}"]["advice"]["flags"][0]["text"] == "This customer has had 3 credits in the last 30 days."


@pytest.mark.parametrize("reason,said", [
    ("Duplicate", "very short"), ("The order on INV/2026/00012 was cancelled:", "template"), ("The order on the invoice was cancelled", "template"),
    ("", "No reason"), ("The order on INV-1 was cancelled: the venue closed on 3 December", None)])
def test_a_short_or_untouched_template_reason_is_flagged(world, reason, said):  # noqa: F811
    cn = _cn(world, reason=reason)
    flags = _items(world)[f"credit_note:{cn.id}"]["advice"]["flags"]
    assert [f["key"] for f in flags] == (["reason"] if said else [])
    assert not said or said in flags[0]["text"]


def test_the_templates_here_are_the_ones_the_screen_offers():
    source = (Path(__file__).resolve().parents[2] / "frontend/src/modules/billing/invoicing/reason-help.jsx").read_text(encoding="utf-8")
    offered = set(re.findall(r'"([^"]*\{no\}[^"]*)"', source)) - {"{no}"}
    assert offered and offered == set(advice.TEMPLATES)
    assert all(advice.matches_template(t.replace("{no}", n)) for t in offered for n in ("AU1/2026/00004", "the invoice"))


def test_a_date_in_a_closed_month_is_flagged_only_while_period_close_is_on(world, monkeypatch):  # noqa: F811
    world["db"].add(TenantPeriodClose(organization_id=world["org"].id, period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), status="closed",
                                      requested_by=world["admin"].id, requested_at=datetime.utcnow()))
    cn = _cn(world)                                                            # dated 1 November
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "off")
    assert "closed_period" not in _keys(world, f"credit_note:{cn.id}")
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "enforce")
    assert _keys(world, f"credit_note:{cn.id}") == ["closed_period"]


def test_typed_tax_out_of_proportion_to_the_invoice_is_flagged(world):  # noqa: F811
    inv = _invoice(world)                                                      # 100 tax on 500: a 100 credit carries 20
    assert _keys(world, f"credit_note:{_cn(world, invoice=inv).id}") == []
    assert _keys(world, f"credit_note:{_cn(world, number='CN-2', invoice=inv, tax='90').id}") == ["tax_change"]


def test_far_above_the_usual_amount_needs_enough_history(world):  # noqa: F811
    old = datetime.utcnow() - timedelta(days=90)
    for n in range(4):
        _cn(world, number=f"H{n}", total="10", tax="2", status=CreditNoteStatus.APPROVED, created_at=old)
    cn = _cn(world)
    assert _keys(world, f"credit_note:{cn.id}") == []                          # four are not enough to call anything usual
    _cn(world, number="H5", total="10", tax="2", status=CreditNoteStatus.APPROVED, created_at=old)
    assert _keys(world, f"credit_note:{cn.id}") == ["large"]


def test_another_organizations_figures_are_never_used(world):  # noqa: F811
    for n in range(6):
        _cn(world, number=f"X{n}", org="other", cust="cust_b", total="1", tax="0", status=CreditNoteStatus.APPROVED)
    cn = _cn(world)
    assert _keys(world, f"credit_note:{cn.id}") == []


def test_a_setting_always_asks_for_a_look_and_a_flag_never_changes_the_version(world):  # noqa: F811
    cn = _cn(world, reason="Duplicate")
    before = {i["key"]: i["version"] for i in inbox.collect(world["db"], world["org"].id)}
    after = _items(world)
    assert all(after[k]["version"] == v for k, v in before.items())
    settings_items = [i for i in after.values() if i["type"] not in advice.MONEY_TYPES]
    assert all(not i["advice"]["routine"] for i in settings_items)
    # a flagged request can still be approved on its own: the person decides
    inbox.decide(world["db"], world["org"].id, world["approver"], "credit_note", cn.id, approve=True, reason=OK)
    assert cn.status == CreditNoteStatus.APPROVED


def test_the_limit_is_the_existing_organization_rule(world, monkeypatch):  # noqa: F811
    cn = _cn(world)
    key = f"credit_note:{cn.id}"
    assert _items(world)[key]["limit"] == {"set": False, "amount": None, "currency": "GBP", "applies": False}
    row = approval_thresholds.propose(world["db"], world["org"].id, world["admin"].id, "GBP", "40", "Small ones")
    approval_thresholds.decide(world["db"], world["org"].id, world["approver"].id, row.id, approve=True, reason=OK)
    monkeypatch.setattr(settings, "APPROVAL_THRESHOLD_MODE", "enforce")
    limit = _items(world)[key]["limit"]
    assert Decimal(limit["amount"]) == 40 and limit["set"] and limit["applies"]


# ── approving together (item 299) ────────────────────────────────────────

def _together(world, records, who="approver", kind="credit_note", reason=OK):  # noqa: F811
    versions = {i["id"]: i["version"] for i in inbox.collect(world["db"], world["org"].id) if i["type"] == kind}
    body = TogetherBody(items=[{"type": kind, "id": r.id, "version": versions.get(r.id, "x")} for r in records], reason=reason)
    return route(body, db=world["db"], organization_id=world["org"].id, approver=world[who])


def test_each_request_is_approved_and_audited_on_its_own(world):  # noqa: F811
    db = world["db"]
    a, b = _cn(world, number="A1"), _cn(world, number="A2")
    out = _together(world, [a, b])
    assert out["approved"] == 2 and [r["state"] for r in out["results"]] == ["approved", "approved"]
    for c in (a, b):
        db.refresh(c)
        assert c.status == CreditNoteStatus.APPROVED and c.approved_by == world["approver"].id
        logs = db.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "CreditNote", BillingAuditLog.entity_id == c.id).all()
        assert sum(1 for x in logs if getattr(x.action, "value", x.action).lower() == "approve") == 1


def test_a_flagged_one_is_refused_and_the_rest_still_go(world):  # noqa: F811
    good, bad = _cn(world, number="A1"), _cn(world, number="A2", reason="Duplicate")
    out = _together(world, [bad, good])
    assert [r["state"] for r in out["results"]] == ["refused", "approved"]
    assert "very short" in out["results"][0]["message"]
    world["db"].refresh(bad)
    assert bad.status == CreditNoteStatus.DRAFT


def test_your_own_request_is_refused_in_a_joint_approval(world):  # noqa: F811
    own, other = _cn(world, number="A1", creator="approver"), _cn(world, number="A2")
    out = _together(world, [own, other])
    assert [r["state"] for r in out["results"]] == ["refused", "approved"]
    world["db"].refresh(own)
    assert own.status == CreditNoteStatus.DRAFT


def test_a_request_that_became_the_fourth_credit_is_refused_on_the_way(world):  # noqa: F811
    rows = [_cn(world, number=f"A{n}") for n in range(4)]
    states = [r["state"] for r in _together(world, rows)["results"]]
    assert states == ["approved", "approved", "approved", "refused"]


def test_another_organizations_request_reads_as_no_longer_waiting(world):  # noqa: F811
    theirs, mine = _cn(world, number="B1", org="other", cust="cust_b"), _cn(world, number="A1")
    out = _together(world, [theirs, mine])
    assert out["results"][0] == {"key": f"credit_note:{theirs.id}", "title": "Request", "state": "refused",
                                 "message": "It is no longer waiting. Refresh the list."}
    world["db"].refresh(theirs)
    assert theirs.status == CreditNoteStatus.DRAFT


def test_one_kind_one_reason_and_a_changed_request_is_refused(world):  # noqa: F811
    cn, r = _cn(world), _refund(world)
    r.reason = WHY
    world["db"].commit()
    with pytest.raises(BadRequestException):
        _together(world, [cn], reason="ok")
    with pytest.raises(BadRequestException):
        advice.approve_together(world["db"], world["org"].id, world["approver"],
                                [{"type": "credit_note", "id": cn.id, "version": "x"}, {"type": "refund", "id": r.id, "version": "x"}], OK)
    stale = advice.approve_together(world["db"], world["org"].id, world["approver"], [{"type": "credit_note", "id": cn.id, "version": "old"}], OK)
    assert stale["approved"] == 0 and "changed" in stale["results"][0]["message"]
    world["db"].refresh(r)
    assert r.status == RefundStatus.PENDING_APPROVAL


def test_only_a_finance_approver_passes_the_route_gate(world):  # noqa: F811
    from app.core.dependencies import get_current_finance_approver

    assert get_current_finance_approver(current_user=world["approver"]) is world["approver"]
    with pytest.raises(ForbiddenException):
        get_current_finance_approver(current_user=world["admin"])


# ── My work (items 294, 301 and 302) ─────────────────────────────────────

def test_my_work_groups_what_waits_and_lists_my_last_decisions(world):  # noqa: F811
    db, org = world["db"], world["org"].id
    first, second = _cn(world, number="A1"), _cn(world, number="A2", total="50", tax="10")
    own = _cn(world, number="A3", creator="approver")
    x = _write_off(world)
    inbox.decide(db, org, world["approver"], "write_off", x.id, approve=True, reason=OK)
    inbox.decide(db, org, world["fa2"], "credit_note", own.id, approve=True, reason=OK)
    mine = _cn(world, number="A4", creator="approver")
    out = my_work.view(db, org, world["approver"])
    group = next(g for g in out["waiting"] if g["key"] == "credit_notes")
    assert [i["id"] for i in group["items"]] == [first.id, second.id]
    assert group["at_stake"] == [{"currency": "GBP", "amount": "150.00"}] and group["oldest"] == group["items"][0]["created_at"]
    assert [d["key"] for d in out["decided"]] == [f"write_off:{x.id}"]          # fa2's decision is not mine
    assert next(o for o in out["others"] if o["key"] == f"credit_note:{mine.id}")["waits_for"].endswith("(Finance Approver)")
    f = out["figures"]
    assert f["waiting"] == sum(len(g["items"]) for g in out["waiting"]) and f["approved_this_month"] == 2 and f["open_exceptions"] == 0
    values = {v["type"]: v["amounts"] for v in f["value_this_month"]}
    assert Decimal(values["credit_note"][0]["amount"]) == 100 and Decimal(values["write_off"][0]["amount"]) == 30 and values["refund"] == []
    db.refresh(x)
    assert x.status == WriteOffStatus.APPROVED


def test_my_work_is_for_the_people_of_the_inbox(world):  # noqa: F811
    with pytest.raises(ForbiddenException):
        get_approvals_viewer(current_user=_user(world["db"], "aud@p2a.example", UserRole.AUDITOR, world["org"].id))
    theirs = _cn(world, number="B1", org="other", cust="cust_b")
    assert f"credit_note:{theirs.id}" not in str(my_work.view(world["db"], world["org"].id, world["approver"]))


# ── one setup guide (item 300) ───────────────────────────────────────────

def test_every_company_has_the_steps_of_set_up_a_country_with_who_is_next(world):  # noqa: F811
    db, org = world["db"], world["org"].id
    fa = country_setup.companies_progress(db, org, world["approver"])["items"]
    admin = country_setup.companies_progress(db, org, world["admin"])["items"]
    assert fa and [i["entity_id"] for i in fa] == [i["entity_id"] for i in admin]
    for row, theirs in zip(fa, admin):
        if row["steps"] is None:
            assert row["next"] is None
            continue
        d = country_setup.detail(db, org, row["country"], row["entity_id"], world["approver"])
        assert [s["state"] == "done" for s in row["steps"]] == [True] + [s["done"] for s in d["steps"].values()] and row["total"] == 7
        assert row["next"]["mine"] is False and (row["next"]["waits_for"] != "you")
        assert theirs["next"]["link"].endswith(f"&step={theirs['next']['step']}")
    assert any(r["steps"] for r in fa)
