"""modules/commercial/platform_stripe_router.py
--------------------------------------------------
Plane 1 — Stripe Checkout + webhook endpoints for Zoiko-billing-the-org.

Two routers, both mounted OUTSIDE the authenticated commercial_billing_router:
  - checkout_router: public (token-based), lets an org start a Checkout
    Session for its own platform invoice with no login.
  - webhook_router: Stripe cannot send a JWT — verifies Stripe-Signature
    itself. A NEW endpoint/secret (PLATFORM_STRIPE_WEBHOOK_SECRET), never
    /billing/webhooks/stripe.
"""

import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.database import get_db
from app.modules.commercial.platform_invoice_service import PlatformInvoiceService
from app.modules.commercial.platform_stripe_service import PlatformStripeService

logger = logging.getLogger(__name__)

checkout_router = APIRouter(
    prefix="/commercial-invoices/public",
    tags=["Plane 1 Invoices (Public)"],
)

webhook_router = APIRouter(prefix="/commercial/stripe", tags=["Plane 1 Stripe Webhook"])


@checkout_router.post(
    "/{token}/checkout",
    summary="Start a Stripe Checkout session to pay a platform invoice via its public link",
)
def create_checkout_session(token: str, db: Session = Depends(get_db)):
    invoice_svc = PlatformInvoiceService(db)
    try:
        invoice = invoice_svc.get_public_invoice(token)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    try:
        return PlatformStripeService(db).create_checkout_session_for_invoice(invoice)
    except BadRequestException as e:
        # e.message, not str(e): Starlette's HTTPException.__str__ prefixes the
        # status ("400: Online payment is not available yet...") and that text
        # was shown verbatim on the public Pay Now page.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=e.message)
    except Exception as e:
        # A Stripe API failure (bad/missing key, network, rejected request)
        # used to surface as an unhandled HTTP 500 on a public page. Report it
        # as an upstream failure instead; nothing was committed (the PENDING
        # payment row is only committed after the session is created).
        if type(e).__module__.split(".")[0] != "stripe":
            raise
        logger.warning("Platform Stripe checkout failed for invoice %s: %s", invoice.id, e)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The payment provider could not start checkout. Please try again shortly.",
        )


@checkout_router.post(
    "/{token}/confirm",
    summary="Confirm a completed Stripe Checkout session for a platform invoice (success-page return)",
)
def confirm_checkout_session(token: str, session_id: str, db: Session = Depends(get_db)):
    invoice_svc = PlatformInvoiceService(db)
    try:
        invoice = invoice_svc.get_public_invoice(token)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    try:
        result = PlatformStripeService(db).confirm_checkout_session(invoice, session_id)
    except BadRequestException as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=e.message)
    except Exception as e:
        if type(e).__module__.split(".")[0] != "stripe":
            raise
        logger.warning("Platform Stripe confirm failed for invoice %s: %s", invoice.id, e)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not reach the payment provider to confirm the payment.",
        )
    # Only the outcome goes back to the (unauthenticated) caller.
    return {
        "status": result.get("status"),
        "invoice_status": invoice.status.value,
        # Paid, but the plan could not be switched on automatically; Zoiko
        # has been alerted. Lets the success page say so instead of
        # claiming the plan is active.
        "activation_pending_review": bool(result.get("activation_pending_review")),
    }


@webhook_router.post("/webhook", status_code=status.HTTP_200_OK)
async def platform_stripe_webhook(
    request: Request,
    stripe_signature: str = Header(..., alias="Stripe-Signature"),
    db: Session = Depends(get_db),
):
    svc = PlatformStripeService(db)
    try:
        result = svc.handle_webhook_event(await request.body(), stripe_signature)
    except BadRequestException as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=e.message)
    except Exception:
        # Signal Stripe to retry; internal error strings must not leak.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook processing failed; the event will be retried",
        )
    return result
