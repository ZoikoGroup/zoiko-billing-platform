"""modules/billing/services/stripe_service.py

Stripe Checkout / PaymentIntents / webhook / subscription integration for the
billing module. Every public method raises BadRequestException with a clear
message when Stripe is not configured (no STRIPE_SECRET_KEY), so callers can
degrade gracefully instead of crashing.

The webhook path is the source of truth for gateway money movement. Event ids
are recorded in the stripe_events ledger (unique constraint) so re-delivered
webhooks are idempotent — the original outcome is returned without re-running
side effects.

The stripe package is imported lazily so the rest of the app (and the test
suite) never fails to import this module when the package is missing.
"""

from app.core.time_utils import utc_now_naive
import logging
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import BadRequestException
from app.modules.billing.models import (
    BillingAuditAction,
    BillingCustomer,
    BillingSubscriptionStatus,
    Dispute,
    DisputeStatus,
    IntegrationConnectionStatus,
    IntegrationEnvironment,
    Invoice,
    InvoiceStatus,
    NumberFormat,
    Payment,
    PaymentGatewayType,
    PaymentStatus,
    PaymentType,
    Refund,
    RefundMethod,
    RefundSource,
    RefundStatus,
    RefundStatusHistory,
    RefundType,
    SequenceReset,
    StripeConnectedAccount,
    StripeEvent,
    Subscription,
    SubscriptionEvent,
)
from app.modules.billing.utils.currency_utils import VALID_CURRENCY_CODES, get_currency_decimal_digits
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.document_sequence import DocumentSequenceService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.payment_service import PaymentService
from app.modules.billing.services.refund_service import RefundService
from app.modules.billing.services.stripe_connect_service import (
    DEAUTHORIZED_REASON,
    _derive_status,
    _resolve_environment,
    configure_stripe_runtime,
    resolve_connected_account,
    resolve_stripe_secret_key,
    resolve_stripe_setting,
)
from app.modules.billing.services.subscription_service import SubscriptionService

logger = logging.getLogger("zoiko_billing")

SYSTEM_ACTOR = None


def _to_cents(amount, currency: Optional[str] = None) -> int:
    value = Decimal(str(amount))
    if value < 0:
        raise BadRequestException("Amount cannot be negative")
    digits = get_currency_decimal_digits((currency or "USD").upper())
    return int((value * (Decimal(10) ** digits)).to_integral_value(rounding=ROUND_HALF_UP))


class PaymentHold(Exception):
    """UK Part B, B1: a money-movement event that must not be booked (wrong or missing currency, unusable amount).
    The inbox row becomes `quarantined` and a person is alerted; nothing is recorded, converted or refunded."""

    def __init__(self, reason: str, invoice_id: Optional[int] = None):
        super().__init__(reason)
        self.reason = reason
        self.invoice_id = invoice_id


def _from_cents(cents, currency: Optional[str] = None) -> Decimal:
    digits = get_currency_decimal_digits((currency or "USD").upper())
    amount = Decimal(str(cents)) / (Decimal(10) ** digits)
    return amount.quantize(Decimal(1).scaleb(-digits))


def _stripe_object_id(value) -> Optional[str]:
    """A Stripe reference that may be expanded (an object with .id) or a plain id string."""
    if value is None:
        return None
    if isinstance(value, str):
        return value or None
    ref = getattr(value, "id", None)
    return ref if isinstance(ref, str) and ref else None


def _stripe_module():
    try:
        import stripe
    except ImportError:
        raise BadRequestException(
            "The 'stripe' package is not installed. Add stripe to requirements.txt and reinstall."
        )
    key = resolve_stripe_secret_key(settings)
    if not key:
        # The missing setting name is for operators (logs), not for end users.
        logger.warning("Stripe is not configured: STRIPE_SECRET_KEY is unset")
        raise BadRequestException(
            "Online card payments are not available yet. Please contact support."
        )
    stripe.api_key = key
    # Transport hardening: bounded retries (with SDK-managed idempotency keys
    # for automatic transport retries) + per-attempt timeout. See
    # stripe_connect_service.configure_stripe_runtime.
    configure_stripe_runtime(stripe)
    return stripe


def _translate_stripe_error(e: Exception) -> BadRequestException:
    """Convert a Stripe SDK error into a safe, client-presentable error.

    Never leaks API keys, request ids, or internal stack details; keeps the
    human-readable message Stripe provides when available."""
    message = getattr(e, "user_message", None) or str(e) or "Stripe request failed"
    code = getattr(e, "code", None)
    if code:
        return BadRequestException(f"Stripe error ({code}): {message}")
    return BadRequestException(f"Stripe error: {message}")


class StripeService:
    def __init__(self, db: Session):
        self.db = db
        self.customer_service = CustomerService(db)
        self.invoice_service = InvoiceService(db)
        self.payment_service = PaymentService(db)
        self.subscription_service = SubscriptionService(db)
        self.refund_service = RefundService(db)
        self.audit = BillingAuditService(db)
        self.sequence_service = DocumentSequenceService(db)

    # ── Config ─────────────────────────────────────────────────────────────

    @staticmethod
    def is_configured() -> bool:
        # Self-heals from .env (see resolve_stripe_secret_key): a key added to
        # .env after the process booted must not leave the invoice payment page
        # reporting "online card payments are not enabled yet".
        return bool(resolve_stripe_secret_key(settings))

    @staticmethod
    def publishable_key() -> Optional[str]:
        return resolve_stripe_setting("STRIPE_PUBLISHABLE_KEY", settings) or None

    # ── Connected-account routing (GAP-1) ──────────────────────────────────
    #
    # CONNECTED ACCOUNT CONTEXT operations (tenant is merchant of record):
    #   ensure_customer, create_checkout_session, create_payment_intent,
    #   list_payment_methods, create_stripe_subscription,
    #   cancel_stripe_subscription, create_stripe_refund.
    # Each resolves the tenant's ACTIVE connected account server-side and
    # passes stripe_account=<connected_account_id> on EVERY Stripe call.
    #
    # PLATFORM CONTEXT operations (no stripe_account header, by design):
    #   OAuth token exchange + Account.retrieve in StripeConnectService
    #   (complete_oauth / sync_status) — these read/act as the platform on
    #   the account object itself; adding a Stripe-Account header there would
    #   change their semantics.

    def _connected_account_id(self, organization_id: int) -> str:
        """Resolve the tenant's ACTIVE connected account id from trusted DB
        data (organization_id → StripeConnectedAccount). Fails safely — raises
        BEFORE any outbound Stripe request — when no active connection exists."""
        return resolve_connected_account(self.db, organization_id).connected_account_id

    # ── Customers ──────────────────────────────────────────────────────────

    def ensure_customer(self, organization_id: int, customer_id: int, created_by: Optional[int] = None) -> BillingCustomer:
        connected_account_id = self._connected_account_id(organization_id)
        customer = self.customer_service.get_customer(customer_id, organization_id)
        if customer.stripe_customer_id:
            stripe = _stripe_module()
            try:
                stripe.Customer.retrieve(
                    customer.stripe_customer_id,
                    stripe_account=connected_account_id,
                )
                return customer
            except Exception:
                logger.warning(
                    "[stripe] Customer %s (stripe=%s) no longer exists upstream; recreating",
                    customer.id, customer.stripe_customer_id,
                )
                customer.stripe_customer_id = None
        stripe = _stripe_module()
        name = customer.company_name or customer.display_name or customer.customer_code
        try:
            created = stripe.Customer.create(
                name=name,
                email=customer.email or None,
                metadata={
                    "organization_id": str(organization_id),
                    "customer_id": str(customer.id),
                    "customer_code": customer.customer_code,
                },
                stripe_account=connected_account_id,
            )
        except Exception as e:
            if isinstance(e, BadRequestException):
                raise
            raise _translate_stripe_error(e)
        customer.stripe_customer_id = created.id
        self.db.commit()
        self.db.refresh(customer)
        self.audit.log(
            organization_id, created_by, BillingAuditAction.UPDATE,
            "BillingCustomer", customer.id,
            new_values={"stripe_customer_id": created.id},
        )
        return customer

    # ── Checkout / PaymentIntents ──────────────────────────────────────────

    def _validate_invoice_payable(self, invoice: Invoice) -> None:
        payable_statuses = {InvoiceStatus.SENT, InvoiceStatus.OVERDUE, InvoiceStatus.PARTIALLY_PAID}
        if invoice.status not in payable_statuses:
            status = invoice.status.value if invoice.status else "unknown"
            raise BadRequestException(f"Cannot collect payment for a {status} invoice")
        balance = Decimal(str(invoice.balance_due if invoice.balance_due is not None else invoice.total_amount or 0))
        if balance <= 0:
            raise BadRequestException("Invoice has no outstanding balance")

    @staticmethod
    def _resolve_and_validate_currency(invoice_currency: Optional[str]) -> str:
        """Fail fast, locally, on an unsupported currency code rather than
        letting Stripe's API reject it after we've already created upstream
        state (a Customer, a Checkout Session, etc.)."""
        currency = (invoice_currency or settings.STRIPE_CURRENCY_DEFAULT).lower()
        if currency.upper() not in VALID_CURRENCY_CODES:
            raise BadRequestException(f"Unsupported currency code: {currency.upper()}")
        return currency

    def _require_payment_attempts_enabled(self) -> None:
        """ZB-SA-CMD-003 §9.2 — 'Pause automatic payment attempts' circuit
        breaker. Gates NEW platform-initiated captures only; the Stripe
        webhook handlers deliberately do NOT call this, because in-flight
        processor activity must not be canceled by a breaker."""
        from app.core.exceptions import BadRequestException
        from app.modules.super_admin.kill_switch_service import (
            TENANT_PAYMENT_ATTEMPTS,
            BillingBlockedError,
            BillingKillSwitchService,
        )

        try:
            BillingKillSwitchService(self.db).require_enabled(TENANT_PAYMENT_ATTEMPTS)
        except BillingBlockedError as exc:
            raise BadRequestException(str(exc))

    def _require_payment_certification(self, invoice: Invoice) -> None:
        """R2-2: PAYMENTS certification flag for this invoice's seller scope. Audit mode logs and lets the
        payment through; enforce mode refuses. Refunds, webhooks and Zoiko's own subscription charging never
        come through here."""
        from app.modules.tax import certification_enforcement as cert

        outcome = cert.evaluate(self.db, "PAYMENTS", "stripe.payment_attempt", cert.payment_parts(self.db, invoice),
                                organization_id=invoice.organization_id, commit_on_block=True)
        if outcome.blocked:
            raise BadRequestException(outcome.message)

    _PROCESSING_MESSAGE = "This invoice payment is processing. Refresh the invoice in a few moments."

    def create_checkout_session(
        self,
        organization_id: int,
        invoice_id: int,
        success_url: str,
        cancel_url: str,
        created_by: Optional[int] = None,
    ) -> Dict[str, Any]:
        self._require_payment_attempts_enabled()
        # Fail-safe gate FIRST: never touch Stripe (or even the customer
        # record) unless this tenant has an ACTIVE connected account.
        connected_account_id = self._connected_account_id(organization_id)
        stripe = _stripe_module()
        invoice = self.invoice_service.get_invoice(invoice_id, organization_id)
        self._require_payment_certification(invoice)
        self._validate_invoice_payable(invoice)
        currency = self._resolve_and_validate_currency(invoice.currency)
        self._payable_minor_units(invoice, currency)
        # C2: ensure_customer commits, and a commit releases a row lock, so it runs BEFORE the invoice is locked.
        customer = self.ensure_customer(organization_id, invoice.customer_id, created_by)
        invoice = self._lock_payable_invoice(organization_id, invoice_id)
        currency = self._resolve_and_validate_currency(invoice.currency)
        balance, amount_in_minor_units = self._payable_minor_units(invoice, currency)

        # C2: one payable attempt per invoice. Both stored attempts (Checkout Session and PaymentIntent) are checked
        # on the connected account; an open session for exactly this amount is reused (double-click / retry safety)
        # only after any other payable attempt is retired. Checkout Sessions are single-use: an expired or
        # completed-and-recorded one falls through to a new creation.
        existing_session = self._single_payable_attempt(
            stripe, organization_id, invoice, connected_account_id, "session", currency, amount_in_minor_units,
            customer.stripe_customer_id,
        )
        if existing_session is not None:
            self.db.commit()                    # releases the row lock; nothing pending
            self.audit.log(
                organization_id, created_by, BillingAuditAction.SEND, "Invoice", invoice_id,
                new_values={"checkout_url": existing_session.url, "reused_open_session": True},
            )
            return {
                "checkout_url": existing_session.url,
                "session_id": existing_session.id,
                "invoice_id": invoice_id,
                "invoice_number": invoice.invoice_number,
                "reused": True,
            }

        # Charge the authoritative outstanding balance, not a sum of original
        # invoice lines. That keeps partial payments, credits, write-offs,
        # rounding, tax and shipping aligned with the amount shown publicly.
        line_items = [{
            "quantity": 1,
            "price_data": {
                "currency": currency,
                "unit_amount": amount_in_minor_units,
                "product_data": {"name": f"Invoice {invoice.invoice_number} balance due"},
            },
        }]

        payment_method_types = [t.strip() for t in settings.STRIPE_PAYMENT_METHOD_TYPES.split(",") if t.strip()] or ["card"]
        metadata = {
            "organization_id": str(organization_id),
            "invoice_id": str(invoice_id),
            "invoice_number": invoice.invoice_number,
        }
        session = stripe.checkout.Session.create(
            mode="payment",
            customer=customer.stripe_customer_id,
            line_items=line_items,
            success_url=success_url,
            cancel_url=cancel_url,
            payment_method_types=payment_method_types,
            billing_address_collection=settings.STRIPE_BILLING_ADDRESS_COLLECTION,
            metadata=metadata,
            payment_intent_data={"metadata": metadata},
            # P14: the invoice balance already carries the tax Zoiko resolved. Never
            # let Stripe add a second tax on top of it.
            automatic_tax={"enabled": False},
            # Idempotency policy: a fresh key per logical creation (uuid) so a
            # transport-level retry inside the SDK reuses it (no duplicate
            # sessions from network blips), while a deliberate user retry
            # after the open-session reuse check above legitimately mints the
            # next session.
            idempotency_key=f"cs-{organization_id}-{invoice_id}-{uuid.uuid4().hex}",
            stripe_account=connected_account_id,
        )
        invoice.stripe_checkout_session_id = session.id
        self.db.commit()                        # saves the new id and releases the row lock
        self.db.refresh(invoice)
        self.audit.log(
            organization_id, created_by, BillingAuditAction.SEND, "Invoice", invoice_id,
            new_values={"stripe_checkout_session_id": session.id, "checkout_url": session.url},
        )
        return {
            "checkout_url": session.url,
            "session_id": session.id,
            "invoice_id": invoice_id,
            "invoice_number": invoice.invoice_number,
        }

    def create_payment_intent(
        self,
        organization_id: int,
        invoice_id: int,
        payment_method_id: Optional[str] = None,
        created_by: Optional[int] = None,
    ) -> Dict[str, Any]:
        self._require_payment_attempts_enabled()
        connected_account_id = self._connected_account_id(organization_id)
        stripe = _stripe_module()
        invoice = self.invoice_service.get_invoice(invoice_id, organization_id)
        self._require_payment_certification(invoice)
        self._validate_invoice_payable(invoice)
        currency = self._resolve_and_validate_currency(invoice.currency)
        self._payable_minor_units(invoice, currency)     # B4: same amount check as checkout
        # C2: ensure_customer commits (which would release a row lock), so it runs BEFORE the invoice is locked.
        customer = self.ensure_customer(organization_id, invoice.customer_id, created_by)
        invoice = self._lock_payable_invoice(organization_id, invoice_id)
        currency = self._resolve_and_validate_currency(invoice.currency)
        balance, amount_in_minor_units = self._payable_minor_units(invoice, currency)

        # B4 + C2: never two payable attempts for one invoice. The open Checkout Session is expired first, then the
        # stored PaymentIntent is reused (same amount, currency and customer) or retired.
        previous_id = invoice.stripe_payment_intent_id or None
        reused = self._single_payable_attempt(
            stripe, organization_id, invoice, connected_account_id, "intent", currency, amount_in_minor_units,
            customer.stripe_customer_id,
        )
        if reused is not None:
            self.db.commit()                    # releases the row lock; nothing pending
            self.audit.log(
                organization_id, created_by, BillingAuditAction.SEND, "Invoice", invoice_id,
                new_values={"stripe_payment_intent_id": reused.id, "reused_open_payment_intent": True},
            )
            return {
                "payment_intent_id": reused.id,
                "client_secret": reused.client_secret,
                "publishable_key": resolve_stripe_setting("STRIPE_PUBLISHABLE_KEY", settings),
                "amount": str(balance),
                "currency": currency,
                "invoice_id": invoice_id,
                "reused": True,
            }
        metadata = {
            "organization_id": str(organization_id),
            "invoice_id": str(invoice_id),
            "invoice_number": invoice.invoice_number,
        }
        kwargs: Dict[str, Any] = {
            "amount": amount_in_minor_units,
            "currency": currency,
            "customer": customer.stripe_customer_id,
            "metadata": metadata,
            "description": f"Invoice {invoice.invoice_number}",
            # B4: deterministic per ATTEMPT (organization, invoice, currency, amount, payment method, previous
            # attempt): a retry of the same attempt (timeout, double click) returns the SAME PaymentIntent, and a
            # new amount never reuses a key Stripe has seen with other parameters.
            "idempotency_key": self._payment_intent_key(organization_id, invoice_id, currency, amount_in_minor_units,
                                                        payment_method_id, previous_id),
            "stripe_account": connected_account_id,
        }
        if payment_method_id:
            kwargs["payment_method"] = payment_method_id
        try:
            payment_intent = stripe.PaymentIntent.create(**kwargs)
        except Exception as e:
            if isinstance(e, BadRequestException):
                raise
            raise _translate_stripe_error(e)
        invoice.stripe_payment_intent_id = payment_intent.id
        self.db.commit()                        # saves the new id and releases the row lock
        self.db.refresh(invoice)
        self.audit.log(
            organization_id, created_by, BillingAuditAction.SEND, "Invoice", invoice_id,
            new_values={"stripe_payment_intent_id": payment_intent.id},
        )
        return {
            "payment_intent_id": payment_intent.id,
            "client_secret": payment_intent.client_secret,
            "publishable_key": resolve_stripe_setting("STRIPE_PUBLISHABLE_KEY", settings),
            "amount": str(balance),
            "currency": currency,
            "invoice_id": invoice_id,
        }

    @staticmethod
    def _payable_minor_units(invoice: Invoice, currency: str):
        """(balance, amount in minor units) to charge; refuses an amount below one minor unit."""
        balance = Decimal(str(invoice.balance_due if invoice.balance_due is not None else invoice.total_amount or 0))
        amount = _to_cents(balance, currency)
        if amount <= 0:
            raise BadRequestException("Invoice balance is below the minimum payable amount")
        return balance, amount

    def _lock_payable_invoice(self, organization_id: int, invoice_id: int) -> Invoice:
        """C2: lock the invoice row (SELECT ... FOR UPDATE) so two payment requests for one invoice run one after
        the other, and re-read it after the lock (the balance or stored attempts may have changed meanwhile).
        Nothing may commit between here and saving the new attempt id: a commit releases the lock."""
        from app.core.exceptions import NotFoundException

        invoice = (
            self.db.query(Invoice)
            .filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id)
            .populate_existing()
            .with_for_update()
            .one_or_none()
        )
        if invoice is None:
            raise NotFoundException("Invoice not found")
        self._validate_invoice_payable(invoice)
        return invoice

    def _single_payable_attempt(self, stripe, organization_id: int, invoice: Invoice, connected_account_id: str,
                                want: str, currency: str, amount_minor: int, stripe_customer_id: Optional[str]):
        """C2: the one shared step before a Checkout Session (want="session") or PaymentIntent (want="intent") is
        created or reused. It looks at BOTH stored attempts on the connected account, the session FIRST: Stripe does
        not let a session's own PaymentIntent be cancelled while unpaid ("you must expire the Checkout Session").

        - an open attempt of the requested type with this amount and currency is returned for reuse, but only after
          the other type is retired;
        - an open session is expired, an unpaid PaymentIntent cancelled; if that fails, refuse;
        - a processing attempt, or one complete but not recorded here, refuses;
        - succeeded and recorded, expired, cancelled or missing: continue;
        - anything that cannot be checked refuses. Never risk two payable attempts.
        Nothing is committed here; the caller holds the invoice row lock."""
        reusable_session = None
        session_intent_id = None
        session_id = invoice.stripe_checkout_session_id or None
        if session_id:
            try:
                session = stripe.checkout.Session.retrieve(session_id, stripe_account=connected_account_id)
            except Exception as exc:
                if getattr(exc, "code", None) != "resource_missing":
                    raise BadRequestException(
                        "We couldn't verify the existing checkout session. Please retry in a moment."
                    ) from exc
                session = None
                invoice.stripe_checkout_session_id = None     # saved with the next attempt id, never on its own
            if session is not None:
                status = getattr(session, "status", None)
                session_intent_id = _stripe_object_id(getattr(session, "payment_intent", None))
                if status == "open":
                    if (want == "session"
                            and getattr(session, "amount_total", None) == amount_minor
                            and str(getattr(session, "currency", "")).lower() == currency):
                        reusable_session = session
                    else:
                        # Another type is wanted, or the balance or currency changed since it was created.
                        try:
                            stripe.checkout.Session.expire(session.id, stripe_account=connected_account_id)
                        except Exception as exc:
                            raise BadRequestException(
                                "We couldn't safely replace the existing checkout session. Please retry in a moment."
                            ) from exc
                elif status == "complete":
                    # Stripe: "Payment processing may still be in progress". Continue only once it is recorded here.
                    if not (session_intent_id and self._intent_recorded(organization_id, session_intent_id)):
                        raise BadRequestException(self._PROCESSING_MESSAGE)
                elif status != "expired":
                    raise BadRequestException(
                        "We couldn't verify the existing checkout session. Please retry in a moment."
                    )

        intent_id = invoice.stripe_payment_intent_id or None
        reusable_intent = None
        if intent_id:
            session_owned = bool(session_intent_id) and intent_id == session_intent_id
            if not (session_owned and reusable_session is not None):     # the reused session's own attempt stays
                # Read AFTER the session was dealt with: expiring a session ends its PaymentIntent too.
                reusable_intent = self._reuse_or_retire_payment_intent(
                    stripe, organization_id, invoice, intent_id, connected_account_id, currency, amount_minor,
                    stripe_customer_id, may_reuse=(want == "intent" and not session_owned),
                    may_cancel=not session_owned,
                )
        return reusable_session if want == "session" else reusable_intent

    def _intent_recorded(self, organization_id: int, payment_intent_id: str) -> bool:
        return (
            self.db.query(Payment.id)
            .filter(Payment.organization_id == organization_id, Payment.stripe_payment_intent_id == payment_intent_id)
            .first()
            is not None
        )

    _UNPAID_INTENT_STATUSES = ("requires_payment_method", "requires_confirmation", "requires_action")

    @staticmethod
    def _payment_intent_key(organization_id: int, invoice_id: int, currency: str, amount_minor: int,
                            payment_method_id: Optional[str], previous_intent_id: Optional[str]) -> str:
        """B4: idempotency key of one payment attempt. The variable part is hashed: short, and it carries no
        payment method id or other identifier in clear."""
        import hashlib

        material = "|".join([str(currency).lower(), str(int(amount_minor)), payment_method_id or "",
                             previous_intent_id or "first"])
        return f"pi-{organization_id}-{invoice_id}-{hashlib.sha256(material.encode()).hexdigest()[:32]}"

    def _reuse_or_retire_payment_intent(self, stripe, organization_id: int, invoice: Invoice, previous_id: str,
                                        connected_account_id: str, currency: str, amount_minor: int,
                                        stripe_customer_id: Optional[str], *, may_reuse: bool = True,
                                        may_cancel: bool = True):
        """B4: the stored attempt, returned when it can still be paid for exactly this amount; otherwise retired
        (cancelled) or refused so that two payable attempts never exist. Returns the reusable PaymentIntent or None
        (create a new one).

        C2: may_reuse is False when a Checkout Session is wanted. may_cancel is False for a Checkout Session's own
        PaymentIntent: Stripe does not allow cancelling it, and once its session has expired it cannot be paid
        ("You can't confirm or cancel the PaymentIntent for a Checkout Session"), so an unpaid one is left as it is."""
        try:
            existing = stripe.PaymentIntent.retrieve(previous_id, stripe_account=connected_account_id)
        except Exception as exc:
            if getattr(exc, "code", None) == "resource_missing":
                return None
            raise BadRequestException(
                "We couldn't verify the existing payment attempt. Please retry in a moment."
            ) from exc
        status = getattr(existing, "status", None)
        if status in self._UNPAID_INTENT_STATUSES:
            existing_customer = getattr(existing, "customer", None)
            existing_customer = getattr(existing_customer, "id", existing_customer)
            if (may_reuse
                    and getattr(existing, "amount", None) == amount_minor
                    and str(getattr(existing, "currency", "")).lower() == currency
                    and existing_customer == stripe_customer_id):
                return existing
            if not may_cancel:
                return None
            try:
                stripe.PaymentIntent.cancel(previous_id, stripe_account=connected_account_id)
            except Exception as exc:
                raise BadRequestException(
                    "We couldn't safely replace the existing payment attempt. Please retry in a moment."
                ) from exc
            return None
        if status in ("processing", "requires_capture"):
            raise BadRequestException(
                "This invoice payment is already processing. Refresh the invoice in a few moments."
            )
        if status == "succeeded":
            if not self._intent_recorded(organization_id, previous_id):
                raise BadRequestException("Payment received for this invoice. Refresh it shortly.")
            return None
        if status == "canceled":
            return None
        raise BadRequestException("We couldn't verify the existing payment attempt. Please retry in a moment.")

    def list_payment_methods(self, organization_id: int, customer_id: int) -> Dict[str, Any]:
        # R3 follow-up 3: the customer is looked up (organization-scoped, 404 when it is another tenant's or does
        # not exist) BEFORE anything about the Stripe connection is checked, so a foreign id is never a 400.
        customer = self.customer_service.get_customer(customer_id, organization_id)
        connected_account_id = self._connected_account_id(organization_id)
        stripe = _stripe_module()
        if not customer.stripe_customer_id:
            return {"customer_id": customer_id, "stripe_customer_id": None, "payment_methods": []}
        try:
            methods = stripe.PaymentMethod.list(
                customer=customer.stripe_customer_id,
                type="card",
                stripe_account=connected_account_id,
            )
        except Exception as e:
            raise _translate_stripe_error(e)
        return {
            "customer_id": customer_id,
            "stripe_customer_id": customer.stripe_customer_id,
            "payment_methods": [
                {
                    "id": m.id,
                    "type": m.type,
                    "card_brand": (m.card or {}).get("brand"),
                    "last4": (m.card or {}).get("last4"),
                    "exp_month": (m.card or {}).get("exp_month"),
                    "exp_year": (m.card or {}).get("exp_year"),
                }
                for m in methods.data
            ],
        }

    # ── Subscriptions ──────────────────────────────────────────────────────

    def create_stripe_subscription(
        self,
        organization_id: int,
        subscription_id: int,
        price_id: Optional[str] = None,
        created_by: Optional[int] = None,
    ) -> Dict[str, Any]:
        connected_account_id = self._connected_account_id(organization_id)
        stripe = _stripe_module()
        sub = self.subscription_service.get_subscription(subscription_id, organization_id)
        if sub.stripe_subscription_id:
            raise BadRequestException(
                f"Subscription already linked to Stripe ({sub.stripe_subscription_id})"
            )
        price_id = price_id or sub.stripe_price_id
        if not price_id:
            raise BadRequestException(
                "A Stripe price_id is required. Pass price_id or set subscription.stripe_price_id first."
            )
        customer = self.ensure_customer(organization_id, sub.customer_id, created_by)
        plan = sub.plan
        params: Dict[str, Any] = {
            "customer": customer.stripe_customer_id,
            "items": [{"price": price_id, "quantity": max(int(sub.quantity or 1), 1)}],
            "metadata": {
                "organization_id": str(organization_id),
                "subscription_id": str(subscription_id),
                "subscription_number": sub.subscription_number,
            },
            # Deterministic per business identity — a retried link attempt
            # re-attaches the SAME Stripe subscription instead of creating a
            # second billing relationship.
            "idempotency_key": f"sub-{organization_id}-{subscription_id}",
            "stripe_account": connected_account_id,
        }
        if plan and getattr(plan, "trial_days", 0) and not sub.trial_end_date:
            params["trial_period_days"] = int(plan.trial_days)
        elif sub.trial_end_date:
            params["trial_end"] = int(sub.trial_end_date.timestamp()) if hasattr(sub.trial_end_date, "timestamp") else int(datetime.combine(sub.trial_end_date, datetime.min.time()).timestamp())
        try:
            stripe_sub = stripe.Subscription.create(**params)
        except Exception as e:
            if isinstance(e, BadRequestException):
                raise
            raise _translate_stripe_error(e)
        sub.stripe_subscription_id = stripe_sub.id
        sub.stripe_price_id = price_id
        sub.cancel_at_period_end = False
        self.db.commit()
        self.db.refresh(sub)
        self.db.add(SubscriptionEvent(
            organization_id=organization_id,
            subscription_id=sub.id,
            event_type="stripe_subscription_created",
            old_value=None,
            new_value={"stripe_subscription_id": stripe_sub.id, "stripe_price_id": price_id},
            created_by=created_by,
        ))
        self.db.commit()
        self.audit.log(
            organization_id, created_by, BillingAuditAction.UPDATE, "Subscription", sub.id,
            new_values={"stripe_subscription_id": stripe_sub.id, "stripe_price_id": price_id},
        )
        return {
            "stripe_subscription_id": stripe_sub.id,
            "status": stripe_sub.status,
            "current_period_start": stripe_sub.current_period_start,
            "current_period_end": stripe_sub.current_period_end,
            "cancel_at_period_end": stripe_sub.cancel_at_period_end,
        }

    def cancel_stripe_subscription(
        self,
        organization_id: int,
        subscription_id: int,
        cancel_at_period_end: bool = True,
        updated_by: Optional[int] = None,
    ) -> Dict[str, Any]:
        connected_account_id = self._connected_account_id(organization_id)
        stripe = _stripe_module()
        sub = self.subscription_service.get_subscription(subscription_id, organization_id)
        if not sub.stripe_subscription_id:
            raise BadRequestException("Subscription is not linked to a Stripe subscription")
        try:
            if cancel_at_period_end:
                # Cancel-at-period-end and deletion are naturally idempotent
                # Stripe-side (repeating them converges to the same state), so
                # no explicit idempotency key is required — only the routing
                # header matters here.
                stripe_sub = stripe.Subscription.modify(
                    sub.stripe_subscription_id, cancel_at_period_end=True,
                    stripe_account=connected_account_id,
                )
            else:
                stripe_sub = stripe.Subscription.delete(
                    sub.stripe_subscription_id,
                    stripe_account=connected_account_id,
                )
        except Exception as e:
            if isinstance(e, BadRequestException):
                raise
            raise _translate_stripe_error(e)
        sub.cancel_at_period_end = True
        sub.stripe_cancel_at = utc_now_naive()
        if not cancel_at_period_end:
            sub.status = BillingSubscriptionStatus.CANCELLED
        self.db.commit()
        self.db.refresh(sub)
        self.db.add(SubscriptionEvent(
            organization_id=organization_id,
            subscription_id=sub.id,
            event_type="stripe_subscription_cancelled",
            old_value=None,
            new_value={
                "stripe_subscription_id": sub.stripe_subscription_id,
                "cancel_at_period_end": cancel_at_period_end,
                "stripe_status": stripe_sub.status,
            },
            created_by=updated_by,
        ))
        self.db.commit()
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.CANCEL, "Subscription", sub.id,
            new_values={"cancel_at_period_end": cancel_at_period_end, "stripe_status": stripe_sub.status},
        )
        return {
            "stripe_subscription_id": sub.stripe_subscription_id,
            "status": stripe_sub.status,
            "cancel_at_period_end": cancel_at_period_end,
        }

    # ── Refunds (outbound) ─────────────────────────────────────────────────

    def create_stripe_refund(self, organization_id: int, refund_id: int, updated_by: Optional[int] = None) -> Dict[str, Any]:
        stripe = _stripe_module()
        refund = self.refund_service.get_refund(refund_id, organization_id)
        if refund.status not in (RefundStatus.APPROVED, RefundStatus.PROCESSING):
            raise BadRequestException(
                f"Only approved or processing refunds can be pushed to Stripe (current: {refund.status.value})"
            )
        if refund.gateway_refund_id:
            return {
                "refund_id": refund_id,
                "gateway_refund_id": refund.gateway_refund_id,
                "status": refund.status.value,
                "already_submitted": True,
            }
        payment = None
        if refund.payment_id:
            payment = self.payment_service.get_payment(refund.payment_id, organization_id)
        if payment is None:
            raise BadRequestException("Refund is not linked to a payment")
        # Cross-tenant guard (defense in depth): the refund must belong to the
        # SAME organization as the caller AND the underlying payment.  The
        # org-scoped get_refund/get_payment lookups above already enforce
        # this; the explicit assert below makes it impossible to bypass by
        # future refactoring.
        if payment.organization_id != organization_id or refund.organization_id != organization_id:
            raise BadRequestException("Refund and payment do not belong to this organization")
        payment_intent_id = payment.stripe_payment_intent_id
        if not payment_intent_id:
            raise BadRequestException("Refund is not linked to a Stripe payment intent")
        # Route against the connected account that owns the ORIGINAL PAYMENT
        # — refunds always execute in the merchant context of the charge.
        connected_account_id = self._connected_account_id(organization_id)
        try:
            created = stripe.Refund.create(
                payment_intent=payment_intent_id,
                amount=_to_cents(refund.amount, payment.currency),
                metadata={"organization_id": str(organization_id), "refund_id": str(refund_id)},
                # Deterministic per business identity: a retried push re-uses
                # the same key so a timeout/re-run can never create a SECOND
                # refund for the same local Refund row.
                idempotency_key=f"rf-{organization_id}-{refund_id}",
                stripe_account=connected_account_id,
            )
        except Exception as e:
            if isinstance(e, BadRequestException):
                raise
            raise _translate_stripe_error(e)
        refund.gateway_refund_id = created.id
        self.refund_service.process_refund(
            refund_id, organization_id, updated_by, gateway_refund_id=created.id,
        )
        return {
            "refund_id": refund_id,
            "gateway_refund_id": created.id,
            "status": created.status,
            "amount": str(refund.amount),
        }

    # ── Webhooks: durable inbox ────────────────────────────────────────────
    #
    # stripe_events is the inbox. A delivery is verified (signature, livemode),
    # stored (status "received") and acknowledged; processing happens in a
    # worker (run_inbox_worker, scheduled, plus an immediate background kick
    # from the router). States: received -> processing -> processed | failed
    # (retry at next_attempt_at with backoff) -> dead_letter after
    # INBOX_MAX_ATTEMPTS. Ordering is never assumed: handlers act on the
    # object's current state and never move a payment/refund backwards.

    INBOX_MAX_ATTEMPTS = 5
    INBOX_LEASE_SECONDS = 600

    @staticmethod
    def _backoff_seconds(attempts: int) -> int:
        return min(3600, 30 * (2 ** max(0, attempts - 1)))

    def _verify_event(self, payload: bytes, signature: str) -> Dict[str, Any]:
        def _text(name):                       # a configured secret is a non-empty string, nothing else
            value = resolve_stripe_setting(name, settings)
            return value if isinstance(value, str) else ""

        platform_secret = _text("STRIPE_WEBHOOK_SECRET")
        connect_secret = _text("STRIPE_WEBHOOK_CONNECT_SECRET")
        if not platform_secret and not connect_secret:
            raise BadRequestException("Stripe webhooks are not configured (STRIPE_WEBHOOK_SECRET)")
        tolerance = getattr(settings, "STRIPE_WEBHOOK_TOLERANCE_SECONDS", 300)
        tolerance = tolerance if isinstance(tolerance, int) and not isinstance(tolerance, bool) and tolerance > 0 else 300
        stripe = _stripe_module()
        event, matched, last_error = None, None, None
        # Verified on the raw body with the official SDK and a bounded timestamp tolerance (replay window).
        for name, secret in (("platform", platform_secret), ("connect", connect_secret)):
            if not secret:
                continue
            try:
                event = stripe.Webhook.construct_event(payload, signature, secret, tolerance=tolerance)
                matched = name
                break
            except Exception as e:
                last_error = e
        if event is None:
            raise BadRequestException(f"Invalid Stripe webhook signature: {last_error}")

        # stripe>=10 SDK: Event is a StripeObject exposing __getitem__ but
        # NOT .get() -- converting to a plain dict up front keeps every
        # downstream .get() call below correct regardless of installed SDK
        # version (Phase 4.1 remediation: this crashed with AttributeError
        # on every real webhook call before test coverage caught it).
        event = event.to_dict() if hasattr(event, "to_dict") else event
        # Separate destinations (spec 05 s5): with a Connect secret configured, which secret signed the event must
        # agree with the event's own shape. A platform-signed event never carries a connected account; a
        # Connect-signed event always does. A mismatch is a misconfigured or hostile destination: refused, not stored.
        if connect_secret and platform_secret:
            has_account = bool(event.get("account"))
            if (matched == "platform" and has_account) or (matched == "connect" and not has_account):
                logger.warning("[stripe] Rejected event %s: signed by the %s destination secret but %s an account",
                               event.get("id"), matched, "carries" if has_account else "has no")
                raise BadRequestException("Stripe event does not match the destination that signed it")
        # P04: a test-mode event must never act in live and vice versa. Stripe
        # always sends livemode on a real event; an event that states a mode
        # different from this environment is refused (and not stored).
        if event.get("livemode") is not None:
            if bool(event["livemode"]) != (_resolve_environment() == IntegrationEnvironment.LIVE):
                logger.warning("[stripe] Rejected event %s: livemode does not match environment", event.get("id"))
                raise BadRequestException("Stripe event livemode does not match this environment")
        return event

    def _inbox_lookup(self, event_id: str, event_account: Optional[str], environment):
        return self.db.query(StripeEvent).filter(
            StripeEvent.provider == "stripe",
            (StripeEvent.environment == environment) | (StripeEvent.environment.is_(None)),  # NULL: pre-inbox rows
            StripeEvent.account_key == (event_account or "platform"),
            StripeEvent.event_id == event_id,
        ).first()

    def _resolve_event_org(self, event: Dict[str, Any], environment) -> Optional[int]:
        """Tenant for an event. A Connect event (event.account set) resolves ONLY through the connected-account map
        for this environment; metadata is never allowed to name the tenant for it (spec 05 s5: never resolve the
        tenant from metadata alone). A platform event (no account) may use the metadata organization_id."""
        data_object = (event.get("data") or {}).get("object") or {}
        event_account = event.get("account") or None
        if event_account:
            mapped = (
                self.db.query(StripeConnectedAccount)
                .filter(
                    StripeConnectedAccount.connected_account_id == event_account,
                    StripeConnectedAccount.environment == environment,
                )
                .first()
            )
            return mapped.organization_id if mapped is not None else None
        return self._extract_org_id(data_object)

    def _quarantine_reason(self, event: Dict[str, Any], org_id: Optional[int]) -> Optional[str]:
        """Why an event must not run a handler, or None: a connected account that is not mapped to a tenant in this
        environment. (Metadata that names another tenant is simply ignored for a Connect event: the account map is
        the only authority, so the event runs for the mapped tenant or not at all.)"""
        if event.get("account") and org_id is None:
            return "Connected account is not mapped to a tenant in this environment"
        return None

    def _store_event(self, event: Dict[str, Any]):
        """Insert the inbox row. Returns (row, created). A duplicate delivery
        (same provider, environment, account, event id) returns the existing row."""
        event_id = event.get("id")
        event_account = event.get("account") or None
        environment = _resolve_environment()
        existing = self._inbox_lookup(event_id, event_account, environment)
        if existing is not None:
            return existing, False
        org_id = self._resolve_event_org(event, environment)
        quarantine = self._quarantine_reason(event, org_id)
        row = StripeEvent(
            provider="stripe",
            event_id=event_id,
            event_type=event.get("type"),
            organization_id=org_id,
            status="quarantined" if quarantine else "received",
            error=quarantine,
            payload=event,
            connected_account_id=event_account,
            account_key=event_account or "platform",
            environment=environment,
            livemode=event.get("livemode"),
            processing_attempts=1,
            # SEC-3: correlation_id == event_id (an operator's lookup key).
            correlation_id=event_id,
        )
        self.db.add(row)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return self._inbox_lookup(event_id, event_account, environment), False
        return row, True

    def receive_webhook(self, payload: bytes, signature: str) -> Dict[str, Any]:
        """Verify, persist, acknowledge. Never runs a handler."""
        event = self._verify_event(payload, signature)
        row, created = self._store_event(event)
        return {
            "received": True,
            "duplicate": not created,
            "type": event.get("type"),
            "status": row.status,
            "event_id": row.event_id,
            "inbox_id": row.id,
        }

    def handle_webhook(self, payload: bytes, signature: str) -> Dict[str, Any]:
        """Synchronous receive + process (kept for callers/tests that want the
        handler outcome inline). The HTTP route uses receive_webhook."""
        return self._process_verified_event(self._verify_event(payload, signature))

    def replay_failed_event(self, event_id: str, organization_id: int) -> Dict[str, Any]:
        """Tenant-triggered re-drive of ONE `failed` row of the caller's own
        organization (organization_id comes from the authenticated caller).
        Dead-lettered rows are replayed only by the platform (replay_inbox_event)."""
        candidates = self.db.query(StripeEvent).filter(StripeEvent.event_id == event_id).all()
        if not candidates:
            raise BadRequestException(f"Stripe event {event_id} not found")
        row = next((r for r in candidates if r.organization_id == organization_id), None)
        if row is None:
            raise BadRequestException("Stripe event does not belong to this organization")
        if row.status != "failed":
            raise BadRequestException(
                f"Only a 'failed' event can be replayed (current status: {row.status})"
            )
        if not row.payload:
            raise BadRequestException("Stored event payload is missing; cannot replay")
        _stripe_module()
        return self._process_verified_event(row.payload)

    def replay_inbox_event(self, inbox_id: int, actor_id: int) -> Dict[str, Any]:
        """Platform replay of a failed / dead-letter row (the caller's
        capability is checked by the router). Audit entry written."""
        from app.modules.super_admin.audit_service import PlatformAuditService
        from app.modules.super_admin.models import PlatformAuditAction

        row = self.db.query(StripeEvent).filter(StripeEvent.id == inbox_id).first()
        if row is None:
            raise BadRequestException("Webhook inbox event not found")
        if row.status not in ("failed", "dead_letter", "quarantined"):
            raise BadRequestException(
                f"Only a failed, dead-letter or quarantined event can be replayed (current status: {row.status})"
            )
        if not row.payload:
            raise BadRequestException("Stored event payload is missing; cannot replay")
        previous = row.status
        if previous == "quarantined":
            # The account map may have been fixed since: resolve again, and stay quarantined if it still disagrees.
            env = row.environment or _resolve_environment()
            org_id = self._resolve_event_org(row.payload, env)
            reason = self._quarantine_reason(row.payload, org_id)
            row.organization_id = org_id
            if reason:
                row.error = reason
                row.replayed_by = actor_id
                row.replayed_at = utc_now_naive()
                self._audit_replay(row, actor_id, previous, outcome="still_quarantined")
                self.db.commit()
                return {"status": "quarantined"}
        row.status = "received"
        row.next_attempt_at = None
        row.dead_lettered_at = None
        row.processing_attempts = 1
        row.error = None
        row.replayed_by = actor_id
        row.replayed_at = utc_now_naive()
        self._audit_replay(row, actor_id, previous)
        self.db.commit()
        return self.process_inbox_row(row.id) or {"status": row.status}

    def _audit_replay(self, row, actor_id: int, previous: str, outcome: Optional[str] = None) -> None:
        from app.modules.super_admin.audit_service import PlatformAuditService
        from app.modules.super_admin.models import PlatformAuditAction

        meta = {"event_id": row.event_id, "event_type": row.event_type, "previous_status": previous}
        if outcome:
            meta["outcome"] = outcome
        PlatformAuditService(self.db).log_no_commit(
            actor_id=actor_id, action=PlatformAuditAction.WEBHOOK_REPLAYED, entity_type="stripe_event",
            entity_id=row.id, metadata=meta,
        )

    def _claim_row(self, row_id: int) -> Optional[StripeEvent]:
        """Atomically move a due row to `processing` with a lease; None if
        another worker claimed it or it is not due."""
        now = utc_now_naive()
        row = self.db.query(StripeEvent).filter(StripeEvent.id == row_id).first()
        if row is None:
            return None
        prior = row.status
        due = prior in ("received", "failed") or (prior == "processing" and row.next_attempt_at is not None)
        if not due:
            return None
        attempts = row.processing_attempts or 1
        claimed = (
            self.db.query(StripeEvent)
            .filter(
                StripeEvent.id == row_id,
                StripeEvent.status == prior,
                StripeEvent.processing_attempts == attempts,
            )
            .update(
                {
                    "status": "processing",
                    "next_attempt_at": now + timedelta(seconds=self.INBOX_LEASE_SECONDS),
                    "processing_attempts": attempts + (1 if prior != "received" else 0),
                },
                synchronize_session=False,
            )
        )
        self.db.commit()
        if claimed != 1:
            return None
        self.db.expire_all()
        return self.db.query(StripeEvent).filter(StripeEvent.id == row_id).first()

    def process_inbox_row(self, row_id: int) -> Optional[Dict[str, Any]]:
        """Claim and run one inbox row. Returns the outcome, or None when the
        row was not claimable (already processed / owned by another worker)."""
        row = self._claim_row(row_id)
        if row is None:
            return None
        return self._run_row(row)

    def run_inbox_worker(self, limit: int = 50) -> Dict[str, int]:
        """Process due rows: received, failed with next_attempt_at reached, and
        processing rows whose lease expired (a crashed worker)."""
        now = utc_now_naive()
        ids = [
            r.id for r in self.db.query(StripeEvent.id)
            .filter(
                (StripeEvent.status == "received")
                | (
                    StripeEvent.status.in_(("failed", "processing"))
                    & (StripeEvent.next_attempt_at <= now)
                )
            )
            .order_by(StripeEvent.id)
            .limit(limit)
            .all()
        ]
        counts = {"claimed": 0, "processed": 0, "failed": 0, "dead_letter": 0}
        for rid in ids:
            out = self.process_inbox_row(rid)
            if out is None:
                continue
            counts["claimed"] += 1
            if out["status"] in counts:
                counts[out["status"]] += 1
        return counts

    def _process_verified_event(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Store (or find) + process inline for an already-verified event.
        A redelivery of a `failed` row genuinely re-runs the handler (WEB-2);
        any other existing row is an idempotent duplicate."""
        event_type = event.get("type")
        row, created = self._store_event(event)
        if not created:
            if row.status in ("failed", "received"):
                if row.status == "failed":
                    row.processing_attempts = (row.processing_attempts or 0) + 1
                row.status = "processing"
                row.error = None
                self.db.commit()
            else:
                return {
                    "received": True,
                    "idempotent": True,
                    "type": event_type,
                    "status": row.status,
                    "processing_attempts": row.processing_attempts,
                }
        else:
            if row.status == "quarantined":            # unknown/mismatched tenant: no handler, visible in the inbox
                return {"received": True, "quarantined": True, "type": event_type, "status": "quarantined",
                        "event_id": row.event_id, "error": row.error}
            row.status = "processing"
            self.db.commit()
        return self._run_row(row)

    def _run_row(self, row: StripeEvent) -> Dict[str, Any]:
        event = row.payload or {}
        event_id = row.event_id
        event_type = row.event_type
        event_account = row.connected_account_id
        org_id = row.organization_id
        data_object = (event.get("data") or {}).get("object") or {}
        handler = self._handlers().get(event_type)
        if handler is None:
            return self._finalize_event(event_id, org_id, "processed", None, None, event_type, event_account)
        try:
            result = handler(data_object, org_id, event_account)
        except PaymentHold as hold:
            # B1: stored safely and acknowledged; quarantined (never `failed`, so it is not retried into a dead
            # letter) and a person is alerted. An operator replay reaches the same hold again.
            self.db.rollback()
            logger.warning("[stripe] Webhook %s (%s) held: %s", event_id, event_type, hold.reason)
            self._report_payment_hold_attention(org_id, event_id, event_type, hold)
            return self._finalize_event(event_id, org_id, "quarantined", {"action": "held", "reason": hold.reason},
                                        hold.reason, event_type, event_account)
        except Exception as e:
            logger.exception("[stripe] Webhook %s (%s) handler failed", event_id, event_type)
            self.db.rollback()
            return self._finalize_event(event_id, org_id, "failed", None, str(e), event_type, event_account)
        return self._finalize_event(event_id, org_id, "processed", result, None, event_type, event_account)

    def _finalize_event(
        self,
        event_id: str,
        organization_id: Optional[int],
        status: str,
        result: Optional[Any],
        error: Optional[str],
        event_type: Optional[str] = None,
        event_account: Optional[str] = None,
    ) -> Dict[str, Any]:
        env = _resolve_environment()
        row = (
            self.db.query(StripeEvent)
            .filter(
                StripeEvent.event_id == event_id,
                StripeEvent.account_key == (event_account or "platform"),
                (StripeEvent.environment == env) | (StripeEvent.environment.is_(None)),
            )
            .first()
        )
        if row:
            if status == "failed":
                if (row.processing_attempts or 1) >= self.INBOX_MAX_ATTEMPTS:
                    status = "dead_letter"
                    row.dead_lettered_at = utc_now_naive()
                    row.next_attempt_at = None
                else:
                    row.next_attempt_at = utc_now_naive() + timedelta(
                        seconds=self._backoff_seconds(row.processing_attempts or 1)
                    )
            else:
                row.next_attempt_at = None
            row.status = status
            row.organization_id = organization_id or row.organization_id
            row.error = error
            row.connected_account_id = event_account or row.connected_account_id
            row.environment = env
            # SEC-3 backfill: legacy rows created before correlation_id existed
            # (or any row that somehow still lacks it) get it set here too, so
            # every row this code touches ends up with a lookup key.
            row.correlation_id = row.correlation_id or event_id
            try:
                self.db.commit()
            except Exception:
                self.db.rollback()
        return {
            "received": True,
            "type": event_type,
            "status": status,
            "result": result,
            "error": error,
            # SEC-3: an operator can grep `stripe_events` by this.
            "event_id": event_id,
        }

    @staticmethod
    def _extract_org_id(data_object: Optional[Dict[str, Any]]) -> Optional[int]:
        if not data_object:
            return None
        metadata = data_object.get("metadata") or {}
        raw = metadata.get("organization_id") or data_object.get("organization_id")
        if raw:
            try:
                return int(raw)
            except (TypeError, ValueError):
                return None
        return None

    def _handlers(self) -> Dict[str, Any]:
        return {
            "checkout.session.completed": self._handle_checkout_session_completed,
            "checkout.session.expired": self._noop_handler,
            "payment_intent.succeeded": self._handle_payment_intent_succeeded,
            "payment_intent.payment_failed": self._handle_payment_intent_payment_failed,
            "payment_intent.canceled": self._noop_handler,
            "payment_intent.processing": self._handle_payment_intent_processing,
            "checkout.session.async_payment_succeeded": self._handle_checkout_session_completed,
            "checkout.session.async_payment_failed": self._handle_checkout_async_payment_failed,
            "refund.created": self._handle_refund_created,
            "refund.failed": self._handle_refund_failed,
            "account.application.deauthorized": self._handle_application_deauthorized,
            "invoice.paid": self._handle_invoice_paid,
            "invoice.payment_failed": self._handle_invoice_payment_failed,
            "customer.subscription.created": self._handle_customer_subscription_updated,
            "customer.subscription.updated": self._handle_customer_subscription_updated,
            "customer.subscription.deleted": self._handle_customer_subscription_deleted,
            "charge.refunded": self._handle_charge_refunded,
            "refund.updated": self._handle_refund_updated,
            # Dispute / chargeback events (Phase B — Plane 2 only)
            "charge.dispute.created": self._handle_dispute_event,
            "charge.dispute.updated": self._handle_dispute_event,
            "charge.dispute.closed": self._handle_dispute_event,
            # CON-3: Connect account state changes push the authoritative
            # charges/payouts/requirements flags to us — without this handler
            # a restricted or disabled tenant account would keep accepting
            # payments until someone clicked "sync" manually.
            "account.updated": self._handle_account_updated,
            # R2-5: payouts of a connected account update the payout reconciliation
            "payout.paid": self._handle_payout_paid,
            "payout.failed": self._handle_payout_failed,
        }

    def _payout_account_client(self):
        """None = the live client, built lazily by the service (tests override this hook)."""
        return None

    def _handle_payout_paid(
        self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.modules.billing.services.stripe_account_link_service import StripeAccountLinkService
        return StripeAccountLinkService(self.db, self._payout_account_client()).apply_payout_event(
            event_account, data_object, failed=False)

    def _handle_payout_failed(
        self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.modules.billing.services.stripe_account_link_service import StripeAccountLinkService
        return StripeAccountLinkService(self.db, self._payout_account_client()).apply_payout_event(
            event_account, data_object, failed=True)

    @staticmethod
    def _noop_handler(
        data_object: Optional[Dict[str, Any]],
        organization_id: Optional[int],
        event_account: Optional[str] = None,
    ) -> Dict[str, Any]:
        return {"action": "none"}

    def _handle_account_updated(
        self,
        data_object: Dict[str, Any],
        organization_id: Optional[int],
        event_account: Optional[str] = None,
    ) -> Dict[str, Any]:
        """CON-3: sync the local StripeConnectedAccount row from an
        `account.updated` Connect event.  Tenant resolution is via the event's
        connected_account_id (trusted DB map), never via caller input."""
        acct_id = data_object.get("id")
        if not acct_id:
            return {"action": "ignored", "reason": "no account id"}
        row = (
            self.db.query(StripeConnectedAccount)
            .filter(
                StripeConnectedAccount.connected_account_id == acct_id,
                StripeConnectedAccount.environment == _resolve_environment(),
            )
            .first()
        )
        if row is None:
            # Not a tenant connection we track (e.g. the platform account's own
            # account.updated) — nothing local to update.
            return {"action": "ignored", "reason": "no matching local connection"}
        if row.status == IntegrationConnectionStatus.DISCONNECTED and row.disabled_reason == DEAUTHORIZED_REASON:
            # An older account.updated arriving after the deauthorization must
            # not re-enable payments; only a fresh OAuth connection does.
            return {"action": "ignored", "reason": "connection deauthorized"}
        status = _derive_status(data_object)
        now = utc_now_naive()
        row.charges_enabled = bool(data_object.get("charges_enabled"))
        row.payouts_enabled = bool(data_object.get("payouts_enabled"))
        row.details_submitted = bool(data_object.get("details_submitted"))
        row.capabilities = data_object.get("capabilities")
        row.requirements_currently_due = (data_object.get("requirements") or {}).get("currently_due")
        row.disabled_reason = (data_object.get("requirements") or {}).get("disabled_reason")
        row.country = data_object.get("country") or row.country
        row.default_currency = (data_object.get("default_currency") or "").upper() or row.default_currency
        row.status = status
        row.last_synced_at = now
        if status == IntegrationConnectionStatus.ACTIVE and not row.connected_at:
            row.connected_at = now
        try:
            self.db.commit()
            self.db.refresh(row)
        except Exception:
            self.db.rollback()
            raise
        logger.info(
            "[stripe] account.updated synced connection %s → status=%s",
            acct_id, status.value,
        )
        return {"action": "connection_synced", "connection_id": row.id, "status": status.value}

    # ── P0-8 handlers ──────────────────────────────────────────────────────

    def _handle_application_deauthorized(
        self,
        data_object: Dict[str, Any],
        organization_id: Optional[int],
        event_account: Optional[str] = None,
    ) -> Dict[str, Any]:
        """The tenant revoked Zoiko's access from the Stripe dashboard. Stop new
        online payments for that tenant at once: the connection becomes
        DISCONNECTED with charges disabled, so resolve_connected_account (used
        by every payment path) refuses before any Stripe call."""
        if not event_account:
            return {"action": "ignored", "reason": "no connected account on event"}
        row = (
            self.db.query(StripeConnectedAccount)
            .filter(
                StripeConnectedAccount.connected_account_id == event_account,
                StripeConnectedAccount.environment == _resolve_environment(),
            )
            .first()
        )
        if row is None:
            return {"action": "ignored", "reason": "no matching local connection"}
        row.status = IntegrationConnectionStatus.DISCONNECTED
        row.charges_enabled = False
        row.payouts_enabled = False
        row.disabled_reason = DEAUTHORIZED_REASON
        row.disconnected_at = utc_now_naive()
        self.db.commit()
        logger.warning("[stripe] application deauthorized for connection %s (org %s)", row.id, row.organization_id)
        return {"action": "connection_deauthorized", "connection_id": row.id}

    def _handle_payment_intent_processing(
        self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Async methods (ACH, SEPA): money is in flight. Only a PENDING payment
        moves to PROCESSING; a later state (cleared/failed) is never walked back,
        so an out-of-order delivery is harmless."""
        payment = self._find_payment_by_intent(organization_id, data_object.get("id"))
        if payment is None:
            return {"action": "ignored", "reason": "no matching local payment"}
        if payment.status != PaymentStatus.PENDING:
            return {"action": "skipped", "reason": f"status={payment.status.value}"}
        self.payment_service.update_payment_status(
            payment.id, payment.organization_id, PaymentStatus.PROCESSING, SYSTEM_ACTOR,
        )
        return {"action": "payment_processing", "payment_id": payment.id}

    def _handle_checkout_async_payment_failed(
        self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None,
    ) -> Dict[str, Any]:
        payment = self._find_payment_by_intent(organization_id, data_object.get("payment_intent"))
        if payment is None:
            return {"action": "ignored", "reason": "no matching local payment"}
        if payment.status in (PaymentStatus.CLEARED, PaymentStatus.REFUNDED, PaymentStatus.FAILED):
            return {"action": "skipped", "reason": f"status={payment.status.value}"}
        try:
            self.payment_service.update_payment_status(
                payment.id, payment.organization_id, PaymentStatus.FAILED, SYSTEM_ACTOR,
                failure_reason="Asynchronous payment failed", failure_code="async_payment_failed",
            )
        except BadRequestException:
            return {"action": "skipped", "reason": f"status={payment.status.value}"}
        return {"action": "payment_failed", "payment_id": payment.id}

    def _handle_refund_created(
        self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None,
    ) -> Dict[str, Any]:
        """refund.created: a succeeded refund is recorded exactly like
        refund.updated; a pending one is only acknowledged (the final state
        arrives on refund.updated / refund.failed)."""
        if data_object.get("status") == "succeeded":
            return self._handle_refund_updated(data_object, organization_id, event_account)
        return {"action": "acknowledged", "refund_id": data_object.get("id"), "status": data_object.get("status")}

    def _handle_refund_failed(
        self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None,
    ) -> Dict[str, Any]:
        refund_id = data_object.get("id")
        if not refund_id or organization_id is None:
            return {"action": "ignored", "reason": "no refund id or tenant"}
        refund = self.db.query(Refund).filter(
            Refund.gateway_refund_id == refund_id,
            Refund.organization_id == organization_id,
        ).first()
        if refund is None:
            return {"action": "ignored", "reason": "no matching local refund"}
        if refund.status == RefundStatus.FAILED:
            return {"action": "already_recorded", "refund_id": refund_id}
        if refund.status == RefundStatus.COMPLETED:
            # Money already reversed locally; moving it backwards automatically
            # is a financial decision. Leave the row and surface it.
            logger.error("[stripe] refund %s failed AFTER local completion (refund row %s); needs review", refund_id, refund.id)
            return {"action": "needs_review", "reason": "refund failed after local completion", "refund_id": refund_id}
        previous = refund.status
        refund.status = RefundStatus.FAILED
        self.db.add(RefundStatusHistory(
            organization_id=refund.organization_id,
            refund_id=refund.id,
            from_status=previous,
            to_status=RefundStatus.FAILED,
            reason=f"Stripe refund failed: {data_object.get('failure_reason') or 'unspecified'}",
        ))
        self.db.commit()
        return {"action": "refund_failed", "refund_id": refund_id}


    # ── Payment recording shared by the money-movement handlers ────────────

    def _expected_currency(self, document_currency: Optional[str]) -> Optional[str]:
        """The currency a payment for this document must be in: its own currency, else the same resolution that
        creates the charge (_resolve_and_validate_currency). None when that resolution refuses."""
        if document_currency and str(document_currency).strip():
            return str(document_currency).strip().upper()
        try:
            return self._resolve_and_validate_currency(None).upper()
        except BadRequestException:
            return None

    def _verified_payment_amount(self, document_currency: Optional[str], minor_amount: Any,
                                 event_currency: Any, invoice_id: Optional[int] = None) -> Optional[Decimal]:
        """B1: the amount a webhook may book, checked BEFORE any side effect. Returns the amount, None for a zero
        amount (record nothing), or raises PaymentHold. Never converts a currency."""
        expected = self._expected_currency(document_currency)
        got = str(event_currency).strip().upper() if event_currency is not None else ""
        if not got:
            raise PaymentHold(f"Payment currency is missing (invoice currency {expected or 'unknown'})", invoice_id)
        if expected is None:
            raise PaymentHold(f"Invoice currency cannot be resolved; payment currency is {got}", invoice_id)
        if got != expected:
            raise PaymentHold(f"Payment currency {got} does not match invoice currency {expected}", invoice_id)
        if minor_amount is None or (isinstance(minor_amount, str) and not minor_amount.strip()):
            raise PaymentHold("Payment amount is missing", invoice_id)
        if isinstance(minor_amount, bool):
            raise PaymentHold("Payment amount is not a whole number of minor units", invoice_id)
        try:
            value = Decimal(str(minor_amount))
        except (InvalidOperation, ValueError):
            raise PaymentHold("Payment amount is not a whole number of minor units", invoice_id)
        if not value.is_finite() or value != value.to_integral_value():
            raise PaymentHold("Payment amount is not a whole number of minor units", invoice_id)
        if value < 0:
            raise PaymentHold("Payment amount is negative", invoice_id)
        if value == 0:
            return None
        return _from_cents(int(value), expected)

    # UK Part D, D6 (see close_payment_links at the end of this module)
    def _close_payment_links(self, invoice: Invoice, reason: str) -> dict:
        organization_id = invoice.organization_id
        closed, problems = [], []
        try:
            account = self._connected_account_id(organization_id)
            stripe = _stripe_module()
        except Exception:
            problems.append(("connection", "the Stripe connection is not active, so the link could not be closed"))
            account = stripe = None
        session_id = invoice.stripe_checkout_session_id or None
        session_intent = None
        if stripe is not None and session_id:
            try:
                session = stripe.checkout.Session.retrieve(session_id, stripe_account=account)
                status = getattr(session, "status", None)
                session_intent = _stripe_object_id(getattr(session, "payment_intent", None))
                if status == "open":
                    stripe.checkout.Session.expire(session_id, stripe_account=account)
                    closed.append("checkout_session")
                elif status == "complete" and not (session_intent and self._intent_recorded(organization_id, session_intent)):
                    problems.append((session_id, "a Checkout payment is already complete or processing in Stripe"))
            except Exception as exc:
                if getattr(exc, "code", None) != "resource_missing":
                    problems.append((session_id, "the Checkout Session could not be checked or closed"))
        intent_id = invoice.stripe_payment_intent_id or None
        if stripe is not None and intent_id and intent_id != session_intent:
            try:
                intent = stripe.PaymentIntent.retrieve(intent_id, stripe_account=account)
                status = getattr(intent, "status", None)
                if status in self._UNPAID_INTENT_STATUSES:
                    stripe.PaymentIntent.cancel(intent_id, stripe_account=account)
                    closed.append("payment_intent")
                elif status in ("processing", "requires_capture"):
                    problems.append((intent_id, "a payment is already processing in Stripe"))
                elif status == "succeeded" and not self._intent_recorded(organization_id, intent_id):
                    problems.append((intent_id, "Stripe shows a payment that is not recorded here"))
            except Exception as exc:
                if getattr(exc, "code", None) != "resource_missing":
                    problems.append((intent_id, "the payment attempt could not be checked or cancelled"))
        for attempt, why in problems:
            self._report_link_close_attention(organization_id, invoice, attempt, why, reason)
        return {"result": "attention" if problems else ("closed" if closed else "nothing"), "closed": closed,
                "problems": [why for _, why in problems]}

    def _report_link_close_attention(self, organization_id: int, invoice: Invoice, attempt: str, why: str,
                                     reason: str) -> None:
        """One Attention item per invoice and attempt: a repeat updates it, never a duplicate. Invoice number, reason
        and plain text only: no payment ids, tokens or customer data."""
        import hashlib

        try:
            from app.modules.super_admin.attention_service import AttentionService
            from app.modules.super_admin.models import AttentionSeverity

            key = hashlib.sha256(f"{invoice.id}:{attempt}".encode()).hexdigest()[:24]
            AttentionService(self.db).report_or_update(
                source=LINK_CLOSE_ATTENTION_SOURCE,
                source_key=f"{LINK_CLOSE_ATTENTION_SOURCE}:{key}",
                title=f"Payment link still open: invoice {invoice.invoice_number}",
                description=(
                    f"Invoice {invoice.invoice_number} was {reason}, but {why}. The {reason} stands. A person must "
                    "check the payment in Stripe and, if money is taken that is no longer due, refund it."
                ),
                base_severity=AttentionSeverity.P1,
                organization_id=organization_id,
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            logger.exception("[stripe] Failed to report payment-link Attention item for invoice id %s", invoice.id)

    def _report_payment_hold_attention(self, organization_id: Optional[int], event_id: Optional[str],
                                       event_type: Optional[str], hold: "PaymentHold") -> None:
        """B1: P1 Attention item for a held payment event (one per event; a replay counts another occurrence).
        Only the event id, type, invoice id and the short reason: never the payload or any token."""
        try:
            from app.modules.super_admin.attention_service import AttentionService
            from app.modules.super_admin.models import AttentionSeverity

            where = f" for invoice id {hold.invoice_id}" if hold.invoice_id else ""
            AttentionService(self.db).report_or_update(
                source="stripe_payment_held",
                source_key=f"stripe_payment_held:{event_id}",
                title=f"Stripe payment held: {event_type} {event_id}",
                description=(
                    f"{hold.reason}{where}. Nothing was recorded, allocated, converted or refunded. "
                    "The customer's money may already have been taken in Stripe: a person must review this payment "
                    "and, if it should not stand, refund it in Stripe."
                ),
                base_severity=AttentionSeverity.P1,
                organization_id=organization_id,
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            logger.exception("[stripe] Failed to report Attention item for held event %s", event_id)

    def _record_cleared_payment(
        self,
        organization_id: int,
        invoice: Invoice,
        payment_intent_id: Optional[str],
        charge_id: Optional[str] = None,
        amount: Optional[Decimal] = None,
        payment_method_id: Optional[str] = None,
        notes: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Payment:
        """Record a cleared payment for a money-movement webhook handler.

        WEB-4: `idempotency_key` is a SEPARATE, optional override for the
        dedup check (Payment.transaction_id) — it defaults to
        `payment_intent_id` when not supplied, preserving every existing
        caller's behavior exactly. This lets a caller dedup on some other
        stable Stripe id (e.g. an invoice event id) WITHOUT that value ever
        touching `payment.stripe_payment_intent_id`, which must only ever
        hold a real `pi_...` id or NULL (other code, including the
        reconciliation engine, relies on that invariant).
        """
        # B1: every caller is a webhook handler and passes the amount it verified (_verified_payment_amount). There
        # is no fallback to the invoice balance: a missing amount must never book the whole balance.
        if amount is None or Decimal(str(amount)) <= 0:
            raise BadRequestException("Cannot record a payment without a verified positive amount")
        customer_id = invoice.customer_id
        payment_number = self.sequence_service.next_number(
            organization_id, "payment", "PAY-", NumberFormat.PREFIX_YYYY_SEQ, SequenceReset.ANNUALLY,
        )
        effective_idempotency_key = idempotency_key or payment_intent_id
        payment = self.payment_service.record_payment(
            organization_id=organization_id,
            customer_id=customer_id,
            payment_number=payment_number,
            amount=amount,
            payment_date=date.today(),
            created_by=SYSTEM_ACTOR,
            idempotency_key=effective_idempotency_key,
            payment_type=PaymentType.INVOICE_PAYMENT,
            status=PaymentStatus.CLEARED,
            gateway=PaymentGatewayType.CREDIT_CARD,
            gateway_charge_id=charge_id,
            currency=invoice.currency or settings.STRIPE_CURRENCY_DEFAULT.upper(),
            notes=notes or f"Stripe payment intent {payment_intent_id}",
        )
        if payment_intent_id:
            payment.stripe_payment_intent_id = payment_intent_id
        self.db.commit()
        self._link_payment_method(organization_id, customer_id, payment_method_id)
        self._allocate_payment(organization_id, invoice, payment)
        return payment

    def _link_payment_method(self, organization_id: int, customer_id: int, payment_method_id: Optional[str]) -> None:
        if not payment_method_id or not payment_method_id.startswith("pm_"):
            return
        from app.modules.billing.models import PaymentMethod, PaymentMethodStatus
        existing = (
            self.db.query(PaymentMethod)
            .filter(
                PaymentMethod.organization_id == organization_id,
                PaymentMethod.gateway_payment_method_id == payment_method_id,
            )
            .first()
        )
        if existing:
            return
        self.db.add(PaymentMethod(
            organization_id=organization_id,
            customer_id=customer_id,
            payment_type=PaymentGatewayType.CREDIT_CARD,
            gateway="stripe",
            gateway_customer_id=None,
            gateway_payment_method_id=payment_method_id,
            status=PaymentMethodStatus.ACTIVE,
            is_active=True,
        ))
        self.db.commit()

    def _allocate_payment(self, organization_id: int, invoice: Invoice, payment: Payment) -> None:
        balance = Decimal(str(invoice.balance_due if invoice.balance_due is not None else invoice.total_amount or 0))
        if balance <= 0:
            return
        try:
            self.payment_service.allocate_payment(
                payment_id=payment.id,
                organization_id=organization_id,
                invoice_id=invoice.id,
                amount=min(Decimal(str(payment.amount)), balance),
                created_by=SYSTEM_ACTOR,
                # Money the gateway already collected is always applied; the
                # partial-payment settings govern manual allocations.
                enforce_partial_rules=False,
            )
        except Exception as e:
            if "PaymentAllocation" in str(e) and "already" in str(e).lower():
                logger.info("[stripe] Payment %s already allocated to invoice %s", payment.id, invoice.id)
                return
            raise

    def _find_payment_by_intent(self, organization_id: Optional[int], payment_intent_id: Optional[str]) -> Optional[Payment]:
        if not payment_intent_id or organization_id is None:
            return None
        return self.db.query(Payment).filter(
            Payment.stripe_payment_intent_id == payment_intent_id,
            Payment.organization_id == organization_id,
        ).first()

    # ── Handler: checkout.session.completed ────────────────────────────────

    def _handle_checkout_session_completed(self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None) -> Dict[str, Any]:
        if data_object.get("payment_status") not in ("paid", "no_payment_required"):
            return {"action": "ignored", "reason": f"payment_status={data_object.get('payment_status')}"}
        metadata = data_object.get("metadata") or {}
        invoice_id = metadata.get("invoice_id")
        if not invoice_id:
            return {"action": "ignored", "reason": "no invoice_id in session metadata"}
        try:
            invoice_id = int(invoice_id)
        except (TypeError, ValueError):
            return {"action": "ignored", "reason": "invalid invoice_id in session metadata"}
        if not organization_id:
            # Invoice.id is a per-organization identifier, not globally
            # unique — without a verified organization_id there is no safe
            # way to know which tenant's invoice_id N refers to. Reject
            # rather than fall back to an unscoped lookup that could match
            # another organization's row with the same id.
            logger.warning(
                "[stripe] checkout.session.completed missing organization_id metadata; refusing to guess invoice %s",
                invoice_id,
            )
            return {"action": "ignored", "reason": "no organization_id in session metadata"}
        invoice = self.db.query(Invoice).filter(
            Invoice.id == invoice_id,
            Invoice.organization_id == int(organization_id),
        ).first()
        if invoice is None:
            return {"action": "ignored", "reason": "invoice not found for the given organization_id"}
        # B1: verify currency and amount before any side effect (P11: what the customer actually paid).
        paid_amount = self._verified_payment_amount(invoice.currency, data_object.get("amount_total"),
                                                    data_object.get("currency"), invoice.id)
        if paid_amount is None:
            return {"action": "ignored", "reason": f"zero amount (payment_status={data_object.get('payment_status')})"}
        payment_intent_id = data_object.get("payment_intent")
        charge_id = None
        if payment_intent_id:
            existing_payment = self._find_payment_by_intent(organization_id, payment_intent_id)
            if existing_payment:
                invoice.stripe_payment_intent_id = payment_intent_id
                invoice.stripe_checkout_session_id = data_object.get("id")
                invoice.stripe_invoice_id = data_object.get("invoice")
                self.db.commit()
                return {"action": "already_recorded", "payment_id": existing_payment.id}
            invoice.stripe_payment_intent_id = payment_intent_id
        invoice.stripe_checkout_session_id = data_object.get("id")
        if data_object.get("invoice"):
            invoice.stripe_invoice_id = data_object.get("invoice")
        # P11: record what the customer actually paid (amount_total, verified above), not the invoice balance at
        # webhook time. If it exceeds the balance (credit note applied after the session was created, or PSP tax
        # added by Stripe), the excess stays as an unapplied payment (never dropped, never auto-refunded).
        payment = self._record_cleared_payment(
            organization_id=invoice.organization_id,
            invoice=invoice,
            payment_intent_id=payment_intent_id,
            charge_id=charge_id,
            amount=paid_amount,
            payment_method_id=(data_object.get("payment_method") or {}).get("card") if isinstance(data_object.get("payment_method"), dict) else data_object.get("payment_method"),
            notes=f"Stripe Checkout session {data_object.get('id')}",
        )
        invoice.stripe_payment_intent_id = payment_intent_id or invoice.stripe_payment_intent_id
        self.db.commit()
        return {"action": "payment_recorded", "payment_id": payment.id}

    # ── Handler: payment_intent.succeeded ──────────────────────────────────

    def _handle_payment_intent_succeeded(self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None) -> Dict[str, Any]:
        payment_intent_id = data_object.get("id")
        if not payment_intent_id:
            return {"action": "ignored", "reason": "no payment_intent id"}
        metadata = data_object.get("metadata") or {}
        invoice_id = metadata.get("invoice_id")
        invoice = None
        if invoice_id:
            try:
                invoice_id = int(invoice_id)
            except (TypeError, ValueError):
                invoice_id = None
        if invoice_id and organization_id:
            # Invoice.id is per-organization, not globally unique — only
            # attempt this lookup when we have a verified organization_id to
            # scope it by. A missing organization_id must never fall back to
            # an unscoped id lookup.
            invoice = self.db.query(Invoice).filter(
                Invoice.id == invoice_id,
                Invoice.organization_id == int(organization_id),
            ).first()
        if invoice is None:
            # Fallback: stripe_payment_intent_id is a Stripe-issued
            # identifier we ourselves stored on exactly one of our own
            # invoices — a trustworthy tenant-resolution path independent of
            # the (possibly missing/wrong) event metadata organization_id.
            fallback = self.db.query(Invoice).filter(Invoice.stripe_payment_intent_id == payment_intent_id)
            if organization_id:
                # B1: when the event's tenant is known, the stored id may only find that tenant's invoice.
                fallback = fallback.filter(Invoice.organization_id == int(organization_id))
            invoice = fallback.first()
        if invoice is None:
            return {"action": "ignored", "reason": "no matching invoice"}
        # B1: verify currency and amount before any side effect, including clearing a PROCESSING payment.
        amount = self._verified_payment_amount(invoice.currency, data_object.get("amount_received"),
                                               data_object.get("currency"), invoice.id)
        if amount is None:
            return {"action": "ignored", "reason": "zero amount received"}

        # The invoice fallback above may establish the tenant when legacy
        # processor metadata is absent. Use that trusted local ownership for
        # the duplicate-payment lookup rather than querying globally.
        existing_payment = self._find_payment_by_intent(invoice.organization_id, payment_intent_id)
        if existing_payment:
            if existing_payment.status == PaymentStatus.PROCESSING:
                self.payment_service.update_payment_status(
                    existing_payment.id, existing_payment.organization_id,
                    PaymentStatus.CLEARED, SYSTEM_ACTOR,
                )
            # DIS-2: a checkout-path payment is recorded by
            # checkout.session.completed, which carries NO charge id — the
            # charge only becomes known on this payment_intent event.  Backfill
            # gateway_charge_id here so later charge.dispute.* events can
            # attribute reliably.
            latest_charge = data_object.get("latest_charge")
            if (
                not existing_payment.gateway_charge_id
                and isinstance(latest_charge, str)
                and latest_charge
            ):
                existing_payment.gateway_charge_id = latest_charge
            self._allocate_payment(existing_payment.organization_id, invoice, existing_payment)
            invoice.stripe_payment_intent_id = payment_intent_id
            self.db.commit()
            return {"action": "updated", "payment_id": existing_payment.id}

        latest_charge = data_object.get("latest_charge")
        charge_id = latest_charge if isinstance(latest_charge, str) else None
        pm_data = data_object.get("payment_method")
        pm_id = pm_data if isinstance(pm_data, str) else None
        payment = self._record_cleared_payment(
            organization_id=invoice.organization_id,
            invoice=invoice,
            payment_intent_id=payment_intent_id,
            charge_id=charge_id,
            amount=amount,
            payment_method_id=pm_id,
            notes=f"Stripe payment intent {payment_intent_id}",
        )
        invoice.stripe_payment_intent_id = payment_intent_id
        self.db.commit()
        return {"action": "payment_recorded", "payment_id": payment.id}

    # ── Handler: payment_intent.payment_failed ─────────────────────────────

    def _handle_payment_intent_payment_failed(self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None) -> Dict[str, Any]:
        payment_intent_id = data_object.get("id")
        if not payment_intent_id:
            return {"action": "ignored"}
        payment = self._find_payment_by_intent(organization_id, payment_intent_id)
        if payment is None:
            return {"action": "ignored", "reason": "no matching local payment"}
        last_error = (data_object.get("last_payment_error") or {}).get("message")
        code = (data_object.get("last_payment_error") or {}).get("code")
        try:
            self.payment_service.update_payment_status(
                payment.id, payment.organization_id, PaymentStatus.FAILED, SYSTEM_ACTOR,
                failure_reason=last_error, failure_code=code,
            )
        except BadRequestException:
            logger.warning(
                "[stripe] Could not mark payment %s failed (status=%s)",
                payment.id, payment.status,
            )
            return {"action": "skipped", "reason": f"status={payment.status.value}"}
        return {"action": "payment_failed", "payment_id": payment.id}

    # ── Handler: invoice.paid / invoice.payment_failed ─────────────────────

    def _handle_invoice_paid(self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None) -> Dict[str, Any]:
        metadata = data_object.get("metadata") or {}
        invoice = None
        local_invoice_id = metadata.get("invoice_id")
        if local_invoice_id:
            try:
                local_invoice_id = int(local_invoice_id)
            except (TypeError, ValueError):
                local_invoice_id = None
        if local_invoice_id and organization_id:
            # Invoice.id is per-organization, not globally unique — only
            # attempt this lookup when we have a verified organization_id to
            # scope it by. A missing organization_id must never fall back to
            # an unscoped id lookup.
            invoice = self.db.query(Invoice).filter(
                Invoice.id == local_invoice_id,
                Invoice.organization_id == int(organization_id),
            ).first()
        if invoice is None and data_object.get("id"):
            fallback = self.db.query(Invoice).filter(Invoice.stripe_invoice_id == data_object.get("id"))
            if organization_id:
                # B1: when the event's tenant is known, the stored id may only find that tenant's invoice.
                fallback = fallback.filter(Invoice.organization_id == int(organization_id))
            invoice = fallback.first()
        if invoice is None and metadata.get("subscription_id"):
            try:
                sub_id = int(metadata["subscription_id"])
            except (TypeError, ValueError):
                sub_id = None
            if sub_id and organization_id:
                sub = self.subscription_service.get_subscription(sub_id, int(organization_id))
                if sub:
                    # B1: check the payment against the subscription's currency BEFORE generating an invoice.
                    if self._verified_payment_amount(getattr(sub, "currency", None), data_object.get("amount_paid"),
                                                     data_object.get("currency")) is None:
                        return {"action": "ignored", "reason": "zero amount paid"}
                    result = self.subscription_service.generate_invoice(sub_id, int(organization_id), SYSTEM_ACTOR)
                    if not result.get("skipped"):
                        invoice = self.invoice_service.get_invoice(result["invoice_id"], int(organization_id))
        if invoice is None:
            return {"action": "ignored", "reason": "no matching local invoice"}
        # B1: verify currency and amount before any side effect.
        paid = self._verified_payment_amount(invoice.currency, data_object.get("amount_paid"),
                                             data_object.get("currency"), invoice.id)
        if paid is None:
            return {"action": "ignored", "reason": "zero amount paid"}
        payment_intent_id = data_object.get("payment_intent")
        # WEB-4: some invoice.paid events carry NO PaymentIntent at all (e.g.
        # non-card subscription invoices paid via a source with no PI, such
        # as certain bank-debit methods). record_payment()'s idempotency
        # check is skipped entirely when its key is falsy, so without an
        # explicit fallback here, every redelivery of such an event would
        # create a second, duplicate Payment row for the same invoice.
        # This fallback key is ONLY the dedup/transaction_id value — it is
        # never written to Payment.stripe_payment_intent_id, which must stay
        # a real `pi_...` id or NULL.
        fallback_idempotency_key = (
            None if payment_intent_id else f"invpaid-{data_object.get('id')}"
        )
        if data_object.get("id") and not invoice.stripe_invoice_id:
            invoice.stripe_invoice_id = data_object.get("id")
        payment = self._record_cleared_payment(
            organization_id=invoice.organization_id,
            invoice=invoice,
            payment_intent_id=payment_intent_id,
            amount=paid,
            notes=f"Stripe invoice {data_object.get('id')} paid",
            idempotency_key=fallback_idempotency_key,
        )
        self.db.commit()
        return {"action": "payment_recorded", "payment_id": payment.id}

    def _handle_invoice_payment_failed(self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None) -> Dict[str, Any]:
        payment_intent_id = data_object.get("payment_intent")
        payment = self._find_payment_by_intent(organization_id, payment_intent_id) if payment_intent_id else None
        if payment is None:
            return {"action": "ignored", "reason": "no matching local payment"}
        try:
            self.payment_service.update_payment_status(
                payment.id, payment.organization_id, PaymentStatus.FAILED, SYSTEM_ACTOR,
                failure_reason=(data_object.get("last_finalization_error") or {}).get("message"),
            )
        except BadRequestException:
            return {"action": "skipped", "reason": f"status={payment.status.value}"}
        return {"action": "payment_failed", "payment_id": payment.id}

    # ── Handlers: customer.subscription.updated / deleted ──────────────────

    def _handle_customer_subscription_updated(self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None) -> Dict[str, Any]:
        stripe_sub_id = data_object.get("id")
        if not stripe_sub_id:
            return {"action": "ignored"}
        if organization_id is None:
            return {"action": "ignored", "reason": "no verified organization for subscription event"}
        sub = self.db.query(Subscription).filter(
            Subscription.stripe_subscription_id == stripe_sub_id,
            Subscription.organization_id == organization_id,
        ).first()
        if sub is None:
            return {"action": "ignored", "reason": "no matching local subscription"}
        status = (data_object.get("status") or "").lower()
        if status == "active":
            sub.status = BillingSubscriptionStatus.ACTIVE
        elif status in ("past_due", "unpaid"):
            sub.status = BillingSubscriptionStatus.PAST_DUE
        elif status == "paused":
            sub.status = BillingSubscriptionStatus.PAUSED
        elif status in ("canceled", "cancelled"):
            sub.status = BillingSubscriptionStatus.CANCELLED
        sub.cancel_at_period_end = bool(data_object.get("cancel_at_period_end"))
        items = data_object.get("items") or {}
        for item in (items.get("data") or []):
            price_id = item.get("price", {}).get("id")
            if price_id:
                sub.stripe_price_id = price_id
                break
        self.db.commit()
        return {"action": "subscription_synced", "subscription_id": sub.id, "stripe_status": status}

    def _handle_customer_subscription_deleted(self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None) -> Dict[str, Any]:
        stripe_sub_id = data_object.get("id")
        if not stripe_sub_id:
            return {"action": "ignored"}
        if organization_id is None:
            return {"action": "ignored", "reason": "no verified organization for subscription event"}
        sub = self.db.query(Subscription).filter(
            Subscription.stripe_subscription_id == stripe_sub_id,
            Subscription.organization_id == organization_id,
        ).first()
        if sub is None:
            return {"action": "ignored", "reason": "no matching local subscription"}
        sub.status = BillingSubscriptionStatus.CANCELLED
        sub.cancel_at_period_end = True
        sub.stripe_cancel_at = utc_now_naive()
        self.db.commit()
        self.db.add(SubscriptionEvent(
            organization_id=sub.organization_id,
            subscription_id=sub.id,
            event_type="stripe_subscription_deleted",
            old_value=None,
            new_value={"stripe_subscription_id": stripe_sub_id},
            created_by=SYSTEM_ACTOR,
        ))
        self.db.commit()
        return {"action": "subscription_cancelled", "subscription_id": sub.id}

    # ── Handlers: charge.refunded / refund.updated ─────────────────────────

    def _handle_charge_refunded(self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None) -> Dict[str, Any]:
        refunds = (data_object.get("refunds") or {}).get("data") or []
        results = []
        for refund in refunds:
            if refund.get("status") != "succeeded":
                continue
            results.append(self._process_succeeded_refund(organization_id, data_object, refund))
        return {"action": "refund_processed", "results": results}

    def _handle_refund_updated(self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None) -> Dict[str, Any]:
        if data_object.get("status") != "succeeded":
            return {"action": "ignored", "reason": f"status={data_object.get('status')}"}
        charge = None
        if data_object.get("payment_intent"):
            payment = self._find_payment_by_intent(organization_id, data_object.get("payment_intent"))
            if payment:
                charge = {"id": payment.gateway_charge_id or data_object.get("id"), "payment_intent": data_object.get("payment_intent")}
        if charge is None:
            charge = {"id": data_object.get("id"), "payment_intent": data_object.get("payment_intent")}
        return self._process_succeeded_refund(organization_id, charge, data_object)

    def _process_succeeded_refund(self, organization_id: Optional[int], charge: Dict[str, Any], refund: Dict[str, Any]) -> Dict[str, Any]:
        refund_id = refund.get("id")
        existing = self.db.query(Refund).filter(Refund.gateway_refund_id == refund_id).first()
        if existing:
            return {"refund_id": refund_id, "action": "already_recorded"}
        payment_intent_id = refund.get("payment_intent") or charge.get("payment_intent")
        payment = self._find_payment_by_intent(organization_id, payment_intent_id)
        if payment is None:
            return {"refund_id": refund_id, "action": "ignored", "reason": "no matching payment"}
        refund_currency = (refund.get("currency") or "").upper()
        if refund_currency and refund_currency != (payment.currency or "").upper():
            # Totals/currency that disagree with the local payment are never booked (spec 05: quarantine mismatches).
            return {"refund_id": refund_id, "action": "ignored", "reason": "refund currency differs from the payment currency"}
        amount = _from_cents(refund.get("amount") or 0, payment.currency)
        if amount <= 0:
            return {"refund_id": refund_id, "action": "ignored", "reason": "zero amount"}
        org = organization_id or payment.organization_id
        self._create_gateway_refund(org, payment, refund_id, amount)
        self.payment_service.reverse_allocations_for_refund(org, payment.id, amount, SYSTEM_ACTOR)
        return {"refund_id": refund_id, "action": "recorded", "amount": str(amount)}

    def _create_gateway_refund(
        self,
        organization_id: int,
        payment: Payment,
        gateway_refund_id: str,
        amount: Decimal,
        reason: Optional[str] = None,
    ) -> Refund:
        refund_number = self.sequence_service.next_number(
            organization_id, "refund", "RF-", NumberFormat.PREFIX_YYYY_SEQ, SequenceReset.ANNUALLY,
        )
        refund = Refund(
            organization_id=organization_id,
            customer_id=payment.customer_id,
            payment_id=payment.id,
            invoice_id=payment.allocations[0].invoice_id if payment.allocations else None,
            refund_number=refund_number,
            refund_type=RefundType.FULL if amount >= Decimal(str(payment.amount)) else RefundType.PARTIAL,
            refund_source=RefundSource.PAYMENT,
            refund_method=RefundMethod.CARD_REFUND,
            status=RefundStatus.COMPLETED,
            amount=amount,
            currency=payment.currency,
            gateway=PaymentGatewayType.CREDIT_CARD,
            gateway_refund_id=gateway_refund_id,
            reason=reason or f"Stripe gateway refund {gateway_refund_id}",
            completed_at=utc_now_naive(),
        )
        self.db.add(refund)
        self.db.flush()
        self.db.add(RefundStatusHistory(
            organization_id=organization_id,
            refund_id=refund.id,
            from_status=None,
            to_status=RefundStatus.COMPLETED,
            reason="Stripe gateway refund",
        ))
        return refund

    # Allocation/invoice-balance reversal for a completed refund now lives on
    # PaymentService.reverse_allocations_for_refund — shared with the
    # internal refund-approval workflow (RefundService.complete_refund) so
    # both produce identical invoice/payment state after a refund lands.

    # ── Handler: charge.dispute.created / updated / closed ─────────────────

    def _handle_dispute_event(self, data_object: Dict[str, Any], organization_id: Optional[int], event_account: Optional[str] = None) -> Dict[str, Any]:
        """Upsert a Dispute row for a Stripe charge.dispute.* event.

        A dispute is a financial adjustment layered on top of the original
        Payment — it never modifies or deletes the Payment row.  If a dispute
        is ultimately lost, the caller is expected to reconcile the invoice
        balance separately; we record the event and outcome faithfully.

        Tenant / payment attribution (DIS-2 remediation), in trust order:
          1. gateway_charge_id match  (charge.dispute events always carry it)
          2. stripe_payment_intent_id match via the event's `payment_intent`
             field — covers checkout-path payments whose gateway_charge_id was
             only backfilled by payment_intent.succeeded
          3. organization_id embedded in event metadata (legacy signal)
        The connected_account_id stored on the row is taken from the trusted
        webhook envelope (`event.account`), not from the dispute payload.
        """
        dispute_id = data_object.get("id")
        if not dispute_id:
            return {"action": "ignored", "reason": "no dispute id"}

        charge_id = data_object.get("charge")
        payment = None
        if charge_id:
            payment = (
                self.db.query(Payment)
                .filter(Payment.gateway_charge_id == charge_id)
                .first()
            )
        if payment is None:
            payment_intent_ref = data_object.get("payment_intent")
            if payment_intent_ref:
                payment = (
                    self.db.query(Payment)
                    .filter(Payment.stripe_payment_intent_id == payment_intent_ref)
                    .first()
                )

        if payment is not None and event_account and organization_id is not None and payment.organization_id != organization_id:
            # Cross-tenant guard: the charge belongs to another tenant than the connected account that sent the event.
            logger.warning("[stripe] charge.dispute event %s: payment belongs to a different tenant than the event account", dispute_id)
            return {"action": "ignored", "reason": "payment belongs to a different tenant than the event's connected account"}
        resolved_org_id = (payment.organization_id if payment else None) or organization_id
        if resolved_org_id is None:
            logger.warning(
                "[stripe] charge.dispute event %s: cannot resolve organization; recording with NULL org",
                dispute_id,
            )

        # Map Stripe status string to our DisputeStatus enum; unknown values fall
        # back to NEEDS_RESPONSE so the operations team is alerted.
        status_str = (data_object.get("status") or "needs_response").lower()
        try:
            status = DisputeStatus(status_str)
        except ValueError:
            logger.warning("[stripe] Unknown dispute status %r; defaulting to needs_response", status_str)
            status = DisputeStatus.NEEDS_RESPONSE

        currency = (data_object.get("currency") or "usd").upper()
        amount = _from_cents(data_object.get("amount") or 0, currency)

        evidence_due_by = None
        raw_due = (data_object.get("evidence_details") or {}).get("due_by")
        if raw_due:
            try:
                evidence_due_by = datetime.utcfromtimestamp(int(raw_due))
            except (TypeError, ValueError):
                pass

        # Upsert: a re-delivered event or update event should update the
        # existing row rather than create a duplicate.
        existing = (
            self.db.query(Dispute)
            .filter(Dispute.gateway_dispute_id == dispute_id)
            .first()
        )
        if existing:
            previous_status = existing.status
            existing.status = status
            existing.evidence_due_by = evidence_due_by or existing.evidence_due_by
            if status in (DisputeStatus.WON, DisputeStatus.LOST, DisputeStatus.WARNING_CLOSED):
                existing.closed_at = utc_now_naive()
            # DIS-3: only a genuine transition INTO lost, never a redelivery
            # of an already-LOST event, so this never double-adjusts.
            became_lost = previous_status != DisputeStatus.LOST and status == DisputeStatus.LOST
            try:
                self.db.commit()
            except Exception:
                self.db.rollback()
                return {"action": "dispute_updated", "dispute_id": existing.id, "status": status.value}
            if became_lost:
                self._apply_lost_dispute_adjustment(existing)
            return {"action": "dispute_updated", "dispute_id": existing.id, "status": status.value}

        dispute = Dispute(
            organization_id=resolved_org_id,
            payment_id=payment.id if payment else None,
            # Trusted envelope account (event.account) first — the payload's
            # own `account` key is not part of the dispute object schema.
            connected_account_id=event_account or data_object.get("account") or None,
            gateway_dispute_id=dispute_id,
            gateway_charge_id=charge_id,
            amount=amount,
            currency=currency,
            status=status,
            reason=data_object.get("reason"),
            evidence_due_by=evidence_due_by,
            is_charge_refundable=data_object.get("is_charge_refundable"),
            closed_at=utc_now_naive() if status in (
                DisputeStatus.WON, DisputeStatus.LOST, DisputeStatus.WARNING_CLOSED,
            ) else None,
        )
        self.db.add(dispute)
        try:
            self.db.commit()
            self.db.refresh(dispute)
        except Exception:
            self.db.rollback()
            raise
        logger.info(
            "[stripe] Dispute %s recorded: payment=%s org=%s status=%s",
            dispute_id, payment.id if payment else None, resolved_org_id, status.value,
        )
        if status == DisputeStatus.LOST:
            # Edge case: the very FIRST event we ever see for this dispute
            # already reports it lost (e.g. a delayed/replayed
            # charge.dispute.created that arrives after .closed). Still a
            # genuine transition into lost from our point of view (no prior
            # row existed), so the same adjustment applies.
            self._apply_lost_dispute_adjustment(dispute)
        return {"action": "dispute_recorded", "dispute_id": dispute.id, "status": status.value}

    # ── Lost-dispute financial adjustment + ops signal (DIS-3) ──────────────

    def _apply_lost_dispute_adjustment(self, dispute: Dispute) -> None:
        """A dispute LOST means Stripe has already debited the platform/
        connected account for the disputed amount — the exact same net
        financial effect as a refund of that amount. Reuses the existing
        refund-reversal primitives (_create_gateway_refund +
        PaymentService.reverse_allocations_for_refund) — the same ones the
        charge.refunded/refund.updated handlers use — so invoice
        balance/status stay consistent with every other money-leaving-the-
        platform event in this codebase, rather than inventing a second way
        to move the same numbers. Also raises an Attention Engine item
        (source `stripe_dispute_lost`) so an operator is notified even
        though no one requested a refund.

        Only the payment/invoice this ONE dispute is attached to is ever
        touched — resolved via the dispute's own already-attributed
        `payment_id`/`organization_id` (see the DIS-2 attribution chain
        above), never a broader lookup.
        """
        adjusted = False
        if dispute.payment_id is not None and dispute.organization_id is not None:
            payment = (
                self.db.query(Payment)
                .filter(
                    Payment.id == dispute.payment_id,
                    Payment.organization_id == dispute.organization_id,
                )
                .first()
            )
            if payment is None:
                logger.warning(
                    "[stripe] Lost dispute %s: attributed payment %s not found for org %s; "
                    "no financial adjustment made, ops signal only",
                    dispute.gateway_dispute_id, dispute.payment_id, dispute.organization_id,
                )
            else:
                # Idempotency guard (defense-in-depth on top of the
                # transition-into-LOST gate at the call sites): never create
                # a second adjustment for the same dispute.
                already_adjusted = (
                    self.db.query(Refund)
                    .filter(Refund.gateway_refund_id == dispute.gateway_dispute_id)
                    .first()
                )
                if already_adjusted is None:
                    amount = Decimal(str(dispute.amount or 0))
                    if amount > 0:
                        try:
                            self._create_gateway_refund(
                                dispute.organization_id, payment, dispute.gateway_dispute_id, amount,
                                reason=f"Stripe dispute {dispute.gateway_dispute_id} lost",
                            )
                            self.payment_service.reverse_allocations_for_refund(
                                dispute.organization_id, payment.id, amount, SYSTEM_ACTOR,
                            )
                            adjusted = True
                        except Exception:
                            logger.exception(
                                "[stripe] Failed to apply financial adjustment for lost dispute %s",
                                dispute.gateway_dispute_id,
                            )
                            self.db.rollback()
                else:
                    adjusted = True
        else:
            logger.warning(
                "[stripe] Lost dispute %s has no attributed payment/organization; "
                "no financial adjustment possible, ops signal only",
                dispute.gateway_dispute_id,
            )
        self._report_lost_dispute_attention(dispute, adjusted)

    def _report_lost_dispute_attention(self, dispute: Dispute, adjusted: bool) -> None:
        """Ops-visible signal for a lost dispute, using the same
        AttentionService mechanism core/scheduler.py uses for job failures —
        the established "something needs a human's attention" pattern in
        this codebase."""
        try:
            from app.modules.super_admin.attention_service import AttentionService
            from app.modules.super_admin.models import AttentionSeverity

            description = (
                f"Stripe dispute {dispute.gateway_dispute_id} (amount {dispute.amount} "
                f"{dispute.currency}, payment_id={dispute.payment_id}) was LOST. "
                + (
                    "A matching refund-style adjustment was recorded and the "
                    "invoice/payment balance was reversed automatically."
                    if adjusted else
                    "No automatic financial adjustment could be made — the "
                    "disputed payment could not be resolved locally. Manual "
                    "review required."
                )
            )
            AttentionService(self.db).report_or_update(
                source="stripe_dispute_lost",
                source_key=f"stripe_dispute_lost:{dispute.gateway_dispute_id}",
                title=f"Stripe dispute lost: {dispute.gateway_dispute_id}",
                description=description,
                base_severity=AttentionSeverity.P2,
                organization_id=dispute.organization_id,
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            logger.exception(
                "[stripe] Failed to report Attention Engine item for lost dispute %s",
                dispute.gateway_dispute_id,
            )


# ── UK Part D, D6: close payment links when an invoice is no longer due ──────────────────────────────────────────────

LINK_CLOSE_ATTENTION_SOURCE = "stripe_payment_link_close"


def close_payment_links(db: Session, organization_id: int, invoice_id: int, reason: str) -> dict:
    """Close the invoice's open Checkout Session and unpaid PaymentIntent, after it was cancelled, voided, written off,
    paid another way (bank transfer, manual payment, credit note, credit balance) or its link was revoked.

    Runs AFTER the caller's commit and never raises: a Stripe failure must not undo the cancellation or the payment.
    A failure, or a payment already processing, raises one Attention item per attempt (a repeat updates it).
    Not for the Stripe payment that paid the invoice: that attempt is the one being paid.
    Returns {"result": "nothing" | "closed" | "attention", "closed": [...], "problems": [...]} (no ids or tokens)."""
    try:
        invoice = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id).first()
        if invoice is None or not (invoice.stripe_checkout_session_id or invoice.stripe_payment_intent_id):
            return {"result": "nothing", "closed": [], "problems": []}          # no Stripe call at all
        return StripeService(db)._close_payment_links(invoice, reason)
    except Exception:
        db.rollback()
        logger.exception("[stripe] Closing payment links failed for invoice id %s", invoice_id)
        return {"result": "attention", "closed": [], "problems": ["unexpected error"]}
