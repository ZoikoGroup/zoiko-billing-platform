"""
commercial/tasks/renewal_reminder.py
---------------------------------------
Plane 1 — ZB-COM-016: renewal reminder notification + automatic Stripe charge.

Two responsibilities run as one daily job:

  1. RENEWAL REMINDER EMAIL (7 days ahead)
     For every ACTIVE CommercialSubscription whose current_period_end falls
     within the next RENEWAL_REMINDER_DAYS_AHEAD days (default 7), send the
     org admin a ZB-COM-016 renewal_reminder email that shows:
       • plan name and billing interval (Monthly / Annual)
       • exact amount and currency
       • renewal date
       • card last-4 if the org has a Stripe customer with a default payment method

  2. AUTOMATIC STRIPE CHARGE (open renewal invoices)
     For every open subscription_renewal invoice (issued, not paid, not
     voided) of an ACTIVE subscription whose account has a Stripe customer
     with a default payment method (saved by Checkout, see
     platform_stripe_service), charge the balance off-session. A PENDING
     PlatformPayment is committed BEFORE the charge, so a crash between
     charging and recording can never lead to a second charge: a PENDING
     auto-charge left behind is flagged for a person instead of retried.
     Success clears the payment and allocates it to the invoice; a decline
     marks the payment FAILED and is retried on the next run.

     This mirrors how Stripe Billing subscriptions work: Zoiko owns the charge
     loop rather than relying on the customer to click a checkout link every
     month.

No-ops unless settings.ENABLE_COMMERCIAL_RENEWAL_REMINDER is True.
"""

from app.core.time_utils import utc_now_naive
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from app.database import SessionLocal

logger = logging.getLogger("zoiko_billing.commercial.renewal_reminder")

RENEWAL_REMINDER_DAYS_AHEAD = 7  # send reminder this many days before renewal


# ── helpers ───────────────────────────────────────────────────────────────────

def _to_cents(amount, currency: str = "usd") -> int:
    from app.modules.commercial.platform_stripe_service import to_minor_units

    return to_minor_units(amount, currency)


def _interval_label(billing_interval) -> str:
    if billing_interval is None:
        return "Monthly"
    val = billing_interval.value if hasattr(billing_interval, "value") else str(billing_interval)
    return "Annual" if val == "annual" else "Monthly"


def _get_stripe_customer_default_pm(stripe_customer_id: str):
    """Return (payment_method_id, last4) for the Stripe customer's default
    payment method, or (None, None) when unavailable."""
    from app.config import settings
    if not settings.PLATFORM_STRIPE_SECRET_KEY:
        return None, None
    try:
        import stripe
        stripe.api_key = settings.PLATFORM_STRIPE_SECRET_KEY
        from app.modules.commercial.platform_stripe_service import _as_dict

        customer = _as_dict(stripe.Customer.retrieve(
            stripe_customer_id,
            expand=["invoice_settings.default_payment_method"],
        ))
        pm = (customer.get("invoice_settings") or {}).get("default_payment_method")
        if pm and isinstance(pm, dict):
            last4 = (pm.get("card") or {}).get("last4")
            return pm.get("id"), last4
        return None, None
    except Exception as exc:
        logger.debug("Could not retrieve Stripe default PM for %s: %s", stripe_customer_id, exc)
        return None, None


def _charge_stripe_off_session(
    customer_id: str,
    payment_method_id: str,
    amount_cents: int,
    currency: str,
    description: str,
    metadata: dict,
    idempotency_key: str,
) -> dict:
    """Create an off-session PaymentIntent and confirm it immediately.
    Returns the PaymentIntent dict on success, raises on failure."""
    from app.config import settings
    from app.modules.commercial.platform_stripe_service import _as_dict
    import stripe
    stripe.api_key = settings.PLATFORM_STRIPE_SECRET_KEY
    pi = stripe.PaymentIntent.create(
        amount=amount_cents,
        currency=currency.lower(),
        customer=customer_id,
        payment_method=payment_method_id,
        off_session=True,
        confirm=True,
        description=description,
        metadata=metadata,
        idempotency_key=idempotency_key,
    )
    return _as_dict(pi)


# ── main job ──────────────────────────────────────────────────────────────────

def run_commercial_renewal_reminder_job() -> Dict[str, Any]:
    """Entry point called by APScheduler. Returns a summary dict."""
    from app.config import settings

    start_time = time.monotonic()
    now = datetime.now(timezone.utc).replace(tzinfo=None)  # naive UTC, consistent with DB

    summary: Dict[str, Any] = {
        "started_at": now.isoformat(),
        "reminders_sent": 0,
        "charges_attempted": 0,
        "charges_succeeded": 0,
        "charges_failed": 0,
        "errors": [],
    }

    if not getattr(settings, "ENABLE_COMMERCIAL_RENEWAL_REMINDER", False):
        summary["skipped"] = "ENABLE_COMMERCIAL_RENEWAL_REMINDER is false"
        return summary

    logger.info("[SCHEDULER] Commercial renewal reminder + auto-charge job started")

    db = SessionLocal()
    try:
        from app.modules.auth.models import User
        from app.modules.commercial.enums import CommercialSubscriptionStatus
        from app.modules.commercial.models import CommercialAccount, CommercialSubscription
        from app.modules.commercial.service import CommercialSubscriptionService
        from app.modules.organizations.models import Organization

        # ── 1. Renewal reminder emails ────────────────────────────────────
        window_start = now
        window_end = now + timedelta(days=RENEWAL_REMINDER_DAYS_AHEAD)

        upcoming = (
            db.query(CommercialSubscription)
            .filter(
                CommercialSubscription.status == CommercialSubscriptionStatus.ACTIVE,
                CommercialSubscription.current_period_end.isnot(None),
                CommercialSubscription.current_period_end > window_start,
                CommercialSubscription.current_period_end <= window_end,
                CommercialSubscription.is_complimentary.is_(False),
            )
            .all()
        )

        for sub in upcoming:
            try:
                account = db.query(CommercialAccount).filter(
                    CommercialAccount.id == sub.commercial_account_id
                ).first()
                if account is None:
                    continue

                org = db.query(Organization).filter(
                    Organization.id == account.organization_id
                ).first()
                admin = (
                    db.query(User)
                    .filter(
                        User.organization_id == account.organization_id,
                        User.role == "org_admin",
                    )
                    .order_by(User.id.asc())
                    .first()
                )
                if admin is None:
                    continue

                priced = CommercialSubscriptionService(db).resolve_price(sub)
                if priced is None:
                    continue
                price_amount, currency, interval = priced

                # Lookup card last-4 from Stripe customer if available
                last4 = None
                if account.stripe_customer_id:
                    _, last4 = _get_stripe_customer_default_pm(account.stripe_customer_id)

                from app.config import settings as _s
                billing_url = f"{_s.FRONTEND_URL.rstrip('/')}/billing"
                renewal_date_str = sub.current_period_end.strftime("%B %d, %Y")
                days_left = max(1, (sub.current_period_end - now).days)

                from app.services.email_service import send_renewal_reminder_email
                send_renewal_reminder_email(
                    email=admin.email,
                    customer_name=admin.first_name or admin.name or "there",
                    organization_name=org.organization_name if org else "your organization",
                    plan_name=sub.plan.plan_name if sub.plan else "Subscription",
                    billing_interval=_interval_label(interval),
                    renewal_date=renewal_date_str,
                    amount=f"{price_amount:,.2f}",
                    currency=currency or "USD",
                    days_until_renewal=days_left,
                    payment_method_last4=last4,
                    billing_url=billing_url,
                    organization_id=account.organization_id,
                    db=db,
                )
                summary["reminders_sent"] += 1
                logger.info(
                    "Renewal reminder sent for subscription %s (period_end=%s, admin=%s)",
                    sub.id, sub.current_period_end, admin.email,
                )
            except Exception as row_exc:
                summary["errors"].append(f"reminder sub {sub.id}: {row_exc}")
                logger.error(
                    "Failed to send renewal reminder for subscription %s: %s",
                    sub.id, row_exc, exc_info=True,
                )

        # ── 2. Automatic Stripe charges for open renewal invoices ─────────
        # recurring_invoice.py issues the renewal invoice when the period ends
        # and moves the period forward in the same step, so the open invoice
        # (not the period end) is what says a renewal is owed. The period is
        # NOT advanced again here.
        _auto_charge_open_renewal_invoices(db, summary)

    except Exception as exc:
        db.rollback()
        logger.error("[SCHEDULER] Fatal error in renewal reminder job: %s", exc, exc_info=True)
        summary["errors"].append(str(exc))
    finally:
        db.close()

    elapsed = time.monotonic() - start_time
    summary["duration_seconds"] = round(elapsed, 3)
    logger.info(
        "[SCHEDULER] Renewal reminder job completed in %.3fs — %s",
        elapsed, summary,
    )
    return summary


def _dispatch_renewal_confirmed_email(db, subscription, invoice, account) -> None:
    """Post-commit: send ZB-SUB-005 subscription_renewed confirmation."""
    try:
        from app.modules.auth.models import User
        from app.modules.organizations.models import Organization
        from app.services.email_service import send_subscription_renewed_email

        org = db.query(Organization).filter(
            Organization.id == account.organization_id
        ).first()
        admin = (
            db.query(User)
            .filter(
                User.organization_id == account.organization_id,
                User.role == "org_admin",
            )
            .order_by(User.id.asc())
            .first()
        )
        if admin is None:
            return

        plan_name = subscription.plan.plan_name if subscription.plan else "Subscription"
        currency = invoice.currency or "USD"
        amount_str = f"{invoice.total_amount:,.2f}" if invoice.total_amount else "0.00"
        period_start = subscription.current_period_start
        period_end = subscription.current_period_end
        fmt = "%B %d, %Y"

        send_subscription_renewed_email(
            email=admin.email,
            customer_name=admin.first_name or admin.name or "there",
            subscription_number=str(subscription.id),
            plan_name=plan_name,
            term_start=period_start.strftime(fmt) if period_start else "—",
            term_end=period_end.strftime(fmt) if period_end else "—",
            amount=amount_str,
            currency=currency,
            organization_id=account.organization_id,
            db=db,
        )
    except Exception:
        logger.exception("Failed to dispatch renewal confirmation email for subscription %s", subscription.id)


# Invoice states that still expect payment.
def _open_invoice_statuses():
    from app.modules.commercial.enums import PlatformInvoiceStatus

    return [
        PlatformInvoiceStatus.ISSUED,
        PlatformInvoiceStatus.DELIVERED,
        PlatformInvoiceStatus.DELIVERY_FAILED,
        PlatformInvoiceStatus.DUE,
        PlatformInvoiceStatus.PARTIALLY_PAID,
        PlatformInvoiceStatus.OVERDUE,
    ]


def _auto_charge_note(invoice) -> str:
    return f"Auto-charge for renewal invoice {invoice.invoice_number}"


def _auto_charge_open_renewal_invoices(db, summary: Dict[str, Any]) -> None:
    from app.modules.commercial.enums import (
        CommercialSubscriptionStatus,
        PlatformInvoiceType,
        PlatformPaymentStatus,
    )
    from app.modules.commercial.models import (
        CommercialAccount,
        CommercialSubscription,
        PlatformInvoice,
        PlatformPayment,
    )
    from app.modules.commercial.platform_payment_service import PlatformPaymentService

    invoices = (
        db.query(PlatformInvoice)
        .join(CommercialSubscription, PlatformInvoice.commercial_subscription_id == CommercialSubscription.id)
        .filter(
            PlatformInvoice.invoice_type == PlatformInvoiceType.SUBSCRIPTION_RENEWAL,
            PlatformInvoice.status.in_(_open_invoice_statuses()),
            PlatformInvoice.balance_due > 0,
            CommercialSubscription.status == CommercialSubscriptionStatus.ACTIVE,
            CommercialSubscription.is_complimentary.is_(False),
        )
        .order_by(PlatformInvoice.id.asc())
        .all()
    )

    for invoice in invoices:
        try:
            account = db.query(CommercialAccount).filter(
                CommercialAccount.id == invoice.commercial_account_id
            ).first()
            if account is None or not account.stripe_customer_id:
                continue

            note = _auto_charge_note(invoice)
            earlier = (
                db.query(PlatformPayment)
                .filter(
                    PlatformPayment.commercial_account_id == account.id,
                    PlatformPayment.notes == note,
                    PlatformPayment.status.in_([
                        PlatformPaymentStatus.PENDING, PlatformPaymentStatus.PROCESSING,
                    ]),
                )
                .first()
            )
            if earlier is not None:
                # A charge was started but never recorded (crash or DB error
                # after Stripe answered). It may have gone through: never
                # charge again on top of it.
                summary["errors"].append(
                    f"invoice {invoice.id}: unresolved auto-charge {earlier.payment_number}"
                )
                _flag_unresolved_auto_charge(db, earlier, invoice, account)
                continue

            pm_id, _ = _get_stripe_customer_default_pm(account.stripe_customer_id)
            if pm_id is None:
                logger.info(
                    "No default payment method for account %s; not auto-charging invoice %s",
                    account.id, invoice.id,
                )
                continue

            subscription = invoice.subscription if hasattr(invoice, "subscription") else None
            plan_name = (
                subscription.plan.plan_name
                if subscription is not None and getattr(subscription, "plan", None) is not None
                else "Subscription"
            )
            amount = invoice.balance_due
            currency = invoice.currency or "USD"

            # Committed before Stripe is called: proof that a charge was
            # attempted, whatever happens next.
            payment = PlatformPaymentService(db).record(
                account_id=account.id,
                actor_id=None,
                amount=amount,
                currency=currency,
                payment_method="card",
                notes=note,
            )
            db.commit()

            summary["charges_attempted"] += 1
            try:
                pi = _charge_stripe_off_session(
                    customer_id=account.stripe_customer_id,
                    payment_method_id=pm_id,
                    amount_cents=_to_cents(amount, currency),
                    currency=currency,
                    description=f"Renewal - {plan_name} (invoice {invoice.invoice_number})",
                    metadata={
                        "platform_invoice_id": str(invoice.id),
                        "platform_payment_id": str(payment.id),
                        "commercial_account_id": str(account.id),
                    },
                    idempotency_key=f"renewal-charge-{payment.id}",
                )
            except Exception as stripe_exc:  # card declined, authentication required, ...
                db.rollback()
                _mark_auto_charge_failed(db, payment.id, str(getattr(stripe_exc, "user_message", None) or stripe_exc))
                summary["charges_failed"] += 1
                summary["errors"].append(f"auto-charge invoice {invoice.id}: {stripe_exc}")
                logger.warning("Auto-charge declined for invoice %s: %s", invoice.id, stripe_exc)
                continue

            if pi.get("status") != "succeeded":
                # Off-session card charges settle synchronously; anything else
                # (requires_action, processing) is left for a person.
                _mark_auto_charge_failed(db, payment.id, f"PaymentIntent status {pi.get('status')}")
                summary["charges_failed"] += 1
                logger.warning(
                    "Auto-charge for invoice %s returned status=%s (not succeeded)",
                    invoice.id, pi.get("status"),
                )
                continue

            payment.status = PlatformPaymentStatus.CLEARED
            payment.cleared_at = utc_now_naive()
            payment.gateway_payment_intent_id = pi.get("id")
            payment.transaction_id = pi.get("id")
            db.flush()
            PlatformPaymentService(db).allocate(
                payment_id=payment.id,
                invoice_id=invoice.id,
                amount=min(amount, invoice.balance_due),
                actor_id=None,
            )
            db.commit()
            summary["charges_succeeded"] += 1
            logger.info(
                "Auto-charge succeeded for invoice %s (payment %s, PI=%s)",
                invoice.id, payment.id, pi.get("id"),
            )
            if subscription is not None:
                _dispatch_renewal_confirmed_email(db, subscription, invoice, account)
        except Exception as row_exc:  # noqa: BLE001 - one invoice must not block the rest
            db.rollback()
            summary["errors"].append(f"charge-loop invoice {invoice.id}: {row_exc}")
            logger.error(
                "Error auto-charging renewal invoice %s: %s", invoice.id, row_exc, exc_info=True,
            )


def _mark_auto_charge_failed(db, payment_id: int, reason: str) -> None:
    from app.modules.commercial.enums import PlatformPaymentStatus
    from app.modules.commercial.models import PlatformPayment

    payment = db.query(PlatformPayment).filter(PlatformPayment.id == payment_id).first()
    if payment is None:
        return
    payment.status = PlatformPaymentStatus.FAILED
    payment.failure_reason = (reason or "Charge failed")[:2000]
    db.commit()


def _flag_unresolved_auto_charge(db, payment, invoice, account) -> None:
    try:
        from app.modules.super_admin.attention_service import AttentionService
        from app.modules.super_admin.models import AttentionSeverity

        AttentionService(db).report_or_update(
            source="platform_payment",
            source_key=f"platform_payment:{payment.id}:auto_charge_unresolved",
            title="Renewal auto-charge has no recorded outcome",
            description=(
                f"Auto-charge {payment.payment_number} for renewal invoice {invoice.invoice_number} "
                "was started but its result was never recorded. Check Stripe for a PaymentIntent "
                f"with metadata platform_payment_id={payment.id}, then record or fail the payment. "
                "The invoice will not be charged again until this payment is resolved."
            ),
            organization_id=account.organization_id,
            base_severity=AttentionSeverity.P1,
        )
        db.commit()
    except Exception:  # noqa: BLE001 - alerting must not break the job
        db.rollback()
        logger.warning("Could not raise attention item for auto-charge %s", payment.id, exc_info=True)
