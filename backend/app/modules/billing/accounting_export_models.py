"""
app/modules/billing/accounting_export_models.py
-----------------------------------------------
Accounting export (P1-7; replaces the "ledger" decision: Billing keeps no ledger, the tenant's accounting
system - ZoikoSuite first - receives an export).

  accounting_export_batches  one per organization + target + period (stable id = batch_key, so a re-run of
                             the same period reuses the batch). Holds the reconciliation result.
  accounting_export_records  one per exported document/tax component, with a per-record idempotency key
                             (hash of organization, target, record type, record id and content). Unique per
                             organization + target, so a re-run can never send the same record twice.
Tenant data: organization_id NOT NULL on both. No customer contact data is stored here.
"""
import enum

from app.core.money_type import Money
from sqlalchemy import (
    JSON, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint,
)

from app.database import Base


class ExportBatchStatus(str, enum.Enum):
    COMPLETED = "completed"          # every record sent, reconciliation matched
    PARTIAL = "partial"              # at least one record failed or is unreconciled
    FAILED = "failed"                # nothing could be sent (target refused / unavailable)


class ExportRecordStatus(str, enum.Enum):
    SENT = "sent"
    FAILED = "failed"
    SUPERSEDED = "superseded"        # the source record changed; a newer revision was sent


class AccountingExportBatch(Base):
    __tablename__ = "accounting_export_batches"

    id               = Column(Integer, primary_key=True, index=True)
    organization_id  = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    target           = Column(String(40), nullable=False)
    batch_key        = Column(String(64), nullable=False)
    period_start     = Column(Date, nullable=False)
    period_end       = Column(Date, nullable=False)
    status           = Column(String(20), nullable=False)
    runs             = Column(Integer, nullable=False, default=1)
    records_sent     = Column(Integer, nullable=False, default=0)
    records_failed   = Column(Integer, nullable=False, default=0)
    reconciliation   = Column(JSON, nullable=True)
    reconciled       = Column(Integer, nullable=False, default=0)       # 1 = every count and total matched
    created_by       = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at       = Column(DateTime(timezone=True), nullable=False)
    last_run_at      = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "target", "batch_key", name="uq_accounting_export_batch_key"),
    )


class AccountingExportRecord(Base):
    __tablename__ = "accounting_export_records"

    id               = Column(Integer, primary_key=True, index=True)
    organization_id  = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    batch_id         = Column(Integer, ForeignKey("accounting_export_batches.id", ondelete="RESTRICT"), nullable=False, index=True)
    target           = Column(String(40), nullable=False)
    record_type      = Column(String(30), nullable=False)    # invoice | payment | credit_note | debit_note | tax_component
    record_id        = Column(Integer, nullable=False)
    idempotency_key  = Column(String(64), nullable=False)
    content_hash     = Column(String(64), nullable=False)
    currency         = Column(String(3), nullable=False)
    amount           = Column(Money(15, 3), nullable=False)
    status           = Column(String(20), nullable=False)
    attempts         = Column(Integer, nullable=False, default=0)
    external_ref     = Column(String(120), nullable=True)
    error_code       = Column(String(60), nullable=True)
    supersedes_key   = Column(String(64), nullable=True)
    sent_at          = Column(DateTime(timezone=True), nullable=True)
    created_at       = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "target", "idempotency_key", name="uq_accounting_export_record_key"),
        Index("ix_accounting_export_record_source", "organization_id", "target", "record_type", "record_id"),
    )
