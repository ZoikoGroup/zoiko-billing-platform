"""Notifications page feed: category tabs, per-category unread badges,
retention cleanup and the scheduled job that runs it."""

from datetime import datetime, timedelta, timezone

from app.modules.notifications import in_app
from app.modules.notifications.models import InAppNotification
from tests.conftest import make_org_admin, make_organization


def _org(db):
    org = make_organization(db, code="FEED1")
    return org, make_org_admin(db, org.id)


def test_category_filter_and_unread_badges(db_session):
    org, admin = _org(db_session)
    for kind in ("invoice_issued", "invoice_paid", "payment_received", "subscription_renewed",
                 "quote_accepted", "email_failed"):
        in_app.notify_and_commit(db_session, org.id, kind, kind)

    first = in_app.list_for_user(db_session, admin)
    assert first["unread_by_category"] == {"invoices": 2, "payments": 1, "subscriptions": 1, "other": 2}
    assert first["unread_count"] == 6

    titles = lambda cat: {i["title"] for i in in_app.list_for_user(db_session, admin, category=cat)["items"]}
    assert titles("invoices") == {"invoice_issued", "invoice_paid"}
    assert titles("payments") == {"payment_received"}
    assert titles("other") == {"quote_accepted", "email_failed"}   # uncategorised kinds stay visible

    # Later pages skip the badge query.
    page2 = in_app.list_for_user(db_session, admin, limit=2, before_id=first["items"][1]["id"])
    assert page2["unread_by_category"] is None and page2["unread_count"] == 6


def test_category_and_unread_combine(db_session):
    org, admin = _org(db_session)
    in_app.notify_and_commit(db_session, org.id, "invoice_issued", "read one")
    in_app.mark_read(db_session, admin)
    in_app.notify_and_commit(db_session, org.id, "invoice_issued", "unread one")
    res = in_app.list_for_user(db_session, admin, category="invoices", unread_only=True)
    assert [i["title"] for i in res["items"]] == ["unread one"]


def test_retention_keeps_recent_and_unread_rows(db_session):
    org, admin = _org(db_session)
    now = datetime.now(timezone.utc)

    def row(title, age_days, read):
        n = InAppNotification(organization_id=org.id, user_id=admin.id, kind="invoice_issued", title=title,
                              created_at=now - timedelta(days=age_days),
                              read_at=(now - timedelta(days=age_days)) if read else None)
        db_session.add(n)

    row("old read", 120, True)          # read and past 90 days -> deleted
    row("old unread", 120, False)       # unread is kept up to a year
    row("ancient unread", 400, False)   # past a year -> deleted
    row("recent read", 10, True)
    db_session.commit()

    assert in_app.purge_expired(db_session, now=now) == 2
    left = {n.title for n in db_session.query(InAppNotification).all()}
    assert left == {"old unread", "recent read"}


def test_attention_summary_counts_and_top_rows(db_session):
    from datetime import date

    from app.modules.billing.models import InvoiceStatus
    from app.modules.notifications.attention import TOP_N, attention_summary
    from tests.conftest import make_customer, make_invoice

    org, _ = _org(db_session)
    cust = make_customer(db_session, org.id, code="ATT1")
    for i in range(TOP_N + 2):
        inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.OVERDUE,
                           total_amount="100.00", invoice_number=f"INV-ATT-{i}")
        inv.balance_due = 100
        inv.due_date = date(2026, 1, 1 + i)
    make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="5", invoice_number="INV-NOT")
    db_session.commit()

    res = attention_summary(db_session, org.id)
    assert res["overdue"]["count"] == TOP_N + 2
    assert len(res["overdue"]["items"]) == TOP_N
    assert res["overdue"]["items"][0]["invoice_number"] == "INV-ATT-0"   # oldest due first
    assert res["overdue"]["items"][0]["days_overdue"] > 0
    assert sum(t["amount"] for t in res["overdue"]["totals"]) == 100.0 * (TOP_N + 2)
    assert res["expiring_contracts"]["count"] == 0


def test_retention_job_is_scheduled_daily():
    from app.core.scheduler import get_job_definitions

    jobs = {d[2]: d for d in get_job_definitions()}
    func_ref, minutes, _, _ = jobs["notification_retention_job"]
    assert minutes == 24 * 60
    module, attr = func_ref.split(":")
    import importlib
    assert callable(getattr(importlib.import_module(module), attr))
