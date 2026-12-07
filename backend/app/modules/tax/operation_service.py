"""
app/modules/tax/operation_service.py
------------------------------------
Records and reads fiscal-finalize operations (P1-3). Every read and write is scoped
by organization_id. Recording never changes what finalize does: a failure to record
is logged and swallowed by the hooks (`record_*` helpers), except `begin`, which runs
before any provider call so the operation id exists first.
"""
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.tax.operation_models import ACTIVE_STATES, TRANSITIONS, OperationState, TaxOperation

logger = logging.getLogger(__name__)

NEXT_ACTIONS = {
    OperationState.FINALIZING: "Wait: the invoice is being issued. Do not retry; check this operation again shortly.",
    OperationState.STATUTORY_PENDING: "Waiting for the tax authority's registration. The invoice and payment link are "
                                      "released only after it is confirmed.",
    OperationState.ISSUED: None,
    OperationState.VOIDED: None,
}
HELD_NEXT_ACTION = "Resolve the reason shown (for example re-quote, add the missing evidence, or ask your tax contact), then finalize again."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clip(text: Optional[str], n: int = 500) -> Optional[str]:
    return None if text is None else str(text)[:n]


class OperationService:
    def __init__(self, db: Session, now=None):
        self.db = db
        self.now = now or _now

    def get(self, organization_id: int, operation_id: str) -> TaxOperation:
        row = self.db.query(TaxOperation).filter(TaxOperation.organization_id == organization_id,
                                                 TaxOperation.operation_id == operation_id).first()
        if row is None:
            raise NotFoundException("Operation", operation_id)
        return row

    def active_for(self, organization_id: int, document_type: str, document_id: int) -> Optional[TaxOperation]:
        return self.db.query(TaxOperation).filter(
            TaxOperation.organization_id == organization_id, TaxOperation.document_type == document_type,
            TaxOperation.document_id == document_id, TaxOperation.state.in_(ACTIVE_STATES)
        ).order_by(TaxOperation.id.desc()).first()

    def latest_for(self, organization_id: int, document_type: str, document_id: int) -> Optional[TaxOperation]:
        return self.db.query(TaxOperation).filter(
            TaxOperation.organization_id == organization_id, TaxOperation.document_type == document_type,
            TaxOperation.document_id == document_id).order_by(TaxOperation.id.desc()).first()

    def begin(self, organization_id: int, document_type: str, document_id: int, actor_id: Optional[int],
              correlation_id: Optional[str] = None) -> TaxOperation:
        """The operation row, stored (committed) before any check or provider call. A second finalize of a
        document with an open operation reuses it (a HELD one goes back to FINALIZING)."""
        row = self.active_for(organization_id, document_type, document_id)
        now = self.now()
        if row is None:
            row = TaxOperation(operation_id=str(uuid.uuid4()), organization_id=organization_id,
                               document_type=document_type, document_id=document_id, state=OperationState.FINALIZING,
                               correlation_id=correlation_id or uuid.uuid4().hex, created_by=actor_id, created_at=now,
                               updated_at=now, next_action=NEXT_ACTIONS[OperationState.FINALIZING])
            self.db.add(row)
        elif row.state == OperationState.HELD:
            self._move(row, OperationState.FINALIZING)
        self.db.commit()
        return row

    def _move(self, row: TaxOperation, to: OperationState, *, code: Optional[str] = None,
              error: Optional[str] = None, quote_id: Optional[int] = None) -> TaxOperation:
        if row.state != to and to not in TRANSITIONS[row.state]:
            raise BadRequestException(f"An operation cannot move from {row.state.name} to {to.name}.")
        now = self.now()
        row.state, row.updated_at = to, now
        row.hold_code = _clip(code, 60) if to == OperationState.HELD else None
        row.safe_error = _clip(error) if to == OperationState.HELD else None
        row.next_action = HELD_NEXT_ACTION if to == OperationState.HELD else NEXT_ACTIONS[to]
        if quote_id is not None:
            row.tax_quote_id = quote_id
        if to in (OperationState.ISSUED, OperationState.VOIDED):
            row.completed_at = now
        return row

    # Transitions (callers commit; the record_* helpers below commit for hook sites that do not).
    def hold(self, row, code: str, safe_error: str, quote_id: Optional[int] = None):
        return self._move(row, OperationState.HELD, code=code, error=safe_error, quote_id=quote_id)

    def statutory_pending(self, row, quote_id: Optional[int] = None):
        return self._move(row, OperationState.STATUTORY_PENDING, quote_id=quote_id)

    def issued(self, row, quote_id: Optional[int] = None):
        return self._move(row, OperationState.ISSUED, quote_id=quote_id)

    def void(self, row):
        return self._move(row, OperationState.VOIDED)

    # ── hook helpers: never raise into the finalize path ──
    def record_issued(self, organization_id: int, document_type: str, document_id: int, quote_id=None) -> None:
        try:
            row = self.active_for(organization_id, document_type, document_id)
            if row is not None and row.state != OperationState.ISSUED:
                self.issued(row, quote_id)
        except Exception:                                    # noqa: BLE001
            logger.exception("tax operation: could not record ISSUED for %s %s", document_type, document_id)

    def record_hold(self, organization_id: int, document_type: str, document_id: int, code: str, safe_error: str,
                    commit: bool = True) -> None:
        try:
            row = self.active_for(organization_id, document_type, document_id)
            if row is not None and row.state != OperationState.HELD:
                self.hold(row, code, safe_error)
                if commit:
                    self.db.commit()
        except Exception:                                    # noqa: BLE001
            logger.exception("tax operation: could not record HELD for %s %s", document_type, document_id)
            self.db.rollback()


def view_operation(row: TaxOperation) -> dict:
    """What a tenant may see: state, safe error, next action, correlation id. No provider payload, credential or
    other organization's data."""
    return {
        "operation_id": row.operation_id, "operation_type": row.operation_type, "document_type": row.document_type,
        "document_id": row.document_id, "tax_quote_id": row.tax_quote_id, "state": row.state.name,
        "hold_code": row.hold_code, "safe_error": row.safe_error, "next_action": row.next_action,
        "retryable": row.state == OperationState.HELD, "correlation_id": row.correlation_id,
        "created_at": row.created_at, "updated_at": row.updated_at, "completed_at": row.completed_at,
    }
