"""modules/commercial/platform_stripe_service.py
--------------------------------------------------
Plane 1 — Stripe Checkout / webhook integration for Zoiko-billing-the-org.

Uses Zoiko's OWN Stripe account (PLATFORM_STRIPE_SECRET_KEY) — never a
tenant's StripeConnectedAccount, never Plane 2's STRIPE_* settings. Every
public method raises BadRequestException with a clear message when Platform
Stripe is not configured, matching billing/services/stripe_service.py's
degrade pattern — but this module imports NOTHING from billing/.

Webhook idempotency uses PlatformStripeEvent (separate table/endpoint/secret
from Plane 2's stripe_events/STRIPE_WEBHOOK_SECRET/webhooks/stripe route).

The stripe package is imported lazily so the rest of the app (and the test
suite) never fails to import this module when the package is missing.
"""

from app.core.time_utils import utc_now_naive
import logging
import uuid
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import Settings, settings
from app.core.cors import checkout_return_base
from app.core.exceptions import BadRequestException
from app.modules.commercial.enums import (
    CommercialSubscriptionStatus,
    PlatformInvoiceStatus,
    PlatformPaymentStatus,
)
from app.modules.commercial.models import (
    CommercialAccount,
    CommercialSubscription,
    PlatformInvoice,
    PlatformPayment,
    PlatformStripeEvent,
)
from app.modules.commercial.platform_invoice_service import PlatformInvoiceService
from app.modules.commercial.platform_payment_service import PlatformPaymentService
from app.modules.commercial.service import CommercialSubscriptionService

logger = logging.getLogger("zoiko_billing.commercial.stripe")

# Events whose Checkout Session carries a settled payment.
_CHECKOUT_PAID_EVENTS = ("checkout.session.completed", "checkout.session.async_payment_succeeded")

_NON_PAYABLE_INVOICE_STATUSES = {
    PlatformInvoiceStatus.DRAFT,
    PlatformInvoiceStatus.PAID,
    PlatformInvoiceStatus.VOIDED,
    PlatformInvoiceStatus.CREDITED,
}


def _to_cents(amount) -> int:
    value = Decimal(str(amount))
    if value < 0:
        raise BadRequestException("Amount cannot be negative")
    return int((value * Decimal("100")).to_integral_value(rounding=ROUND_HALF_UP))


# Stripe expects these currencies in whole units, not hundredths
# (https://docs.stripe.com/currencies#zero-decimal).
ZERO_DECIMAL_CURRENCIES = frozenset({
    "bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga",
    "pyg", "rwf", "ugx", "vnd", "vuv", "xaf", "xof", "xpf",
})


def to_minor_units(amount, currency) -> int:
    """Amount in the smallest unit Stripe expects for `currency`."""
    if (currency or "usd").lower() in ZERO_DECIMAL_CURRENCIES:
        value = Decimal(str(amount))
        if value < 0:
            raise BadRequestException("Amount cannot be negative")
        return int(value.to_integral_value(rounding=ROUND_HALF_UP))
    return _to_cents(amount)


def _as_dict(obj) -> Dict[str, Any]:
    """A plain dict from a Stripe response. stripe-python 15+ objects are not
    dicts and have no .get(); test doubles may already be dicts."""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "to_dict"):
        out = obj.to_dict()
        return out if isinstance(out, dict) else {}
    return {}


# A Checkout Session stays open for 24 hours. Only sessions younger than this
# are worth looking up again for reuse.
_REUSABLE_SESSION_MAX_AGE = timedelta(hours=23)


def _expected_livemode() -> bool:
    """Whether this deployment is configured for Stripe *live* mode, inferred
    from the configured secret key's prefix (Stripe's own convention:
    sk_live_... vs sk_test_...). There's no separate "environment" setting to
    check against — the key IS the environment here."""
    return settings.PLATFORM_STRIPE_SECRET_KEY.startswith("sk_live_")


def _platform_secret_key() -> str:
    """The platform Stripe secret key. Settings are cached at process start, so
    a key added to .env after the server booted (or a server launched with a
    stale environment) used to read as "not configured" until a manual
    restart. If the cached value is empty, re-read .env once before giving up,
    and adopt the key if found."""
    if settings.PLATFORM_STRIPE_SECRET_KEY:
        return settings.PLATFORM_STRIPE_SECRET_KEY
    try:
        fresh = Settings()
    except Exception:  # noqa: BLE001 - never let a config re-read break checkout
        return ""
    if fresh.PLATFORM_STRIPE_SECRET_KEY:
        settings.PLATFORM_STRIPE_SECRET_KEY = fresh.PLATFORM_STRIPE_SECRET_KEY
        if not settings.PLATFORM_STRIPE_WEBHOOK_SECRET:
            settings.PLATFORM_STRIPE_WEBHOOK_SECRET = fresh.PLATFORM_STRIPE_WEBHOOK_SECRET
        if not settings.PLATFORM_STRIPE_PUBLISHABLE_KEY:
            settings.PLATFORM_STRIPE_PUBLISHABLE_KEY = fresh.PLATFORM_STRIPE_PUBLISHABLE_KEY
        logger.info("Adopted PLATFORM_STRIPE_SECRET_KEY from .env after startup")
    return settings.PLATFORM_STRIPE_SECRET_KEY


def _is_missing_customer_error(exc: Exception) -> bool:
    """A Stripe 'No such customer' error (stale stored Customer id)."""
    if type(exc).__module__.split(".")[0] != "stripe":
        return False
    code = getattr(exc, "code", None)
    param = getattr(exc, "param", None)
    message = str(getattr(exc, "user_message", None) or exc).lower()
    return (code == "resource_missing" and param in (None, "customer")) and "customer" in message


def _stripe_module():
    try:
        import stripe
    except ImportError:
        raise BadRequestException(
            "The 'stripe' package is not installed. Add stripe to requirements.txt and reinstall."
        )
    key = _platform_secret_key()
    if not key:
        # The missing setting name is for operators (logs), not for end users.
        logger.warning("Platform Stripe is not configured: PLATFORM_STRIPE_SECRET_KEY is unset")
        raise BadRequestException(
            "Online payment is not available yet. Please contact Zoiko support to complete payment."
        )
    stripe.api_key = key
    # Bounded retries on connection errors / 409 / 5xx so a transient Stripe or
    # network blip does not surface as a failed checkout.
    stripe.max_network_retries = 2
    return stripe


def run_in_savepoint(db: Session, fn):
    """Run fn() so that a ValueError undoes only fn's own changes.

    Not `with db.begin_nested()`: some steps inside activation (email/audit
    logging) commit the session themselves, which closes the savepoint early
    and made the context manager fail with "Can't operate on closed
    transaction". Here the savepoint is released/rolled back only if still
    active."""
    savepoint = db.begin_nested()
    try:
        result = fn()
    except ValueError:
        if savepoint.is_active:
            savepoint.rollback()
        raise
    if savepoint.is_active:
        savepoint.commit()
    return result


class PlatformStripeService:
    def __init__(self, db: Session):
        self.db = db

    # ── Customer ─────────────────────────────────────────────────────────

    def get_or_create_customer(self, account: CommercialAccount) -> str:
        """Reuse the org's Stripe Customer id if one exists; otherwise create
        a new Customer under Zoiko's own Stripe account and store it."""
        if account.stripe_customer_id:
            return account.stripe_customer_id

        stripe = _stripe_module()
        org = account.organization
        org_name = org.organization_name if org else f"CommercialAccount {account.id}"

        from app.modules.auth.models import User

        admin = (
            self.db.query(User)
            .filter(User.organization_id == account.organization_id, User.role == "org_admin")
            .first()
        )
        customer = stripe.Customer.create(
            name=org_name,
            email=admin.email if admin else None,
            metadata={"commercial_account_id": str(account.id)},
            idempotency_key=f"pcust-{account.id}-{uuid.uuid4().hex}",
        )
        account.stripe_customer_id = customer.id
        self.db.flush()
        return customer.id

    # ── Checkout ─────────────────────────────────────────────────────────

    def _assert_account_chargeable(self, account: CommercialAccount) -> None:
        """Run the same guards that activating the paid subscription will run
        (billing kill switch, COM-04 billing classification) BEFORE sending
        the payer to Stripe. Otherwise an organization that may not be
        charged (e.g. billing_classification=qa_automation, or a Zoiko One
        entitlement) could pay, and the payment could then never be applied."""
        from app.modules.super_admin.kill_switch_service import BillingBlockedError

        try:
            CommercialSubscriptionService(self.db)._assert_may_charge_commercially(account.id)
        except BillingBlockedError as exc:
            raise BadRequestException(str(exc))
        except ValueError as exc:
            # The reason names internal classifications: log it for operators,
            # show the payer (public page) a plain message.
            logger.warning("Refusing platform checkout for commercial account %s: %s", account.id, exc)
            raise BadRequestException(
                "Online payment isn't available for this organization. "
                "Please contact Zoiko support to complete payment."
            )

    def account_can_pay_online(self, account: Optional[CommercialAccount]) -> bool:
        """Whether checkout would start for this account (key configured and
        the charging guards allow it). For the public invoice page's Pay
        button; never raises."""
        if account is None or not _platform_secret_key():
            return False
        try:
            CommercialSubscriptionService(self.db)._assert_may_charge_commercially(account.id)
        except ValueError:
            return False
        return True

    def create_checkout_session_for_invoice(self, invoice: PlatformInvoice) -> Dict[str, Any]:
        """Create a Checkout Session for an invoice's balance_due, off the
        public invoice link. Records a PENDING PlatformPayment carrying the
        session id — the webhook is what actually clears it (§B4: an
        org never gets credit for a payment that hasn't been confirmed)."""
        stripe = _stripe_module()

        account = invoice.account
        if account is None:
            raise BadRequestException("Invoice has no associated commercial account")
        if invoice.status in _NON_PAYABLE_INVOICE_STATUSES:
            raise BadRequestException(f"Invoice cannot be paid in status {invoice.status.value}")
        if invoice.balance_due is None or invoice.balance_due <= 0:
            raise BadRequestException("Invoice has no balance due")
        self._assert_account_chargeable(account)

        currency = (invoice.currency or "USD").lower()
        amount_minor = to_minor_units(invoice.balance_due, currency)

        # A second click on Pay (or a retry, or a second tab) must hand back
        # the session that is already open, not a second payable session:
        # two open sessions for one invoice let the payer be charged twice.
        reusable = self._reusable_open_session(stripe, invoice, amount_minor, currency)
        if reusable is not None:
            return {"checkout_url": reusable["url"], "session_id": reusable["id"], "reused": True}

        metadata = {"platform_invoice_id": str(invoice.id)}
        # FRONTEND_URL, or the local app when checkout was started from one.
        base_url = checkout_return_base()

        def _create(customer_id: str):
            return stripe.checkout.Session.create(
                mode="payment",
                customer=customer_id,
                line_items=[{
                    "quantity": 1,
                    "price_data": {
                        "currency": currency,
                        "unit_amount": amount_minor,
                        "product_data": {"name": f"Invoice {invoice.invoice_number}"},
                    },
                }],
                # {CHECKOUT_SESSION_ID} is filled in by Stripe: the success page
                # hands it back to /confirm so the payment is verified with
                # Stripe directly, without depending on webhook delivery.
                success_url=(
                    f"{base_url}/platform-invoice/{invoice.public_token}/success"
                    "?session_id={CHECKOUT_SESSION_ID}"
                ),
                cancel_url=f"{base_url}/platform-invoice/{invoice.public_token}",
                metadata=metadata,
                # Keep the card on the Customer so renewal invoices can be
                # charged automatically (commercial/tasks/renewal_reminder.py).
                # Stripe Checkout shows the payer the matching consent text.
                payment_intent_data={"metadata": metadata, "setup_future_usage": "off_session"},
                idempotency_key=f"pcs-{invoice.id}-{uuid.uuid4().hex}",
            )

        try:
            session = _create(self.get_or_create_customer(account))
        except Exception as exc:  # noqa: BLE001
            if not _is_missing_customer_error(exc):
                raise
            # The stored Customer does not exist on this Stripe account (keys
            # switched test -> live, or the customer was deleted): create a
            # fresh one and retry once instead of failing every checkout.
            logger.warning(
                "Stripe customer %s for commercial account %s no longer exists; creating a new one",
                account.stripe_customer_id, account.id,
            )
            account.stripe_customer_id = None
            self.db.flush()
            session = _create(self.get_or_create_customer(account))

        payment = PlatformPaymentService(self.db).record(
            account_id=account.id,
            actor_id=None,
            amount=invoice.balance_due,
            currency=invoice.currency,
            payment_method="card",
            notes=f"Stripe Checkout session for invoice {invoice.invoice_number}",
        )
        payment.gateway_checkout_session_id = session.id
        self.db.commit()

        return {"checkout_url": session.url, "session_id": session.id}

    def _reusable_open_session(
        self, stripe, invoice: PlatformInvoice, amount_minor: int, currency: str,
    ) -> Optional[Dict[str, Any]]:
        """The still-open Checkout Session for this invoice, if one exists
        for the current balance. An open session for a stale amount (the
        invoice changed since) is expired so the old amount cannot be paid."""
        pending = (
            self.db.query(PlatformPayment)
            .filter(
                PlatformPayment.commercial_account_id == invoice.commercial_account_id,
                PlatformPayment.status == PlatformPaymentStatus.PENDING,
                PlatformPayment.gateway_checkout_session_id.isnot(None),
                PlatformPayment.created_at >= utc_now_naive() - _REUSABLE_SESSION_MAX_AGE,
            )
            .order_by(PlatformPayment.id.desc())
            .limit(10)
            .all()
        )
        reuse = None
        for payment in pending:
            session_id = payment.gateway_checkout_session_id
            try:
                session = _as_dict(stripe.checkout.Session.retrieve(session_id))
            except Exception as exc:  # noqa: BLE001
                if getattr(exc, "code", None) == "resource_missing":
                    continue  # made with other keys (test vs live); not payable here
                logger.warning("Could not look up Checkout session %s: %s", session_id, exc)
                # Cannot tell whether it is still payable: refuse rather than
                # risk a second open session for the same invoice.
                raise BadRequestException(
                    "We couldn't verify an earlier checkout for this invoice. Please try again in a moment."
                )
            if str((session.get("metadata") or {}).get("platform_invoice_id")) != str(invoice.id):
                continue
            if session.get("status") != "open":
                continue
            if (
                reuse is None
                and session.get("amount_total") == amount_minor
                and str(session.get("currency") or "").lower() == currency
                and session.get("url")
            ):
                reuse = session
                continue
            # Open, but for an amount that is no longer owed, or a duplicate.
            try:
                stripe.checkout.Session.expire(session_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not expire stale Checkout session %s: %s", session_id, exc)
                raise BadRequestException(
                    "We couldn't close an earlier checkout for this invoice. Please try again in a moment."
                )
        return reuse

    def _remember_payment_method(self, stripe, data_object: dict) -> None:
        """Make the card just used the Customer's default, so the renewal job
        can charge it off-session. Best effort: a failure here must never
        undo a recorded payment."""
        customer_id = data_object.get("customer")
        payment_intent_id = data_object.get("payment_intent")
        if not customer_id or not payment_intent_id:
            return
        try:
            intent = _as_dict(stripe.PaymentIntent.retrieve(payment_intent_id))
            payment_method = intent.get("payment_method")
            if isinstance(payment_method, dict):
                payment_method = payment_method.get("id")
            if not payment_method or not isinstance(payment_method, str):
                return
            stripe.Customer.modify(
                customer_id, invoice_settings={"default_payment_method": payment_method},
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Could not set default payment method for Stripe customer %s: %s", customer_id, exc,
            )

    # ── Return-from-Checkout confirmation ────────────────────────────────

    def confirm_checkout_session(self, invoice: PlatformInvoice, session_id: str) -> Dict[str, Any]:
        """Verify a Checkout Session directly with Stripe when the payer lands
        on the success page, and apply it exactly as the webhook would.

        The webhook stays the primary path; this makes activation independent
        of webhook delivery (endpoint not registered, wrong signing secret,
        delivery delay). Nothing from the browser is trusted: the session is
        fetched server-side with the platform secret key, must belong to THIS
        invoice and must be paid. Idempotent with the webhook (the payment row
        is locked and an already-cleared payment is a no-op)."""
        if not session_id or not str(session_id).startswith("cs_"):
            raise BadRequestException("Invalid checkout session reference")
        stripe = _stripe_module()
        session = stripe.checkout.Session.retrieve(session_id)
        session = session.to_dict() if hasattr(session, "to_dict") else dict(session)

        if str((session.get("metadata") or {}).get("platform_invoice_id")) != str(invoice.id):
            raise BadRequestException("This checkout session does not belong to this invoice")
        if session.get("livemode") is not None and session.get("livemode") != _expected_livemode():
            raise BadRequestException("Checkout session environment mismatch")

        if session.get("payment_status") not in ("paid", "no_payment_required"):
            return {"status": "pending", "payment_status": session.get("payment_status")}

        try:
            result = self._handle_checkout_completed(session)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        if result.get("trial_converted"):
            self._dispatch_trial_converted_email(result["trial_converted"])
        if result.get("action") == "payment_recorded":
            self._remember_payment_method(stripe, session)
        if result.get("action") in ("payment_recorded", "already_recorded"):
            from app.core import cache_service

            org_id = invoice.account.organization_id if invoice.account is not None else None
            if org_id:
                cache_service.invalidate_subscription_caches(org_id)
        if result.get("action") == "ignored":
            # Paid on Stripe, but no PlatformPayment row carries this session
            # (e.g. created by another environment): leave it to the webhook /
            # an operator rather than inventing a payment here.
            logger.warning("Confirmed Checkout session %s for invoice %s matched no payment: %s",
                           session_id, invoice.id, result.get("reason"))
            return {"status": "unmatched", **result}
        return {"status": "paid", **result}

    # ── Webhook ──────────────────────────────────────────────────────────

    def handle_webhook_event(self, payload: bytes, sig_header: str) -> Dict[str, Any]:
        if not settings.PLATFORM_STRIPE_WEBHOOK_SECRET:
            # Same late-.env adoption as the secret key: a signing secret added
            # after boot must not reject every delivery until a restart.
            try:
                fresh = Settings().PLATFORM_STRIPE_WEBHOOK_SECRET
            except Exception:  # noqa: BLE001
                fresh = ""
            if fresh:
                settings.PLATFORM_STRIPE_WEBHOOK_SECRET = fresh
                logger.info("Adopted PLATFORM_STRIPE_WEBHOOK_SECRET from .env after startup")
        if not settings.PLATFORM_STRIPE_WEBHOOK_SECRET:
            raise BadRequestException(
                "Platform Stripe webhooks are not configured (PLATFORM_STRIPE_WEBHOOK_SECRET)"
            )
        stripe = _stripe_module()
        try:
            event = stripe.Webhook.construct_event(
                payload, sig_header, settings.PLATFORM_STRIPE_WEBHOOK_SECRET,
            )
        except Exception as e:
            raise BadRequestException(f"Invalid Stripe webhook signature: {e}")

        event = event.to_dict() if hasattr(event, "to_dict") else event

        # Environment check (PAY-01): Plane 1 uses a single, non-Connect
        # Stripe account (unlike Plane 2's Connect flow, which resolves the
        # tenant via the event's connected-account envelope) — there's no
        # "account id" to check here, only test vs. live. Reject a
        # live-mode event delivered to a test-configured deployment (or
        # vice versa): a valid signature only proves the payload came from
        # *some* Stripe webhook endpoint secret we hold, not that it's for
        # the environment this process is actually running as.
        event_livemode = event.get("livemode")
        if event_livemode is not None and event_livemode != _expected_livemode():
            raise BadRequestException(
                f"Stripe webhook environment mismatch: event livemode={event_livemode}, "
                f"this deployment is configured for livemode={_expected_livemode()}"
            )

        event_id = event.get("id")
        event_type = event.get("type")
        data_object = (event.get("data") or {}).get("object") or {}

        record = (
            self.db.query(PlatformStripeEvent)
            .filter(PlatformStripeEvent.stripe_event_id == event_id)
            .first()
        )
        if record is not None and record.status != "failed":
            return {"received": True, "duplicate": True}

        if record is None:
            record = PlatformStripeEvent(
                stripe_event_id=event_id, event_type=event_type, status="processing",
            )
            self.db.add(record)
        else:
            record.status = "processing"
            record.error = None
        self.db.commit()

        try:
            result = self._route_event(event_type, data_object)
            record.status = "processed"
            record.processed_at = utc_now_naive()
            self.db.commit()
            if result.get("trial_converted"):
                # ZB-COM-015 confirmation — only after the conversion is
                # durably committed (see complete_trial_conversion).
                self._dispatch_trial_converted_email(result["trial_converted"])
            if result.get("action") == "payment_recorded" and event_type in _CHECKOUT_PAID_EVENTS:
                self._remember_payment_method(stripe, data_object)
            return {"received": True, **result}
        except Exception as exc:
            self.db.rollback()
            record = (
                self.db.query(PlatformStripeEvent)
                .filter(PlatformStripeEvent.stripe_event_id == event_id)
                .first()
            )
            if record is not None:
                record.status = "failed"
                record.error = str(exc)[:2000]
                self.db.commit()
            logger.error(
                "Platform Stripe webhook handler failed for event %s (%s): %s",
                event_id, event_type, exc, exc_info=True,
            )
            raise

    def _route_event(self, event_type: str, data_object: dict) -> Dict[str, Any]:
        # async_payment_succeeded / _failed settle delayed payment methods
        # (bank debits): their checkout.session.completed arrives unpaid.
        if event_type in _CHECKOUT_PAID_EVENTS:
            return self._handle_checkout_completed(data_object)
        if event_type in (
            "checkout.session.expired",
            "checkout.session.async_payment_failed",
            "payment_intent.payment_failed",
        ):
            return self._handle_payment_failed(data_object)
        return {"action": "ignored", "event_type": event_type}

    def _find_pending_payment(self, data_object: dict, *, lock: bool = False) -> Optional[PlatformPayment]:
        session_id = data_object.get("id")
        payment_intent_id = data_object.get("payment_intent") or (
            data_object.get("id") if data_object.get("object") == "payment_intent" else None
        )
        query = self.db.query(PlatformPayment)
        if lock:
            # The webhook and the success-page confirmation can process the
            # same session at the same moment; the row lock makes the second
            # one wait and then see CLEARED, so the money is applied once.
            query = query.with_for_update()
        return (
            query
            .filter(
                or_(
                    PlatformPayment.gateway_checkout_session_id.in_(
                        [v for v in (session_id, payment_intent_id) if v]
                    ),
                    PlatformPayment.gateway_payment_intent_id.in_(
                        [v for v in (session_id, payment_intent_id) if v]
                    ),
                )
            )
            .first()
        )

    def _handle_checkout_completed(self, data_object: dict) -> Dict[str, Any]:
        if data_object.get("payment_status") not in (None, "paid", "no_payment_required"):
            # A completed session whose payment has not settled (delayed
            # payment methods) must not grant credit. Mark it PROCESSING and
            # keep the PaymentIntent id: checkout.session.async_payment_*
            # settles it later.
            waiting = self._find_pending_payment(data_object, lock=True)
            if waiting is not None and waiting.status == PlatformPaymentStatus.PENDING:
                waiting.status = PlatformPaymentStatus.PROCESSING
                waiting.gateway_payment_intent_id = (
                    data_object.get("payment_intent") or waiting.gateway_payment_intent_id
                )
                self.db.flush()
            return {"action": "ignored", "reason": f"payment_status={data_object.get('payment_status')}"}
        payment = self._find_pending_payment(data_object, lock=True)
        if payment is None:
            return {"action": "ignored", "reason": "no matching PlatformPayment for session"}
        if payment.status == PlatformPaymentStatus.CLEARED:
            # A payment whose activation was refused earlier (flagged for
            # review) is retried on the next confirm/webhook delivery, e.g.
            # after the organization was made chargeable. Only flagged
            # payments: re-running activation for any replay could revive a
            # subscription suspended later for an unrelated reason.
            if self._activation_flag_open(payment):
                return self._retry_activation(payment, data_object)
            return {"action": "already_recorded", "payment_id": payment.id}

        payment.status = PlatformPaymentStatus.CLEARED
        payment.cleared_at = utc_now_naive()
        payment.gateway_payment_intent_id = data_object.get("payment_intent") or payment.gateway_payment_intent_id
        payment.transaction_id = data_object.get("payment_intent") or payment.transaction_id
        self.db.flush()

        # First-ever cleared payment for this account gates activation of a
        # PENDING self-serve subscription (§B4 — entitlement must not race
        # ahead of payment). Counted BEFORE allocation touches anything else.
        cleared_count = (
            self.db.query(PlatformPayment)
            .filter(
                PlatformPayment.commercial_account_id == payment.commercial_account_id,
                PlatformPayment.status == PlatformPaymentStatus.CLEARED,
            )
            .count()
        )

        metadata = data_object.get("metadata") or {}
        invoice_id = metadata.get("platform_invoice_id")
        invoice = None
        if invoice_id:
            invoice = (
                self.db.query(PlatformInvoice)
                .filter(PlatformInvoice.id == int(invoice_id))
                .first()
            )
            if invoice is not None and invoice.balance_due and invoice.balance_due > 0:
                PlatformPaymentService(self.db).allocate(
                    payment_id=payment.id,
                    invoice_id=invoice.id,
                    amount=min(payment.amount, invoice.balance_due),
                    actor_id=None,
                )

        # Recording + allocating the payment above must survive whatever happens
        # next. Activation re-runs the charging guards (kill switch, COM-04
        # billing classification); if one refuses now -- after the money was
        # taken -- raising would roll the cleared payment back too, and every
        # webhook retry / success-page confirm would fail the same way. Undo
        # only the activation (savepoint) and flag it for a human instead.
        try:
            return run_in_savepoint(self.db, lambda: self._activate_after_checkout(payment, invoice, cleared_count))
        except ValueError as exc:
            self._flag_paid_not_activated(payment, invoice, exc)
            return {"action": "payment_recorded", "payment_id": payment.id, "activation_pending_review": True}

    def _activate_after_checkout(
        self, payment: PlatformPayment, invoice: Optional[PlatformInvoice], cleared_count: int,
    ) -> Dict[str, Any]:
        """Activate / convert / upgrade whatever the cleared payment paid for."""
        if invoice is not None:
            # A paid PLAN_CHANGE invoice is the payment half of a self-serve
            # upgrade: only now does the plan swap actually happen.
            if invoice is not None and not invoice.balance_due:
                from app.modules.commercial.plan_change_billing import complete_plan_change_for_invoice

                applied = complete_plan_change_for_invoice(self.db, invoice)
                if applied is not None:
                    out = {
                        "action": "payment_recorded",
                        "payment_id": payment.id,
                        "plan_change_applied": applied.change_id,
                    }
                    if applied.trial_converted_subscription_id:
                        # Post-commit confirmation email, same as a plain conversion.
                        out["trial_converted"] = applied.trial_converted_subscription_id
                    return out

            # §5.2 invoice-linkage trigger (mirrors
            # _maybe_complete_trial_conversion_on_allocation): this payment
            # settled an invoice tied to a trial-conversion subscription. The
            # conversion is bound to THAT subscription's state, not to whether
            # this is the account's first-ever cleared payment — an account
            # with a prior cleared payment (manual record, earlier invoice)
            # must still auto-convert on the Stripe payment of its conversion
            # invoice rather than staying TRIALING forever.
            if (
                invoice is not None
                and not invoice.balance_due
                and invoice.commercial_subscription_id is not None
            ):
                invoice_subscription = (
                    self.db.query(CommercialSubscription)
                    .filter(
                        CommercialSubscription.id == invoice.commercial_subscription_id,
                        CommercialSubscription.status.in_([
                            CommercialSubscriptionStatus.PENDING,
                            CommercialSubscriptionStatus.TRIALING,
                            CommercialSubscriptionStatus.TRIAL_RECOVERY,
                            CommercialSubscriptionStatus.SUSPENDED,
                        ]),
                    )
                    .first()
                )
                if invoice_subscription is not None:
                    if invoice_subscription.status in (
                        CommercialSubscriptionStatus.TRIALING,
                        CommercialSubscriptionStatus.TRIAL_RECOVERY,
                    ):
                        from app.modules.commercial.trial_conversion_service import (
                            TrialConversionService,
                        )

                        TrialConversionService(self.db).complete_trial_conversion(
                            subscription=invoice_subscription,
                        )
                        return {
                            "action": "payment_recorded",
                            "payment_id": payment.id,
                            "trial_converted": invoice_subscription.id,
                        }
                    CommercialSubscriptionService(self.db).transition(
                        invoice_subscription, CommercialSubscriptionStatus.ACTIVE,
                    )
                    # Without this a subscription activated through its linked
                    # invoice has no billing period at all (the first-payment
                    # block below only sees PENDING/TRIALING rows, and this one
                    # is already ACTIVE by then), so no renewal date or
                    # renewal invoice would ever be derived for it.
                    self._stamp_first_period(invoice_subscription)

        if cleared_count == 1:
            # PENDING: never-activated self-serve subscription paying for
            # the first time. TRIALING: still inside the free-trial window and
            # paying (either converts to the paid plan or settles the first
            # invoice ahead of expiry) — activation must not wait for the
            # trial to lapse. TRIAL_RECOVERY: §5.2 — inside the read/export
            # recovery window and paying: this is the self-serve trial->paid
            # conversion commit. SUSPENDED: same, but the free trial expired
            # before they paid (commercial/tasks/trial_expiry.py) — paying
            # now must still reinstate it, not leave it stuck suspended.
            subscription = (
                self.db.query(CommercialSubscription)
                .filter(
                    CommercialSubscription.commercial_account_id == payment.commercial_account_id,
                    CommercialSubscription.status.in_([
                        CommercialSubscriptionStatus.PENDING,
                        CommercialSubscriptionStatus.TRIALING,
                        CommercialSubscriptionStatus.TRIAL_RECOVERY,
                        CommercialSubscriptionStatus.SUSPENDED,
                    ]),
                )
                .first()
            )
            if subscription is not None:
                if subscription.status in (
                    CommercialSubscriptionStatus.TRIALING,
                    CommercialSubscriptionStatus.TRIAL_RECOVERY,
                ):
                    # §5.2 — a trial paying its first cleared invoice converts
                    # through the genuine CONVERTED marker (state + snapshot +
                    # audit in the caller's transaction). The ZB-COM-015
                    # confirmation email is dispatched post-commit by
                    # handle_webhook_event.
                    from app.modules.commercial.trial_conversion_service import (
                        TrialConversionService,
                    )

                    TrialConversionService(self.db).complete_trial_conversion(
                        subscription=subscription,
                    )
                    return {
                        "action": "payment_recorded",
                        "payment_id": payment.id,
                        "trial_converted": subscription.id,
                    }
                CommercialSubscriptionService(self.db).transition(
                    subscription, CommercialSubscriptionStatus.ACTIVE,
                )
                # Stamp the billing period start/end from the payment date so
                # that renewal invoicing and the "next billing date" API field
                # have correct anchors. For PENDING first-time activations this
                # is the canonical plan-start moment; trial_ends_at is already
                # None for PENDING (never trialing), but cleared defensively for
                # SUSPENDED (trial had expired and they are now paying).
                now = utc_now_naive()
                self._stamp_first_period(subscription, now=now)

        return {"action": "payment_recorded", "payment_id": payment.id}

    @staticmethod
    def _activation_flag_key(payment) -> str:
        return f"platform_payment:{payment.id}:paid_not_activated"

    def _activation_flag_open(self, payment) -> bool:
        from app.modules.super_admin.models import AttentionItem, AttentionStatus

        return (
            self.db.query(AttentionItem.id)
            .filter(
                AttentionItem.source_key == self._activation_flag_key(payment),
                AttentionItem.status.notin_([
                    AttentionStatus.RESOLVED, AttentionStatus.CLOSED, AttentionStatus.SUPPRESSED,
                ]),
            )
            .first()
            is not None
        )

    def _retry_activation(self, payment, data_object: dict) -> Dict[str, Any]:
        invoice_id = (data_object.get("metadata") or {}).get("platform_invoice_id")
        invoice = (
            self.db.query(PlatformInvoice).filter(PlatformInvoice.id == int(invoice_id)).first()
            if invoice_id else None
        )
        # Same "was this the account's first cleared payment" answer the
        # original attempt saw: count cleared payments up to this one only.
        cleared_count = (
            self.db.query(PlatformPayment)
            .filter(
                PlatformPayment.commercial_account_id == payment.commercial_account_id,
                PlatformPayment.status == PlatformPaymentStatus.CLEARED,
                PlatformPayment.id <= payment.id,
            )
            .count()
        )
        try:
            result = run_in_savepoint(self.db, lambda: self._activate_after_checkout(payment, invoice, cleared_count))
        except ValueError as exc:
            self._flag_paid_not_activated(payment, invoice, exc)
            return {"action": "already_recorded", "payment_id": payment.id, "activation_pending_review": True}
        from app.modules.super_admin.attention_service import AttentionService

        AttentionService(self.db).auto_resolve(
            "platform_payment", self._activation_flag_key(payment),
            "Subscription activated on a later confirmation.",
        )
        logger.info("Platform payment %s: activation succeeded on retry", payment.id)
        return {**result, "action": "payment_recorded", "activation_retried": True}

    def _flag_paid_not_activated(self, payment, invoice, exc: Exception) -> None:
        logger.error(
            "Platform payment %s cleared but activation was refused (invoice %s): %s",
            payment.id, getattr(invoice, "id", None), exc,
        )
        try:
            from app.modules.super_admin.attention_service import AttentionService
            from app.modules.super_admin.models import AttentionSeverity

            org_id = invoice.account.organization_id if invoice is not None and invoice.account else None
            AttentionService(self.db).report_or_update(
                source="platform_payment",
                source_key=self._activation_flag_key(payment),
                title="Paid Zoiko subscription was not activated",
                description=(
                    f"Platform payment {payment.payment_number} cleared on Stripe"
                    f"{f' for invoice {invoice.invoice_number}' if invoice is not None else ''}, "
                    f"but the subscription could not be activated: {exc}. "
                    "Activate it manually or refund the payment."
                ),
                organization_id=org_id,
                base_severity=AttentionSeverity.P1,
            )
        except Exception:  # noqa: BLE001 - never let alerting break the payment path
            logger.warning("Could not raise attention item for platform payment %s", payment.id, exc_info=True)

    def _stamp_first_period(self, subscription, now: Optional[datetime] = None) -> None:
        """Anchor the billing period on the first payment date (the canonical
        plan-start moment) and clear any trial/recovery markers."""
        now = now or utc_now_naive()
        subscription.trial_ends_at = None
        subscription.recovery_ends_at = None
        subscription.current_period_start = now
        from app.modules.commercial.service import CommercialSubscriptionService as _CSS

        # Interval comes from the resolved price (published version first, then
        # the plan row); a plan that states none renews monthly.
        interval = None
        resolved = _CSS(self.db).resolve_price(subscription)
        if resolved is not None:
            interval = resolved[2]
        if interval is None and subscription.plan is not None:
            interval = subscription.plan.billing_interval
        months = 12 if interval is not None and interval.value == "annual" else 1
        subscription.current_period_end = _CSS._add_months(now, months)
        self.db.flush()

    def _dispatch_trial_converted_email(self, subscription_id: int) -> None:
        from app.modules.commercial.models import CommercialSubscription
        from app.modules.commercial.trial_conversion_service import (
            notify_trial_converted_after_commit,
        )

        subscription = (
            self.db.query(CommercialSubscription)
            .filter(CommercialSubscription.id == subscription_id)
            .first()
        )
        if subscription is not None:
            notify_trial_converted_after_commit(self.db, subscription)

    def _handle_payment_failed(self, data_object: dict) -> Dict[str, Any]:
        payment = self._find_pending_payment(data_object)
        if payment is None:
            return {"action": "ignored", "reason": "no matching PlatformPayment"}
        if payment.status == PlatformPaymentStatus.CLEARED:
            return {"action": "ignored", "reason": "already cleared"}

        payment.status = PlatformPaymentStatus.FAILED
        payment.failure_reason = data_object.get("last_payment_error", {}).get("message") if isinstance(
            data_object.get("last_payment_error"), dict
        ) else "Checkout session expired or payment failed"
        self.db.flush()
        return {"action": "payment_failed", "payment_id": payment.id}
