"""Optional approval limit (16 Dec 2026, Part 6) and a closed period's effect on debit notes.

Default: everything needs approval, as today. An Org Admin proposes a limit per currency, a different Finance Approver
decides it, and (behind APPROVAL_THRESHOLD_MODE) documents below it skip approval."""
from datetime import date
from decimal import Decimal

import pytest

import app.core.role_alignment as ra
from app.config import Settings, settings
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.core.role_alignment import capabilities_for
from app.modules.auth.models import UserRole
from app.modules.billing.models import (
    CreditNote, CreditNoteStatus, Refund, RefundStatus, WriteOff, WriteOffStatus,
)
from app.modules.billing.services.credit_note_service import CreditNoteService
from app.modules.billing.services.refund_service import RefundService
from app.modules.billing.services.write_off_service import WriteOffService
from app.modules.tax import approval_thresholds as lim
from app.modules.tax import finance_approvals_inbox as inbox
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.finance_approvals import FinanceApprovalRequest
from tests.conftest import make_customer
from tests.test_finance_checker import _fa, _hold_or_create, _issued, mode  # noqa: F401
from tests.test_tax_phase2_policy import _user
from tests.test_tax_phase3a_governed import w as gw  # noqa: F401

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")


@pytest.fixture()
def world(gw, monkeypatch):
    db = gw["db"]
    gw["admin"] = _user(db, "admin@thr.example", UserRole.ORG_ADMIN, gw["org"].id)
    gw["fa"] = _fa(gw)
    gw["cust"] = make_customer(db, gw["org"].id, code="C-T")
    # a standalone credit is typed by hand only for a manual-tax company (item 91)
    gw["cust"].billed_by_entity_id = LegalEntityService(db).create_entity(
        gw["org"].id, gw["admin"].id, entity_code="MANUAL", legal_name="Manual Tax Ltd", country_code="GB").id
    db.commit()
    return gw


def approve_limit(world, currency, amount):
    row = lim.propose(world["db"], world["org"].id, world["admin"].id, currency, amount, "small items")
    lim.decide(world["db"], world["org"].id, world["fa"].id, row.id, approve=True, reason=None)
    return row


def set_mode(monkeypatch, value):
    monkeypatch.setattr(settings, "APPROVAL_THRESHOLD_MODE", value)


def test_default_is_off_with_its_own_flag_and_the_global_mode_does_not_enable_it(monkeypatch):
    assert Settings.model_fields["APPROVAL_THRESHOLD_MODE"].default == "off"
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", "enforce")
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    assert ra.current_mode("approval_threshold.apply") == "off"


# ── proposing and deciding the limit ──

def test_org_admin_proposes_and_a_different_finance_approver_decides(world):
    d, org = world["db"], world["org"].id
    row = lim.propose(d, org, world["admin"].id, "gbp", "100", "Small items")
    assert (row.currency, row.amount, row.state) == ("GBP", Decimal("100"), "proposed")
    with pytest.raises(ForbiddenException):                                          # the proposer cannot decide
        lim.decide(d, org, world["admin"].id, row.id, approve=True, reason=None)
    done = lim.decide(d, org, world["fa"].id, row.id, approve=True, reason=None)
    assert done.state == "approved" and done.decided_by == world["fa"].id
    from app.modules.billing.models import BillingAuditLog

    assert d.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "ApprovalLimit").count() == 2


def test_a_limit_needs_a_finance_approver_and_sane_values(world):
    d, org, admin = world["db"], world["org"].id, world["admin"].id
    for bad in ("-1", "abc"):
        with pytest.raises(BadRequestException):
            lim.propose(d, org, admin, "GBP", bad, None)
    with pytest.raises(BadRequestException):
        lim.propose(d, org, admin, "POUNDS", "10", None)
    lim.propose(d, org, admin, "GBP", "10", None)
    with pytest.raises(ConflictException):                                           # one open proposal per currency
        lim.propose(d, org, admin, "GBP", "20", None)
    world["fa"].is_active = False
    d.commit()
    with pytest.raises(ConflictException):
        lim.propose(d, org, admin, "EUR", "10", None)


def test_rejection_needs_a_reason_and_changes_nothing(world):
    d, org = world["db"], world["org"].id
    row = lim.propose(d, org, world["admin"].id, "GBP", "100", None)
    with pytest.raises(BadRequestException):
        lim.decide(d, org, world["fa"].id, row.id, approve=False, reason=None)
    assert lim.decide(d, org, world["fa"].id, row.id, approve=False, reason="Too high").state == "rejected"
    assert lim.list_limits(d, org)["effective"] == {}


def test_the_newest_approved_value_wins_per_currency_and_zero_removes_the_limit(world):
    approve_limit(world, "GBP", "100")
    approve_limit(world, "EUR", "50")
    approve_limit(world, "GBP", "200")
    out = lim.list_limits(world["db"], world["org"].id)
    assert out["effective"] == {"GBP": "200.0000", "EUR": "50.0000"} or {k: Decimal(v) for k, v in out["effective"].items()} == {"GBP": Decimal("200"), "EUR": Decimal("50")}
    assert sorted(l["state"] for l in out["limits"] if l["currency"] == "GBP") == ["approved", "superseded"]
    approve_limit(world, "GBP", "0")
    assert Decimal(lim.list_limits(world["db"], world["org"].id)["effective"]["GBP"]) == 0


def test_another_organization_cannot_decide_or_see_a_limit(world):
    from tests.conftest import make_organization

    other = make_organization(world["db"], code="THR2", name="Other Org")
    row = lim.propose(world["db"], world["org"].id, world["admin"].id, "GBP", "100", None)
    with pytest.raises(NotFoundException):
        lim.decide(world["db"], other.id, world["fa"].id, row.id, approve=True, reason=None)
    assert lim.list_limits(world["db"], other.id)["limits"] == []
    assert inbox.counts(inbox.collect(world["db"], other.id))["total"] == 0


def test_inbox_shows_the_proposal_with_old_and_new(world, monkeypatch):
    set_mode(monkeypatch, "enforce")
    approve_limit(world, "GBP", "100")
    lim.propose(world["db"], world["org"].id, world["admin"].id, "GBP", "250", "Volume grew")
    item = inbox.collect(world["db"], world["org"].id)[0]
    assert item["type"] == "approval_threshold" and item["tab"] == "period"
    assert item["diff"][0]["old"].startswith("100") and item["diff"][0]["new"].startswith("250")
    out = inbox.decide(world["db"], world["org"].id, world["fa"], "approval_threshold", item["id"], approve=True, reason=None) \
        if world["fa"].id != world["admin"].id else None
    assert out["state"] == "approved"


# ── applying it ──

@pytest.mark.parametrize("value,applies", [("off", False), ("audit", False), ("enforce", True)])
def test_below_the_limit_per_mode(world, monkeypatch, value, applies):
    set_mode(monkeypatch, "enforce")
    approve_limit(world, "GBP", "100")
    set_mode(monkeypatch, value)
    calls = []
    monkeypatch.setattr(lim, "record_would_refuse", lambda org, action, role: calls.append((org, action, role)))
    assert lim.below_limit(world["db"], world["org"].id, "GBP", Decimal("99.99")) is applies
    assert (calls == [(world["org"].id, "approval_threshold.apply", "skip")]) is (value == "audit")
    assert lim.below_limit(world["db"], world["org"].id, "GBP", Decimal("100")) is False         # at the limit: needs approval
    assert lim.below_limit(world["db"], world["org"].id, "EUR", Decimal("1")) is False            # no limit for that currency


def test_no_limit_means_everything_needs_approval_in_every_mode(world, monkeypatch):
    for value in ("off", "audit", "enforce"):
        set_mode(monkeypatch, value)
        assert lim.below_limit(world["db"], world["org"].id, "GBP", Decimal("0.01")) is False


def _draft_credit_note(world, amount):
    return CreditNoteService(world["db"]).create_credit_note(
        world["org"].id, world["maker"].id, world["cust"].id, "auto", "adjustment", Decimal(amount), date(2026, 11, 1),
        subtotal=Decimal(amount), tax_amount=Decimal("0"), currency="GBP")


def test_credit_note_below_the_limit_is_approved_without_a_person_and_above_it_is_not(world, monkeypatch):
    set_mode(monkeypatch, "enforce")
    approve_limit(world, "GBP", "100")
    small, big = _draft_credit_note(world, "40"), _draft_credit_note(world, "400")
    assert small.status == CreditNoteStatus.APPROVED and small.approved_by is None and small.approved_at is not None
    assert big.status == CreditNoteStatus.DRAFT
    assert [i["key"] for i in inbox.collect(world["db"], world["org"].id) if i["type"] == "credit_note"] == [f"credit_note:{big.id}"]


def test_credit_note_with_the_feature_off_stays_a_draft_even_with_an_approved_limit(world, monkeypatch):
    set_mode(monkeypatch, "enforce")
    approve_limit(world, "GBP", "100")
    set_mode(monkeypatch, "off")
    assert _draft_credit_note(world, "40").status == CreditNoteStatus.DRAFT


def test_refund_and_write_off_below_the_limit_skip_approval(world, monkeypatch):
    set_mode(monkeypatch, "enforce")
    approve_limit(world, "GBP", "100")
    d, org = world["db"], world["org"].id
    refunds, writeoffs = [], []
    for n, amt in (("RF-S", "40"), ("RF-B", "400")):
        r = Refund(organization_id=org, customer_id=world["cust"].id, refund_number=n, refund_type="manual_refund", refund_source="payment",
                   refund_method="bank_transfer", status=RefundStatus.DRAFT, amount=Decimal(amt), currency="GBP",
                   created_by=world["maker"].id, is_active=True)
        w_ = WriteOff(organization_id=org, customer_id=world["cust"].id, write_off_number=n.replace("RF", "WO"), write_off_type="bad_debt",
                      adjustment_type=None, write_off_source="invoice", status=WriteOffStatus.DRAFT, amount=Decimal(amt), currency="GBP",
                      created_by=world["maker"].id, is_active=True)
        d.add_all([r, w_]); d.commit(); refunds.append(r); writeoffs.append(w_)
    for r in refunds:
        RefundService(d).submit_for_approval(r.id, org, world["maker"].id)
    for x in writeoffs:
        WriteOffService(d).submit_for_approval(x.id, org, world["maker"].id)
    assert [r.status for r in refunds] == [RefundStatus.APPROVED, RefundStatus.PENDING_APPROVAL]
    assert [x.status for x in writeoffs] == [WriteOffStatus.APPROVED, WriteOffStatus.PENDING_APPROVAL]
    assert refunds[0].approved_by is None


def test_debit_note_below_the_limit_is_issued_when_the_checker_rule_would_hold_it(world, monkeypatch):
    from app.modules.billing.debit_note_models import DebitNote
    from app.modules.tax.governed_debit_service import GovernedDebitService
    from tests.test_finance_checker import _debit_request

    mode(monkeypatch, "debit_note.approval", "enforce")
    inv = _issued(world)
    currency = GovernedDebitService(world["db"]).preview(
        world["org"].id, inv.id, lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal("50.00")}])["currency"]
    set_mode(monkeypatch, "enforce")
    approve_limit(world, currency, "1000")
    out = _hold_or_create(world, inv)
    assert out["status"] == "ISSUED" and world["db"].query(FinanceApprovalRequest).count() == 0
    assert world["db"].query(DebitNote).count() == 1
    set_mode(monkeypatch, "off")                                                      # limit ignored: held as before
    out2 = _hold_or_create(world, inv)
    assert out2.status_code == 202 and world["db"].query(FinanceApprovalRequest).count() == 1


def test_capabilities(world, monkeypatch):
    set_mode(monkeypatch, "off")
    assert not capabilities_for("org_admin")["approval_threshold.propose"]
    set_mode(monkeypatch, "enforce")
    assert capabilities_for("org_admin")["approval_threshold.propose"] and capabilities_for("finance_approver")["approval_threshold.decide"]
    assert not capabilities_for("finance_approver")["approval_threshold.propose"] and not capabilities_for("billing_admin")["approval_threshold.decide"]


# ── a closed period and a debit note ──

def test_a_debit_note_in_a_closed_period_takes_the_next_open_day_and_records_the_original(world, monkeypatch):
    from app.modules.tax import tenant_period_close as tpc
    from app.modules.tax.governed_debit_service import GovernedDebitService
    from app.modules.tax.tenant_period_close import PeriodDateRedirect
    from tests.test_finance_checker import _debit_request

    inv = _issued(world)
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "enforce")
    start = date.today().replace(day=1)
    prev_end = start.replace(day=1) - __import__("datetime").timedelta(days=1)
    month = prev_end.strftime("%Y-%m")
    row = tpc.request_close(world["db"], world["org"].id, world["admin"].id, month, None, None)
    tpc.decide(world["db"], world["org"].id, world["fa"], row.id, approve=True, reason=None)
    req = _debit_request(world, inv)
    note = GovernedDebitService(world["db"]).create(world["org"].id, world["maker"].id, inv.id, lines=[l.model_dump() for l in req.lines],
                                                    reason=req.reason, issue_date=prev_end)
    assert note.issue_date == start
    rec = world["db"].query(PeriodDateRedirect).one()
    assert (rec.document_type, rec.document_id, rec.original_date, rec.effective_date) == ("debit_note", note.id, prev_end, start)
