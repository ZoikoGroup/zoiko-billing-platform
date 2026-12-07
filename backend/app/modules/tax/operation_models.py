"""
app/modules/tax/operation_models.py
-----------------------------------
Persisted fiscal-finalize operations (P1-3; Doc 02 "Fiscal document lifecycle" and
"API contract": GET /operations/{id}).

One row per attempt to issue a governed invoice. Tenant data: every row and every
query carries organization_id.

  FINALIZING          the operation exists (stored before any provider call); checks are running
                      or a provider commit is still in flight
  STATUTORY_PENDING   authority registration is mandatory and not yet confirmed (frozen payload
                      persisted); no final invoice or payment link is released
  HELD                validation failed, the provider outcome is unknown, or a legal blocker;
                      reservation and evidence are kept, an operator resolves it
  ISSUED              terminal: the invoice is issued
  VOIDED              terminal: formally voided from HELD
"""
import enum

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint

from app.core.db_types import CaseInsensitiveEnum
from app.database import Base


class OperationState(str, enum.Enum):
    FINALIZING = "finalizing"
    STATUTORY_PENDING = "statutory_pending"
    HELD = "held"
    ISSUED = "issued"
    VOIDED = "voided"


ACTIVE_STATES = (OperationState.FINALIZING, OperationState.STATUTORY_PENDING, OperationState.HELD)

TRANSITIONS = {
    OperationState.FINALIZING: {OperationState.STATUTORY_PENDING, OperationState.HELD, OperationState.ISSUED},
    OperationState.STATUTORY_PENDING: {OperationState.HELD, OperationState.ISSUED},
    OperationState.HELD: {OperationState.FINALIZING, OperationState.STATUTORY_PENDING, OperationState.ISSUED,
                          OperationState.VOIDED},
    OperationState.ISSUED: set(),
    OperationState.VOIDED: set(),
}


class TaxOperation(Base):
    __tablename__ = "tax_operations"

    id              = Column(Integer, primary_key=True, index=True)
    operation_id    = Column(String(36), nullable=False, unique=True)          # the public id (UUID)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    operation_type  = Column(String(40), nullable=False, default="FINALIZE_INVOICE")
    document_type   = Column(String(20), nullable=False)
    document_id     = Column(Integer, nullable=False)
    tax_quote_id    = Column(Integer, ForeignKey("tax_quotes.id", ondelete="RESTRICT"), nullable=True)
    state           = Column(CaseInsensitiveEnum(OperationState), nullable=False, index=True)
    correlation_id  = Column(String(64), nullable=False)
    hold_code       = Column(String(60), nullable=True)
    safe_error      = Column(Text, nullable=True)                              # never a provider payload or credential
    next_action     = Column(Text, nullable=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), nullable=False)
    updated_at      = Column(DateTime(timezone=True), nullable=False)
    completed_at    = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_tax_operations_document", "organization_id", "document_type", "document_id"),)
