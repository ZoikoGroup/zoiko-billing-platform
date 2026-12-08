"""Task 11 (8 Dec 2026): Stripe Connect webhook and payment-lifecycle controls, spec 05 "Stripe webhooks & payment
lifecycle" and tests P01-P14. Synthetic test-mode payloads only; no key, no call to Stripe.

New controls proven here:
  P06   real HMAC signature through the real stripe SDK; altered body, wrong secret and an old timestamp refused;
        the tolerance is a setting; separate platform and Connect destination secrets must agree with the event.
  P10   an unknown connected account is QUARANTINED (stored, no handler), metadata can never name the tenant for a
        Connect event, replay after the mapping is fixed runs the handler for the mapped tenant only.
  P05   a deauthorized account keeps its history, new charges stay blocked, a card refund is refused cleanly.
  P09   a completed Checkout session that is not paid never records a payment.
  P12   partial refunds and a dispute are booked as refunds / a dispute row, never as credit notes, and the local
        refund total equals what Stripe reports; a refund in another currency is not booked; a dispute of another
        tenant's charge is not attributed.
  Cross-tenant negatives for the Connect envelope.
"""
import hashlib
import hmac
import json
import time
from datetime import datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import (
    CreditNote,
    Dispute,
    IntegrationConnectionStatus,
    InvoiceStatus,
    Payment,
    PaymentAllocation,
    PaymentStatus,
    Refund,
    StripeConnectedAccount,
    StripeEvent,
)
from app.modules.billing.services import stripe_service as ss
from app.modules.billing.services.stripe_connect_service import resolve_connected_account
from app.modules.billing.services.stripe_service import StripeService
from tests.test_stripe_plane2_phase_gaps import (  # noqa: F401  (db is a fixture)
    _allocation,
    _connect,
    _customer,
    _invoice,
    _org,
    _payment,
    db,
)

PLATFORM, CONNECT = "whsec_platform_test_secret", "whsec_connect_test_secret"


# ── a configured world, independent of any .env ────────────────────────────────────────────────

@pytest.fixture()
def cfg(monkeypatch):
    values = {"STRIPE_WEBHOOK_SECRET": PLATFORM, "STRIPE_WEBHOOK_CONNECT_SECRET": CONNECT}
    monkeypatch.setattr(ss, "resolve_stripe_setting", lambda name, target=None: values.get(name, ""))
    monkeypatch.setattr(ss.settings, "STRIPE_SECRET_KEY", "sk_test_synthetic", raising=False)
    monkeypatch.setattr(ss.settings, "STRIPE_WEBHOOK_TOLERANCE_SECONDS", 300, raising=False)
    return values


def _event(eid="evt_1", etype="payment_intent.canceled", account=None, obj=None, livemode=False):
    e = {"id": eid, "object": "event", "type": etype, "livemode": livemode, "api_version": "2025-01-27.acacia",
         "created": int(time.time()), "data": {"object": obj or {"id": "pi_x"}}}
    if account:
        e["account"] = account
    return e


def _sign(body: bytes, secret: str, ts=None) -> str:
    ts = int(time.time()) if ts is None else ts
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def _body(event) -> bytes:
    return json.dumps(event).encode()


# ── P06: signature, tolerance, separate destinations ───────────────────────────────────────────

def test_p06_a_real_signature_is_accepted_and_the_event_is_stored_before_any_handler_runs(db, cfg):
    body = _body(_event("evt_sig_ok"))
    with patch.object(StripeService, "_handlers", side_effect=AssertionError("handler ran on receive")):
        out = StripeService(db).receive_webhook(body, _sign(body, PLATFORM))
    assert out["received"] is True and out["status"] == "received"
    assert db.query(StripeEvent).filter_by(event_id="evt_sig_ok").one().status == "received"


@pytest.mark.parametrize("how", ["altered_body", "wrong_secret", "garbage_header", "missing_v1"])
def test_p06_a_bad_signature_is_refused_and_nothing_is_stored(db, cfg, how):
    body = _body(_event("evt_sig_bad"))
    header = _sign(body, PLATFORM)
    if how == "altered_body":
        body = body.replace(b"pi_x", b"pi_y")
    elif how == "wrong_secret":
        header = _sign(body, "whsec_attacker")
    elif how == "garbage_header":
        header = "not-a-signature"
    elif how == "missing_v1":
        header = f"t={int(time.time())}"
    with pytest.raises(BadRequestException, match="Invalid Stripe webhook signature"):
        StripeService(db).receive_webhook(body, header)
    assert db.query(StripeEvent).count() == 0


def test_p06_an_old_timestamp_is_refused_even_with_a_valid_mac_and_the_tolerance_is_a_setting(db, cfg, monkeypatch):
    body = _body(_event("evt_old"))
    old = _sign(body, PLATFORM, ts=int(time.time()) - 3600)
    with pytest.raises(BadRequestException, match="Invalid Stripe webhook signature"):
        StripeService(db).receive_webhook(body, old)
    assert db.query(StripeEvent).count() == 0
    # a window wide enough for that timestamp accepts it: the setting is what bounds replays
    monkeypatch.setattr(ss.settings, "STRIPE_WEBHOOK_TOLERANCE_SECONDS", 7200, raising=False)
    assert StripeService(db).receive_webhook(body, old)["received"] is True
    # and a tighter one refuses a minute-old signature
    monkeypatch.setattr(ss.settings, "STRIPE_WEBHOOK_TOLERANCE_SECONDS", 10, raising=False)
    body2 = _body(_event("evt_old2"))
    with pytest.raises(BadRequestException):
        StripeService(db).receive_webhook(body2, _sign(body2, PLATFORM, ts=int(time.time()) - 60))


def test_p06_each_destination_secret_must_agree_with_the_event_it_signed(db, cfg):
    svc = StripeService(db)
    plat = _body(_event("evt_plat"))                                    # a platform-account event
    conn = _body(_event("evt_conn", account="acct_A"))                  # a connected-account event
    assert svc.receive_webhook(plat, _sign(plat, PLATFORM))["received"] is True
    assert svc.receive_webhook(conn, _sign(conn, CONNECT))["received"] is True
    # crossed: the platform destination secret signing a Connect event, and the reverse, are refused
    cross1 = _body(_event("evt_x1", account="acct_A"))
    with pytest.raises(BadRequestException, match="does not match the destination"):
        svc.receive_webhook(cross1, _sign(cross1, PLATFORM))
    cross2 = _body(_event("evt_x2"))
    with pytest.raises(BadRequestException, match="does not match the destination"):
        svc.receive_webhook(cross2, _sign(cross2, CONNECT))
    assert {r.event_id for r in db.query(StripeEvent)} == {"evt_plat", "evt_conn"}


def test_p06_without_a_connect_secret_the_legacy_single_secret_still_verifies_both_kinds(db, cfg):
    cfg["STRIPE_WEBHOOK_CONNECT_SECRET"] = ""
    svc = StripeService(db)
    a = _body(_event("evt_l1"))
    b = _body(_event("evt_l2", account="acct_A"))
    assert svc.receive_webhook(a, _sign(a, PLATFORM))["received"] is True
    assert svc.receive_webhook(b, _sign(b, PLATFORM))["received"] is True


def test_p06_nothing_configured_refuses_every_delivery(db, cfg):
    cfg["STRIPE_WEBHOOK_SECRET"] = ""
    cfg["STRIPE_WEBHOOK_CONNECT_SECRET"] = ""
    body = _body(_event())
    with pytest.raises(BadRequestException, match="not configured"):
        StripeService(db).receive_webhook(body, _sign(body, PLATFORM))


def test_p04_a_test_mode_event_is_refused_in_a_live_environment(db, cfg, monkeypatch):
    monkeypatch.setattr(ss.settings, "STRIPE_SECRET_KEY", "sk_live_synthetic", raising=False)
    body = _body(_event("evt_lm", livemode=False))
    with pytest.raises(BadRequestException, match="livemode"):
        StripeService(db).receive_webhook(body, _sign(body, PLATFORM))
    assert db.query(StripeEvent).count() == 0


# ── P10: unknown account is quarantined, metadata never names the tenant ──────────────────────────

def _checkout_paid(session_id, invoice_id, org_in_metadata):
    return {"id": session_id, "payment_status": "paid", "payment_intent": "pi_q1", "amount_total": 10000,
            "currency": "usd", "metadata": {"invoice_id": str(invoice_id), "organization_id": str(org_in_metadata)}}


def test_p10_an_unknown_connected_account_is_quarantined_and_metadata_cannot_name_the_tenant(db, cfg):
    _org(db, 1); _customer(db, 1, 1); inv = _invoice(db, 1, 1, 1, total=100.0)
    _connect(db, 1, "acct_A")
    body = _body(_event("evt_q1", "checkout.session.completed", account="acct_ghost",
                        obj=_checkout_paid("cs_q1", 1, org_in_metadata=1)))   # metadata tries to claim tenant 1
    out = StripeService(db).receive_webhook(body, _sign(body, CONNECT))
    assert out["status"] == "quarantined"
    row = db.query(StripeEvent).filter_by(event_id="evt_q1").one()
    assert row.organization_id is None and row.status == "quarantined" and "not mapped" in row.error
    assert StripeService(db).run_inbox_worker()["claimed"] == 0          # the worker never takes a quarantined row
    db.refresh(inv)
    assert inv.status == InvoiceStatus.SENT and inv.paid_amount == Decimal("0")
    assert db.query(Payment).count() == 0, "no handler ran: no payment recorded for tenant 1"


def test_p10_the_account_map_not_the_metadata_decides_the_tenant(db, cfg):
    _org(db, 1); _org(db, 2, "Tenant B")
    _customer(db, 1, 1); _customer(db, 2, 2)
    _invoice(db, 1, 1, 7, total=100.0)
    inv_b = _invoice(db, 2, 2, 8, total=100.0)
    _connect(db, 1, "acct_A"); _connect(db, 2, "acct_B")
    # acct_A's event names tenant 2 and tenant 2's invoice 8 in metadata: it runs for tenant 1 (the map) or not at all
    body = _body(_event("evt_m1", "checkout.session.completed", account="acct_A",
                        obj=_checkout_paid("cs_m1", 8, org_in_metadata=2)))
    StripeService(db).receive_webhook(body, _sign(body, CONNECT))
    StripeService(db).run_inbox_worker()
    row = db.query(StripeEvent).filter_by(event_id="evt_m1").one()
    assert row.organization_id == 1
    db.refresh(inv_b)
    assert db.query(Payment).filter(Payment.organization_id == 2).count() == 0
    assert inv_b.status == InvoiceStatus.SENT and inv_b.paid_amount == Decimal("0"),         "tenant 2's invoice must never be paid because another account's event named it in metadata"


def test_p10_replay_after_the_mapping_is_fixed_runs_the_handler_for_the_mapped_tenant_only(db, cfg):
    _org(db, 1); _customer(db, 1, 1); _invoice(db, 1, 1, 1, total=100.0)
    body = _body(_event("evt_q2", "payment_intent.canceled", account="acct_late", obj={"id": "pi_late"}))
    StripeService(db).receive_webhook(body, _sign(body, CONNECT))
    row = db.query(StripeEvent).filter_by(event_id="evt_q2").one()
    svc = StripeService(db)
    # still unmapped: replay leaves it quarantined and writes an audit entry saying so
    assert svc.replay_inbox_event(row.id, actor_id=9)["status"] == "quarantined"
    db.refresh(row)
    assert row.status == "quarantined" and row.replayed_by == 9
    from app.modules.super_admin.models import PlatformAuditLog
    audit = db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "stripe_event").all()
    assert audit and audit[-1].metadata_.get("outcome") == "still_quarantined"
    # the account is now linked to tenant 1 (an authorized, audited operation elsewhere): replay runs it
    _connect(db, 1, "acct_late")
    out = svc.replay_inbox_event(row.id, actor_id=9)
    db.refresh(row)
    assert out["status"] == "processed" and row.status == "processed" and row.organization_id == 1


def test_p10_a_handled_connect_event_carries_the_envelope_account_and_tenant(db, cfg):
    _org(db, 2, "Tenant B"); _connect(db, 2, "acct_B")
    body = _body(_event("evt_ok", "payment_intent.canceled", account="acct_B"))
    StripeService(db).receive_webhook(body, _sign(body, CONNECT))
    StripeService(db).run_inbox_worker()
    row = db.query(StripeEvent).filter_by(event_id="evt_ok").one()
    assert (row.status, row.organization_id, row.connected_account_id) == ("processed", 2, "acct_B")


# ── P05: deauthorization keeps history ───────────────────────────────────────────────────────────

def test_p05_a_deauthorized_account_keeps_its_history_blocks_new_charges_and_refuses_a_card_refund_cleanly(db, cfg):
    _org(db, 1); _customer(db, 1, 1); inv = _invoice(db, 1, 1, 1, total=50.0)
    pay = _payment(db, 1, 1, 1, amount=50.0, intent_id="pi_hist", charge_id="ch_hist")
    _allocation(db, pay, inv)
    _connect(db, 1, "acct_A")
    body = _body(_event("evt_da", "account.application.deauthorized", account="acct_A", obj={"id": "ca_platform"}))
    StripeService(db).receive_webhook(body, _sign(body, CONNECT))
    StripeService(db).run_inbox_worker()
    conn = db.query(StripeConnectedAccount).one()
    # the connection row and its identifiers are kept (history, reconnect path); only the ability to charge goes
    assert conn.status == IntegrationConnectionStatus.DISCONNECTED and conn.connected_account_id == "acct_A"
    assert conn.charges_enabled is False and conn.disconnected_at is not None
    with pytest.raises(BadRequestException):
        resolve_connected_account(db, 1)
    # history untouched
    db.refresh(pay); db.refresh(inv)
    assert pay.status == PaymentStatus.CLEARED and pay.amount == Decimal("50.00")
    assert inv.status == InvoiceStatus.PAID
    assert db.query(PaymentAllocation).filter_by(payment_id=pay.id).count() == 1
    # a card refund needs the disconnected account: refused with a clear error, nothing created at Stripe
    from app.modules.billing.models import RefundMethod, RefundSource, RefundStatus, RefundType
    refund = Refund(organization_id=1, customer_id=1, payment_id=pay.id, refund_number="RF-1", refund_type=RefundType.PARTIAL,
                    refund_source=RefundSource.PAYMENT, refund_method=RefundMethod.CARD_REFUND,
                    status=RefundStatus.APPROVED, amount=Decimal("10.00"), currency="USD")
    db.add(refund); db.commit()
    with pytest.raises(BadRequestException):
        StripeService(db).create_stripe_refund(1, refund.id, 1)
    db.refresh(refund)
    assert refund.gateway_refund_id is None


# ── P09: an unpaid completed session is never a payment ──────────────────────────────────────────

@pytest.mark.parametrize("status", ["unpaid", "open", None])
def test_p09_a_completed_session_that_is_not_paid_records_nothing(db, cfg, status):
    _org(db, 1); _customer(db, 1, 1); inv = _invoice(db, 1, 1, 1, total=100.0)
    _connect(db, 1, "acct_A")
    obj = _checkout_paid("cs_unpaid", 1, 1)
    obj["payment_status"] = status
    out = StripeService(db)._handle_checkout_session_completed(obj, 1, "acct_A")
    assert out["action"] == "ignored" and "payment_status" in out["reason"]
    db.refresh(inv)
    assert db.query(Payment).count() == 0 and inv.status == InvoiceStatus.SENT and inv.balance_due == Decimal("100.00")


# ── P12: partial refunds and a dispute; separate from credit notes ───────────────────────────────

def _refund_obj(rid, cents, pi="pi_p12", currency="usd"):
    return {"id": rid, "object": "refund", "status": "succeeded", "amount": cents, "currency": currency,
            "payment_intent": pi, "charge": "ch_p12"}


def test_p12_partial_refunds_and_a_dispute_are_booked_separately_and_match_what_stripe_reports(db, cfg):
    _org(db, 1); _customer(db, 1, 1); inv = _invoice(db, 1, 1, 1, total=50.0)
    pay = _payment(db, 1, 1, 1, amount=50.0, intent_id="pi_p12", charge_id="ch_p12")
    _allocation(db, pay, inv)
    _connect(db, 1, "acct_A")
    svc = StripeService(db)
    charge = {"id": "ch_p12", "payment_intent": "pi_p12", "amount": 5000, "currency": "usd", "amount_refunded": 3000,
              "refunds": {"data": [_refund_obj("re_1", 2000), _refund_obj("re_2", 1000)]}}
    first = svc._handle_charge_refunded(charge, 1, "acct_A")
    assert [r["action"] for r in first["results"]] == ["recorded", "recorded"]
    again = svc._handle_charge_refunded(charge, 1, "acct_A")                         # redelivery: no second booking
    assert [r["action"] for r in again["results"]] == ["already_recorded", "already_recorded"]
    refunds = db.query(Refund).filter_by(payment_id=pay.id).all()
    local_total = sum((r.amount for r in refunds), Decimal("0"))
    assert local_total * 100 == charge["amount_refunded"], "journal matches the processor: 20.00 + 10.00 = 3000 cents"
    assert {r.gateway_refund_id for r in refunds} == {"re_1", "re_2"}
    # then a dispute on the same charge: its own row; the payment, the refunds and the credit notes are not rewritten
    dispute = {"id": "dp_p12", "charge": "ch_p12", "amount": 5000, "currency": "usd", "status": "needs_response",
               "reason": "fraudulent", "evidence_details": {}}
    assert svc._handle_dispute_event(dispute, 1, "acct_A")["action"] in ("dispute_recorded", "dispute_created", "recorded")
    d = db.query(Dispute).one()
    assert d.payment_id == pay.id and d.amount == Decimal("50.00") and d.organization_id == 1
    assert db.query(CreditNote).count() == 0, "a refund and a dispute are never credit notes (a statutory document)"
    db.refresh(pay)
    assert pay.amount == Decimal("50.00")
    assert db.query(Refund).filter_by(payment_id=pay.id).count() == 2          # the dispute added no refund while open


def test_p12_a_refund_in_another_currency_is_not_booked(db, cfg):
    _org(db, 1); _customer(db, 1, 1); inv = _invoice(db, 1, 1, 1, total=50.0)
    pay = _payment(db, 1, 1, 1, amount=50.0, intent_id="pi_p12", charge_id="ch_p12")
    _allocation(db, pay, inv)
    out = StripeService(db)._process_succeeded_refund(1, {"payment_intent": "pi_p12"}, _refund_obj("re_eur", 1000, currency="eur"))
    assert out["action"] == "ignored" and "currency" in out["reason"]
    assert db.query(Refund).count() == 0 and db.query(PaymentAllocation).filter_by(payment_id=pay.id).count() == 1


# ── cross-tenant negatives on the Connect envelope ────────────────────────────────────────────────

def test_cross_tenant_a_dispute_of_another_tenants_charge_is_not_attributed(db, cfg):
    _org(db, 1); _org(db, 2, "Tenant B")
    _customer(db, 1, 1); _customer(db, 2, 2)
    pay_b = _payment(db, 2, 2, 5, amount=80.0, intent_id="pi_b", charge_id="ch_b")
    _connect(db, 1, "acct_A"); _connect(db, 2, "acct_B")
    dispute = {"id": "dp_x", "charge": "ch_b", "amount": 8000, "currency": "usd", "status": "lost", "evidence_details": {}}
    out = StripeService(db)._handle_dispute_event(dispute, 1, "acct_A")        # acct_A claims tenant B's charge
    assert out["action"] == "ignored" and "different tenant" in out["reason"]
    assert db.query(Dispute).count() == 0
    db.refresh(pay_b)
    assert pay_b.status == PaymentStatus.CLEARED and db.query(Refund).count() == 0


def test_cross_tenant_an_event_of_one_account_cannot_move_another_tenants_payment(db, cfg):
    _org(db, 1); _org(db, 2, "Tenant B")
    _customer(db, 1, 1); _customer(db, 2, 2)
    pay_b = _payment(db, 2, 2, 5, amount=80.0, status=PaymentStatus.PENDING, intent_id="pi_b")
    _connect(db, 1, "acct_A"); _connect(db, 2, "acct_B")
    svc = StripeService(db)
    out = svc._handle_payment_intent_processing({"id": "pi_b"}, 1, "acct_A")           # tenant A's envelope, B's intent
    assert out["action"] == "ignored"
    db.refresh(pay_b)
    assert pay_b.status == PaymentStatus.PENDING


def test_cross_tenant_the_same_event_id_on_two_accounts_is_two_distinct_inbox_rows(db, cfg):
    _org(db, 1); _org(db, 2, "Tenant B")
    _connect(db, 1, "acct_A"); _connect(db, 2, "acct_B")
    svc = StripeService(db)
    for acct in ("acct_A", "acct_B"):
        body = _body(_event("evt_same", "payment_intent.canceled", account=acct))
        svc.receive_webhook(body, _sign(body, CONNECT))
    assert {(r.account_key, r.organization_id) for r in db.query(StripeEvent)} == {("acct_A", 1), ("acct_B", 2)}
