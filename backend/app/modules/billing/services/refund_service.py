from app.core.time_utils import utc_now_naive
import logging
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    ForbiddenException,
)
from app.modules.billing.models import (
    BillingAuditAction,
    CommunicationEventStatus,
    CommunicationEventType,
    CreditNoteStatus,
    InvoiceStatus,
    Payment,
    PaymentStatus,
    Refund,
    RefundCommunication,
    RefundSource,
    RefundStatus,
    RefundStatusHistory,
)
from app.modules.billing.repositories.credit import (
    CreditNoteRepository,
    RefundCommunicationRepository,
    RefundRepository,
    RefundStatusHistoryRepository,
)
from app.modules.billing.repositories.invoice import InvoiceRepository
from app.modules.billing.repositories.payment import PaymentRepository
from app.modules.billing.utils.document_dates import document_date
from app.modules.billing.services.issuing_company import issuer_branding
from app.modules.tax.decision_reason import require_decision_reason
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.services.base import (
    filter_allowed, render_document_number, safe_commit_and_refresh, sequence_window_start,
)
from app.modules.billing.models import Refund as RefundModel
from app.modules.billing.models import CreditNote as CreditNoteModel
from app.modules.billing.models import Invoice as InvoiceModel
from app.modules.billing.models import NumberFormat, SequenceReset
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.payment_service import PaymentService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.utils.currency_utils import format_amount, round_money
from app.services.email_service import send_refund_email

logger = logging.getLogger("zoiko_billing")

def _email_event_id(kind: str, record_id, trigger: str) -> str:
    """Dedupe scope for a record email: the automatic send happens once per
    record; every manual resend is its own send."""
    if trigger == "manual_resend":
        import uuid
        return f"{kind}:{record_id}:resend:{uuid.uuid4().hex}"
    return f"{kind}:{record_id}:{trigger}"


REFUND_ALLOWED_FIELDS = {
    "customer_id", "refund_number", "refund_type", "amount",
    "payment_id", "invoice_id", "credit_note_id",
    "refund_source", "refund_method", "reason", "notes",
    "gateway", "gateway_refund_id", "reference_number",
    "currency", "exchange_rate", "idempotency_key",
}


class RefundService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = RefundRepository(db)
        self.history_repo = RefundStatusHistoryRepository(db)
        self.comms_repo = RefundCommunicationRepository(db)
        self.payment_repo = PaymentRepository(db)
        self.invoice_repo = InvoiceRepository(db)
        self.credit_note_repo = CreditNoteRepository(db)
        self.customer_service = CustomerService(db)
        self.audit = BillingAuditService(db)
        self.invoice_service = InvoiceService(db)
        self.payment_service = PaymentService(db)

    # ── Status Machine ──────────────────────────────────────────────────────
    # Draft -> Pending Approval -> Approved -> Processing -> Completed
    #                                                      -> Failed
    # Draft/Pending Approval/Approved -> Cancelled; Pending Approval -> Rejected
    # RefundStatus.PENDING is a legacy pre-RC2-Phase-2 value kept only so
    # rows created before this migration can still be progressed/cancelled.

    def _validate_status_transition(self, current: RefundStatus, target: RefundStatus) -> None:
        valid = {
            RefundStatus.DRAFT: [RefundStatus.PENDING_APPROVAL, RefundStatus.CANCELLED],
            RefundStatus.PENDING: [RefundStatus.PROCESSING, RefundStatus.CANCELLED],
            RefundStatus.PENDING_APPROVAL: [RefundStatus.APPROVED, RefundStatus.REJECTED, RefundStatus.CANCELLED],
            RefundStatus.APPROVED: [RefundStatus.PROCESSING, RefundStatus.CANCELLED],
            RefundStatus.PROCESSING: [RefundStatus.COMPLETED, RefundStatus.FAILED],
            RefundStatus.COMPLETED: [],
            RefundStatus.FAILED: [RefundStatus.PROCESSING, RefundStatus.CANCELLED],
            RefundStatus.REJECTED: [],
            RefundStatus.CANCELLED: [],
        }
        if target not in valid.get(current, []):
            raise BadRequestException(f"Cannot transition refund from {current.value} to {target.value}")

    def _record_status_history(
        self, organization_id: int, refund_id: int, from_status: Optional[str], to_status: str,
        changed_by: Optional[int] = None, reason: Optional[str] = None,
    ) -> RefundStatusHistory:
        return self.history_repo.log_status_change(organization_id, refund_id, from_status, to_status, changed_by, reason)

    def _generate_refund_number(self, organization_id: int) -> str:
        from app.modules.billing.services.settings_service import BillingConfigurationService
        from app.modules.billing.services.document_sequence import DocumentSequenceService
        config_svc = BillingConfigurationService(self.db)
        config = config_svc.get_configuration(organization_id)
        prefix = config.refund_prefix or "RF-"
        fmt = config.refund_number_format or NumberFormat.PREFIX_YYYY_SEQ
        reset = getattr(config, "refund_sequence_reset", None) or getattr(config, "invoice_sequence_reset", SequenceReset.ANNUALLY)

        return DocumentSequenceService(self.db).next_number(
            organization_id, "refund", prefix, fmt, reset,
        )

    @staticmethod
    def _infer_source(payment_id: Optional[int], invoice_id: Optional[int], credit_note_id: Optional[int]) -> RefundSource:
        if payment_id:
            return RefundSource.PAYMENT
        if credit_note_id:
            return RefundSource.CREDIT_NOTE
        if invoice_id:
            return RefundSource.INVOICE
        return RefundSource.CUSTOMER_CREDIT_BALANCE

    @staticmethod
    def _validate_source_reference(
        source: RefundSource, payment_id: Optional[int], invoice_id: Optional[int], credit_note_id: Optional[int],
    ) -> None:
        if source == RefundSource.PAYMENT and not payment_id:
            raise BadRequestException("payment_id is required when refund_source is 'payment'")
        if source == RefundSource.INVOICE and not invoice_id:
            raise BadRequestException("invoice_id is required when refund_source is 'invoice'")
        if source == RefundSource.CREDIT_NOTE and not credit_note_id:
            raise BadRequestException("credit_note_id is required when refund_source is 'credit_note'")

    # ── Create ───────────────────────────────────────────────────────────────

    # Payments Settings "Refund Policy" -> how many days after the payment a
    # refund may be issued (None = no limit).
    REFUND_POLICY_DAYS = {
        "no_refunds": 0, "within_7_days": 7, "within_14_days": 14,
        "within_30_days": 30, "within_90_days": 90, "anytime": None,
    }

    def _check_refund_window(self, organization_id: int, payment) -> None:
        from datetime import date as _date

        from app.modules.billing.services.settings_service import BillingConfigurationService

        config = BillingConfigurationService(self.db).get_configuration(organization_id)
        from app.modules.billing.services.settings_service import settings_reviewed

        payment_settings = getattr(config, "payment_extra_settings", None) or {}
        if not settings_reviewed(payment_settings):
            return  # saved before the refund window applied: not enforced until saved again
        policy = payment_settings.get("refund_policy") or "anytime"
        days = self.REFUND_POLICY_DAYS.get(policy)
        if days is None:
            return
        if days == 0:
            raise BadRequestException("Refunds are turned off by the refund policy in Payments Settings.")
        paid_on = payment.payment_date or (payment.created_at.date() if payment.created_at else None)
        if paid_on and (_date.today() - paid_on).days > days:
            raise BadRequestException(
                f"Payment {payment.payment_number} is older than the {days}-day refund window in Payments Settings."
            )

    def create_refund(
        self, organization_id: int, created_by: int,
        customer_id: int, refund_number: str,
        refund_type: str, amount: Decimal, **data: Any,
    ) -> Refund:
        from app.modules.billing.services.settings_service import BillingConfigurationService

        data = filter_allowed(data, REFUND_ALLOWED_FIELDS)

        if amount <= 0:
            raise BadRequestException("Refund amount must be greater than zero")

        # Idempotent replay: a retried "create refund" request (e.g. a
        # network timeout on the original call) with the same caller-
        # supplied key returns the existing refund instead of creating a
        # second one — checked before any locking/validation work below.
        idempotency_key = (data.get("idempotency_key") or "").strip() or None
        data["idempotency_key"] = idempotency_key
        if idempotency_key:
            existing = self.repo.get_first(organization_id, idempotency_key=idempotency_key)
            if existing:
                return self._idempotent_replay(existing, customer_id, amount, data)

        customer = self.customer_service.get_customer(customer_id, organization_id)

        if not refund_number or refund_number.strip().lower() in ("auto", "auto-generated", ""):
            refund_number = self._generate_refund_number(organization_id)
        if self.repo.exists(organization_id, refund_number=refund_number):
            raise AlreadyExistsException("Refund", "refund_number")

        payment_id = data.get("payment_id")
        invoice_id = data.get("invoice_id")
        credit_note_id = data.get("credit_note_id")

        raw_source = data.get("refund_source")
        source = RefundSource(raw_source) if raw_source else self._infer_source(payment_id, invoice_id, credit_note_id)
        self._validate_source_reference(source, payment_id, invoice_id, credit_note_id)
        data["refund_source"] = source.value

        # ── Row-locked source lookups (prevents concurrent over-refund) ──
        payment = invoice = credit_note = None
        if payment_id:
            payment = self.payment_repo.get_by_id_for_update(payment_id, organization_id)
            if payment.customer_id != customer_id:
                raise BadRequestException("Payment does not belong to this customer")
            # Only money that actually cleared can be returned. The UI only
            # offers cleared payments, but this must hold for direct API
            # callers too: a pending/processing payment has not settled, a
            # failed/cancelled one never moved money, and a REFUNDED one is
            # already fully returned.
            if payment.status != PaymentStatus.CLEARED:
                status_label = getattr(payment.status, "value", payment.status)
                raise BadRequestException(
                    f"Only cleared payments can be refunded; payment {payment.payment_number} is '{status_label}'."
                )
            self._check_refund_window(organization_id, payment)
        if invoice_id:
            invoice = self.invoice_repo.get_by_id_for_update(invoice_id, organization_id)
            if invoice.customer_id != customer_id:
                raise BadRequestException("Invoice does not belong to this customer")
            if invoice.status == InvoiceStatus.CANCELLED:
                raise BadRequestException("Cannot refund a cancelled invoice")
        if credit_note_id:
            credit_note = self.credit_note_repo.get_by_id_for_update(credit_note_id, organization_id)
            if credit_note.customer_id != customer_id:
                raise BadRequestException("Credit note does not belong to this customer")

        # ── Resolve currency ──────────────────────────────────────────────
        if not data.get("currency"):
            if payment and payment.currency:
                data["currency"] = payment.currency
            elif invoice and invoice.currency:
                data["currency"] = invoice.currency
            elif credit_note and credit_note.currency:
                data["currency"] = credit_note.currency
            else:
                config_svc = BillingConfigurationService(self.db)
                data["currency"] = config_svc.get_default_currency(organization_id)

        # ── Currency must match the source entity's currency ──────────────
        for label, entity in (("payment", payment), ("invoice", invoice), ("credit note", credit_note)):
            if entity is not None and getattr(entity, "currency", None) and data["currency"] != entity.currency:
                raise BadRequestException(
                    f"Refund currency ({data['currency']}) must match the {label}'s currency "
                    f"({entity.currency}). Cross-currency refunds are not yet supported."
                )

        # ── Resolve exchange rate if not provided ─────────────────────────
        fx_audit: dict = {}
        if not data.get("exchange_rate") and data.get("currency"):
            from app.modules.billing.services.exchange_rate_service import ExchangeRateService, fx_audit_fields
            config_svc = BillingConfigurationService(self.db)
            org_config = config_svc.get_configuration(organization_id)
            if not org_config.base_currency:
                raise ValueError("Base currency is not configured for the organization.")
            base_currency = (
                org_config.base_currency.value if hasattr(org_config.base_currency, "value")
                else str(org_config.base_currency)
            )
            if data["currency"] != base_currency:
                rate_svc = ExchangeRateService(self.db)
                rate, fx_source, fx_date = rate_svc.get_rate(organization_id, data["currency"], base_currency)
                data["exchange_rate"] = rate
                fx_audit = fx_audit_fields(rate, fx_source, fx_date)

        # ── Refundable-amount guard, per source — never exceed what's left.
        # Uses the *reserved* total (every non-terminal-negative refund —
        # draft, pending approval, approved, processing, or completed), not
        # just money that has already moved: otherwise two draft refunds
        # against the same payment could each individually pass validation
        # and later both be approved/completed, jointly exceeding the
        # refundable amount. ──
        if source == RefundSource.PAYMENT:
            reserved = self.repo.get_total_reserved_for_payment(organization_id, payment.id)
            remaining = Decimal(str(payment.amount)) - reserved
            if amount > remaining:
                raise BadRequestException(
                    f"Refund amount {amount} exceeds remaining refundable amount {remaining} "
                    f"(payment: {payment.amount}, already committed: {reserved})"
                )
        elif source == RefundSource.INVOICE:
            reserved = self.repo.get_total_reserved_for_invoice(organization_id, invoice.id)
            remaining = Decimal(str(invoice.paid_amount or 0)) - reserved
            if amount > remaining:
                raise BadRequestException(
                    f"Refund amount {amount} exceeds the invoice's refundable paid amount {remaining} "
                    f"(paid: {invoice.paid_amount}, already committed: {reserved})"
                )
        elif source == RefundSource.CREDIT_NOTE:
            if credit_note.status not in (CreditNoteStatus.ISSUED, CreditNoteStatus.PARTIALLY_APPLIED):
                raise BadRequestException("Credit note must be issued (and not fully applied/voided) to be refunded")
            reserved = self.repo.get_total_reserved_for_credit_note(organization_id, credit_note.id)
            remaining = Decimal(str(credit_note.remaining_amount)) - reserved
            if amount > remaining:
                raise BadRequestException(f"Refund amount {amount} exceeds the credit note's remaining balance {remaining}")
        else:  # CUSTOMER_CREDIT_BALANCE
            # Row-lock the customer so two concurrent requests can't both see
            # the same headroom, and subtract credit-balance refunds already in
            # flight: the balance is only decremented when a refund completes
            # (complete_refund), so without this several drafts could each pass
            # and jointly exceed the balance.
            locked_customer = self.customer_service.repo.get_by_id_for_update(customer_id, organization_id)
            balance = Decimal(str(locked_customer.credit_balance or 0))
            in_flight = self.repo.get_in_flight_credit_balance_refunds(organization_id, customer_id)
            available = balance - in_flight
            if amount > available:
                raise BadRequestException(
                    f"Refund amount {amount} exceeds the customer's available credit balance {available} "
                    f"(balance: {balance}, already committed to other refunds: {in_flight})"
                )

        try:
            refund = self.repo.create(
                organization_id, customer_id=customer_id,
                refund_number=refund_number, refund_type=refund_type,
                amount=amount, status=RefundStatus.DRAFT, created_by=created_by, **data,
            )
        except AlreadyExistsException:
            # A concurrent request with the same idempotency key won the race
            # between the replay lookup above and this insert (the
            # uq_refunds_org_idempotency_key constraint rejected ours): return
            # that refund rather than a conflict, so retries stay deterministic.
            if idempotency_key:
                existing = self.repo.get_first(organization_id, idempotency_key=idempotency_key)
                if existing:
                    return self._idempotent_replay(existing, customer_id, amount, data)
            raise
        self._remember_source(refund)
        self._record_status_history(organization_id, refund.id, None, RefundStatus.DRAFT.value, created_by)
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "Refund", refund.id, new_values={**data, **fx_audit})
        return refund

    def _remember_source(self, refund: Refund) -> None:
        """Item 108: keep the issuing company and the paid invoices on the refund, before a full refund removes the payment's
        links to them. Never overwritten once known."""
        from app.modules.billing.models import PaymentAllocation
        from app.modules.billing.services.document_identifiers import _invoice_seller_entity_id

        if refund.paid_invoice_ids is None and refund.payment_id:
            refund.paid_invoice_ids = [i for (i,) in self.db.query(PaymentAllocation.invoice_id).filter(
                PaymentAllocation.payment_id == refund.payment_id,
                PaymentAllocation.organization_id == refund.organization_id).order_by(PaymentAllocation.id)] or None
        if refund.seller_entity_id is None:
            refund.seller_entity_id = _invoice_seller_entity_id(self.db, refund.organization_id, refund)

    @staticmethod
    def _idempotent_replay(existing: Refund, customer_id: int, amount: Decimal, data: Dict[str, Any]) -> Refund:
        """Return the refund an earlier request with this idempotency key
        created -- but only if this request is the same financial operation.
        Reusing a key for a different customer/amount/source would otherwise
        silently return an unrelated refund (the same rule as the invoice
        module's find_idempotent_invoice)."""
        source = getattr(existing.refund_source, "value", existing.refund_source)
        same = (
            existing.customer_id == customer_id
            and Decimal(str(existing.amount)) == Decimal(str(amount))
            and source == getattr(data.get("refund_source"), "value", data.get("refund_source") or source)
            and existing.payment_id == data.get("payment_id")
            and existing.invoice_id == data.get("invoice_id")
            and existing.credit_note_id == data.get("credit_note_id")
        )
        if not same:
            raise AlreadyExistsException("Refund", "idempotency_key")
        return existing

    def update_refund(self, refund_id: int, organization_id: int, updated_by: int, **data: Any) -> Refund:
        data = filter_allowed(data, REFUND_ALLOWED_FIELDS)
        refund = self.repo.get_by_id(refund_id, organization_id)
        if refund.status != RefundStatus.DRAFT:
            raise BadRequestException("Only draft refunds can be edited")
        updated = self.repo.update(refund_id, organization_id, **data)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Refund", refund_id)
        return updated

    def get_refund(self, refund_id: int, organization_id: int) -> Refund:
        return self.repo.get_by_id(refund_id, organization_id)

    def get_by_number(self, organization_id: int, number: str) -> Optional[Refund]:
        return self.repo.get_by_number(organization_id, number)

    def list_refunds(
        self, organization_id: int, page: int = 1, per_page: int = 20,
        search_term: Optional[str] = None, customer_id: Optional[int] = None,
        status: Optional[str] = None, refund_type: Optional[str] = None,
        refund_source: Optional[str] = None, refund_method: Optional[str] = None,
        sort_by: str = "created_at", sort_order: str = "desc",
    ) -> Dict[str, Any]:
        return self.repo.list_paginated(
            organization_id=organization_id, page=page, per_page=per_page,
            sort_by=sort_by, sort_order=sort_order,
            search_term=search_term, customer_id=customer_id,
            status=status, refund_type=refund_type,
            refund_source=refund_source, refund_method=refund_method,
        )

    # ── Approval Workflow ────────────────────────────────────────────────────

    def submit_for_approval(self, refund_id: int, organization_id: int, updated_by: int, reason: Optional[str] = None) -> Refund:
        refund = self.repo.get_by_id(refund_id, organization_id)
        self._validate_status_transition(refund.status, RefundStatus.PENDING_APPROVAL)
        old_status = refund.status.value
        refund.status = RefundStatus.PENDING_APPROVAL
        safe_commit_and_refresh(self.db, refund)
        self._record_status_history(organization_id, refund_id, old_status, RefundStatus.PENDING_APPROVAL.value, updated_by, reason)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Refund", refund_id)
        from app.modules.tax.approval_thresholds import below_limit

        if below_limit(self.db, organization_id, refund.currency, refund.amount):
            # Below the organization's approved limit: approved without a person (the limit itself was approved).
            refund.status, refund.approved_at, refund.approved_by = RefundStatus.APPROVED, utc_now_naive(), None
            self._record_status_history(organization_id, refund_id, RefundStatus.PENDING_APPROVAL.value,
                                        RefundStatus.APPROVED.value, updated_by, "Below the organization's approval limit")
            self.db.commit()
            return refund
        from app.modules.tax.approval_notices import approval_requested

        approval_requested(self.db, organization_id, updated_by, f"Refund {refund.refund_number}", entity_type="Refund",
                           entity_id=refund.id)
        self.db.commit()
        return refund

    def approve_refund(self, refund_id: int, organization_id: int, updated_by: int, reason: Optional[str] = None,
                       confirm_self: bool = False) -> Refund:
        refund = self.repo.get_by_id(refund_id, organization_id)
        # §25 SoD: the user who requested/submitted a refund cannot approve
        # it, even if they hold a role that could approve someone else's.
        if refund.created_by == updated_by:
            from app.modules.tax.approval_fallback import self_gate

            self_gate(self.db, organization_id, updated_by, confirm=confirm_self, approve=True, entity_type="Refund",
                      entity_id=refund_id, refusal=(
                "You cannot approve a refund you submitted yourself. "
                "Ask another Finance Approver to review it."
            ))
        reason = require_decision_reason(reason, True)
        self._validate_status_transition(refund.status, RefundStatus.APPROVED)
        old_status = refund.status.value
        refund.status = RefundStatus.APPROVED
        refund.approved_at = utc_now_naive()
        refund.approved_by = updated_by
        safe_commit_and_refresh(self.db, refund)
        self._record_status_history(organization_id, refund_id, old_status, RefundStatus.APPROVED.value, updated_by, reason)
        self.audit.log(organization_id, updated_by, BillingAuditAction.APPROVE, "Refund", refund_id,
                       new_values={"requested_by": refund.created_by, "approved_by": updated_by, "reason": reason})
        self._notify_decided(organization_id, refund, True, reason)
        return refund

    def reject_refund(self, refund_id: int, organization_id: int, updated_by: int, reason: str,
                      confirm_self: bool = False) -> Refund:
        refund = self.repo.get_by_id(refund_id, organization_id)
        # §25 SoD: mirrors approve_refund's self-action guard (and
        # DiscountService.reject_discount's identical check) -- the user who
        # requested/submitted a refund cannot also be the one who rejects it,
        # even if they hold a role that could reject someone else's.
        if refund.created_by == updated_by:
            from app.modules.tax.approval_fallback import self_gate

            self_gate(self.db, organization_id, updated_by, confirm=confirm_self, approve=False, entity_type="Refund",
                      entity_id=refund_id, refusal=(
                "You cannot reject a refund you submitted yourself. "
                "Ask another Finance Approver to review it."
            ))
        reason = require_decision_reason(reason, False)
        self._validate_status_transition(refund.status, RefundStatus.REJECTED)
        old_status = refund.status.value
        refund.status = RefundStatus.REJECTED
        refund.cancellation_reason = reason
        safe_commit_and_refresh(self.db, refund)
        self._record_status_history(organization_id, refund_id, old_status, RefundStatus.REJECTED.value, updated_by, reason)
        self.audit.log(organization_id, updated_by, BillingAuditAction.REJECT, "Refund", refund_id,
                       new_values={"requested_by": refund.created_by, "rejected_by": updated_by, "reason": reason})
        self._notify_decided(organization_id, refund, False, reason)
        return refund

    def _notify_decided(self, organization_id, refund, approved, reason) -> None:
        from app.modules.tax.approval_notices import approval_decided

        approval_decided(self.db, organization_id, refund.created_by, f"Refund {refund.refund_number}", approved,
                         reason=reason, entity_type="Refund", entity_id=refund.id, link=f"/billing/refunds/{refund.id}")
        self.db.commit()

    def cancel_refund(self, refund_id: int, organization_id: int, updated_by: int, reason: Optional[str] = None) -> Refund:
        refund = self.repo.get_by_id(refund_id, organization_id)
        self._validate_status_transition(refund.status, RefundStatus.CANCELLED)
        old_status = refund.status.value
        refund.status = RefundStatus.CANCELLED
        refund.cancelled_at = utc_now_naive()
        refund.cancelled_by = updated_by
        refund.cancellation_reason = reason
        safe_commit_and_refresh(self.db, refund)
        self._record_status_history(organization_id, refund_id, old_status, RefundStatus.CANCELLED.value, updated_by, reason)
        self.audit.log(organization_id, updated_by, BillingAuditAction.CANCEL, "Refund", refund_id)
        return refund

    # ── Processing ───────────────────────────────────────────────────────────

    def process_refund(
        self, refund_id: int, organization_id: int, updated_by: int,
        gateway_refund_id: Optional[str] = None, reference_number: Optional[str] = None,
    ) -> Refund:
        refund = self.repo.get_by_id(refund_id, organization_id)
        self._validate_status_transition(refund.status, RefundStatus.PROCESSING)
        old_status = refund.status.value
        refund.status = RefundStatus.PROCESSING
        refund.processing_started_at = utc_now_naive()
        refund.processed_by = updated_by
        if gateway_refund_id:
            refund.gateway_refund_id = gateway_refund_id
        if reference_number:
            refund.reference_number = reference_number
        safe_commit_and_refresh(self.db, refund)
        self._record_status_history(organization_id, refund_id, old_status, RefundStatus.PROCESSING.value, updated_by)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Refund", refund_id)
        return refund

    def complete_refund(self, refund_id: int, organization_id: int, updated_by: int) -> Refund:
        refund = self.repo.get_by_id(refund_id, organization_id)
        self._validate_status_transition(refund.status, RefundStatus.COMPLETED)

        # Pre-validate the one source whose "remaining balance" is a mutable,
        # persisted field (credit_note.remaining_amount) — payment/invoice
        # refundable amounts are derived from immutable, already-validated
        # figures, so re-checking here would be redundant.
        credit_note = None
        if refund.refund_source == RefundSource.CREDIT_NOTE and refund.credit_note_id:
            credit_note = self.credit_note_repo.get_by_id_for_update(refund.credit_note_id, organization_id)
            if Decimal(str(refund.amount)) > Decimal(str(credit_note.remaining_amount)):
                raise BadRequestException("Refund amount exceeds the credit note's remaining balance")

        self._remember_source(refund)                  # a refund made before the company was kept on it
        old_status = refund.status.value
        refund.status = RefundStatus.COMPLETED
        refund.completed_at = utc_now_naive()
        safe_commit_and_refresh(self.db, refund)
        self._record_status_history(organization_id, refund_id, old_status, RefundStatus.COMPLETED.value, updated_by)
        self.audit.log(organization_id, updated_by, BillingAuditAction.REFUND, "Refund", refund_id)

        # ── Source-specific balance sync. A completed refund has already
        # moved money and must not be rolled back by a downstream sync
        # failure — failures are logged loudly instead for manual
        # reconciliation, mirroring the credit-note/email best-effort style. ──
        try:
            source = refund.refund_source
            if source == RefundSource.PAYMENT and refund.payment_id:
                # Phase 1 audit BROKEN bug fix: update_payment_status blocks
                # any status change once a payment has PaymentAllocation rows,
                # which is always the case for a normal completed refund flow.
                # reverse_allocations_for_refund is the authorized path: it
                # removes the allocations, restores invoice balances, and sets
                # payment.status = REFUNDED when total refunded >= payment.amount.
                payment = self.payment_service.reverse_allocations_for_refund(
                    organization_id=organization_id,
                    payment_id=refund.payment_id,
                    amount=Decimal(str(refund.amount)),
                    updated_by=updated_by,
                )
                logger.info("[BILLING] Payment %d allocation reversed for refund %d (payment.status=%s)", payment.id, refund_id, payment.status)
            elif source == RefundSource.INVOICE and refund.invoice_id:
                self.invoice_service.record_refund(refund.invoice_id, organization_id, Decimal(str(refund.amount)), updated_by)
                invoice = self.invoice_repo.get_by_id(refund.invoice_id, organization_id)
                self.customer_service.sync_outstanding_balance(invoice.customer_id, organization_id)
            elif source == RefundSource.CREDIT_NOTE and credit_note is not None:
                old_cn_status = credit_note.status.value
                credit_note.remaining_amount = Decimal(str(credit_note.remaining_amount)) - Decimal(str(refund.amount))
                if credit_note.remaining_amount <= 0:
                    credit_note.status = CreditNoteStatus.FULLY_APPLIED
                safe_commit_and_refresh(self.db, credit_note)
                self.audit.log(
                    organization_id, updated_by, BillingAuditAction.UPDATE, "CreditNote", credit_note.id,
                    old_values={"status": old_cn_status},
                    new_values={"status": credit_note.status.value, "refunded_amount": str(refund.amount)},
                )
            elif source == RefundSource.CUSTOMER_CREDIT_BALANCE:
                self.customer_service.adjust_credit_balance(
                    refund.customer_id, organization_id, Decimal(str(refund.amount)), "decrease",
                    reason=f"Refund {refund.refund_number}", updated_by=updated_by,
                )
        except Exception as e:
            logger.error(
                "[BILLING] Balance sync failed for completed refund %d (source=%s): %s",
                refund_id, refund.refund_source, e,
            )

        email_result = self._send_email_best_effort(refund, organization_id, updated_by, trigger="completed")
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.SEND, "Refund", refund_id,
            new_values=email_result,
        )
        return refund

    def fail_refund(self, refund_id: int, organization_id: int, failure_reason: str, updated_by: int) -> Refund:
        refund = self.repo.get_by_id(refund_id, organization_id)
        self._validate_status_transition(refund.status, RefundStatus.FAILED)
        old_status = refund.status.value
        refund.status = RefundStatus.FAILED
        refund.failure_reason = failure_reason
        safe_commit_and_refresh(self.db, refund)
        self._record_status_history(organization_id, refund_id, old_status, RefundStatus.FAILED.value, updated_by, failure_reason)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Refund", refund_id)
        return refund

    # ── Email / PDF Receipt ─────────────────────────────────────────────────

    def send_refund_via_email(self, refund_id: int, organization_id: int, sent_by: int) -> Dict[str, Any]:
        """Explicit (re)send — mirrors CreditNoteService.send_credit_note_via_email.
        Raises if the customer has no usable email since the caller explicitly
        asked to email it (unlike the best-effort send after completion)."""
        refund = self.repo.get_by_id(refund_id, organization_id)
        if refund.status != RefundStatus.COMPLETED:
            raise BadRequestException(
                f"Cannot email a refund in '{refund.status.value}' status. It must be completed first."
            )
        result = self._send_email_best_effort(refund, organization_id, sent_by, trigger="manual_resend", raise_on_missing_email=True)
        self.audit.log(organization_id, sent_by, BillingAuditAction.SEND, "Refund", refund_id, new_values=result)
        return {
            "refund_id": refund.id,
            "refund_number": refund.refund_number,
            **result,
        }

    def _render_pdf(self, refund, customer, organization_id: int) -> bytes:
        """The one PDF of this record: the email attachment and the Download button (item 102)."""
        from app.modules.billing.services.pdf_service import generate_refund_pdf
        from app.modules.billing.services.settings_service import BillingConfigurationService
        org_config = BillingConfigurationService(self.db).get_configuration(organization_id)
        return generate_refund_pdf(refund, customer, org_config, db=self.db)

    @staticmethod
    def _pdf_filename(refund) -> str:
        return f"{refund.refund_number or f'refund-{refund.id}'}.pdf"

    def get_pdf(self, refund_id: int, organization_id: int) -> tuple:
        """(content, filename) for the Download button."""
        refund = self.repo.get_by_id(refund_id, organization_id)
        customer = self.customer_service.get_customer(refund.customer_id, organization_id)
        return self._render_pdf(refund, customer, organization_id), self._pdf_filename(refund)

    def _send_email_best_effort(
        self, refund: Refund, organization_id: int, actor_id: int, trigger: str,
        raise_on_missing_email: bool = False,
    ) -> Dict[str, Any]:
        customer = self.customer_service.get_customer(refund.customer_id, organization_id)
        email = (customer.email or "").strip()
        if not email or "@" not in email:
            if raise_on_missing_email:
                raise BadRequestException(
                    f"Customer '{customer.company_name}' does not have a valid email address. "
                    "Please update the customer profile before sending."
                )
            return {"email_sent_to": None, "email_delivered": False}

        pdf_bytes = None
        try:
            pdf_bytes = self._render_pdf(refund, customer, organization_id)
        except Exception as e:
            logger.warning("Failed to generate PDF for refund %d, sending without attachment: %s", refund.id, e)

        email_delivered = False
        try:
            email_delivered = send_refund_email(
                issuer=issuer_branding(self.db, organization_id, refund),
                email=email,
                customer_name=customer.display_name or customer.company_name,
                refund_number=refund.refund_number,
                refund_date=document_date(self.db, organization_id, refund, refund.completed_at),
                amount=format_amount(refund.amount or 0, refund.currency),
                currency=refund.currency or BillingConfigurationService(self.db).get_default_currency(organization_id),
                reason=refund.reason or "",
                organization_id=organization_id,
                db=self.db,
                pdf_bytes=pdf_bytes,
                pdf_filename=self._pdf_filename(refund),
                # BUG-15: one dedupe key per refund send. Without it the email engine keyed on
                # template+recipient, so every refund email after the first to a customer
                # was dropped as a duplicate. The automatic send is idempotent per record;
                # a manual resend is a new send each time.
                event_id=_email_event_id("refund", refund.id, trigger),
            )
        except Exception as e:
            logger.warning("Failed to send refund email for refund %d: %s", refund.id, e)

        comm_status = CommunicationEventStatus.DELIVERED if email_delivered else CommunicationEventStatus.FAILED
        event_type = CommunicationEventType.EMAIL_SENT if email_delivered else CommunicationEventType.EMAIL_FAILED
        self.comms_repo.record_event_safe(
            organization_id=organization_id,
            refund_id=refund.id,
            event_type=event_type,
            status=comm_status,
            recipient=email,
            subject=f"Refund {refund.refund_number}",
            body_preview=f"Refund {refund.refund_number} sent to {email}",
            event_metadata={"email_delivered": email_delivered, "trigger": trigger},
            created_by=actor_id,
        )
        return {"email_sent_to": email, "email_delivered": email_delivered}

    # ── Status History ─────────────────────────────────────────────────────

    def list_status_history(self, refund_id: int, organization_id: int) -> List[RefundStatusHistory]:
        self.repo.get_by_id(refund_id, organization_id)
        return self.history_repo.list_by_refund(organization_id, refund_id)

    # ── Communication History ─────────────────────────────────────────────

    def list_communications(self, refund_id: int, organization_id: int) -> List[RefundCommunication]:
        self.repo.get_by_id(refund_id, organization_id)
        return self.comms_repo.list_by_refund_safe(organization_id, refund_id)

    def add_communication_note(
        self, refund_id: int, organization_id: int, created_by: int,
        note: str, **kwargs: Any,
    ) -> RefundCommunication:
        self.repo.get_by_id(refund_id, organization_id)
        return self.comms_repo.record_event(
            organization_id=organization_id,
            refund_id=refund_id,
            event_type=CommunicationEventType.NOTE_ADDED,
            recipient=None,
            subject=None,
            body_preview=note[:500] if note else None,
            event_metadata={"note": note, **kwargs},
            created_by=created_by,
        )

    # ── Timeline ────────────────────────────────────────────────────────────

    def get_timeline(self, refund_id: int, organization_id: int) -> List[Dict[str, Any]]:
        self.repo.get_by_id(refund_id, organization_id)
        entries = []

        for sh in self.history_repo.list_by_refund(organization_id, refund_id):
            entries.append({
                "timestamp": sh.created_at,
                "event_type": "status_change",
                "title": f"Status changed to {sh.to_status}",
                "description": sh.reason,
                "actor_id": sh.changed_by,
                "metadata": {
                    "from_status": sh.from_status,
                    "to_status": sh.to_status,
                    "status_history_id": sh.id,
                },
            })

        for comm in self.comms_repo.list_by_refund_safe(organization_id, refund_id):
            entries.append({
                "timestamp": comm.created_at,
                "event_type": comm.event_type,
                "title": {
                    CommunicationEventType.EMAIL_SENT: "Refund receipt emailed",
                    CommunicationEventType.EMAIL_DELIVERED: "Email delivered",
                    CommunicationEventType.EMAIL_BOUNCED: "Email bounced",
                    CommunicationEventType.EMAIL_FAILED: "Email failed",
                    CommunicationEventType.NOTE_ADDED: "Note added",
                    CommunicationEventType.MANUAL_RESEND: "Manual resend",
                }.get(comm.event_type, comm.event_type),
                "description": comm.subject or comm.body_preview,
                "actor_id": comm.created_by,
                "metadata": {
                    "recipient": comm.recipient,
                    "status": comm.status,
                    "communication_id": comm.id,
                    **(comm.event_metadata or {}),
                },
            })

        entries.sort(key=lambda e: e["timestamp"], reverse=True)
        return entries

    # ── Customer Refund History ─────────────────────────────────────────────

    def list_customer_refunds(
        self, organization_id: int, customer_id: int, page: int = 1, per_page: int = 20,
    ) -> Dict[str, Any]:
        self.customer_service.get_customer(customer_id, organization_id)
        return self.repo.list_paginated(organization_id=organization_id, page=page, per_page=per_page, customer_id=customer_id)

    def get_customer_refund_summary(self, organization_id: int, customer_id: int) -> Dict[str, Any]:
        self.customer_service.get_customer(customer_id, organization_id)
        refunds = self.repo.list_by_customer(organization_id, customer_id, active_only=True)
        completed = [r for r in refunds if r.status == RefundStatus.COMPLETED]
        in_flight = [
            r for r in refunds
            if r.status in (
                RefundStatus.DRAFT, RefundStatus.PENDING_APPROVAL, RefundStatus.APPROVED,
                RefundStatus.PROCESSING, RefundStatus.PENDING,
            )
        ]
        total_refunded = sum((Decimal(str(r.amount)) for r in completed), Decimal("0"))
        outstanding = sum((Decimal(str(r.amount)) for r in in_flight), Decimal("0"))
        return {
            "customer_id": customer_id,
            "total_refunded": float(total_refunded),
            "outstanding_refund_requests": float(outstanding),
            "refund_count": len(refunds),
            "completed_count": len(completed),
        }

    def list_refundable_payments(self, organization_id: int, customer_id: int) -> List[Dict[str, Any]]:
        """Payments of this customer that a new refund may be raised against,
        each with the amount still refundable. Applies exactly the rules
        create_refund enforces for refund_source='payment' -- payment is
        CLEARED, belongs to the customer, and its committed refunds (every
        non-failed/rejected/cancelled refund, see _get_total_reserved) leave
        something to refund -- so the New Refund form never offers a payment
        the create call would reject, and can show the real ceiling."""
        self.customer_service.get_customer(customer_id, organization_id)
        payments = (
            self.db.query(Payment)
            .filter(
                Payment.organization_id == organization_id,
                Payment.customer_id == customer_id,
                Payment.is_active == True,
                Payment.status == PaymentStatus.CLEARED,
            )
            .order_by(Payment.payment_date.desc(), Payment.id.desc())
            .limit(200)
            .all()
        )
        result = []
        for p in payments:
            amount = Decimal(str(p.amount))
            reserved = self.repo.get_total_reserved_for_payment(organization_id, p.id)
            refundable = amount - reserved
            if refundable <= 0:
                continue
            result.append({
                "id": p.id,
                "payment_number": p.payment_number,
                "payment_date": p.payment_date.isoformat() if p.payment_date else None,
                "currency": p.currency,
                "amount": float(amount),
                "reserved_amount": float(reserved),
                "refundable_amount": float(refundable),
            })
        return result

    def list_refundable_sources(self, organization_id: int, customer_id: int) -> Dict[str, Any]:
        """Everything a new refund for this customer can be drawn from, each
        with the amount still refundable -- computed with exactly the rules
        create_refund enforces per source, so the New Refund form can show a
        ceiling the server will actually accept:

          payment       : CLEARED, amount - every committed refund
          invoice       : not CANCELLED, paid_amount - every committed refund
          credit note   : ISSUED/PARTIALLY_APPLIED, remaining - committed refunds
          credit balance: balance - credit-balance refunds still in flight

        Read-only and tenant-scoped (get_customer 404s for another org)."""
        customer = self.customer_service.get_customer(customer_id, organization_id)

        invoices = (
            self.db.query(InvoiceModel)
            .filter(
                InvoiceModel.organization_id == organization_id,
                InvoiceModel.customer_id == customer_id,
                InvoiceModel.is_active == True,
                InvoiceModel.status != InvoiceStatus.CANCELLED,
                InvoiceModel.paid_amount > 0,
            )
            .order_by(InvoiceModel.issue_date.desc(), InvoiceModel.id.desc())
            .limit(200)
            .all()
        )
        invoice_rows = []
        for inv in invoices:
            paid = Decimal(str(inv.paid_amount or 0))
            reserved = self.repo.get_total_reserved_for_invoice(organization_id, inv.id)
            refundable = paid - reserved
            if refundable > 0:
                invoice_rows.append({
                    "id": inv.id, "invoice_number": inv.invoice_number, "currency": inv.currency,
                    "paid_amount": float(paid), "reserved_amount": float(reserved),
                    "refundable_amount": float(refundable),
                })

        credit_notes = (
            self.db.query(CreditNoteModel)
            .filter(
                CreditNoteModel.organization_id == organization_id,
                CreditNoteModel.customer_id == customer_id,
                CreditNoteModel.is_active == True,
                CreditNoteModel.status.in_([CreditNoteStatus.ISSUED, CreditNoteStatus.PARTIALLY_APPLIED]),
            )
            .order_by(CreditNoteModel.issue_date.desc(), CreditNoteModel.id.desc())
            .limit(200)
            .all()
        )
        credit_note_rows = []
        for cn in credit_notes:
            remaining = Decimal(str(cn.remaining_amount or 0))
            reserved = self.repo.get_total_reserved_for_credit_note(organization_id, cn.id)
            refundable = remaining - reserved
            if refundable > 0:
                credit_note_rows.append({
                    "id": cn.id, "credit_note_number": cn.credit_note_number, "currency": cn.currency,
                    "remaining_amount": float(remaining), "reserved_amount": float(reserved),
                    "refundable_amount": float(refundable),
                })

        balance = Decimal(str(customer.credit_balance or 0))
        in_flight = self.repo.get_in_flight_credit_balance_refunds(organization_id, customer_id)
        return {
            "payments": self.list_refundable_payments(organization_id, customer_id),
            "invoices": invoice_rows,
            "credit_notes": credit_note_rows,
            "credit_balance": {
                "currency": customer.currency,
                "balance": float(balance),
                "reserved_amount": float(in_flight),
                "refundable_amount": float(max(balance - in_flight, Decimal("0"))),
            },
        }

    # ── Dashboard / Reporting ───────────────────────────────────────────────

    def get_dashboard_stats(self, organization_id: int) -> Dict[str, Any]:
        from app.modules.billing.services.metrics import build_currency_rates

        return self.repo.get_dashboard_stats(organization_id, currency_rates=build_currency_rates(self.db, organization_id))

    def get_status_distribution(self, organization_id: int) -> List[Dict[str, Any]]:
        return self.repo.get_status_distribution(organization_id)

    def get_type_distribution(self, organization_id: int) -> List[Dict[str, Any]]:
        return self.repo.get_type_distribution(organization_id)

    def get_method_distribution(self, organization_id: int) -> List[Dict[str, Any]]:
        return self.repo.get_method_distribution(organization_id)

    def get_source_distribution(self, organization_id: int) -> List[Dict[str, Any]]:
        return self.repo.get_source_distribution(organization_id)

    def get_reason_distribution(self, organization_id: int, limit: int = 10) -> List[Dict[str, Any]]:
        return self.repo.get_reason_distribution(organization_id, limit)

    def get_monthly_trend(self, organization_id: int, months: int = 12) -> List[Dict[str, Any]]:
        from app.modules.billing.services.metrics import build_currency_rates

        return self.repo.get_monthly_trend(organization_id, months, currency_rates=build_currency_rates(self.db, organization_id))
