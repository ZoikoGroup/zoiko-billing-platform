"""Contract dashboard charts come from /contracts/summary over every contract
(they were drawn from the latest 100): status counts, value by status,
billing periods, renewals and new contracts per start month."""

from datetime import date
from decimal import Decimal

from app.modules.billing.models import Contract, ContractStatus
from app.modules.billing.services.contract_service import ContractService
from tests.conftest import make_customer, make_organization

TODAY = date.today()


def test_summary_breakdowns_cover_every_contract(db_session):
    org = make_organization(db_session, code="CTRSUM")
    cust = make_customer(db_session, org.id)
    rows = [
        ("C1", ContractStatus.ACTIVE, "1200", "annual", True),
        ("C2", ContractStatus.ACTIVE, "300", "monthly", False),
        ("C3", ContractStatus.EXPIRED, "500", "monthly", False),
        ("C4", ContractStatus.DRAFT, "50", None, False),
    ]
    for number, status, value, period, renew in rows:
        db_session.add(Contract(organization_id=org.id, customer_id=cust.id, contract_number=number,
                                contract_name=number, status=status, value=Decimal(value), currency="USD",
                                billing_period=period, auto_renew=renew, start_date=TODAY))
    db_session.commit()

    s = ContractService(db_session).get_contract_summary(org.id, date_to=TODAY.isoformat())
    assert s["total"] == 4  # date_to includes contracts created today
    assert s["status_counts"] == {"active": 2, "expired": 1, "draft": 1}
    assert s["value_by_status"] == {"active": 1500.0, "expired": 500.0, "draft": 50.0}
    assert s["billing_period_counts"] == {"annual": 1, "monthly": 3}  # the column defaults to monthly
    assert s["renewals"] == 1
    assert len(s["monthly_trend"]) == 12
    assert s["monthly_trend"][-1]["count"] == 4 and s["monthly_trend"][-1]["value"] == 2050.0
