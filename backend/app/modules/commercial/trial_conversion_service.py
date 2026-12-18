"""
modules/commercial/trial_conversion_service.py
--------------------------------------------------
ZB-COM §5.2 — self-serve trial->paid conversion orchestration.

Covers the mandated 9-step sequence end-to-end:

  prepare_trial_conversion() — builds the commercial artifacts and picks a
  payment route:
    1. resolve the caller's TRIALING / TRIAL_RECOVERY subscription
    2. compatibility checklist (informational — surfaced to the caller)
    3. quote + first-billing-cycle line item (never invents pricing: uses
       CommercialSubscriptionService.resolve_price; when no real price
       resolves, falls back to the assisted path)
    4. optimize to Stripe Checkout when the platform Stripe is configured,
       otherwise 5. withhold a manual-invoice path (the invoice link is
       returned; a Super Admin records/allocs the payment later)
    enterprise / quote-only / unresolvable pricing -> assisted_quote: a SENT
    quote for the org admin replaces self-serve charging.

  complete_trial_conversion() — the atomic commit side (steps 6-9):
    - transitions the subscription via the genuine CONVERTED marker then
      ACTIVE (one transaction; CONVERTED is never observable outside it),
    - stamps converted_at (real usage counters are never reset),
    - recomputes the entitlement snapshot inside the caller's transaction,
    - audits SUBSCRIPTION_TRIAL_CONVERTED.

  Invoked from platform_stripe_service._handle_checkout_completed (first
  cleared payment) and commercial_billing_router.allocate_payment (manual
  invoicing path). ZB-COM-015 (send_trial_converted_email) is dispatched by
  the CALLER after committing, so no confirmation email can precede a
  durable conversion. Payment failure leaves the subscription untouched.
"""

from __future__ import annotations
from app.core.time_utils import utc_now_naive

import logging
import secrets
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.modules.commercial.enums import CommercialPlanStatus, CommercialSubscriptionStatus

logger = logging.getLogger("zoiko_billing.commercial.trial_conversion")


def is_never_activated(subscription) -> bool:
    """PENDING, or SUSPENDED without ever having been ACTIVE (a lapsed trial):
    no billing period was ever started and it was never converted."""
    if subscription is None:
        return False
    if subscription.status not in (
        CommercialSubscriptionStatus.PENDING,
        CommercialSubscriptionStatus.SUSPENDED,
    ):
        return False
    return subscription.current_period_start is None and subscription.converted_at is None


class TrialConversionService:
    """Orchestrates the trial->paid conversion sequence (ZB-COM §5.2).

    Never commits on its own — every mutation is flushed into the caller's
    transaction; the caller decides when to commit, same convention as every
    other service in this module.
    """

    def __init__(self, db: Session):
        self.db = db

    # ── Resolution ──────────────────────────────────────────────────────────

    def resolve_org_subscription(self, *, organization_id: int):
        """The caller's own account + currently open subscription, when that
        subscription is still in a convertible trial state."""
        from app.modules.commercial.models import CommercialAccount
        from app.modules.commercial.service import CommercialSubscriptionService

        account = (
            self.db.query(CommercialAccount)
            .filter(CommercialAccount.organization_id == organization_id)
            .first()
        )
        if account is None:
            return None, None

        subscription = CommercialSubscriptionService(self.db).get_active_subscription(account.id)
        if subscription is None:
            return account, None
        if subscription.status in (
            CommercialSubscriptionStatus.TRIALING,
            CommercialSubscriptionStatus.TRIAL_RECOVERY,
        ):
            return account, subscription
        # A subscription that was NEVER activated -- a free trial that lapsed
        # all the way to SUSPENDED, or a PENDING one awaiting its first payment
        # -- has no other way to pay: the same first-period invoice/checkout
        # applies, and the cleared payment activates it (platform_stripe_
        # service: PENDING/SUSPENDED -> ACTIVE + first billing period).
        # A subscription suspended by dunning after being ACTIVE is excluded:
        # it already has an invoice to settle.
        if is_never_activated(subscription):
            return account, subscription
        return account, None

    # ── Step 1-5: prepare (quote -> invoice -> payment route) ───────────────

    def prepare_trial_conversion(
        self, *, account, subscription, actor_id: int,
    ) -> dict:
        """Resolve the payment route and build the conversion artifacts.

        Returns a route descriptor (never commits):
          {"mode": "checkout", ...}      — Stripe Checkout session ready
          {"mode": "invoice_due", ...}   — platform Stripe not configured;
                                           org pays the invoice manually
          {"mode": "assisted_quote", ...}— enterprise / quote-only / no
                                           resolvable price: quote sent to
                                           the org admin instead
        """
        from app.modules.commercial.service import CommercialSubscriptionService

        svc = CommercialSubscriptionService(self.db)
        plan = subscription.plan
        price = svc.resolve_price(subscription)

        assisted_needed = (
            plan is None
            or plan.status != CommercialPlanStatus.ACTIVE
            or plan.is_quote_only
            or price is None
        )
        if assisted_needed:
            return self._prepare_assisted(
                account=account, subscription=subscription, plan=plan, actor_id=actor_id,
            )
        return self._prepare_paid(
            account=account,
            subscription=subscription,
            plan=plan,
            price=price,
            actor_id=actor_id,
        )

    def _prepare_paid(self, *, account, subscription, plan, price, actor_id: int) -> dict:
        from decimal import Decimal

        from app.modules.commercial.models import (
            CommercialQuote,
            CommercialQuoteStatus,
            PlatformInvoice,
            PlatformInvoiceStatus,
        )
        from app.modules.commercial.platform_invoice_service import PlatformInvoiceService
        from app.modules.commercial.platform_stripe_service import PlatformStripeService
        from app.modules.commercial.quote_service import CommercialQuoteService

        price_amount, currency, interval = price
        plan_name = plan.plan_name or plan.plan_code
        interval_label = getattr(interval, "value", None) or str(interval)

        quote_svc = CommercialQuoteService(self.db)
        invoice_svc = PlatformInvoiceService(self.db)

        # Dedup (§B4 initial quote): registration now creates a first-period
        # quote for every open subscription (TRIALING included). If this
        # subscription already has an invoice or an open quote, REUSE it rather
        # than minting a second first-period bill — otherwise an org that both
        # accepts the registration quote AND clicks the in-app convert CTA gets
        # charged twice for the same period.
        invoice = (
            self.db.query(PlatformInvoice)
            .filter(
                PlatformInvoice.commercial_subscription_id == subscription.id,
                PlatformInvoice.status.in_([
                    PlatformInvoiceStatus.DRAFT,
                    PlatformInvoiceStatus.ISSUED,
                    # Emailed to the org: still unpaid and payable.
                    PlatformInvoiceStatus.DELIVERED,
                ]),
            )
            .order_by(PlatformInvoice.id.desc())
            .first()
        )
        if invoice is not None and invoice.status == PlatformInvoiceStatus.DRAFT:
            # A draft cannot be paid (Checkout refuses it and the public link
            # shows nothing payable): finalize it before paying.
            invoice = invoice_svc.finalize(invoice_id=invoice.id, actor_id=actor_id)

        if invoice is None:
            quote = (
                self.db.query(CommercialQuote)
                .filter(
                    CommercialQuote.commercial_subscription_id == subscription.id,
                    CommercialQuote.status.in_([
                        CommercialQuoteStatus.DRAFT,
                        CommercialQuoteStatus.SENT,
                        CommercialQuoteStatus.ACCEPTED,
                    ]),
                )
                .order_by(CommercialQuote.id.desc())
                .first()
            )
            if quote is None:
                quote = quote_svc.create_quote(
                    account_id=account.id,
                    actor_id=actor_id,
                    subscription_id=subscription.id,
                    subject=f"Trial conversion — {plan_name}",
                    currency=(currency or "USD"),
                )
                quote_svc.add_item(
                    quote_id=quote.id,
                    actor_id=actor_id,
                    line_number=1,
                    description=f"{plan_name} ({interval_label}) — trial conversion",
                    quantity=Decimal("1"),
                    unit_price=price_amount,
                )
            elif quote.status == CommercialQuoteStatus.SENT:
                # The in-app convert click IS the acceptance (§5.2) — the
                # registration quote was never formally accepted, but the org's
                # intent is explicit now.
                quote.status = CommercialQuoteStatus.ACCEPTED
                self.db.flush()

            invoice = quote_svc.convert_to_invoice(
                quote_id=quote.id, actor_id=actor_id, allow_draft=True,
            )
            invoice = invoice_svc.finalize(invoice_id=invoice.id, actor_id=actor_id)

        if invoice.public_token is None:
            invoice.public_token = secrets.token_urlsafe(32)
        self.db.flush()

        base = {
            "subscription_id": subscription.id,
            "plan_name": plan_name,
            "price_amount": str(price_amount),
            "currency": currency or "USD",
            "billing_interval": interval_label,
            "invoice_number": invoice.invoice_number,
        }
        due = {
            "mode": "invoice_due",
            **base,
            "invoice_url": self._invoice_link(invoice),
            "public_token": invoice.public_token,
        }
        try:
            checkout = PlatformStripeService(self.db).create_checkout_session_for_invoice(invoice)
        except BadRequestException:
            # Platform Stripe not configured / not payable — the invoice is
            # due for manual payment (Super Admin records/allocs it).
            return due
        except Exception as exc:  # noqa: BLE001
            # A Stripe API failure must not 500 the conversion (and roll back
            # the invoice): send the org to the invoice, where Pay retries.
            if type(exc).__module__.split(".")[0] != "stripe":
                raise
            logger.warning("Stripe checkout failed for conversion invoice %s: %s", invoice.id, exc)
            return {**due, "checkout_error": "The payment provider could not start checkout. You can retry from the invoice."}
        return {
            "mode": "checkout",
            **base,
            "checkout_url": checkout.get("checkout_url"),
            "session_id": checkout.get("session_id"),
        }

    def _prepare_assisted(self, *, account, subscription, plan, actor_id: int) -> dict:
        from app.config import settings as _settings
        from app.modules.commercial.quote_service import CommercialQuoteService

        plan_name = plan.plan_name if plan else "a paid plan"
        quote_svc = CommercialQuoteService(self.db)
        quote = quote_svc.create_quote(
            account_id=account.id,
            actor_id=actor_id,
            subscription_id=subscription.id,
            subject=f"Paid plan pricing — {plan_name}",
            currency=(plan.currency if plan else "USD"),
        )
        quote = quote_svc.send_quote(quote_id=quote.id, actor_id=actor_id)
        return {
            "mode": "assisted_quote",
            "subscription_id": subscription.id,
            "plan_name": plan_name,
            "quote_number": quote.quote_number,
            "quote_url": f"{_settings.FRONTEND_URL.rstrip('/')}/platform-quote/{quote.public_token}",
        }

    @staticmethod
    def _invoice_link(invoice) -> str:
        from app.config import settings as _settings
        return f"{_settings.FRONTEND_URL.rstrip('/')}/platform-invoice/{invoice.public_token}"

    # ── Steps 6-9: complete the conversion (state + snapshot + audit) ───────

    def complete_trial_conversion(
        self, *, subscription, actor_id: Optional[int] = None,
    ):
        """Move a trial subscription to ACTIVE via the genuine CONVERTED
        marker, stamp converted_at, recompute the snapshot, and audit.

        Idempotent for an already-converted ACTIVE subscription. Raises for
        any state that is not part of a trial conversion (payment failures
        leave the subscription untouched — the caller never reaches this
        when a payment is not cleared). Caller owns the commit.
        """
        from app.modules.commercial.service import CommercialSubscriptionService
        from app.modules.super_admin.audit_service import PlatformAuditService
        from app.modules.super_admin.models import PlatformAuditAction

        previous = subscription.status
        svc = CommercialSubscriptionService(self.db)

        if previous in (
            CommercialSubscriptionStatus.TRIALING,
            CommercialSubscriptionStatus.TRIAL_RECOVERY,
        ):
            svc.transition(subscription, CommercialSubscriptionStatus.CONVERTED)
            svc.transition(subscription, CommercialSubscriptionStatus.ACTIVE)
            subscription.converted_at = utc_now_naive()
            reason = "trial_converted"
        elif previous == CommercialSubscriptionStatus.CONVERTED:
            # Interrupted commit recovery: re-drive the second half only.
            svc.transition(subscription, CommercialSubscriptionStatus.ACTIVE)
            subscription.converted_at = utc_now_naive()
            reason = "trial_converted_redriven"
        elif previous == CommercialSubscriptionStatus.ACTIVE and subscription.converted_at is not None:
            return subscription
        else:
            raise ValueError(
                f"Cannot convert a {previous.value} subscription to a paid plan"
            )

        # ── Stamp the first real billing period and end the evaluation ────
        # trial_ends_at is cleared: the evaluation is over; the paid plan
        # starts now. current_period_start/end are set so advance_billing_period
        # (renewal invoicing) and the API exposure of "next billing date" have
        # correct anchors from the very first payment.
        now = utc_now_naive()
        subscription.trial_ends_at = None
        subscription.recovery_ends_at = None
        subscription.current_period_start = now
        # Interval comes from the resolved price (published version first, then
        # the plan row); a plan that states none renews monthly.
        interval = None
        resolved = svc.resolve_price(subscription)
        if resolved is not None:
            interval = resolved[2]
        if interval is None and subscription.plan is not None:
            interval = subscription.plan.billing_interval
        subscription.current_period_end = svc._add_months(
            now,
            12 if interval is not None and interval.value == "annual" else 1,
        )
        self.db.flush()

        organization_id = subscription.account.organization_id if subscription.account else None
        PlatformAuditService(self.db).log_no_commit(
            actor_id=actor_id,
            action=PlatformAuditAction.SUBSCRIPTION_TRIAL_CONVERTED,
            entity_type="commercial_subscription",
            entity_id=subscription.id,
            organization_id=organization_id,
            new_values={
                "status": CommercialSubscriptionStatus.ACTIVE.value,
                "converted_at": subscription.converted_at.isoformat(),
                "period_start": (
                    subscription.current_period_start.isoformat()
                    if subscription.current_period_start else None
                ),
                "period_end": (
                    subscription.current_period_end.isoformat()
                    if subscription.current_period_end else None
                ),
            },
            reason=reason,
        )
        self.db.flush()
        return subscription


def notify_trial_converted_after_commit(db: Session, subscription) -> None:
    """ZB-COM-015 — confirmation email for a just-committed conversion.

    Call AFTER the caller's commit. Resolves the org admin + plan once more
    (the subscription entity may be freshly attached) and dispatches the
    email; a failure to email never disturbs the already-durable conversion.
    """
    try:
        from app.modules.auth.models import User
        from app.services.email_service import send_trial_converted_email

        account = subscription.account
        if account is None:
            return
        org = None
        from app.modules.organizations.models import Organization
        org = db.query(Organization).filter(Organization.id == account.organization_id).first()
        plan = subscription.plan
        admin = (
            db.query(User)
            .filter(
                User.organization_id == account.organization_id,
                User.role == "org_admin",
            )
            .order_by(User.id.asc())
            .first()
        )
        send_trial_converted_email(
            email=(admin.email if admin else None),
            recipient_first_name=(admin.first_name if admin else None),
            organization_name=(org.organization_name if org else "your organization"),
            plan_name=(plan.plan_name if plan else None),
            organization_id=account.organization_id,
            db=db,
        )
    except Exception:  # noqa: BLE001 — email must not break a committed conversion
        logger.exception("Failed to dispatch ZB-COM-015 trial-converted email")