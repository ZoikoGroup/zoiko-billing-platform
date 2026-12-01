"""Organization Admin dashboard: customer counts agree with the Customers
dashboard and the billing overview (one definition), Recent Customers are
the newest live customers with a proper name, Billing Admins counts active
users with that role (org admins are reported separately), and the invoice /
subscription figures are the canonical metrics."""

from datetime import date, datetime, timedelta
from types import SimpleNamespace

from app.modules.auth.models import User, UserRole
from app.modules.billing.models import BillingCustomer, CustomerStatus, InvoiceStatus
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.dashboard_service import BillingDashboardService
from app.modules.organizations.router import get_my_organization_dashboard_stats
from tests.conftest import make_customer, make_invoice, make_organization

TODAY = date.today()


def _stats(db, org):
    return get_my_organization_dashboard_stats(current_user=SimpleNamespace(organization_id=org.id), db=db)


def _customer(db, org_id, code, **kw):
    c = BillingCustomer(organization_id=org_id, customer_code=code, company_name=kw.pop("company_name", f"Co {code}"),
                        display_name=kw.pop("display_name", f"Name {code}"), email=f"{code.lower()}@example.com",
                        currency="USD", **kw)
    db.add(c)
    db.flush()
    return c


def _user(db, org_id, email, role, active=True):
    db.add(User(email=email, hashed_password="x", role=role, organization_id=org_id, is_active=active,
                first_name="T", last_name="U", is_verified=True))


def test_customer_counts_match_the_customers_dashboard_and_overview(db_session):
    org = make_organization(db_session, code="ODC")
    _customer(db_session, org.id, "A1")
    _customer(db_session, org.id, "A2")
    _customer(db_session, org.id, "S1", status=CustomerStatus.SUSPENDED, is_active=False)
    _customer(db_session, org.id, "I1", status=CustomerStatus.INACTIVE, is_active=False)
    _customer(db_session, org.id, "D1", deleted_at=datetime.utcnow())          # deleted: in no count
    # Status and flag drifted apart (is_active still True on a suspended row):
    # it is NOT active on any screen.
    _customer(db_session, org.id, "X1", status=CustomerStatus.SUSPENDED, is_active=True)
    db_session.commit()

    org_dash = _stats(db_session, org)
    customers_kpi = CustomerService(db_session).get_kpi_data(org.id)
    overview = BillingDashboardService(db_session).get_kpis(org.id, use_cache=False)
    assert (org_dash.total_customers, org_dash.active_customers) == (5, 2)
    assert (customers_kpi["total_customers"], customers_kpi["active_customers"], customers_kpi["inactive_customers"]) == (5, 2, 3)
    assert overview["active_customers"] == 2


def test_recent_customers_are_newest_first_live_only_with_proper_names(db_session):
    org = make_organization(db_session, code="ODR")
    base = datetime.utcnow()
    for i, code in enumerate(["OLD", "MID", "NEW"]):
        _customer(db_session, org.id, code, display_name=f"{code} Display", created_at=base + timedelta(minutes=i))
    _customer(db_session, org.id, "GONE", display_name="Deleted One", deleted_at=base, created_at=base + timedelta(hours=1))
    _customer(db_session, org.id, "OFF", display_name="Deactivated One", status=CustomerStatus.INACTIVE,
              is_active=False, created_at=base + timedelta(hours=2))
    person = _customer(db_session, org.id, "PERS", display_name="", company_name="", created_at=base + timedelta(hours=3))
    person.first_name, person.last_name = "Asha", "Rao"
    junk = _customer(db_session, org.id, "HASH", display_name="# Company Name *: Required", company_name="# Company Name *: Required",
                     status=CustomerStatus.INACTIVE, is_active=False, created_at=base + timedelta(hours=4))
    db_session.commit()

    recent = _stats(db_session, org).recent_customers
    assert [c.name for c in recent] == ["Asha Rao", "NEW Display", "MID Display", "OLD Display"]
    assert recent[0].initials == "AR" and recent[1].company_name == "Co NEW"
    assert all(c.status == "active" for c in recent)
    assert junk.id not in [c.id for c in recent]


def test_billing_admins_counts_active_billing_admin_users_and_reports_org_admins(db_session):
    org = make_organization(db_session, code="ODB")
    other = make_organization(db_session, code="ODB2")
    _user(db_session, org.id, "oa@x.test", UserRole.ORG_ADMIN)
    _user(db_session, org.id, "oa2@x.test", UserRole.ORG_ADMIN, active=False)
    _user(db_session, org.id, "ba1@x.test", UserRole.BILLING_ADMIN)
    _user(db_session, org.id, "ba2@x.test", UserRole.BILLING_ADMIN, active=False)   # deactivated: not counted
    _user(db_session, org.id, "fa@x.test", UserRole.FINANCE_APPROVER)
    _user(db_session, other.id, "ba3@x.test", UserRole.BILLING_ADMIN)               # another org
    db_session.commit()
    s = _stats(db_session, org)
    assert s.billing_admins == 1 and s.org_admins == 1


def test_open_invoices_and_active_subscriptions_are_the_canonical_figures(db_session):
    from app.modules.billing.services.metrics import BillingMetrics

    org = make_organization(db_session, code="ODM")
    cust = make_customer(db_session, org.id)
    make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="100.00", invoice_number="O1")
    make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.OVERDUE, total_amount="50.00", invoice_number="O2")
    make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.PAID, total_amount="70.00", invoice_number="P1")
    make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="30.00", invoice_number="D1")
    db_session.commit()
    s = _stats(db_session, org)
    kpis = BillingDashboardService(db_session).get_kpis(org.id, use_cache=False)
    assert s.open_invoices == 2                                  # sent + overdue; paid and draft are not open
    assert s.outstanding_amount == kpis["outstanding_amount"] == BillingMetrics(db_session, org.id).outstanding() == 150.0
    assert s.active_subscriptions == kpis["active_subscriptions"]


def test_recent_customers_carry_real_contact_fields_and_never_another_orgs_rows(db_session):
    org = make_organization(db_session, code="ODF")
    other = make_organization(db_session, code="ODF2")
    mine = _customer(db_session, org.id, "MINE", display_name="Mine Co", created_at=datetime.utcnow())
    mine.email, mine.billing_country = "ap@mine.test", "United Kingdom"
    _customer(db_session, other.id, "THEIRS", display_name="Their Co", created_at=datetime.utcnow())
    db_session.commit()
    recent = _stats(db_session, org).recent_customers
    assert [c.name for c in recent] == ["Mine Co"]                      # tenant isolation
    c = recent[0]
    assert (c.email, c.country, c.customer_type) == ("ap@mine.test", "United Kingdom", "business")
    assert c.created_at and len(c.created_at) == 10                     # an ISO date, not free text
