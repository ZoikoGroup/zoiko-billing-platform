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


def test_cleanup_protects_customers_with_quotations_payments_and_subscriptions_and_stays_in_its_org(db_session):
    from app.modules.billing.models import BillingSubscriptionStatus
    from scripts.cleanup_template_rows import cleanup
    from tests.conftest import make_quotation, make_subscription, make_subscription_plan

    org = make_organization(db_session, code="TPLPR")
    other = make_organization(db_session, code="TPLPR2")

    def junk(o, code, email):
        c = BillingCustomer(organization_id=o.id, customer_code=code, company_name=f"# {code}: Optional.",
                            display_name=f"# {code}: Optional.", email=email, status=CustomerStatus.ACTIVE,
                            is_active=True, currency="USD")
        db_session.add(c)
        db_session.flush()
        return c

    free = junk(org, "FREE", "f@x.test")
    with_quote = junk(org, "QUOTE", "q@x.test")
    with_payment = junk(org, "PAY", "p@x.test")
    with_sub = junk(org, "SUB", "s@x.test")
    foreign = junk(other, "OTHER", "o@x.test")                      # another tenant's: must never be touched
    make_quotation(db_session, org.id, with_quote.id, quote_number="Q-1")
    db_session.add(Payment(organization_id=org.id, customer_id=with_payment.id, payment_number="P-9", amount="1.00",
                           net_amount="1.00", currency="USD", status=PaymentStatus.CLEARED,
                           payment_type=list(Payment.payment_type.type.enum_class)[0], payment_date=date.today()))
    plan = make_subscription_plan(db_session, org.id)
    make_subscription(db_session, org.id, with_sub.id, plan.id, status=BillingSubscriptionStatus.ACTIVE)
    db_session.commit()

    dry = cleanup(db_session, org.id, apply=False)
    assert [r["id"] for r in dry["deactivated"]] == [free.id]                   # only the unlinked one
    assert {r["id"] for r in dry["skipped"]} == {with_quote.id, with_payment.id, with_sub.id}
    assert all(db_session.get(BillingCustomer, i).deleted_at is None for i in (free.id, with_quote.id, foreign.id))

    cleanup(db_session, org.id, apply=True)
    db_session.expire_all()
    assert db_session.get(BillingCustomer, free.id).deleted_at is not None      # soft-deleted, not removed
    assert db_session.get(BillingCustomer, with_quote.id).deleted_at is None    # history protected
    assert db_session.get(BillingCustomer, foreign.id).deleted_at is None       # other org untouched
