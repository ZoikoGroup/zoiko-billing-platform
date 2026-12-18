"""Tenant period close (16 Dec 2026, Part 5), behind TENANT_PERIOD_CLOSE (off | audit | enforce, default off).

Org Admin asks, Finance Approver approves; a closed period redirects new documents to the next open period with the
original date recorded; unresolved discrepancies block the close unless a Finance Approver records a documented override
with MFA; reopening needs the same two people; another organization is never affected."""
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

import app.core.role_alignment as ra
from app.config import Settings, settings
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.core.role_alignment import capabilities_for
from app.modules.auth.models import UserRole
from app.modules.billing.models import InvoiceStatus
from app.modules.billing.services.credit_note_service import CreditNoteService
from app.modules.super_admin.models import ReconciliationException, ReconciliationRun
from app.modules.tax import finance_approvals_inbox as inbox
from app.modules.tax import tenant_period_close as tpc
from app.modules.tax.tenant_period_close import PeriodDateRedirect
from tests.conftest import make_customer, make_invoice
from tests.test_tax_phase2_policy import _user, w  # noqa: F401

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")

NOV = "2026-11"


@pytest.fixture()
def world(w, monkeypatch):
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "enforce")
    db = w["db"]
    w["admin"] = _user(db, "admin@p2a.example", UserRole.ORG_ADMIN, w["org"].id)
    w["admin_b"] = _user(db, "admin@p2b.example", UserRole.ORG_ADMIN, w["other"].id)
    w["fa_b"] = _user(db, "fa@p2b.example", UserRole.FINANCE_APPROVER, w["other"].id)
    w["cust"] = make_customer(db, w["org"].id, code="C-A")
    db.commit()
    return w


def request(world, month=NOV, entity=None, who="admin"):
    return tpc.request_close(world["db"], world["org"].id, world[who].id, month, entity, "month end")


def close(world, month=NOV, entity=None):
    row = request(world, month, entity)
    return tpc.decide(world["db"], world["org"].id, world["approver"], row.id, approve=True, reason=None)


def credit_note(world, day, invoice=None, number="auto"):
    return CreditNoteService(world["db"]).create_credit_note(
        world["org"].id, world["proposer"].id, world["cust"].id, number, "adjustment", Decimal("100"), day,
        subtotal=Decimal("100"), tax_amount=Decimal("0"), currency="GBP", **({"invoice_id": invoice.id} if invoice else {}))


def discrepancy(world, org="org", day=datetime(2026, 11, 10, 9, 0), kind="payout_mismatch", resolved=False):
    db = world["db"]
    run = ReconciliationRun(started_at=day)
    db.add(run)
    db.flush()
    from app.modules.super_admin.models import ReconciliationExceptionStatus as S

    db.add(ReconciliationException(run_id=run.id, kind=kind, organization_id=world[org].id, entity_type="payment", entity_id=1,
                                   status=S.RESOLVED if resolved else S.OPEN))
    db.commit()


def test_default_is_off_and_it_has_its_own_flag():
    assert Settings.model_fields["TENANT_PERIOD_CLOSE"].default == "off"


def test_the_global_role_alignment_mode_does_not_turn_it_on(monkeypatch):
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "off")
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", "enforce")
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    assert tpc.mode() == "off"


# ── off: the feature does nothing ──

def test_off_nothing_is_reachable_and_no_document_moves(world, monkeypatch):
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "off")
    with pytest.raises(NotFoundException):
        request(world)
    assert tpc.effective_date(world["db"], world["org"].id, None, date(2026, 11, 5)) == (date(2026, 11, 5), None)
    assert capabilities_for("org_admin")["period_close.request"] is False and capabilities_for("finance_approver")["period_close.decide"] is False
    assert inbox.counts(inbox.collect(world["db"], world["org"].id))["period"] == 0


def test_off_with_an_old_closed_row_still_moves_nothing(world, monkeypatch):
    close(world)                                                    # closed while the feature was on
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "off")
    cn = credit_note(world, date(2026, 11, 5))
    assert cn.issue_date == date(2026, 11, 5)
    assert world["db"].query(PeriodDateRedirect).count() == 0


# ── close and approve ──

def test_org_admin_requests_finance_approver_approves_and_it_is_audited(world):
    row = request(world)
    assert row.status == "close_pending" and row.requested_by == world["admin"].id
    assert [i["type"] for i in inbox.collect(world["db"], world["org"].id)] == ["period_close"]
    done = tpc.decide(world["db"], world["org"].id, world["approver"], row.id, approve=True, reason=None)
    assert done.status == "closed" and done.decided_by == world["approver"].id
    assert [h["event"] for h in done.history] == ["close requested", "close approved"]
    from app.modules.billing.models import BillingAuditLog

    events = world["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "TenantPeriodClose").all()
    assert len(events) == 2 and all(e.organization_id == world["org"].id for e in events)


def test_the_maker_cannot_approve_their_own_request(world):
    row = request(world)
    world["admin"].role = UserRole.FINANCE_APPROVER                 # even if later given the checker role
    world["db"].commit()
    with pytest.raises(ForbiddenException):
        tpc.decide(world["db"], world["org"].id, world["admin"], row.id, approve=True, reason=None)


def test_reject_needs_a_reason_and_the_period_stays_open_and_can_be_asked_again(world):
    row = request(world)
    with pytest.raises(BadRequestException):
        tpc.decide(world["db"], world["org"].id, world["approver"], row.id, approve=False, reason="")
    done = tpc.decide(world["db"], world["org"].id, world["approver"], row.id, approve=False, reason="Accruals missing")
    assert done.status == "rejected" and tpc.covering_close(world["db"], world["org"].id, None, date(2026, 11, 5)) is None
    again = request(world)
    assert again.id == row.id and again.status == "close_pending"


def test_a_period_cannot_be_closed_before_it_ends_or_twice(world):
    future = date.today().strftime("%Y-%m")
    with pytest.raises(BadRequestException):
        request(world, future)
    with pytest.raises(BadRequestException):
        request(world, "2026-13")
    close(world)
    with pytest.raises(ConflictException):
        request(world)


def test_decided_requests_cannot_be_decided_again(world):
    row = request(world)
    tpc.decide(world["db"], world["org"].id, world["approver"], row.id, approve=True, reason=None)
    with pytest.raises(ConflictException):
        tpc.decide(world["db"], world["org"].id, world["fa_b"] if False else world["approver"], row.id, approve=False, reason="x y z")


# ── discrepancies block; a documented override with MFA closes over them ──

def test_unresolved_discrepancies_block_the_close(world):
    discrepancy(world)
    row = request(world)
    assert (row.unresolved_count, row.unresolved_summary) == (1, {"payout_mismatch": 1})
    with pytest.raises(ConflictException) as exc:
        tpc.decide(world["db"], world["org"].id, world["approver"], row.id, approve=True, reason=None)
    assert getattr(exc.value, "error_code", None) == "PERIOD_CLOSE_BLOCKED" or "block" in str(exc.value).lower()
    world["db"].refresh(row)
    assert row.status == "close_pending"


def test_resolved_or_other_month_or_other_tenant_discrepancies_do_not_block(world):
    discrepancy(world, resolved=True)
    discrepancy(world, day=datetime(2026, 10, 10, 9, 0))
    discrepancy(world, org="other")
    row = request(world)
    assert row.unresolved_count == 0
    assert tpc.decide(world["db"], world["org"].id, world["approver"], row.id, approve=True, reason=None).status == "closed"


def test_override_needs_a_documented_reason_and_mfa_and_is_done_by_the_finance_approver(world):
    discrepancy(world)
    row = request(world)
    d, org, fa = world["db"], world["org"].id, world["approver"]
    with pytest.raises(ConflictException):                                         # no reason
        tpc.decide(d, org, fa, row.id, approve=True, reason=None, verify_mfa=lambda: None)
    with pytest.raises(ConflictException):                                         # too short
        tpc.decide(d, org, fa, row.id, approve=True, reason=None, override_reason="because", verify_mfa=lambda: None)
    def refused():
        raise BadRequestException("MFA code is not valid")
    with pytest.raises(BadRequestException):                                       # wrong factor: nothing changes
        tpc.decide(d, org, fa, row.id, approve=True, reason=None, override_reason="Processor report arrives next week, reviewed", verify_mfa=refused)
    d.refresh(row)
    assert row.status == "close_pending" and row.override_reason is None
    done = tpc.decide(d, org, fa, row.id, approve=True, reason=None, override_reason="Processor report arrives next week, reviewed",
                      verify_mfa=lambda: None)
    assert done.status == "closed_override" and "Processor report" in done.override_reason and done.decided_by == fa.id
    assert done.history[-1]["event"].startswith("closed over discrepancies")


def test_the_override_cannot_be_recorded_by_the_maker(world):
    discrepancy(world)
    row = request(world)
    world["admin"].role = UserRole.FINANCE_APPROVER
    world["db"].commit()
    with pytest.raises(ForbiddenException):
        tpc.decide(world["db"], world["org"].id, world["admin"], row.id, approve=True, reason=None,
                   override_reason="A long enough documented reason here", verify_mfa=lambda: None)


def test_without_a_code_the_mfa_step_is_required(world, monkeypatch):
    discrepancy(world)
    row = request(world)
    monkeypatch.setattr("app.config.step_up_bypass_active", lambda: False)
    with pytest.raises(BadRequestException) as exc:
        tpc.decide(world["db"], world["org"].id, world["approver"], row.id, approve=True, reason=None,
                   override_reason="A long enough documented reason here")
    assert "authenticator" in str(exc.value)


# ── documents in a closed period ──

def test_enforce_redirects_a_credit_note_to_the_next_open_period_and_keeps_the_original_date(world):
    close(world)
    cn = credit_note(world, date(2026, 11, 5))
    assert cn.issue_date == date(2026, 12, 1)
    rec = world["db"].query(PeriodDateRedirect).one()
    assert (rec.document_type, rec.document_id, rec.original_date, rec.effective_date) == ("credit_note", cn.id, date(2026, 11, 5), date(2026, 12, 1))
    assert credit_note(world, date(2026, 12, 3), number="CN-DEC").issue_date == date(2026, 12, 3)           # open period: untouched


def test_consecutive_closed_months_are_skipped(world):
    close(world, "2026-10"); close(world, NOV)
    assert credit_note(world, date(2026, 10, 20)).issue_date == date(2026, 12, 1)


def test_audit_counts_what_would_move_but_moves_nothing(world, monkeypatch):
    close(world)
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "audit")
    calls = []
    monkeypatch.setattr(ra, "record_would_refuse", lambda org, action, role: calls.append((org, action, role)))
    monkeypatch.setattr(tpc, "record_would_refuse", lambda org, action, role: calls.append((org, action, role)))
    cn = credit_note(world, date(2026, 11, 5))
    assert cn.issue_date == date(2026, 11, 5) and calls == [(world["org"].id, "tenant_period_close", "redirect")]
    assert world["db"].query(PeriodDateRedirect).count() == 0


def test_an_invoice_in_a_closed_period_is_redirected_when_legacy_and_refused_when_governed(world, monkeypatch):
    from app.modules.billing.services.invoice_service import InvoiceService

    close(world)
    inv = make_invoice(world["db"], world["org"].id, world["cust"].id, status=InvoiceStatus.DRAFT, invoice_number="INV-X")
    inv.issue_date, inv.due_date, inv.tax_date = date(2026, 11, 5), date(2026, 12, 5), date(2026, 11, 5)
    world["db"].commit()
    svc = InvoiceService(world["db"])
    monkeypatch.setattr(InvoiceService, "_is_governed", lambda self, i: True)
    with pytest.raises(BadRequestException) as exc:
        svc._apply_period_close(inv, world["org"].id)
    assert str(exc.value.detail if hasattr(exc.value, "detail") else exc.value).endswith("This month is closed. Choose a date in an open month and get a new tax quote.")
    assert inv.issue_date == date(2026, 11, 5)
    monkeypatch.setattr(InvoiceService, "_is_governed", lambda self, i: False)
    svc._apply_period_close(inv, world["org"].id)
    assert (inv.issue_date, inv.tax_date, inv.due_date) == (date(2026, 12, 1), date(2026, 12, 1), date(2026, 12, 31))
    rec = world["db"].query(PeriodDateRedirect).one()
    assert (rec.document_type, rec.original_date) == ("invoice", date(2026, 11, 5))


def test_a_close_for_one_seller_entity_does_not_touch_another_but_all_entities_covers_everyone(world):
    close(world, NOV, entity=world["entity"].id)
    d, org = world["db"], world["org"].id
    assert tpc.effective_date(d, org, world["entity"].id, date(2026, 11, 5))[0] == date(2026, 12, 1)
    assert tpc.effective_date(d, org, 999, date(2026, 11, 5))[0] == date(2026, 11, 5)
    close(world, "2026-10")                                                                 # entity NULL = every entity
    assert tpc.effective_date(d, org, 999, date(2026, 10, 5))[0] == date(2026, 11, 1)       # Nov is closed for the other entity only
    assert tpc.effective_date(d, org, world["entity"].id, date(2026, 10, 5))[0] == date(2026, 12, 1)


def test_a_seller_entity_of_another_tenant_is_refused(world):
    with pytest.raises(NotFoundException):
        tpc.request_close(world["db"], world["org"].id, world["admin"].id, NOV, world["other_entity"].id)


# ── reopen ──

def test_reopen_needs_the_org_admin_to_ask_and_a_different_finance_approver_to_approve(world):
    row = close(world)
    d, org = world["db"], world["org"].id
    with pytest.raises(BadRequestException):
        tpc.request_reopen(d, org, world["admin"].id, row.id, " ")
    asked = tpc.request_reopen(d, org, world["admin"].id, row.id, "Late supplier invoice")
    assert asked.status == "reopen_pending"
    assert credit_note(world, date(2026, 11, 5)).issue_date == date(2026, 12, 1)             # still closed while it waits
    world["admin"].role = UserRole.FINANCE_APPROVER
    d.commit()
    with pytest.raises(ForbiddenException):
        tpc.decide(d, org, world["admin"], row.id, approve=True, reason=None)
    done = tpc.decide(d, org, world["approver"], row.id, approve=True, reason=None)
    assert done.status == "reopened"
    assert credit_note(world, date(2026, 11, 6), number="CN-R").issue_date == date(2026, 11, 6)   # open again
    assert [h["event"] for h in done.history] == ["close requested", "close approved", "reopen requested", "reopen approved"]


def test_a_rejected_reopen_keeps_the_period_closed_and_only_a_closed_period_can_be_reopened(world):
    row = close(world)
    d, org = world["db"], world["org"].id
    tpc.request_reopen(d, org, world["admin"].id, row.id, "Late invoice")
    kept = tpc.decide(d, org, world["approver"], row.id, approve=False, reason="Post it in December")
    assert kept.status == "closed" and credit_note(world, date(2026, 11, 7), number="CN-K").issue_date == date(2026, 12, 1)
    open_row = request(world, "2026-10")
    with pytest.raises(ConflictException):
        tpc.request_reopen(d, org, world["admin"].id, open_row.id, "not closed yet")


# ── tenants ──

def test_another_organization_never_sees_or_decides_a_period_and_is_not_affected(world):
    row = request(world)
    d = world["db"]
    assert tpc.list_periods(d, world["other"].id) == [] and inbox.counts(inbox.collect(d, world["other"].id))["period"] == 0
    with pytest.raises(NotFoundException):
        tpc.decide(d, world["other"].id, world["fa_b"], row.id, approve=True, reason=None)
    with pytest.raises(NotFoundException):
        tpc.request_reopen(d, world["other"].id, world["admin_b"].id, row.id, "nope nope")
    tpc.decide(d, world["org"].id, world["approver"], row.id, approve=True, reason=None)
    assert tpc.effective_date(d, world["other"].id, None, date(2026, 11, 5)) == (date(2026, 11, 5), None)


def test_capabilities_and_inbox_when_on(world):
    assert capabilities_for("org_admin")["period_close.request"] and capabilities_for("finance_approver")["period_close.decide"]
    assert not capabilities_for("finance_approver")["period_close.request"] and not capabilities_for("org_admin")["period_close.decide"]
    discrepancy(world)
    request(world)
    item = inbox.collect(world["db"], world["org"].id)[0]
    assert item["tab"] == "period" and item["needs_mfa"] is True and any("override" in (d["new"] or "") for d in item["diff"])


def test_a_redirected_document_keeps_its_original_date_in_the_audit_trail_and_for_display(world):
    from app.modules.billing.models import BillingAuditLog

    close(world)
    cn = credit_note(world, date(2026, 11, 5))
    d, org = world["db"], world["org"].id
    info = tpc.date_redirect(d, org, "credit_note", cn.id)
    assert info["original_date"] == "2026-11-05" and info["effective_date"] == "2026-12-01"
    assert "05 Nov 2026" in info["message"] and "01 Dec 2026" in info["message"]
    entry = [r for r in d.query(BillingAuditLog).filter(BillingAuditLog.organization_id == org, BillingAuditLog.entity_id == cn.id,
                                                       BillingAuditLog.entity_type == "CreditNote").all()
             if (r.changes or {}).get("reason") == "period_closed"]
    assert len(entry) == 1 and entry[0].changes["original_date"] == "2026-11-05" and entry[0].old_values == {"date": "2026-11-05"}
    assert tpc.date_redirect(d, org, "credit_note", cn.id + 999) is None
    assert tpc.date_redirect(d, world["other"].id if "other" in world else org + 999, "credit_note", cn.id) is None


def test_a_legacy_invoice_redirect_is_audited_with_the_original_date(world, monkeypatch):
    from app.modules.billing.models import BillingAuditLog
    from app.modules.billing.services.invoice_service import InvoiceService

    close(world)
    inv = make_invoice(world["db"], world["org"].id, world["cust"].id, status=InvoiceStatus.DRAFT, invoice_number="INV-AUD")
    inv.issue_date, inv.due_date, inv.tax_date = date(2026, 11, 5), date(2026, 12, 5), date(2026, 11, 5)
    world["db"].commit()
    monkeypatch.setattr(InvoiceService, "_is_governed", lambda self, i: False)
    InvoiceService(world["db"])._apply_period_close(inv, world["org"].id)
    world["db"].commit()
    rows = world["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "Invoice", BillingAuditLog.entity_id == inv.id).all()
    assert any((r.changes or {}).get("original_date") == "2026-11-05" for r in rows)


def test_the_date_redirect_endpoint_is_tenant_scoped_and_knows_three_document_types(world):
    from app.modules.tax.approvals_router import document_date_redirect

    close(world)
    cn = credit_note(world, date(2026, 11, 5))
    d, org = world["db"], world["org"].id
    assert document_date_redirect("credit_note", cn.id, db=d, organization_id=org, user=None)["redirect"]["original_date"] == "2026-11-05"
    assert document_date_redirect("credit_note", cn.id, db=d, organization_id=world["other"].id, user=None)["redirect"] is None
    with pytest.raises(NotFoundException):
        document_date_redirect("refund", cn.id, db=d, organization_id=org, user=None)
