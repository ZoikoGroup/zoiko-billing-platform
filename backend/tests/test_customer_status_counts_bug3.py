"""BUG-3: every status count on the Customers page matches what that
status's list returns (Inactive used to be "total minus active", so a
suspended customer was counted as Inactive too and the tab listed nobody)."""

from app.modules.billing.models import CustomerStatus
from app.modules.billing.services.customer_service import CustomerService
from tests.conftest import make_customer, make_organization


def test_status_counts_match_the_lists(db_session):
    org = make_organization(db_session, code="BUG3")
    for i in range(3):
        make_customer(db_session, org.id, code=f"A{i}", email=f"a{i}@example.com")
    suspended = make_customer(db_session, org.id, code="S1", email="s1@example.com")
    suspended.status, suspended.is_active = CustomerStatus.SUSPENDED, False
    db_session.commit()

    svc = CustomerService(db_session)
    by_status = svc.get_kpi_data(org.id)["customers_by_status"]
    for status in ("active", "inactive", "suspended"):
        listed = svc.list_customers(org.id, status=status, include_inactive=True)["total"]
        assert listed == by_status.get(status, 0), status
    assert by_status.get("inactive", 0) == 0                       # the suspended one is not "inactive"
    assert sum(by_status.values()) == svc.list_customers(org.id, include_inactive=True)["total"]
