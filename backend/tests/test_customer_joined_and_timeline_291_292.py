"""Item 291: customers who joined this calendar month, where the organization is. Item 292: status names people can read."""
from datetime import datetime, timezone

import pytest

from app.modules.billing.models import BillingCustomer, InvoiceStatus
from app.modules.billing.services import customer_service
from app.modules.billing.services.invoice_service import plain_status
from app.modules.billing.utils.org_time import get_zone
from tests.conftest import make_customer, make_organization


@pytest.mark.parametrize("zone,expected", [("Australia/Sydney", 2), ("UTC", 1), ("America/New_York", 1)])
def test_291_the_month_starts_at_the_organizations_midnight(db_session, monkeypatch, zone, expected):
    org, other = make_organization(db_session, code="J1"), make_organization(db_session, code="J2")
    org.timezone = zone
    # 1 December starts in Sydney at 13:00 UTC on 30 November, and in New York at 05:00 UTC on 1 December.
    joined = {"a": datetime(2026, 11, 30, 13, 30), "b": datetime(2026, 12, 15, 9, 0), "old": datetime(2026, 11, 30, 12, 30), "gone": datetime(2026, 12, 15, 9, 0)}
    for i, (name, at) in enumerate(joined.items()):
        c = make_customer(db_session, org.id, f"J{i}")
        c.created_at = at.replace(tzinfo=timezone.utc)
        c.deleted_at = datetime(2026, 12, 16) if name == "gone" else None
    make_customer(db_session, other.id, "JX").created_at = joined["b"].replace(tzinfo=timezone.utc)
    db_session.commit()
    monkeypatch.setattr(customer_service, "org_now", lambda db, oid: datetime(2026, 12, 20, 12, tzinfo=timezone.utc).astimezone(get_zone(zone)))
    assert customer_service.CustomerService(db_session).get_kpi_data(org.id)["new_this_month"] == expected
    assert db_session.query(BillingCustomer).count() == 5


def test_292_every_status_reads_as_plain_words():
    names = [plain_status(s) for s in InvoiceStatus]
    assert "Sent" in names and "Partially paid" in names and "Written off" in names
    assert not any("_" in n or "." in n or not n[0].isupper() for n in names), names
    assert plain_status("partially_paid") == "Partially paid" and plain_status(None) == ""
