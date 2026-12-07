"""Billing History folders: GET /billing/customers/billing-history groups
invoices and payments per customer with the dashboard's own rules (billed
excludes draft/cancelled, outstanding = open balance, collected = cleared
payments), stays inside the caller's organization, and filters by search
and date."""

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.billing.models import InvoiceStatus, PaymentStatus
from app.modules.billing.routers.customer_router import billing_history_by_customer
from tests.conftest import make_customer, make_invoice, make_organization, make_payment


def _call(db, org, **kw):
    params = {"search_term": None, "date_from": None, "date_to": None, **kw}
    return billing_history_by_customer(db=db, current_user=SimpleNamespace(id=1, organization_id=org.id), **params)


def _setup(db):
    org = make_organization(db, code="BH1")
    other = make_organization(db, code="BH2", name="Other")
    acme = make_customer(db, org.id, code="ACME", email="a@acme.com")
    acme.company_name, acme.display_name = "Acme Corporation", "Acme"
    globex = make_customer(db, org.id, code="GLOBEX", email="g@globex.com")
    globex.company_name = globex.display_name = "Globex"
    make_customer(db, org.id, code="IDLE", email="i@x.com")                 # no history: no folder
    make_invoice(db, org.id, acme.id, status=InvoiceStatus.SENT, total_amount="300", paid_amount="100", invoice_number="A1")
    make_invoice(db, org.id, acme.id, status=InvoiceStatus.PAID, total_amount="200", paid_amount="200", invoice_number="A2")
    make_invoice(db, org.id, acme.id, status=InvoiceStatus.DRAFT, total_amount="999", invoice_number="A3")
    make_payment(db, org.id, acme.id, amount="300", payment_number="P1")
    make_payment(db, org.id, acme.id, amount="50", status=PaymentStatus.FAILED, payment_number="P2")
    make_payment(db, org.id, globex.id, amount="75", payment_number="P3")
    stranger = make_customer(db, other.id, code="X", email="x@x.com")
    make_invoice(db, other.id, stranger.id, total_amount="5000", invoice_number="X1")
    db.commit()
    return org, acme, globex


def test_folders_use_dashboard_rules_and_stay_in_the_org(db_session):
    org, acme, globex = _setup(db_session)
    res = _call(db_session, org)
    by_id = {f["customer_id"]: f for f in res["items"]}
    assert set(by_id) == {acme.id, globex.id}
    a = by_id[acme.id]
    assert a["name"] == "Acme" and a["company_name"] == "Acme Corporation"
    assert a["invoice_count"] == 3                       # drafts are history too
    assert a["billed"] == 500                            # ...but not billed revenue
    assert a["outstanding"] == 200                       # open balance of A1
    assert a["payment_count"] == 2 and a["collected"] == 300   # failed payment not collected
    assert by_id[globex.id]["company_name"] is None      # same as the name: not repeated
    assert res["totals"] == {"customers": 2, "invoices": 3, "payments": 3, "billed": 500, "collected": 375, "outstanding": 200}


def test_search_and_dates_filter_folders(db_session):
    org, acme, _ = _setup(db_session)
    assert [f["customer_id"] for f in _call(db_session, org, search_term="corporation")["items"]] == [acme.id]
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert _call(db_session, org, date_from=tomorrow)["items"] == []
    with pytest.raises(HTTPException):
        _call(db_session, org, date_from="2026-12-31", date_to="2026-01-01")


def test_customer_kpi_response_keeps_status_counts_and_monthly_new_customers(db_session):
    """These fields were computed but not declared on CustomerKPIResponse, so
    the API dropped them and Customer Reports showed empty charts."""
    from app.modules.billing.schemas import CustomerKPIResponse
    from app.modules.billing.services.customer_service import CustomerService

    org, acme, globex = _setup(db_session)
    raw = CustomerService(db_session).get_kpi_data(org.id)
    out = CustomerKPIResponse(**raw).model_dump()
    assert out["customers_by_status"].get("active") == 3
    assert out["open_invoices"] == 1 and out["overdue_invoices"] == 0
    months = out["new_customers_by_month"]
    assert len(months) == 12 and months[-1]["count"] == 3          # all three created this month
