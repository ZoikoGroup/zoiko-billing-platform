"""Organization Admin dashboard insights: real period data, tenant isolation,
and a genuine activity feed."""

from datetime import date, datetime, timedelta

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import BillingAuditAction, BillingAuditLog, InvoiceStatus
from app.modules.organizations.dashboard_insights import build_insights, parse_range
from tests.conftest import make_customer, make_invoice, make_organization

TODAY = date.today()


def _invoice(db, org, cust, number, issued, total="100.00", status=InvoiceStatus.SENT):
    inv = make_invoice(db, org.id, cust.id, status=status, total_amount=total, invoice_number=number)
    inv.issue_date = issued
    return inv


def test_range_parsing_defaults_and_validation():
    start, end = parse_range(None, None)
    assert end == TODAY and (end - start).days == 29
    assert parse_range("2026-01-01", "2026-01-31") == (date(2026, 1, 1), date(2026, 1, 31))
    for bad in (("nope", None), ("2026-02-01", "2026-01-01"), ("2020-01-01", "2026-12-31")):
        with pytest.raises(BadRequestException):
            parse_range(*bad)


def test_series_and_kpis_cover_only_the_selected_range_and_only_this_org(db_session):
    mine = make_organization(db_session, code="DIA")
    theirs = make_organization(db_session, code="DIB")
    c1, c2 = make_customer(db_session, mine.id, code="C1"), make_customer(db_session, theirs.id, code="C2")
    _invoice(db_session, mine, c1, "IN-1", TODAY - timedelta(days=3), "100.00")
    _invoice(db_session, mine, c1, "IN-2", TODAY - timedelta(days=40), "900.00")        # outside a 30-day range
    _invoice(db_session, theirs, c2, "OUT-1", TODAY - timedelta(days=3), "5000.00")     # another tenant
    db_session.commit()

    out = build_insights(db_session, mine.id, (TODAY - timedelta(days=29)).isoformat(), TODAY.isoformat())
    assert out["range"]["granularity"] == "day" and len(out["revenue_series"]) == 30
    assert out["kpis"]["billed"] == 100.0 and out["kpis"]["invoices_issued"] == 1
    assert sum(p["revenue"] for p in out["revenue_series"]) == 100.0
    assert out["invoice_status"] == [{"status": "sent", "count": 1}]

    wide = build_insights(db_session, mine.id, (TODAY - timedelta(days=89)).isoformat(), TODAY.isoformat())
    assert wide["range"]["granularity"] == "month"
    assert wide["kpis"]["billed"] == 1000.0                                             # now both of mine, never theirs


def test_empty_range_is_empty_not_invented(db_session):
    org = make_organization(db_session, code="DIE")
    out = build_insights(db_session, org.id, None, None)
    assert out["kpis"]["billed"] == 0 and out["invoice_status"] == [] and out["activity"] == []
    assert all(p["revenue"] == 0 for p in out["revenue_series"])


def test_customer_growth_counts_new_customers_per_bucket(db_session):
    org = make_organization(db_session, code="DIG")
    old = make_customer(db_session, org.id, code="OLD", email="old@x.test")
    old.created_at = datetime.utcnow() - timedelta(days=100)
    new = make_customer(db_session, org.id, code="NEW", email="new@x.test")
    new.created_at = datetime.utcnow() - timedelta(days=2)
    db_session.commit()
    pts = build_insights(db_session, org.id, (TODAY - timedelta(days=29)).isoformat(), TODAY.isoformat())["customer_growth"]
    assert sum(p["new_customers"] for p in pts) == 1
    assert pts[0]["total_customers"] == 1 and pts[-1]["total_customers"] == 2        # the older customer is counted in the base


def test_activity_feed_is_the_orgs_real_audit_events_newest_first(db_session):
    mine = make_organization(db_session, code="DIF")
    theirs = make_organization(db_session, code="DIF2")
    cust = make_customer(db_session, mine.id, code="C1")
    inv = _invoice(db_session, mine, cust, "IN-77", TODAY)
    other_cust = make_customer(db_session, theirs.id, code="C9")
    other_inv = _invoice(db_session, theirs, other_cust, "OTHER-1", TODAY)
    base = datetime.utcnow()
    for org, entity, eid, action, minutes in (
        (mine, "BillingCustomer", cust.id, BillingAuditAction.CREATE, 1),
        (mine, "Invoice", inv.id, BillingAuditAction.CREATE, 2),
        (mine, "Invoice", inv.id, BillingAuditAction.SEND, 3),
        (mine, "Invoice", inv.id, BillingAuditAction.UPDATE, 4),               # noise: not a feed event
        (theirs, "Invoice", other_inv.id, BillingAuditAction.CREATE, 5),       # another tenant
    ):
        db_session.add(BillingAuditLog(organization_id=org.id, entity_type=entity, entity_id=eid, action=action,
                                       timestamp=base + timedelta(minutes=minutes)))
    db_session.commit()
    feed = build_insights(db_session, mine.id, None, None)["activity"]
    assert [e["title"] for e in feed] == ["Invoice IN-77 sent", "Invoice IN-77 created", f"Customer {cust.display_name} created"]
    assert feed[0]["href"] == f"/billing/invoices/{inv.id}"
    assert all("OTHER-1" not in e["title"] for e in feed)
