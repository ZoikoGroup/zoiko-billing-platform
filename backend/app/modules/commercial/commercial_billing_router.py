"""
modules/commercial/commercial_billing_router.py
-----------------------------------------------
Plane 1 — Commercial billing endpoints for the Super Admin Command Center.

Authenticated endpoints require capability checks. Public quote endpoints
(token-based, unauthenticated) are mounted separately.

DOCTRINE:
  - All capability checks use require_capability from core/capabilities.py
  - Public quote endpoints are OUTSIDE the authenticated router
  - No client-side money aggregation — all totals from backend
"""

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.core.capabilities import require_capability
from app.core.dependencies import get_current_super_admin
from app.core.exceptions import BadRequestException
from app.database import get_db
from app.modules.commercial.enums import (
    CommercialEvaluationConversionPolicy,
    CommercialEvaluationExpiryAction,
    CommercialEvaluationPaymentRequirement,
    CommercialQuoteStatus,
    PlatformInvoiceStatus,
    PlatformPaymentStatus,
)
from app.modules.commercial.models import (
    CommercialEvaluationProgram,
    CommercialEvaluationProgramCap,
    CommercialAccount,
    CommercialPlan,
    CommercialQuote,
    CommercialQuoteItem,
    EntitlementDefinition,
    PlatformCreditNote,
    PlatformInvoice,
    PlatformInvoiceItem,
    PlatformPayment,
    PlatformPaymentAllocation,
    PlatformRefund,
)
from app.modules.commercial.platform_invoice_service import PlatformInvoiceService
from app.modules.commercial.platform_payment_service import PlatformPaymentService
from app.modules.commercial.platform_reconciliation_service import PlatformReconciliationService
from app.modules.commercial.quote_service import CommercialQuoteService
from app.modules.super_admin.kill_switch_service import (
    PAUSE_PLATFORM_INVOICE_FINALIZATION,
    BillingBlockedError,
    BillingKillSwitchService,
)

logger = logging.getLogger("zoiko_billing.commercial.router")


def _maybe_complete_trial_conversion_on_allocation(db: Session, invoice_id: int, actor_id: int) -> Optional[int]:
    """§5.2 manual-invoicing path: a just-allocated payment that makes a
    trial-conversion invoice fully paid completes the conversion in the
    caller's transaction (same commit governs payment + subscription state).
    Mirrors the Stripe webhook trigger (first cleared payment) for orgs paid
    outside Stripe. Returns the converted subscription id, or None."""
    from app.modules.commercial.enums import CommercialSubscriptionStatus
    from app.modules.commercial.models import CommercialSubscription, PlatformInvoice
    from app.modules.commercial.trial_conversion_service import TrialConversionService

    invoice = db.query(PlatformInvoice).filter(PlatformInvoice.id == invoice_id).first()
    if (
        invoice is None
        or invoice.balance_due != 0
        or invoice.commercial_subscription_id is None
    ):
        return None

    subscription = (
        db.query(CommercialSubscription)
        .filter(CommercialSubscription.id == invoice.commercial_subscription_id)
        .first()
    )
    if subscription is None or subscription.status not in (
        CommercialSubscriptionStatus.TRIALING,
        CommercialSubscriptionStatus.TRIAL_RECOVERY,
    ):
        return None

    TrialConversionService(db).complete_trial_conversion(
        subscription=subscription, actor_id=actor_id,
    )
    return subscription.id


def _notify_trial_converted(db: Session, subscription_id: int) -> None:
    from app.modules.commercial.models import CommercialSubscription
    from app.modules.commercial.trial_conversion_service import (
        notify_trial_converted_after_commit,
    )

    subscription = (
        db.query(CommercialSubscription)
        .filter(CommercialSubscription.id == subscription_id)
        .first()
    )
    if subscription is not None:
        notify_trial_converted_after_commit(db, subscription)


# ═══════════════════════════════════════════════════════════════════════════════
# Schemas
# ═══════════════════════════════════════════════════════════════════════════════


class QuoteCreateRequest(BaseModel):
    account_id: int
    subject: Optional[str] = None
    notes: Optional[str] = None
    terms: Optional[str] = None
    valid_until: Optional[date] = None
    currency: str = "USD"
    subscription_id: Optional[int] = None


class QuoteItemRequest(BaseModel):
    line_number: int
    description: str
    quantity: Decimal = Decimal("1")
    unit_price: Decimal
    discount_amount: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")


class QuoteRejectRequest(BaseModel):
    reason: str = ""


class QuoteDiscountRequest(BaseModel):
    discount_amount: Decimal
    reason: Optional[str] = None
    approver_id: Optional[int] = None


class InvoiceCreateRequest(BaseModel):
    account_id: int
    subscription_id: Optional[int] = None
    issue_date: Optional[date] = None
    due_date: Optional[date] = None
    notes: Optional[str] = None
    currency: str = "USD"


class InvoiceItemRequest(BaseModel):
    line_number: int
    description: str
    quantity: Decimal = Decimal("1")
    unit_price: Decimal
    discount_amount: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")


class InvoiceVoidRequest(BaseModel):
    reason: str


class PaymentRecordRequest(BaseModel):
    account_id: int
    amount: Decimal
    currency: str = "USD"
    payment_method: Optional[str] = None
    transaction_id: Optional[str] = None
    notes: Optional[str] = None


class PaymentAllocateRequest(BaseModel):
    invoice_id: int
    amount: Decimal


class CreditNoteCreateRequest(BaseModel):
    account_id: int
    invoice_id: Optional[int] = None
    reason: Optional[str] = None
    subtotal: Decimal = Decimal("0")
    discount_amount: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")
    total_amount: Decimal
    currency: str = "USD"


class RefundCreateRequest(BaseModel):
    account_id: int
    invoice_id: Optional[int] = None
    payment_id: Optional[int] = None
    credit_note_id: Optional[int] = None
    amount: Decimal
    currency: str = "USD"
    reason: Optional[str] = None


class EvaluationProgramCreateRequest(BaseModel):
    plan_id: int
    duration_days: int
    payment_requirement: CommercialEvaluationPaymentRequirement = CommercialEvaluationPaymentRequirement.NONE
    conversion_policy: CommercialEvaluationConversionPolicy = CommercialEvaluationConversionPolicy.MANUAL
    expiry_action: CommercialEvaluationExpiryAction = CommercialEvaluationExpiryAction.SUSPEND
    approved_by: Optional[int] = None
    # §5 — the plan whose entitlement bundle is granted during the trial
    # (separate from plan_id, the plan whose signup triggers the program).
    # Per §5, the standard trial grants Professional's bundle regardless of
    # the signup plan.
    granted_plan_id: Optional[int] = None


class EvaluationProgramStatusRequest(BaseModel):
    is_active: bool


# ═══════════════════════════════════════════════════════════════════════════════
# Authenticated router (requires super_admin + capability)
# ═══════════════════════════════════════════════════════════════════════════════

router = APIRouter(
    prefix="/super-admin/commercial-billing",
    tags=["Plane 1 Commercial Billing"],
)


# ── Quotes ──────────────────────────────────────────────────────────────────

@router.post(
    "/quotes",
    status_code=status.HTTP_201_CREATED,
    summary="Create a commercial quote",
    dependencies=[Depends(require_capability("commercial_quote.write"))],
)
def create_quote(
    data: QuoteCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = CommercialQuoteService(db)
    quote = svc.create_quote(
        account_id=data.account_id,
        actor_id=current_user.id,
        subject=data.subject,
        notes=data.notes,
        terms=data.terms,
        valid_until=data.valid_until,
        currency=data.currency,
        subscription_id=data.subscription_id,
    )
    db.commit()
    # db.commit() expires every attribute on `quote` (Session default
    # expire_on_commit=True). Returning it unrefreshed serializes to `{}` —
    # FastAPI's fallback encoder for a non-Pydantic object reads
    # vars(obj)/__dict__ directly rather than going through the instrumented
    # attribute descriptors that would trigger SQLAlchemy's lazy reload, so
    # an expired object dumps empty even though every field is safely
    # persisted (compare `_serialize_public_quote`, which uses `.attr`
    # access and is unaffected). db.refresh() repopulates it synchronously.
    db.refresh(quote)
    return quote


@router.get(
    "/quotes",
    summary="List commercial quotes",
    dependencies=[Depends(require_capability("commercial_financial.read"))],
)
def list_quotes(
    db: Session = Depends(get_db),
    account_id: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
):
    query = db.query(CommercialQuote).options(
        joinedload(CommercialQuote.account).joinedload(CommercialAccount.organization)
    )
    if account_id:
        query = query.filter(CommercialQuote.commercial_account_id == account_id)
    if status_filter:
        query = query.filter(CommercialQuote.status == status_filter)
    quotes = query.order_by(CommercialQuote.created_at.desc()).limit(limit).all()
    return [_serialize_quote_summary(quote) for quote in quotes]


@router.get(
    "/quotes/{quote_id}",
    summary="Get a commercial quote",
    dependencies=[Depends(require_capability("commercial_financial.read"))],
)
def get_quote(quote_id: int, db: Session = Depends(get_db)):
    svc = CommercialQuoteService(db)
    return _serialize_quote_detail(svc._get_quote(quote_id))


@router.post(
    "/quotes/{quote_id}/items",
    status_code=status.HTTP_201_CREATED,
    summary="Add a line item to a DRAFT commercial quote",
    dependencies=[Depends(require_capability("commercial_quote.write"))],
)
def add_quote_item(
    quote_id: int,
    data: QuoteItemRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = CommercialQuoteService(db)
    item = svc.add_item(
        quote_id=quote_id,
        actor_id=current_user.id,
        line_number=data.line_number,
        description=data.description,
        quantity=data.quantity,
        unit_price=data.unit_price,
        discount_amount=data.discount_amount,
        tax_amount=data.tax_amount,
    )
    db.commit()
    db.refresh(item)  # see create_quote's comment on why this is required
    return item


@router.post(
    "/quotes/{quote_id}/discount",
    summary="Set a quote-level discount (amount + reason + approver, §B7)",
    dependencies=[Depends(require_capability("commercial_quote.write"))],
)
def set_quote_discount(
    quote_id: int,
    data: QuoteDiscountRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = CommercialQuoteService(db)
    quote = svc.set_discount(
        quote_id=quote_id,
        actor_id=current_user.id,
        discount_amount=data.discount_amount,
        reason=data.reason,
        approver_id=data.approver_id,
    )
    db.commit()
    db.refresh(quote)  # see create_quote's comment on why this is required
    return quote


@router.post(
    "/quotes/{quote_id}/send",
    summary="Send a commercial quote",
    dependencies=[Depends(require_capability("commercial_quote.write"))],
)
def send_quote(
    quote_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = CommercialQuoteService(db)
    quote = svc.send_quote(quote_id=quote_id, actor_id=current_user.id)
    db.commit()
    db.refresh(quote)  # see create_quote's comment on why this is required
    return quote


def _convert_and_invoice_accepted_quote(
    db: Session, quote: CommercialQuote, actor_id: Optional[int]
) -> None:
    """Acceptance is the billing trigger: an accepted quote is converted to a
    PlatformInvoice, finalized (DRAFT -> ISSUED), and emailed to the org's
    admin — no invoice is ever generated/sent before the org accepts a quote.

    A failure to email doesn't undo the acceptance/invoice: the invoice
    already exists and is valid, and PlatformInvoiceService.send() records
    its own delivery-attempt failure for later retry.
    """
    quote_svc = CommercialQuoteService(db)
    invoice_svc = PlatformInvoiceService(db)

    invoice = quote_svc.convert_to_invoice(quote_id=quote.id, actor_id=actor_id)
    db.commit()

    invoice = invoice_svc.finalize(invoice_id=invoice.id, actor_id=actor_id)
    db.commit()

    try:
        invoice_svc.send(invoice_id=invoice.id, actor_id=actor_id)
    except Exception:
        logger.exception(
            "Failed to auto-send invoice %s after quote %s acceptance",
            invoice.id,
            quote.id,
        )
    db.commit()


@router.post(
    "/quotes/{quote_id}/approve",
    summary="Approve a commercial quote (enforces approver != creator)",
    dependencies=[Depends(require_capability("commercial_quote.approve"))],
)
def approve_quote(
    quote_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = CommercialQuoteService(db)
    quote = svc.approve_quote(quote_id=quote_id, actor_id=current_user.id)
    db.commit()
    _convert_and_invoice_accepted_quote(db, quote, current_user.id)
    # _convert_and_invoice_accepted_quote() commits multiple times (its own
    # invoice creation/finalize/send steps), each of which re-expires every
    # object in the session, including `quote` — refresh right before
    # returning it (see create_quote's comment for the full explanation).
    db.refresh(quote)
    return quote


@router.post(
    "/quotes/{quote_id}/reject",
    summary="Reject a commercial quote",
    dependencies=[Depends(require_capability("commercial_quote.approve"))],
)
def reject_quote(
    quote_id: int,
    data: QuoteRejectRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = CommercialQuoteService(db)
    quote = svc.reject_quote(
        quote_id=quote_id, actor_id=current_user.id, reason=data.reason
    )
    db.commit()
    db.refresh(quote)  # see create_quote's comment on why this is required
    return quote


@router.post(
    "/quotes/{quote_id}/convert",
    summary="Convert an accepted quote to a platform invoice",
    dependencies=[Depends(require_capability("commercial_quote.write"))],
)
def convert_quote(
    quote_id: int,
    due_date: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = CommercialQuoteService(db)
    invoice = svc.convert_to_invoice(
        quote_id=quote_id, actor_id=current_user.id, due_date=due_date
    )
    db.commit()
    db.refresh(invoice)  # see create_quote's comment on why this is required
    return invoice


# ── Platform Invoices ───────────────────────────────────────────────────────

@router.post(
    "/invoices",
    status_code=status.HTTP_201_CREATED,
    summary="Create a platform invoice",
    dependencies=[Depends(require_capability("commercial_financial.write"))],
)
def create_invoice(
    data: InvoiceCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = PlatformInvoiceService(db)
    invoice = svc.create_draft(
        account_id=data.account_id,
        actor_id=current_user.id,
        subscription_id=data.subscription_id,
        issue_date=data.issue_date,
        due_date=data.due_date,
        notes=data.notes,
        currency=data.currency,
    )
    db.commit()
    db.refresh(invoice)  # see create_quote's comment on why this is required
    return invoice


@router.get(
    "/invoices",
    summary="List platform invoices",
    dependencies=[Depends(require_capability("commercial_financial.read"))],
)
def list_invoices(
    db: Session = Depends(get_db),
    account_id: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
):
    query = db.query(PlatformInvoice).options(
        joinedload(PlatformInvoice.account).joinedload(CommercialAccount.organization)
    )
    if account_id:
        query = query.filter(PlatformInvoice.commercial_account_id == account_id)
    if status_filter:
        query = query.filter(PlatformInvoice.status == status_filter)
    invoices = query.order_by(PlatformInvoice.created_at.desc()).limit(limit).all()
    return [_serialize_invoice_summary(invoice) for invoice in invoices]


@router.get(
    "/invoices/{invoice_id}",
    summary="Get a platform invoice",
    dependencies=[Depends(require_capability("commercial_financial.read"))],
)
def get_invoice(invoice_id: int, db: Session = Depends(get_db)):
    svc = PlatformInvoiceService(db)
    return _serialize_invoice_detail(svc._get_invoice(invoice_id))


@router.post(
    "/invoices/{invoice_id}/finalize",
    summary="Finalize a platform invoice (DRAFT → ISSUED)",
    dependencies=[Depends(require_capability("commercial_financial.write"))],
)
def finalize_invoice(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    # Circuit breaker check
    ks = BillingKillSwitchService(db)
    if not ks.is_enabled(PAUSE_PLATFORM_INVOICE_FINALIZATION):
        ks.ensure_switch(PAUSE_PLATFORM_INVOICE_FINALIZATION)

    svc = PlatformInvoiceService(db)
    invoice = svc.finalize(invoice_id=invoice_id, actor_id=current_user.id)
    db.commit()
    db.refresh(invoice)  # see create_quote's comment on why this is required
    return invoice


@router.post(
    "/invoices/{invoice_id}/send",
    summary="Send an issued platform invoice to the org's admin by email",
    dependencies=[Depends(require_capability("commercial_financial.write"))],
)
def send_invoice(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = PlatformInvoiceService(db)
    invoice = svc.send(invoice_id=invoice_id, actor_id=current_user.id)
    db.commit()
    db.refresh(invoice)  # see create_quote's comment on why this is required
    return invoice


@router.post(
    "/invoices/{invoice_id}/void",
    summary="Void a platform invoice",
    dependencies=[Depends(require_capability("commercial_financial.write"))],
)
def void_invoice(
    invoice_id: int,
    data: InvoiceVoidRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = PlatformInvoiceService(db)
    invoice = svc.void(
        invoice_id=invoice_id, actor_id=current_user.id, reason=data.reason
    )
    db.commit()
    db.refresh(invoice)  # see create_quote's comment on why this is required
    return invoice


@router.post(
    "/invoices/{invoice_id}/items",
    status_code=status.HTTP_201_CREATED,
    summary="Add item to a platform invoice (DRAFT only)",
    dependencies=[Depends(require_capability("commercial_financial.write"))],
)
def add_invoice_item(
    invoice_id: int,
    data: InvoiceItemRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = PlatformInvoiceService(db)
    item = svc.add_item(
        invoice_id=invoice_id,
        actor_id=current_user.id,
        line_number=data.line_number,
        description=data.description,
        quantity=data.quantity,
        unit_price=data.unit_price,
        discount_amount=data.discount_amount,
        tax_amount=data.tax_amount,
    )
    db.commit()
    db.refresh(item)  # see create_quote's comment on why this is required
    return item


# ── Platform Payments ───────────────────────────────────────────────────────

@router.post(
    "/payments",
    status_code=status.HTTP_201_CREATED,
    summary="Record a platform payment",
    dependencies=[Depends(require_capability("commercial_payment.write"))],
)
def record_payment(
    data: PaymentRecordRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = PlatformPaymentService(db)
    payment = svc.record(
        account_id=data.account_id,
        actor_id=current_user.id,
        amount=data.amount,
        currency=data.currency,
        payment_method=data.payment_method,
        transaction_id=data.transaction_id,
        notes=data.notes,
    )
    db.commit()
    db.refresh(payment)  # see create_quote's comment on why this is required
    return payment


def _payment_out(db, payments):
    """Payments as dicts with `unallocated_amount` = amount minus its allocations: what a payment holds that is not
    yet applied to an invoice (an overpayment, or money received before an invoice existed). Shown in the admin
    payments list and allocatable to another invoice later."""
    from sqlalchemy import func

    ids = [p.id for p in payments]
    allocated = dict(db.query(PlatformPaymentAllocation.platform_payment_id, func.sum(PlatformPaymentAllocation.amount))
                     .filter(PlatformPaymentAllocation.platform_payment_id.in_(ids))
                     .group_by(PlatformPaymentAllocation.platform_payment_id).all()) if ids else {}
    out = []
    for p in payments:
        row = {c.name: getattr(p, c.name) for c in p.__table__.columns}
        row["unallocated_amount"] = (p.amount or 0) - (allocated.get(p.id) or 0)
        out.append(row)
    return out


@router.get(
    "/payments",
    summary="List platform payments",
    dependencies=[Depends(require_capability("commercial_financial.read"))],
)
def list_payments(
    db: Session = Depends(get_db),
    account_id: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
):
    query = db.query(PlatformPayment)
    if account_id:
        query = query.filter(PlatformPayment.commercial_account_id == account_id)
    if status_filter:
        query = query.filter(PlatformPayment.status == status_filter)
    return _payment_out(db, query.order_by(PlatformPayment.created_at.desc()).limit(limit).all())


@router.post(
    "/payments/{payment_id}/allocate",
    summary="Allocate a payment to an invoice",
    dependencies=[Depends(require_capability("commercial_payment.write"))],
)
def allocate_payment(
    payment_id: int,
    data: PaymentAllocateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = PlatformPaymentService(db)
    allocation = svc.allocate(
        payment_id=payment_id,
        invoice_id=data.invoice_id,
        amount=data.amount,
        actor_id=current_user.id,
    )
    trial_converted_id = _maybe_complete_trial_conversion_on_allocation(db, data.invoice_id, current_user.id)
    # A manually-allocated payment that settles a self-serve upgrade invoice
    # applies the plan swap, same as the Stripe webhook does.
    from app.modules.commercial.models import PlatformInvoice
    from app.modules.commercial.plan_change_billing import complete_plan_change_for_invoice

    complete_plan_change_for_invoice(
        db,
        db.query(PlatformInvoice).filter(PlatformInvoice.id == data.invoice_id).first(),
        actor_id=current_user.id,
    )
    db.commit()
    db.refresh(allocation)  # see create_quote's comment on why this is required
    if trial_converted_id is not None:
        _notify_trial_converted(db, trial_converted_id)
    return allocation


@router.post(
    "/payments/{payment_id}/deallocate",
    summary="Deallocate a payment from an invoice",
    dependencies=[Depends(require_capability("commercial_payment.write"))],
)
def deallocate_payment(
    payment_id: int,
    invoice_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    svc = PlatformPaymentService(db)
    svc.deallocate(
        payment_id=payment_id,
        invoice_id=invoice_id,
        actor_id=current_user.id,
    )
    db.commit()
    return {"status": "deallocated"}


# ── Reconciliation ──────────────────────────────────────────────────────────

@router.post(
    "/reconciliation/run",
    summary="Run platform ledger reconciliation",
    dependencies=[Depends(require_capability("commercial_financial.read"))],
)
def run_reconciliation(
    db: Session = Depends(get_db),
):
    svc = PlatformReconciliationService(db)
    run = svc.run_reconciliation(trigger="manual")
    db.commit()
    db.refresh(run)  # see create_quote's comment on why this is required
    return run


@router.get(
    "/reconciliation/runs",
    summary="List reconciliation runs",
    dependencies=[Depends(require_capability("commercial_financial.read"))],
)
def list_reconciliation_runs(
    db: Session = Depends(get_db),
    limit: int = Query(20, ge=1, le=100),
):
    from app.modules.super_admin.models import ReconciliationRun

    return (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.plane == "plane1")
        .order_by(ReconciliationRun.started_at.desc())
        .limit(limit)
        .all()
    )


# ── Evaluation Programs (§B3) ────────────────────────────────────────────────
# Minimum-viable CRUD: create a program (starts is_active=False — a create
# does NOT itself grant any trial) and toggle is_active. No program is ever
# seeded; activating one is a deliberate business decision made here, by a
# platform_administrator, not by this codebase on anyone's behalf.

def _evaluation_program_actors(db: Session, programs) -> dict:
    """{user_id: {"name", "email"}} for every created_by / approved_by in
    ``programs`` — one query, so the UI can show a person instead of
    "user #2"."""
    from app.modules.auth.models import User

    ids = {uid for p in programs for uid in (p.created_by, p.approved_by) if uid is not None}
    if not ids:
        return {}
    actors = {}
    for user in db.query(User).filter(User.id.in_(ids)).all():
        name = " ".join(part for part in (user.first_name, user.last_name) if part and part.strip()).strip()
        actors[user.id] = {"name": name or None, "email": user.email}
    return actors


def _serialize_evaluation_program(program: CommercialEvaluationProgram, actors: Optional[dict] = None) -> dict:
    caps = program.caps or []
    if actors is None:
        from sqlalchemy.orm import object_session

        session = object_session(program)
        actors = _evaluation_program_actors(session, [program]) if session is not None else {}
    created_by_actor = actors.get(program.created_by) or {}
    approved_by_actor = actors.get(program.approved_by) or {}
    return {
        "id": program.id,
        "plan_id": program.plan_id,
        "plan_code": program.plan.plan_code if program.plan else None,
        "plan_name": program.plan.plan_name if program.plan else None,
        "granted_plan_id": program.granted_plan_id,
        "granted_plan_code": program.granted_plan.plan_code if program.granted_plan else None,
        "granted_plan_name": program.granted_plan.plan_name if program.granted_plan else None,
        "is_active": program.is_active,
        "duration_days": program.duration_days,
        "payment_requirement": program.payment_requirement.value,
        "conversion_policy": program.conversion_policy.value,
        "expiry_action": program.expiry_action.value,
        "created_by": program.created_by,
        "created_by_name": created_by_actor.get("name"),
        "created_by_email": created_by_actor.get("email"),
        "approved_by": program.approved_by,
        "approved_by_name": approved_by_actor.get("name"),
        "approved_by_email": approved_by_actor.get("email"),
        "created_at": program.created_at.isoformat() if program.created_at else None,
        "caps": [
            {
                "id": cap.id,
                "entitlement_definition_id": cap.entitlement_definition_id,
                "entitlement_key": cap.entitlement_definition.key
                if cap.entitlement_definition
                else None,
                "value_type": cap.entitlement_definition.value_type.value
                if cap.entitlement_definition
                else None,
                "cap_value": cap.cap_value,
            }
            for cap in caps
        ],
    }


@router.post(
    "/evaluation-programs",
    status_code=status.HTTP_201_CREATED,
    summary="Create a Plane 1 evaluation/trial program for one plan (§B3) — starts inactive",
    dependencies=[Depends(require_capability("commercial_evaluation_program.write"))],
)
def create_evaluation_program(
    data: EvaluationProgramCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    plan = db.query(CommercialPlan).filter(CommercialPlan.id == data.plan_id).first()
    if plan is None:
        raise BadRequestException(f"CommercialPlan {data.plan_id} not found")
    if data.duration_days <= 0:
        raise BadRequestException("duration_days must be positive")
    # Only behaviour the system really performs can be configured: a trial ends
    # with the customer paying to continue, and otherwise the account is suspended
    # (see tasks/trial_expiry.py). Auto-charge and downgrade do not exist, so a new
    # program may not promise them. Existing programs are left untouched.
    if data.conversion_policy != CommercialEvaluationConversionPolicy.MANUAL:
        raise BadRequestException("Only manual conversion is supported: the customer pays to continue.")
    if data.expiry_action != CommercialEvaluationExpiryAction.SUSPEND:
        raise BadRequestException("Only suspension at the end of the recovery window is supported.")
    if data.granted_plan_id is not None:
        granted_plan = (
            db.query(CommercialPlan)
            .filter(CommercialPlan.id == data.granted_plan_id)
            .first()
        )
        if granted_plan is None:
            raise BadRequestException(f"granted_plan_id {data.granted_plan_id} not found")

    program = CommercialEvaluationProgram(
        plan_id=data.plan_id,
        is_active=False,
        duration_days=data.duration_days,
        payment_requirement=data.payment_requirement,
        conversion_policy=data.conversion_policy,
        expiry_action=data.expiry_action,
        created_by=current_user.id,
        approved_by=data.approved_by,
        granted_plan_id=data.granted_plan_id,
    )
    db.add(program)
    db.commit()
    db.refresh(program)
    return _serialize_evaluation_program(program)


@router.get(
    "/evaluation-programs",
    summary="List Plane 1 evaluation/trial programs",
    dependencies=[Depends(require_capability("commercial_financial.read"))],
)
def list_evaluation_programs(db: Session = Depends(get_db)):
    programs = db.query(CommercialEvaluationProgram).order_by(CommercialEvaluationProgram.id.desc()).all()
    actors = _evaluation_program_actors(db, programs)
    return [_serialize_evaluation_program(p, actors) for p in programs]


@router.patch(
    "/evaluation-programs/{program_id}/status",
    summary="Activate or deactivate an evaluation program (§B3 — the explicit on/off switch)",
    dependencies=[Depends(require_capability("commercial_evaluation_program.write"))],
)
def set_evaluation_program_status(
    program_id: int,
    data: EvaluationProgramStatusRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    program = db.query(CommercialEvaluationProgram).filter(CommercialEvaluationProgram.id == program_id).first()
    if program is None:
        raise BadRequestException(f"CommercialEvaluationProgram {program_id} not found")
    if data.is_active and program.approved_by is None:
        raise BadRequestException(
            "Cannot activate an evaluation program with no approved_by — §B3 requires a logged approval. "
            "Approve it first."
        )
    if program.is_active != data.is_active:
        program.is_active = data.is_active
        PlatformAuditService(db).log_no_commit(
            actor_id=current_user.id,
            actor_role="super_admin",
            action=PlatformAuditAction.ACTIVATE if data.is_active else PlatformAuditAction.DEACTIVATE,
            entity_type="CommercialEvaluationProgram",
            entity_id=program.id,
            old_values={"is_active": not data.is_active},
            new_values={"is_active": data.is_active},
        )
    db.commit()
    db.refresh(program)
    return _serialize_evaluation_program(program)


@router.post(
    "/evaluation-programs/{program_id}/approve",
    summary="Record the §B3 approval for an evaluation program so it can be activated",
    dependencies=[Depends(require_capability("commercial_evaluation_program.write"))],
)
def approve_evaluation_program(
    program_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_super_admin),
):
    """Sets approved_by to the calling Super Admin (the creator may approve
    their own program) and writes the approval to the platform audit trail.
    Approval does not activate the program — that stays an explicit,
    separate switch."""
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    program = db.query(CommercialEvaluationProgram).filter(CommercialEvaluationProgram.id == program_id).first()
    if program is None:
        raise BadRequestException(f"CommercialEvaluationProgram {program_id} not found")
    if program.approved_by is not None:
        raise BadRequestException(
            f"CommercialEvaluationProgram {program_id} is already approved (by user #{program.approved_by})."
        )
    program.approved_by = current_user.id
    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role="super_admin",
        action=PlatformAuditAction.UPDATE,
        entity_type="CommercialEvaluationProgram",
        entity_id=program.id,
        old_values={"approved_by": None},
        new_values={"approved_by": current_user.id},
        metadata={"event": "evaluation_program_approved"},
    )
    db.commit()
    db.refresh(program)
    return _serialize_evaluation_program(program)


# ═══════════════════════════════════════════════════════════════════════════════
# Public (unauthenticated) quote + invoice endpoints
# Mounted OUTSIDE the authenticated router (see main.py). Responses are
# hand-built dicts, never raw ORM objects — this is the one place in the
# module reachable with no auth, so internal FK ids (commercial_account_id,
# created_by, discount_approver_id, ...) must never leak into the payload.
# ═══════════════════════════════════════════════════════════════════════════════

public_quote_router = APIRouter(
    prefix="/commercial-quotes/public",
    tags=["Plane 1 Quotes (Public)"],
)

public_invoice_router = APIRouter(
    prefix="/commercial-invoices/public",
    tags=["Plane 1 Invoices (Public)"],
)


class PublicQuoteRejectRequest(BaseModel):
    reason: str = ""


def _serialize_public_quote_item(item) -> dict:
    return {
        "line_number": item.line_number,
        "description": item.description,
        "quantity": str(item.quantity),
        "unit_price": str(item.unit_price),
        "discount_amount": str(item.discount_amount),
        "tax_amount": str(item.tax_amount),
        "total": str(item.total),
    }


def _serialize_public_quote(quote: CommercialQuote) -> dict:
    return {
        "quote_number": quote.quote_number,
        "status": quote.status.value,
        "subject": quote.subject,
        "notes": quote.notes,
        "terms": quote.terms,
        "currency": quote.currency,
        "subtotal": str(quote.subtotal),
        "discount_amount": str(quote.discount_amount),
        "tax_amount": str(quote.tax_amount),
        "total_amount": str(quote.total_amount),
        "valid_until": quote.valid_until.isoformat() if quote.valid_until else None,
        "created_at": quote.created_at.isoformat() if quote.created_at else None,
        "items": [
            _serialize_public_quote_item(i)
            for i in sorted(quote.items, key=lambda i: i.line_number)
        ],
    }


def _serialize_public_invoice_item(item) -> dict:
    return {
        "line_number": item.line_number,
        "description": item.description,
        "quantity": str(item.quantity),
        "unit_price": str(item.unit_price),
        "discount_amount": str(item.discount_amount),
        "tax_amount": str(item.tax_amount),
        "total": str(item.total),
    }


def _serialize_public_invoice(invoice: PlatformInvoice) -> dict:
    return {
        "invoice_number": invoice.invoice_number,
        "status": invoice.status.value,
        "notes": invoice.notes,
        "currency": invoice.currency,
        "issue_date": invoice.issue_date.isoformat() if invoice.issue_date else None,
        "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
        "subtotal": str(invoice.subtotal),
        "discount_amount": str(invoice.discount_amount),
        "tax_amount": str(invoice.tax_amount),
        "total_amount": str(invoice.total_amount),
        "paid_amount": str(invoice.paid_amount),
        "balance_due": str(invoice.balance_due),
        "recipient_org_name": (
            invoice.account.organization.organization_name
            if invoice.account and invoice.account.organization
            else None
        ),
        "items": [
            _serialize_public_invoice_item(i)
            for i in sorted(invoice.items, key=lambda i: i.line_number)
        ],
    }


def _masked_identifier(value):
    from app.modules.tax.identifier_crypto import mask_or_none
    return mask_or_none(value)


def _serialize_organization_summary(invoice: PlatformInvoice) -> dict:
    organization = invoice.account.organization if invoice.account else None
    if not organization:
        return {}
    return {
        "id": organization.id,
        "name": organization.organization_name,
        "display_name": organization.display_name,
        "code": organization.organization_code,
        "legal_name": organization.legal_name,
        "email": organization.email,
        "phone": organization.phone,
        "address": organization.address,
        "city": organization.city,
        "state": organization.state,
        "country": organization.country,
        "postal_code": organization.postal_code,
        "tax_no": _masked_identifier(organization.tax_no),
        "registration_number": organization.registration_number,
    }


def _serialize_quote_summary(quote: CommercialQuote) -> dict:
    organization = _serialize_organization_summary(quote)
    return {
        "id": quote.id,
        "commercial_account_id": quote.commercial_account_id,
        "quote_number": quote.quote_number,
        "status": quote.status.value,
        "subject": quote.subject,
        "currency": quote.currency,
        "subtotal": str(quote.subtotal),
        "discount_amount": str(quote.discount_amount),
        "tax_amount": str(quote.tax_amount),
        "total_amount": str(quote.total_amount),
        "valid_until": quote.valid_until.isoformat() if quote.valid_until else None,
        "organization": organization,
        "organization_name": organization.get("name"),
        "created_at": quote.created_at.isoformat() if quote.created_at else None,
    }


def _serialize_invoice_summary(invoice: PlatformInvoice) -> dict:
    payment_status = invoice.payment_status.value
    return {
        "id": invoice.id,
        "commercial_account_id": invoice.commercial_account_id,
        "invoice_number": invoice.invoice_number,
        "status": invoice.status.value,
        "invoice_type": invoice.invoice_type.value,
        "currency": invoice.currency,
        "issue_date": invoice.issue_date.isoformat() if invoice.issue_date else None,
        "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
        "total_amount": str(invoice.total_amount),
        "paid_amount": str(invoice.paid_amount),
        "balance_due": str(invoice.balance_due),
        "delivery_status": invoice.delivery_status.value,
        "payment_status": payment_status,
        "paid_at": invoice.paid_at.isoformat() if invoice.paid_at else None,
        "is_paid": payment_status == "full" or invoice.balance_due == 0,
        "organization": _serialize_organization_summary(invoice),
        "organization_name": (
            invoice.account.organization.organization_name
            if invoice.account and invoice.account.organization
            else None
        ),
        "created_at": invoice.created_at.isoformat() if invoice.created_at else None,
    }


def _serialize_quote_detail(quote: CommercialQuote) -> dict:
    """Authenticated (Super Admin) quote detail — same item/money shape as
    the public serializer, plus internal fields safe only for staff eyes."""
    data = _serialize_public_quote(quote)
    data.update(
        {
            "id": quote.id,
            "commercial_account_id": quote.commercial_account_id,
            "organization": _serialize_organization_summary(quote),
            "created_by": quote.created_by,
            "public_token": quote.public_token,
            "discount_reason": quote.discount_reason,
            "discount_approver_id": quote.discount_approver_id,
        }
    )
    return data


def _serialize_invoice_detail(invoice: PlatformInvoice) -> dict:
    """Authenticated (Super Admin) invoice detail — same item/money shape as
    the public serializer, plus internal fields safe only for staff eyes."""
    data = _serialize_public_invoice(invoice)
    data.update(
        {
            "id": invoice.id,
            "commercial_account_id": invoice.commercial_account_id,
            "created_by": invoice.created_by,
            "public_token": invoice.public_token,
            "delivery_status": invoice.delivery_status.value,
            "payment_status": invoice.payment_status.value,
            "paid_at": invoice.paid_at.isoformat() if invoice.paid_at else None,
            "is_paid": invoice.payment_status.value == "full" or invoice.balance_due == 0,
            "organization": _serialize_organization_summary(invoice),
            "delivery_attempts": [
                {
                    "channel": a.channel,
                    "provider": a.provider,
                    "attempted_at": a.attempted_at.isoformat() if a.attempted_at else None,
                    "result": a.result,
                    "error_detail": a.error_detail,
                }
                for a in sorted(invoice.delivery_attempts, key=lambda a: a.attempted_at or datetime.min)
            ],
        }
    )
    return data


def _public_quote_or_404(svc: "CommercialQuoteService", token: str):
    """Resolve a public quote link token, or 404. The service raises
    ValueError("Quote not found or link expired") for an unknown token, which
    these unauthenticated routes used to let escape as an HTTP 500 -- the same
    mapping the platform invoice checkout route already applies."""
    try:
        return svc.get_public_quote(token)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@public_quote_router.get(
    "/{token}",
    summary="Publicly view a quote via signed link token",
)
def get_public_quote(token: str, db: Session = Depends(get_db)):
    svc = CommercialQuoteService(db)
    return _serialize_public_quote(_public_quote_or_404(svc, token))


@public_quote_router.post(
    "/{token}/accept",
    summary="Publicly accept a quote via signed link token",
)
def accept_public_quote(token: str, db: Session = Depends(get_db)):
    svc = CommercialQuoteService(db)
    _public_quote_or_404(svc, token)
    try:
        quote = svc.accept_public_quote(token)
    except ValueError as e:  # e.g. "Quote cannot be accepted in status: ..."
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    db.commit()
    _convert_and_invoice_accepted_quote(db, quote, quote.created_by)
    return _serialize_public_quote(quote)


@public_quote_router.post(
    "/{token}/reject",
    summary="Publicly reject a quote via signed link token",
)
def reject_public_quote(
    token: str,
    data: PublicQuoteRejectRequest,
    db: Session = Depends(get_db),
):
    svc = CommercialQuoteService(db)
    _public_quote_or_404(svc, token)
    try:
        quote = svc.reject_public_quote(token, data.reason)
    except ValueError as e:  # e.g. "Quote cannot be rejected in status: ..."
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    db.commit()
    return _serialize_public_quote(quote)


@public_invoice_router.get(
    "/{token}",
    summary="Publicly view a platform invoice via signed link token",
)
def get_public_invoice(token: str, db: Session = Depends(get_db)):
    svc = PlatformInvoiceService(db)
    try:
        invoice = svc.get_public_invoice(token)
    except ValueError as e:  # unknown/expired link token
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    from app.modules.commercial.platform_stripe_service import PlatformStripeService

    # Lets the page show payment instructions instead of a Pay button that
    # can only dead-end (no platform key, or an organization the charging
    # guards refuse). A boolean only — nothing about the key or the
    # organization's classification is exposed.
    available = PlatformStripeService(db).account_can_pay_online(invoice.account)
    return {**_serialize_public_invoice(invoice), "online_payment_available": available}
