"""P0-6/P0-7/P0-8: durable webhook inbox, event key, livemode, new handlers."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import BadRequestException
from app.database import Base
from app.modules.billing.models import (
    BillingCustomer, IntegrationConnectionStatus, IntegrationEnvironment, Invoice, InvoiceStatus,
    Payment, PaymentGatewayType, PaymentStatus, PaymentType, Refund, RefundMethod, RefundSource,
    RefundStatus, RefundType, StripeConnectedAccount, StripeEvent,
)
from app.modules.billing.services.stripe_connect_service import resolve_connected_account
from app.modules.billing.services.stripe_service import StripeService

MODULE = "app.modules.billing.services.stripe_service"


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _org(db, org_id=1, name="Tenant A"):
    from app.modules.organizations.models import Organization
    db.add(Organization(id=org_id, organization_name=name, organization_code=name.lower().replace(" ", "-")[:20]))
    db.commit()


def _connect(db, org_id, acct, status=IntegrationConnectionStatus.ACTIVE):
    row = StripeConnectedAccount(
        organization_id=org_id, environment=IntegrationEnvironment.TEST, connected_account_id=acct,
        status=status, charges_enabled=status == IntegrationConnectionStatus.ACTIVE,
        payouts_enabled=True, details_submitted=True,
    )
    db.add(row)
    db.commit()
    return row


def _payment(db, org_id, intent, status=PaymentStatus.PENDING, pid=None):
    db.add(BillingCustomer(id=org_id, organization_id=org_id, customer_code=f"C{org_id}",
                           company_name="Co", display_name="Co", currency="USD"))
    p = Payment(
        id=pid, organization_id=org_id, customer_id=org_id, payment_number=f"P-{intent}",
        amount=Decimal("50"), currency="USD", status=status,
        payment_type=PaymentType.INVOICE_PAYMENT, gateway=PaymentGatewayType.CREDIT_CARD,
        stripe_payment_intent_id=intent, payment_date=date.today(),
    )
    db.add(p)
    db.commit()
    return p


def _receive(svc, event, secret_ok=True):
    with patch(f"{MODULE}.settings") as s:
        s.STRIPE_WEBHOOK_SECRET = "whsec_test"
        s.STRIPE_SECRET_KEY = "sk_test_x"
        ms = MagicMock()
        me = MagicMock()
        me.to_dict.return_value = event
        ms.Webhook.construct_event.return_value = me
        with patch(f"{MODULE}._stripe_module", return_value=ms):
            return svc.receive_webhook(b"{}", "t=1,v1=sig")


def evt(eid, etype="payment_intent.canceled", account=None, livemode=False, obj=None):
    e = {"id": eid, "type": etype, "livemode": livemode, "data": {"object": obj or {}}}
    if account:
        e["account"] = account
    return e


# ── P0-6: inbox ────────────────────────────────────────────────────────────

def test_receive_stores_before_processing_and_runs_no_handler(db):
    svc = StripeService(db)
    with patch.object(StripeService, "_handlers", side_effect=AssertionError("handler ran")):
        out = _receive(svc, evt("evt_1"))
    assert out["status"] == "received" and out["duplicate"] is False
    row = db.query(StripeEvent).one()
    assert row.status == "received" and row.payload["id"] == "evt_1"
    assert row.environment == IntegrationEnvironment.TEST and row.livemode is False


def test_worker_processes_received_rows(db):
    svc = StripeService(db)
    _receive(svc, evt("evt_1"))
    counts = svc.run_inbox_worker()
    assert counts["processed"] == 1
    assert db.query(StripeEvent).one().status == "processed"
    assert svc.run_inbox_worker()["claimed"] == 0  # nothing left


def test_handler_crash_retries_with_backoff_then_dead_letters(db):
    svc = StripeService(db)
    _receive(svc, evt("evt_boom", "payment_intent.canceled"))

    def boom(*a, **k):
        raise RuntimeError("handler exploded")

    with patch.object(StripeService, "_handlers", return_value={"payment_intent.canceled": boom}):
        assert svc.run_inbox_worker()["failed"] == 1
        row = db.query(StripeEvent).one()
        assert row.status == "failed" and row.next_attempt_at is not None
        assert svc.run_inbox_worker()["claimed"] == 0  # backoff not elapsed
        for _ in range(StripeService.INBOX_MAX_ATTEMPTS):
            row = db.query(StripeEvent).one()
            if row.status == "dead_letter":
                break
            row.next_attempt_at = datetime.utcnow() - timedelta(seconds=1)
            db.commit()
            svc.run_inbox_worker()
    row = db.query(StripeEvent).one()
    assert row.status == "dead_letter" and row.dead_lettered_at is not None
    assert row.processing_attempts == StripeService.INBOX_MAX_ATTEMPTS
    assert svc.run_inbox_worker()["claimed"] == 0  # a dead letter is not retried


def test_expired_processing_lease_is_picked_up_again(db):
    svc = StripeService(db)
    _receive(svc, evt("evt_crash"))
    row = db.query(StripeEvent).one()
    row.status = "processing"  # worker died mid-run
    row.next_attempt_at = datetime.utcnow() - timedelta(seconds=1)
    db.commit()
    assert svc.run_inbox_worker()["processed"] == 1


def test_duplicate_delivery_is_idempotent(db):
    svc = StripeService(db)
    _receive(svc, evt("evt_dup"))
    again = _receive(svc, evt("evt_dup"))
    assert again["duplicate"] is True
    assert db.query(StripeEvent).count() == 1


def test_replay_resets_dead_letter_and_audits(db):
    from app.modules.super_admin.models import PlatformAuditLog
    svc = StripeService(db)
    _receive(svc, evt("evt_r"))
    row = db.query(StripeEvent).one()
    row.status, row.processing_attempts, row.error = "dead_letter", 5, "x"
    db.commit()
    out = svc.replay_inbox_event(row.id, actor_id=77)
    assert out["status"] == "processed"
    row = db.query(StripeEvent).one()
    assert row.replayed_by == 77 and row.replayed_at is not None
    log = db.query(PlatformAuditLog).one()
    assert log.actor_id == 77 and log.entity_id == row.id


def test_replay_refuses_processed_event(db):
    svc = StripeService(db)
    _receive(svc, evt("evt_p"))
    svc.run_inbox_worker()
    with pytest.raises(BadRequestException):
        svc.replay_inbox_event(db.query(StripeEvent).one().id, 1)


def test_tenant_replay_cannot_touch_other_tenant_or_dead_letter(db):
    _org(db, 1); _org(db, 2, "B")
    db.add(StripeEvent(event_id="evt_t", event_type="x", organization_id=1, status="failed", payload={}))
    db.add(StripeEvent(event_id="evt_d", event_type="x", organization_id=1, status="dead_letter",
                       payload={"id": "evt_d"}, account_key="platform"))
    db.commit()
    svc = StripeService(db)
    with pytest.raises(BadRequestException, match="does not belong"):
        svc.replay_failed_event("evt_t", organization_id=2)
    with pytest.raises(BadRequestException, match="Only a 'failed'"):
        svc.replay_failed_event("evt_d", organization_id=1)


def test_out_of_order_processing_never_regresses_a_cleared_payment(db):
    _org(db, 1)
    _connect(db, 1, "acct_A")
    pay = _payment(db, 1, "pi_o", status=PaymentStatus.CLEARED)
    svc = StripeService(db)
    out = svc._handle_payment_intent_processing({"id": "pi_o"}, 1, "acct_A")
    assert out["action"] == "skipped"
    db.refresh(pay)
    assert pay.status == PaymentStatus.CLEARED


# ── P0-7: key and livemode ─────────────────────────────────────────────────

def test_same_event_id_on_different_accounts_are_distinct_rows(db):
    _org(db, 1); _org(db, 2, "B")
    _connect(db, 1, "acct_A"); _connect(db, 2, "acct_B")
    svc = StripeService(db)
    _receive(svc, evt("evt_same", account="acct_A"))
    _receive(svc, evt("evt_same", account="acct_B"))
    rows = db.query(StripeEvent).order_by(StripeEvent.id).all()
    assert [r.organization_id for r in rows] == [1, 2]


def test_database_key_is_provider_env_account_event(db):
    db.add(StripeEvent(event_id="e", event_type="t", status="received", account_key="platform",
                       environment=IntegrationEnvironment.TEST))
    db.commit()
    db.add(StripeEvent(event_id="e", event_type="t", status="received", account_key="platform",
                       environment=IntegrationEnvironment.TEST))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(StripeEvent(event_id="e", event_type="t", status="received", account_key="platform",
                       environment=IntegrationEnvironment.LIVE))
    db.commit()  # same id in another environment is a different event


def test_test_mode_event_in_live_environment_is_rejected_and_not_stored(db):
    svc = StripeService(db)
    with pytest.raises(BadRequestException, match="livemode"):
        _receive(svc, evt("evt_l", livemode=True))  # environment is TEST (sk_test_)
    assert db.query(StripeEvent).count() == 0


def test_live_key_rejects_test_mode_event(db):
    svc = StripeService(db)
    with patch(f"{MODULE}.settings") as s, patch(f"{MODULE}._resolve_environment",
                                                  return_value=IntegrationEnvironment.LIVE):
        s.STRIPE_WEBHOOK_SECRET = "whsec_test"
        ms = MagicMock()
        me = MagicMock()
        me.to_dict.return_value = evt("evt_x", livemode=False)
        ms.Webhook.construct_event.return_value = me
        with patch(f"{MODULE}._stripe_module", return_value=ms):
            with pytest.raises(BadRequestException, match="livemode"):
                svc.receive_webhook(b"{}", "sig")


# ── P0-8: handlers ─────────────────────────────────────────────────────────

def test_deauthorization_blocks_new_payment_sessions_at_once(db):
    _org(db, 1)
    _connect(db, 1, "acct_A")
    assert resolve_connected_account(db, 1).connected_account_id == "acct_A"
    svc = StripeService(db)
    _receive(svc, evt("evt_da", "account.application.deauthorized", account="acct_A",
                      obj={"id": "ca_platform"}))
    svc.run_inbox_worker()
    row = db.query(StripeConnectedAccount).one()
    assert row.status == IntegrationConnectionStatus.DISCONNECTED and row.charges_enabled is False
    with pytest.raises(BadRequestException):
        resolve_connected_account(db, 1)


def test_stale_account_updated_cannot_reactivate_a_deauthorized_connection(db):
    _org(db, 1)
    _connect(db, 1, "acct_A")
    svc = StripeService(db)
    _receive(svc, evt("evt_da", "account.application.deauthorized", account="acct_A"))
    svc.run_inbox_worker()
    out = svc._handle_account_updated(
        {"id": "acct_A", "charges_enabled": True, "payouts_enabled": True, "details_submitted": True,
         "requirements": {}}, 1, "acct_A")
    assert out["action"] == "ignored"
    with pytest.raises(BadRequestException):
        resolve_connected_account(db, 1)


def test_deauthorization_only_affects_the_event_account(db):
    _org(db, 1); _org(db, 2, "B")
    _connect(db, 1, "acct_A"); _connect(db, 2, "acct_B")
    svc = StripeService(db)
    _receive(svc, evt("evt_da", "account.application.deauthorized", account="acct_A"))
    svc.run_inbox_worker()
    assert resolve_connected_account(db, 2).connected_account_id == "acct_B"


def test_payment_intent_processing_moves_pending_to_processing(db):
    _org(db, 1)
    _connect(db, 1, "acct_A")
    pay = _payment(db, 1, "pi_p")
    out = StripeService(db)._handle_payment_intent_processing({"id": "pi_p"}, 1, "acct_A")
    assert out["action"] == "payment_processing"
    db.refresh(pay)
    assert pay.status == PaymentStatus.PROCESSING


def test_async_payment_failed_marks_payment_failed_but_never_a_cleared_one(db):
    _org(db, 1)
    _connect(db, 1, "acct_A")
    pay = _payment(db, 1, "pi_f", status=PaymentStatus.PROCESSING)
    svc = StripeService(db)
    assert svc._handle_checkout_async_payment_failed({"payment_intent": "pi_f"}, 1)["action"] == "payment_failed"
    db.refresh(pay)
    assert pay.status == PaymentStatus.FAILED
    pay.status = PaymentStatus.CLEARED
    db.commit()
    assert svc._handle_checkout_async_payment_failed({"payment_intent": "pi_f"}, 1)["action"] == "skipped"


def test_async_payment_succeeded_is_routed_to_the_checkout_handler(db):
    handlers = StripeService(db)._handlers()
    assert handlers["checkout.session.async_payment_succeeded"] == handlers["checkout.session.completed"]
    for t in ("payment_intent.processing", "checkout.session.async_payment_failed", "refund.created",
              "refund.failed", "account.application.deauthorized"):
        assert t in handlers


def _refund(db, org_id, gateway_id, status):
    r = Refund(
        organization_id=org_id, customer_id=org_id, refund_number=f"RF-{gateway_id}",
        refund_type=RefundType.FULL, refund_source=RefundSource.PAYMENT, refund_method=RefundMethod.CARD_REFUND,
        status=status, amount=Decimal("10"), currency="USD", gateway=PaymentGatewayType.CREDIT_CARD,
        gateway_refund_id=gateway_id,
    )
    db.add(r)
    db.commit()
    return r


def test_refund_failed_marks_open_refund_failed_with_history(db):
    _org(db, 1)
    r = _refund(db, 1, "re_1", RefundStatus.PROCESSING)
    out = StripeService(db)._handle_refund_failed({"id": "re_1", "failure_reason": "lost_or_stolen_card"}, 1)
    assert out["action"] == "refund_failed"
    db.refresh(r)
    assert r.status == RefundStatus.FAILED
    assert StripeService(db)._handle_refund_failed({"id": "re_1"}, 1)["action"] == "already_recorded"


def test_refund_failed_after_completion_is_flagged_not_silently_reversed(db):
    _org(db, 1)
    r = _refund(db, 1, "re_2", RefundStatus.COMPLETED)
    out = StripeService(db)._handle_refund_failed({"id": "re_2"}, 1)
    assert out["action"] == "needs_review"
    db.refresh(r)
    assert r.status == RefundStatus.COMPLETED


def test_refund_failed_is_tenant_scoped(db):
    _org(db, 1); _org(db, 2, "B")
    r = _refund(db, 1, "re_3", RefundStatus.PROCESSING)
    out = StripeService(db)._handle_refund_failed({"id": "re_3"}, 2)
    assert out["action"] == "ignored"
    db.refresh(r)
    assert r.status == RefundStatus.PROCESSING


def test_refund_created_pending_is_only_acknowledged(db):
    out = StripeService(db)._handle_refund_created({"id": "re_9", "status": "pending"}, 1)
    assert out["action"] == "acknowledged"
