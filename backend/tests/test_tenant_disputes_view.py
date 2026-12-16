"""Tenant read-only disputes list and detail (decision of 16 Dec 2026): roles, fields, links, tenant isolation, no writes."""
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.core.exceptions import ForbiddenException, NotFoundException
from app.modules.auth.models import UserRole
from app.modules.billing.models import Dispute, DisputeStatus, PaymentAllocation
from app.modules.billing.routers import dispute_router as dr
from tests.conftest import make_customer, make_organization, make_payment
from tests.test_tax_phase2_policy import _user
from tests.test_tax_phase3a_governed import w  # noqa: F401


@pytest.fixture()
def d(w):
    db = w["db"]
    pay = make_payment(db, w["org"].id, w["customer"].id, amount="55.00", currency="GBP", payment_number="PAY-D1")
    inv = w["invoice"] if "invoice" in w else None
    from tests.test_zoikosuite_recording import issued
    inv = issued(w)
    db.add(PaymentAllocation(organization_id=w["org"].id, payment_id=pay.id, invoice_id=inv.id, amount=Decimal("20")))
    due = datetime(2027, 1, 5, tzinfo=timezone.utc)
    mine = Dispute(organization_id=w["org"].id, payment_id=pay.id, gateway_dispute_id="dp_mine", amount=Decimal("55.00"),
                   currency="GBP", status=DisputeStatus.NEEDS_RESPONSE, reason="fraudulent", evidence_due_by=due)
    lost = Dispute(organization_id=w["org"].id, payment_id=None, gateway_dispute_id="dp_lost", amount=Decimal("9.5"), currency="GBP",
                   status=DisputeStatus.LOST, closed_at=due)
    other = make_organization(db, code="DSPX", name="Other")
    ocust = make_customer(db, other.id, code="OC1")
    opay = make_payment(db, other.id, ocust.id, amount="7.00", payment_number="PAY-OTHER")
    theirs = Dispute(organization_id=other.id, payment_id=opay.id, gateway_dispute_id="dp_theirs", amount=Decimal("7"), currency="USD",
                     status=DisputeStatus.UNDER_REVIEW)
    db.add_all([mine, lost, theirs])
    db.commit()
    w.update(inv=inv, pay=pay, mine=mine, lost=lost, theirs=theirs)
    for role in ("org_admin", "finance_approver", "billing_admin", "auditor"):
        w[role] = _user(db, f"{role}@disp.example", UserRole(role), w["org"].id)
    db.commit()
    return w


def test_org_admin_finance_approver_and_billing_admin_may_view_and_nobody_else(d):
    for r in ("org_admin", "finance_approver", "billing_admin"):
        assert dr.get_current_disputes_viewer(d[r]) is d[r]
    with pytest.raises(ForbiddenException):
        dr.get_current_disputes_viewer(d["auditor"])


def test_the_list_shows_provider_id_status_amount_due_date_and_the_linked_payment_and_invoice(d):
    out = dr.list_disputes(page=1, per_page=20, status=None, db=d["db"], current_user=d["finance_approver"])
    assert out["total"] == 2
    row = next(r for r in out["items"] if r["provider_dispute_id"] == "dp_mine")
    assert row["status"] == "needs_response" and row["amount"] == "55.000" and row["currency"] == "GBP"
    assert row["evidence_due_by"].startswith("2027-01-05") and row["outcome"] is None
    assert row["payment"]["payment_number"] == "PAY-D1" and [i["id"] for i in row["invoices"]] == [d["inv"].id]
    assert row["fee"] is None and row["fee_recorded"] is False


def test_outcome_and_a_dispute_without_a_payment(d):
    row = dr.get_dispute(d["lost"].id, db=d["db"], current_user=d["org_admin"])
    assert row["outcome"] == "lost" and row["payment"] is None and row["invoices"] == []


def test_status_filter(d):
    out = dr.list_disputes(page=1, per_page=20, status="lost", db=d["db"], current_user=d["billing_admin"])
    assert [r["provider_dispute_id"] for r in out["items"]] == ["dp_lost"]
    assert dr.list_disputes(page=1, per_page=20, status="nonsense", db=d["db"], current_user=d["billing_admin"])["items"] == []


def test_another_tenant_sees_none_of_these_and_cannot_open_them(d):
    outsider = _user(d["db"], "o@other.example", UserRole.ORG_ADMIN, d["theirs"].organization_id)
    d["db"].commit()
    out = dr.list_disputes(page=1, per_page=20, status=None, db=d["db"], current_user=outsider)
    assert [r["provider_dispute_id"] for r in out["items"]] == ["dp_theirs"]
    with pytest.raises(NotFoundException):
        dr.get_dispute(d["mine"].id, db=d["db"], current_user=outsider)
    with pytest.raises(NotFoundException):
        dr.get_dispute(d["theirs"].id, db=d["db"], current_user=d["org_admin"])


def test_the_router_has_no_write_route():
    methods = {m for r in dr.router.routes for m in r.methods}
    assert methods <= {"GET", "HEAD"}
