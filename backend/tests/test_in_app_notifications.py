"""Org admins get bell notifications for billing events.

Production bug: org "NA"'s admin received no in-app notifications. There
was no in-app notification store for org users at all -- the bell was a
plain link to a page rebuilt from overdue/aging queries -- so nothing an
invoice, payment or quote did could ever show up there.
"""

from datetime import date
from decimal import Decimal

from app.modules.billing.models import InvoiceItem, InvoiceStatus, Quotation, QuoteStatus
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.payment_service import PaymentService
from app.modules.billing.services.quote_service import QuoteService
from app.modules.notifications import in_app
from app.modules.notifications.models import InAppNotification
from tests.conftest import make_customer, make_invoice, make_org_admin, make_organization


def _setup(db):
    org = make_organization(db, code="BELL1")
    admin = make_org_admin(db, org.id)
    cust = make_customer(db, org.id, code="BELLC")
    return org, admin, cust


def test_issuing_an_invoice_notifies_the_org_admin(db_session):
    org, admin, cust = _setup(db_session)
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.DRAFT,
                       total_amount="2400.00", invoice_number="INV-BELL-1")
    db_session.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1,
                               description="Consulting", quantity="1", unit_price="2400.00", total="2400.00"))
    db_session.commit()

    InvoiceService(db_session).finalize_invoice(inv.id, org.id, admin.id)

    feed = in_app.list_for_user(db_session, admin)
    assert feed["unread_count"] == 1
    item = feed["items"][0]
    assert item["kind"] == "invoice_issued"
    assert "INV-BELL-1" in item["title"]
    assert item["link"] == f"/billing/invoices/{inv.id}"
    assert in_app.unread_count(db_session, admin) == 1


def test_payment_and_quote_acceptance_notify(db_session):
    org, admin, cust = _setup(db_session)
    PaymentService(db_session).record_payment(
        organization_id=org.id, customer_id=cust.id, payment_number="PAY-BELL-1",
        amount=Decimal("500.00"), payment_date=date.today(), created_by=admin.id,
    )
    quote = Quotation(organization_id=org.id, customer_id=cust.id, quote_number="QTE-BELL-1",
                      status=QuoteStatus.SENT, subtotal="100", total_amount="100", currency="USD",
                      valid_until=date.today())
    db_session.add(quote)
    db_session.commit()
    QuoteService(db_session).accept_quote(quote.id, org.id, admin.id)

    kinds = {i["kind"] for i in in_app.list_for_user(db_session, admin)["items"]}
    assert {"payment_received", "quote_accepted"} <= kinds


def test_mark_read_and_isolation(db_session):
    org, admin, _ = _setup(db_session)
    other_org = make_organization(db_session, code="BELL2")
    other_admin = make_org_admin(db_session, other_org.id)
    in_app.notify_and_commit(db_session, org.id, "invoice_issued", "Invoice X issued")

    assert in_app.unread_count(db_session, other_admin) == 0  # never another org's bell
    assert in_app.unread_count(db_session, admin) == 1
    in_app.mark_read(db_session, admin)
    assert in_app.unread_count(db_session, admin) == 0
    assert db_session.query(InAppNotification).filter_by(user_id=admin.id).one().read_at is not None


def test_email_delivery_status_reports_blank_smtp(db_session, monkeypatch):
    org, _, _ = _setup(db_session)
    import app.services.email_service as es
    monkeypatch.setattr(es, "_get_smtp_settings", lambda db=None: {"host": "", "from_email": ""})
    status = in_app.email_delivery_status(db_session, org.id)
    assert status["smtp_configured"] is False
    assert status["last_attempt"] is None


# ── Real-time delivery ─────────────────────────────────────────────────────

import asyncio

from app.modules.notifications import realtime
from app.modules.notifications import router as notif_router


def test_feed_pages_newest_first_with_a_stable_cursor(db_session):
    org, admin, _ = _setup(db_session)
    for i in range(5):
        in_app.notify_and_commit(db_session, org.id, "invoice_issued", f"Invoice {i} issued")
    first = in_app.list_for_user(db_session, admin, limit=2)
    assert [i["title"] for i in first["items"]] == ["Invoice 4 issued", "Invoice 3 issued"]
    assert first["has_more"] is True
    # A row arriving between pages must not shift the next page.
    in_app.notify_and_commit(db_session, org.id, "invoice_issued", "Invoice 5 issued")
    second = in_app.list_for_user(db_session, admin, limit=2, before_id=first["next_before_id"])
    assert [i["title"] for i in second["items"]] == ["Invoice 2 issued", "Invoice 1 issued"]
    last = in_app.list_for_user(db_session, admin, limit=2, before_id=second["next_before_id"])
    assert [i["title"] for i in last["items"]] == ["Invoice 0 issued"]
    assert last["has_more"] is False and last["next_before_id"] is None


def test_stream_state_reports_only_newer_rows(db_session):
    org, admin, _ = _setup(db_session)
    in_app.notify_and_commit(db_session, org.id, "invoice_issued", "A")
    snap = in_app.stream_state(db_session, admin.id, org.id)
    assert snap["unread_count"] == 1 and len(snap["items"]) == 1
    in_app.notify_and_commit(db_session, org.id, "invoice_paid", "B")
    upd = in_app.stream_state(db_session, admin.id, org.id, after_id=snap["latest_id"])
    assert [i["title"] for i in upd["items"]] == ["B"]
    assert upd["unread_count"] == 2 and upd["latest_id"] > snap["latest_id"]
    idle = in_app.stream_state(db_session, admin.id, org.id, after_id=upd["latest_id"])
    assert idle["items"] == [] and idle["latest_id"] == upd["latest_id"]


class _Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, org_id):
        self.calls.append(org_id)
        return 0


def test_streams_are_woken_on_commit_only(db_session, monkeypatch):
    org, admin, _ = _setup(db_session)
    rec = _Recorder()
    monkeypatch.setattr(realtime.broker, "publish", rec)

    in_app.notify_org(db_session, org.id, "invoice_issued", "Rolled back")
    assert rec.calls == []          # not before commit
    db_session.rollback()
    db_session.commit()
    assert rec.calls == []          # never for a rolled-back write

    in_app.notify_and_commit(db_session, org.id, "invoice_issued", "Kept")
    assert rec.calls == [org.id]

    in_app.mark_read(db_session, admin)  # other tabs/devices update their badge
    assert rec.calls == [org.id, org.id]
    in_app.mark_read(db_session, admin)  # nothing left unread: no wake-up
    assert rec.calls == [org.id, org.id]


def test_broker_wakes_subscribers_of_that_org_only():
    async def run():
        a = realtime.broker.subscribe(101)
        b = realtime.broker.subscribe(202)
        try:
            assert realtime.broker.publish(101) == 1
            assert await a.wait(0.5) is True
            assert await b.wait(0.05) is False
        finally:
            realtime.broker.unsubscribe(a)
            realtime.broker.unsubscribe(b)
        assert realtime.broker.subscriber_count(101) == 0

    asyncio.run(run())


def test_failed_email_raises_one_deduplicated_bell_notice(db_session):
    org, admin, _ = _setup(db_session)
    for _ in range(3):
        in_app.notify_email_failed(db_session, org.id, "invoice_sent", "invoice_sent", "a@b.test",
                                   "SMTP connection refused\nTraceback ...")
    items = in_app.list_for_user(db_session, admin)["items"]
    assert len(items) == 1
    assert items[0]["kind"] == "email_failed"
    assert "a@b.test" in items[0]["body"] and "SMTP connection refused" in items[0]["body"]
    assert "Traceback" not in items[0]["body"]
    # A different kind of email is its own notice.
    in_app.notify_email_failed(db_session, org.id, "payment_receipt", "payment_receipt", "a@b.test")
    assert in_app.unread_count(db_session, admin) == 2


def test_engine_failure_log_notifies_the_org(db_session):
    from app.services.email_foundation.engine import CommunicationAuditLogger
    from app.services.email_foundation.enums import SendStatus, TemplateTier

    org, admin, _ = _setup(db_session)
    tier = list(TemplateTier)[0]
    CommunicationAuditLogger.log_attempt(db_session, None, "c@d.test", org.id, "invoice_sent", "invoice_sent",
                                         tier, SendStatus.SENT)
    assert in_app.unread_count(db_session, admin) == 0
    CommunicationAuditLogger.log_attempt(db_session, None, "c@d.test", org.id, "invoice_sent", "invoice_sent",
                                         tier, SendStatus.FAILED, error_message="550 mailbox unavailable")
    assert in_app.list_for_user(db_session, admin)["items"][0]["kind"] == "email_failed"


class _FakeRequest:
    def __init__(self):
        self.gone = False

    async def is_disconnected(self):
        return self.gone


def test_stream_pushes_snapshot_then_updates(monkeypatch):
    states = iter([
        {"unread_count": 1, "latest_id": 5, "items": [{"id": 5}]},
        {"unread_count": 2, "latest_id": 6, "items": [{"id": 6}]},
        {"unread_count": 2, "latest_id": 6, "items": []},
    ])
    seen_after = []

    def fake_read(user_id, org_id, after_id):
        seen_after.append(after_id)
        return next(states)

    monkeypatch.setattr(notif_router, "_read_state", fake_read)
    monkeypatch.setattr(notif_router, "STREAM_CHECK_SECONDS", 0.05)
    monkeypatch.setattr(notif_router, "STREAM_MAX_SECONDS", 0.12)

    async def run():
        out = []
        gen = notif_router._events(_FakeRequest(), 1, 77, None)
        async for chunk in gen:
            out.append(chunk)
            if chunk.startswith("event: snapshot"):
                realtime.broker.publish(77)
        return out

    out = asyncio.run(run())
    assert out[0].startswith("retry:")
    assert out[1].startswith("event: snapshot") and '"latest_id":5' in out[1]
    assert any(c.startswith("event: update") and '"latest_id":6' in c for c in out)
    assert out[-1].startswith("event: reconnect") and '"after_id":6' in out[-1]
    assert seen_after[:2] == [None, 5]
    assert realtime.broker.subscriber_count(77) == 0


def test_stream_endpoint_over_http_delivers_a_committed_notification(db_session, monkeypatch):
    """End to end through FastAPI: snapshot, then a notification committed
    while the stream is open arrives as an update."""
    import threading

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from sqlalchemy import create_engine

    import app.database as app_db
    from app.database import Base, get_db

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    Factory = sessionmaker(bind=engine, autoflush=False)
    setup = Factory()
    org, admin, _ = _setup(setup)
    org_id, admin_id = org.id, admin.id
    in_app.notify_and_commit(setup, org_id, "invoice_issued", "Before connect")
    setup.close()

    monkeypatch.setattr(app_db, "SessionLocal", Factory)
    monkeypatch.setattr(notif_router, "STREAM_CHECK_SECONDS", 0.1)
    monkeypatch.setattr(notif_router, "STREAM_MAX_SECONDS", 1.5)

    class _U:
        id = admin_id
        organization_id = org_id

    api = FastAPI()
    api.include_router(notif_router.router, prefix="/api")
    api.dependency_overrides[get_db] = lambda: Factory()
    api.dependency_overrides[notif_router._org_user] = lambda: _U()

    def write_later():
        import time as _t
        _t.sleep(0.4)
        s = Factory()
        in_app.notify_and_commit(s, org_id, "payment_received", "While connected")
        s.close()

    threading.Thread(target=write_later, daemon=True).start()
    with TestClient(api) as client:
        with client.stream("GET", "/api/notifications/stream") as res:
            assert res.status_code == 200
            assert res.headers["content-type"].startswith("text/event-stream")
            body = "".join(res.iter_text())
    assert "event: snapshot" in body and "Before connect" in body
    assert "event: update" in body and "While connected" in body
    assert body.rstrip().splitlines()[-2].startswith("event: reconnect")
