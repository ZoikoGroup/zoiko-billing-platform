"""Credit limits: a warning by default, a block on issue when the Customer
Setting "Block invoices over credit limit" is on; 0 / blank = no limit; the
Over Credit Limit KPI and list filter follow issued invoices."""

from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import InvoiceItem, InvoiceStatus
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_invoice, make_organization


def _setup(db, code, limit, block=False):
    org = make_organization(db, code=code)
    cust = make_customer(db, org.id)
    cust.credit_limit = limit
    config = BillingConfigurationService(db).get_configuration(org.id)
    config.customer_extra_settings = {"block_invoices_over_credit_limit": block}
    config.auto_send_invoices = False
    db.commit()
    return org, cust


def _draft(db, org_id, cust_id, number, total):
    inv = make_invoice(db, org_id, cust_id, status=InvoiceStatus.DRAFT, total_amount=total, invoice_number=number)
    db.add(InvoiceItem(organization_id=org_id, invoice_id=inv.id, line_number=1, description="Work",
                       quantity="1", unit_price=total, total=total))
    db.commit()
    return inv


def test_zero_or_blank_limit_means_no_limit(db_session):
    for code, limit in (("CL0", Decimal("0")), ("CLN", None)):
        org, cust = _setup(db_session, code, limit, block=True)
        check = CustomerService(db_session).credit_check(cust.id, org.id, Decimal("1000000"), "USD")
        assert check["has_limit"] is False and check["over_limit"] is False
        inv = _draft(db_session, org.id, cust.id, f"{code}-1", "999999.00")
        assert InvoiceService(db_session).finalize_invoice(inv.id, org.id, None).status == InvoiceStatus.SENT


def test_over_limit_warns_by_default_and_admin_can_proceed(db_session):
    org, cust = _setup(db_session, "CLW", Decimal("500"))
    make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="400.00", invoice_number="CLW-OLD")
    check = CustomerService(db_session).credit_check(cust.id, org.id, Decimal("200"), "USD")
    assert check["over_limit"] is True and check["block"] is False
    assert (check["outstanding"], check["after"], check["credit_limit"]) == (400.0, 600.0, 500.0)
    assert "over their credit limit" in check["message"]

    inv = _draft(db_session, org.id, cust.id, "CLW-NEW", "200.00")
    assert InvoiceService(db_session).finalize_invoice(inv.id, org.id, None).status == InvoiceStatus.SENT
    # The cached balance follows the issue, so the KPI / list filter see it.
    db_session.refresh(cust)
    assert Decimal(str(cust.outstanding_balance)) == Decimal("600.00")
    kpi = CustomerService(db_session).get_kpi_data(org.id)
    assert kpi["customers_over_credit_limit"] == 1
    listed = CustomerService(db_session).list_customers(org.id, over_credit_limit=True)
    assert [c.id for c in listed["items"]] == [cust.id]


def test_block_setting_refuses_issue_over_the_limit(db_session):
    org, cust = _setup(db_session, "CLB", Decimal("500"), block=True)
    inv = _draft(db_session, org.id, cust.id, "CLB-1", "800.00")
    with pytest.raises(BadRequestException, match="blocked in Customer Settings"):
        InvoiceService(db_session).finalize_invoice(inv.id, org.id, None)
    db_session.refresh(inv)
    assert inv.status == InvoiceStatus.DRAFT
    ok = _draft(db_session, org.id, cust.id, "CLB-2", "300.00")
    assert InvoiceService(db_session).finalize_invoice(ok.id, org.id, None).status == InvoiceStatus.SENT
