"""Customer dashboard: Avg Revenue / Customer is BILLED revenue ÷ customers
(the subtitle said collected), and template junk rows removed by
scripts/cleanup_template_rows.py leave every customer count."""

from datetime import date

from app.modules.billing.models import BillingCustomer, CustomerStatus, InvoiceStatus, Payment, PaymentStatus
from app.modules.billing.services.customer_service import CustomerService
from tests.conftest import make_customer, make_invoice, make_organization


def test_avg_revenue_is_billed_revenue_per_customer(db_session):
    org = make_organization(db_session, code="AVGREV")
    a = make_customer(db_session, org.id, code="A")
    make_customer(db_session, org.id, code="B", email="b@example.com")
    make_invoice(db_session, org.id, a.id, status=InvoiceStatus.SENT, total_amount="1000.00", invoice_number="AV-1")
    db_session.add(Payment(organization_id=org.id, customer_id=a.id, payment_number="P-1", amount="100.00",
                           net_amount="100.00", currency="USD", status=PaymentStatus.CLEARED,
                           payment_type=list(Payment.payment_type.type.enum_class)[0], payment_date=date.today()))
    db_session.commit()
    k = CustomerService(db_session).get_kpi_data(org.id)
    assert k["total_revenue"] == 1000.0
    assert k["avg_revenue_per_customer"] == 500.0  # billed 1,000 / 2, not collected 100 / 2


def test_cleanup_dry_run_changes_nothing_and_apply_leaves_the_counts(db_session):
    from scripts.cleanup_template_rows import cleanup

    org = make_organization(db_session, code="TPLCLN")
    real = make_customer(db_session, org.id, code="REAL")
    make_invoice(db_session, org.id, real.id, status=InvoiceStatus.SENT, total_amount="900.00", invoice_number="TC-1")
    for i, name in enumerate(["# Company Name *: Required", "#Email: x@example.com"]):
        db_session.add(BillingCustomer(organization_id=org.id, customer_code=f"TPL{i}", company_name=name,
                                       display_name=name, email=f"t{i}@example.com", status=CustomerStatus.ACTIVE,
                                       is_active=True, currency="USD"))
    linked = make_customer(db_session, org.id, code="LNK", email="l@example.com")
    linked.company_name = "# has history"
    make_invoice(db_session, org.id, linked.id, status=InvoiceStatus.SENT, total_amount="100.00", invoice_number="TC-2")
    db_session.commit()
    svc = CustomerService(db_session)
    before = svc.get_kpi_data(org.id)
    assert (before["total_customers"], before["active_customers"]) == (4, 4)

    result = cleanup(db_session, org.id, apply=False)
    assert len(result["deactivated"]) == 2 and len(result["skipped"]) == 1
    assert svc.get_kpi_data(org.id)["total_customers"] == 4  # dry run: nothing changed

    cleanup(db_session, org.id, apply=True)
    after = svc.get_kpi_data(org.id)
    assert (after["total_customers"], after["active_customers"]) == (2, 2)  # junk gone, linked row kept
    assert after["total_revenue"] == 1000.0 and after["avg_revenue_per_customer"] == 500.0
