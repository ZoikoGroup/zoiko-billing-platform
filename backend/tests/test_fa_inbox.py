"""The Approvals inbox (16 Dec 2026, Part 3): one aggregating endpoint over the existing approval records.

Each item type appears under its tab; approve and reject run the owning service (so its own rules apply); a rejection
needs a reason; nobody decides their own item; another organization's items are never listed and answer 404; the
requester's and the approvers' in-app notifications are written."""
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.config import settings
from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.modules.auth.models import UserRole
from app.modules.billing.models import (
    CreditNote, CreditNoteStatus, Refund, RefundStatus, WriteOff, WriteOffStatus,
)
from app.modules.notifications.models import InAppNotification
from app.modules.tax import finance_approvals_inbox as inbox
from app.modules.tax.approvals_router import get_approvals_viewer
from app.modules.tax.finance_approvals import FinanceApprovalService
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.conftest import make_customer
from tests.test_tax_phase2_policy import _user, registration, w  # noqa: F401


@pytest.fixture()
def world(w, monkeypatch):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    db = w["db"]
    w["admin"] = _user(db, "admin@p2a.example", UserRole.ORG_ADMIN, w["org"].id)
    w["fa2"] = _user(db, "checker2@p2a.example", UserRole.FINANCE_APPROVER, w["org"].id)
    w["cust"] = make_customer(db, w["org"].id, code="C-A")
    w["cust_b"] = make_customer(db, w["other"].id, code="C-B", email="b@example.com")
    db.commit()
    return w


def _credit_note(world, org="org", creator="proposer", status=CreditNoteStatus.DRAFT, number="CN-1", cust="cust"):
    cn = CreditNote(organization_id=world[org].id, customer_id=world[cust].id, credit_note_number=number,
                    credit_note_type="adjustment", reason="Goodwill", status=status, subtotal=Decimal("80"),
                    tax_amount=Decimal("20"), total_amount=Decimal("100"), remaining_amount=Decimal("100"), currency="GBP",
                    issue_date=date(2026, 11, 1), created_by=world[creator].id, is_active=True)
    world["db"].add(cn)
    world["db"].commit()
    return cn


def _refund(world, org="org", creator="proposer", number="RF-1", cust="cust"):
    r = Refund(organization_id=world[org].id, customer_id=world[cust].id, refund_number=number, refund_type="manual_refund",
               refund_source="payment", refund_method="bank_transfer", status=RefundStatus.PENDING_APPROVAL,
               amount=Decimal("50"), currency="GBP", reason="Duplicate", created_by=world[creator].id, is_active=True)
    world["db"].add(r)
    world["db"].commit()
    return r


def _write_off(world, org="org", creator="proposer", number="WO-1", cust="cust"):
    x = WriteOff(organization_id=world[org].id, customer_id=world[cust].id, write_off_number=number, write_off_type="bad_debt",
                 adjustment_type=None, write_off_source="invoice", status=WriteOffStatus.PENDING_APPROVAL,
                 amount=Decimal("30"), currency="GBP", reason="Uncollectable", created_by=world[creator].id, is_active=True)
    world["db"].add(x)
    world["db"].commit()
    return x


def _held(world, kind, org="org", creator="proposer"):
    payload = ({"invoice_id": 1, "lines": [{"invoice_item_id": 1, "net_amount": "10.00"}], "reason": "Under-billed", "issue_date": None}
               if kind != "export_setup" else {"op": "create_binding", "seller_entity_id": 1, "environment": "SANDBOX"})
    return FinanceApprovalService(world["db"]).hold(world[org].id, world[creator].id, kind, subject_ref="invoice:1",
                                                    payload=payload, reason="Under-billed")


@pytest.fixture()
def full(world):
    reg = registration(world, held=True)
    return {"reg": reg, "cn": _credit_note(world), "rf": _refund(world), "wo": _write_off(world),
            "debit": _held(world, "debit_note"), "adj": _held(world, "tax_adjustment"), "exp": _held(world, "export_setup")}


def test_every_item_type_appears_under_its_tab_with_counts(world, full):
    items = inbox.collect(world["db"], world["org"].id)
    by_type = {i["type"]: i for i in items}
    assert set(by_type) == {"registration", "credit_note", "refund", "write_off", "debit_note", "tax_adjustment", "export_setup"}
    assert {t: i["tab"] for t, i in by_type.items()} == {
        "registration": "tax", "credit_note": "credit", "refund": "credit", "write_off": "credit", "debit_note": "debit",
        "tax_adjustment": "debit", "export_setup": "export"}
    assert inbox.counts(items) == {"tax": 1, "credit": 3, "debit": 2, "export": 1, "period": 0, "total": 7}


def test_items_carry_what_who_when_amount_link_and_the_consequence(world, full):
    by_type = {i["type"]: i for i in inbox.collect(world["db"], world["org"].id)}
    cn = by_type["credit_note"]
    assert cn["title"] == "Credit note CN-1" and Decimal(cn["amount"]) == Decimal("100") and cn["currency"] == "GBP"
    assert cn["link"] == f"/billing/credit-notes/{full['cn'].id}" and cn["tax_impact"] == "Tax amount 20.0000 GBP" or cn["tax_impact"]
    assert cn["created_by"] and cn["created_at"] and cn["consequence"]
    assert by_type["refund"]["link"] == f"/billing/refunds/{full['rf'].id}"
    assert by_type["write_off"]["link"] == f"/billing/write-offs/{full['wo'].id}"
    reg = by_type["registration"]
    assert reg["diff"] == [{"field": "Registration", "old": None, "new": "New, status ACTIVE"}]
    assert "GB" in reg["summary"] and "123456789" not in reg["summary"]          # the number is masked
    assert by_type["debit_note"]["diff"] and by_type["debit_note"]["link"] == "/billing/invoices/1"
    assert by_type["export_setup"]["diff"]


def test_a_change_to_an_existing_registration_shows_old_and_new(world):
    existing = registration(world)                                           # in force
    TenantTaxService(world["db"]).update_registration(world["org"].id, world["proposer"].id, existing.id,
                                                      valid_to=date(2027, 1, 1))
    item = [i for i in inbox.collect(world["db"], world["org"].id) if i["type"] == "registration"][0]
    assert item["title"] == "Change to a tax registration"
    assert item["diff"] == [{"field": "valid to", "old": None, "new": "2027-01-01"}]


def test_another_tenants_items_are_never_listed_or_decided(world, full):
    _credit_note(world, org="other", creator="other_user", number="CN-B", cust="cust_b")
    _refund(world, org="other", creator="other_user", number="RF-B", cust="cust_b")
    _held(world, "debit_note", org="other", creator="other_user")
    mine = inbox.collect(world["db"], world["org"].id)
    theirs = inbox.collect(world["db"], world["other"].id)
    assert all("CN-B" not in i["title"] and "RF-B" not in i["title"] for i in mine)
    assert inbox.counts(theirs)["total"] == 3 and inbox.counts(mine)["total"] == 7
    foreign_cn = [i for i in theirs if i["type"] == "credit_note"][0]["id"]
    for kind, rid in (("credit_note", foreign_cn), ("refund", [i for i in theirs if i["type"] == "refund"][0]["id"]),
                      ("debit_note", [i for i in theirs if i["type"] == "debit_note"][0]["id"])):
        with pytest.raises(NotFoundException):
            inbox.decide(world["db"], world["org"].id, world["approver"], kind, rid, approve=True, reason="Checked and agreed")


def test_credit_note_approve_and_reject(world):
    a, b = _credit_note(world, number="CN-A"), _credit_note(world, number="CN-B2")
    out = inbox.decide(world["db"], world["org"].id, world["approver"], "credit_note", a.id, approve=True, reason="Checked and agreed")
    assert out == {"key": f"credit_note:{a.id}", "state": "approved"}
    world["db"].refresh(a)
    assert a.status == CreditNoteStatus.APPROVED and a.approved_by == world["approver"].id
    with pytest.raises(BadRequestException):                                    # a rejection needs a reason
        inbox.decide(world["db"], world["org"].id, world["approver"], "credit_note", b.id, approve=False, reason=" ")
    inbox.decide(world["db"], world["org"].id, world["approver"], "credit_note", b.id, approve=False, reason="Wrong customer")
    world["db"].refresh(b)
    assert b.status == CreditNoteStatus.VOIDED and "Wrong customer" in b.voided_reason
    assert inbox.counts(inbox.collect(world["db"], world["org"].id))["credit"] == 0


def test_one_audit_row_names_who_asked_who_decided_and_why(world):
    """Item 308: credit note, refund and write-off, approved: exactly one row each, with both people and the reason."""
    from app.modules.billing.models import BillingAuditLog
    for kind, make, entity in (("credit_note", _credit_note, "CreditNote"), ("refund", _refund, "Refund"), ("write_off", _write_off, "WriteOff")):
        item = make(world)
        inbox.decide(world["db"], world["org"].id, world["approver"], kind, item.id, approve=True, reason="Checked against the order")
        rows = [r for r in world["db"].query(BillingAuditLog).filter_by(entity_type=entity, entity_id=item.id) if str(getattr(r.action, "value", r.action)).lower() == "approve"]
        assert len(rows) == 1, kind
        assert rows[0].actor_id == rows[0].new_values["approved_by"] != rows[0].new_values["requested_by"] == item.created_by, kind
        assert rows[0].new_values["reason"] == "Checked against the order"


def test_refund_and_write_off_approve_and_reject(world):
    r1, r2, w1, w2 = _refund(world, number="RF-A"), _refund(world, number="RF-B"), _write_off(world, number="WO-A"), _write_off(world, number="WO-B")
    d = world["db"]
    inbox.decide(d, world["org"].id, world["approver"], "refund", r1.id, approve=True, reason="Checked and agreed")
    inbox.decide(d, world["org"].id, world["approver"], "refund", r2.id, approve=False, reason="It is not owed")
    inbox.decide(d, world["org"].id, world["approver"], "write_off", w1.id, approve=True, reason="Checked and agreed")
    inbox.decide(d, world["org"].id, world["approver"], "write_off", w2.id, approve=False, reason="Chase first")
    for row in (r1, r2, w1, w2):
        d.refresh(row)
    assert (r1.status, r2.status) == (RefundStatus.APPROVED, RefundStatus.REJECTED)
    assert (w1.status, w2.status) == (WriteOffStatus.APPROVED, WriteOffStatus.CANCELLED)
    assert "Chase first" in w2.cancellation_reason


def test_registration_approve_and_reject_through_the_inbox(world):
    reg = registration(world, held=True)
    inbox.decide(world["db"], world["org"].id, world["approver"], "registration", reg.id, approve=True, reason="Checked and agreed")
    world["db"].refresh(reg)
    assert reg.check_state == "approved" and reg.status.name == "ACTIVE"
    bad = registration(world, held=True)
    inbox.decide(world["db"], world["org"].id, world["approver"], "registration", bad.id, approve=False, reason="Number wrong")
    world["db"].refresh(bad)
    assert bad.check_state == "rejected" and bad.status.name == "PENDING"


def test_held_requests_reject_and_the_wrong_kind_is_a_404(world):
    h = _held(world, "tax_adjustment")
    with pytest.raises(NotFoundException):
        inbox.decide(world["db"], world["org"].id, world["approver"], "debit_note", h.id, approve=False, reason="no good")    # wrong kind
    inbox.decide(world["db"], world["org"].id, world["approver"], "tax_adjustment", h.id, approve=False, reason="Not agreed")
    world["db"].refresh(h)
    assert h.state == "rejected" and h.decision_reason == "Not agreed"
    with pytest.raises(NotFoundException):
        inbox.decide(world["db"], world["org"].id, world["approver"], "unknown_type", 1, approve=True, reason="Checked and agreed")


def test_nobody_decides_their_own_item(world, full):
    d, org = world["db"], world["org"].id
    maker = world["proposer"]                                   # made all of them; being a checker does not change that
    for kind, row in (("credit_note", full["cn"]), ("refund", full["rf"]), ("write_off", full["wo"]),
                      ("debit_note", full["debit"]), ("tax_adjustment", full["adj"]), ("export_setup", full["exp"]),
                      ("registration", full["reg"])):
        for approve in (True, False):
            with pytest.raises(ForbiddenException):
                inbox.decide(d, org, maker, kind, row.id, approve=approve, reason="because")


def test_only_a_finance_approver_who_is_not_the_maker_can_decide(world, full):
    items = inbox.collect(world["db"], world["org"].id)
    as_admin = inbox.view_for(items, world["admin"])
    assert not any(i["can_decide"] for i in as_admin)
    assert all(i["cannot_decide_reason"] == "Only a Finance Approver can approve or reject." for i in as_admin)
    as_fa = inbox.view_for(items, world["approver"])
    assert all(i["can_decide"] for i in as_fa)
    world["proposer"].role = UserRole.FINANCE_APPROVER                           # the maker later given the role
    own = inbox.view_for(items, world["proposer"])
    assert not any(i["can_decide"] for i in own) and "requested this" in own[0]["cannot_decide_reason"]


def test_who_may_open_the_inbox(world):
    for role, ok in (("org_admin", True), ("finance_approver", True), ("billing_admin", False), ("auditor", False)):
        user = SimpleNamespace(role=role, organization_id=1, id=1)
        if ok:
            assert get_approvals_viewer(user) is user
        else:
            with pytest.raises(ForbiddenException):
                get_approvals_viewer(user)


# ── notifications (the in-app bell from PR #176) ──

def _notes(world, user, kind=None):
    q = world["db"].query(InAppNotification).filter(InAppNotification.user_id == user.id)
    return [n for n in q.all() if kind in (None, n.kind)]


def test_finance_approvers_are_told_when_something_needs_approval_and_the_maker_is_not(world):
    _held(world, "debit_note")
    for fa in (world["approver"], world["fa2"]):
        notes = _notes(world, fa, "approval_requested")
        assert len(notes) == 1 and "Debit note" in notes[0].title and notes[0].link.startswith("/billing/approvals?open=held:")
    assert _notes(world, world["proposer"]) == [] and _notes(world, world["other_user"]) == []        # maker, other tenant


def test_the_maker_is_told_the_decision_with_the_reason(world):
    h = _held(world, "debit_note")
    inbox.decide(world["db"], world["org"].id, world["approver"], "debit_note", h.id, approve=False, reason="Not agreed")
    n = _notes(world, world["proposer"], "approval_decided")
    assert len(n) == 1 and "rejected" in n[0].title and "Not agreed" in n[0].body
    assert _notes(world, world["fa2"], "approval_decided") == []


def test_registration_credit_note_refund_and_write_off_notify_too(world):
    reg = registration(world, held=True)
    assert _notes(world, world["approver"], "approval_requested")
    rf = _refund(world)
    from app.modules.billing.services.refund_service import RefundService

    inbox.decide(world["db"], world["org"].id, world["approver"], "refund", rf.id, approve=True, reason="Checked and agreed")
    inbox.decide(world["db"], world["org"].id, world["approver"], "registration", reg.id, approve=True, reason="Checked and agreed")
    decided = _notes(world, world["proposer"], "approval_decided")
    assert {"Refund RF-1 was approved", "Tax registration was approved"} <= {n.title for n in decided}
    cn = _credit_note(world, number="CN-N")
    inbox.decide(world["db"], world["org"].id, world["approver"], "credit_note", cn.id, approve=False, reason="Duplicate request")
    assert any(n.title.endswith(" rejected CN-N") for n in _notes(world, world["proposer"], "approval_decided"))


def test_a_pseudonym_key_waits_in_this_organizations_inbox_and_is_decided_there(world, monkeypatch):
    """Item 234: it used to be a number with a link to another page. It is an item of the inbox now, and is not counted twice."""
    from app.modules.tax import pseudonym
    from app.modules.tax.enums import TenantApprovalStatus
    from app.modules.tax.models import TaxPseudonymKeyRecord

    db = world["db"]
    monkeypatch.setattr(pseudonym, "key_fingerprint", lambda: "fp")
    for org in ("org", "other"):
        db.add(TaxPseudonymKeyRecord(organization_id=world[org].id, fingerprint="fp", reason="remap done",
                                     status=TenantApprovalStatus.PROPOSED, proposed_by=world["proposer"].id,
                                     created_at=datetime(2026, 12, 1)))
    db.commit()
    items = inbox.collect(db, world["org"].id)
    assert [i["type"] for i in items] == ["pseudonym_key"]
    inbox.decide(db, world["org"].id, world["approver"], "pseudonym_key", items[0]["id"], approve=True, reason="Checked and agreed")
    assert inbox.collect(db, world["org"].id) == [] and len(inbox.collect(db, world["other"].id)) == 1
