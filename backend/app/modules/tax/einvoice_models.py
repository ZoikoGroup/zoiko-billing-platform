"""
app/modules/tax/einvoice_models.py
----------------------------------
India e-invoice (IRP) tables (P1-5). Tenant data: every row and every query carries organization_id.

  einvoice_obligations  per seller entity: effective-dated, Tax-approved statement that e-invoicing applies
                        (with the PAN-turnover evidence reference). Never inferred from tenant revenue.
  einvoice_records      one per fiscal document that needs an IRN: the frozen statutory payload (digest),
                        the registration state and the authority's answer (IRN, AckNo, AckDt, signed
                        invoice, signed QR, response digest). The seller GSTIN is encrypted (P0-2), and so are the
                        payload, the signed invoice and the signed QR, which contain GSTINs too (29 Dec 2026).
"""
import enum

from sqlalchemy import JSON, Column, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint

from app.core.db_types import CaseInsensitiveEnum
from app.database import Base
from app.modules.tax.enums import TenantApprovalStatus
from app.modules.tax.identifier_crypto import EncryptedIdentifier, EncryptedJSON


class EInvoiceState(str, enum.Enum):
    PENDING = "pending"                    # payload frozen, nothing sent yet or outcome unknown (see last_error_code)
    REGISTERED = "registered"              # IRN, ack and signed QR stored and checked
    REJECTED = "rejected"                  # the authority refused; correct pre-issue facts, same document identity
    REVIEW_REQUIRED = "review_required"    # the answer did not match what we sent (e.g. signed QR mismatch)
    CANCELLED = "cancelled"                # cancelled inside the window; the document identity is never reused


class EInvoiceObligation(Base):
    __tablename__ = "einvoice_obligations"

    id                    = Column(Integer, primary_key=True, index=True)
    organization_id       = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    seller_entity_id      = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=False)
    effective_from        = Column(Date, nullable=False)
    effective_to          = Column(Date, nullable=True)                 # exclusive; NULL = open-ended
    document_types        = Column(JSON, nullable=False)                # e.g. ["invoice", "credit_note", "debit_note"]
    turnover_evidence_ref = Column(String(500), nullable=False)
    status                = Column(CaseInsensitiveEnum(TenantApprovalStatus), nullable=False, index=True,
                                   default=TenantApprovalStatus.PROPOSED)
    proposed_by           = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_by           = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at           = Column(DateTime(timezone=True), nullable=True)
    decision_reason       = Column(Text, nullable=True)
    created_at            = Column(DateTime(timezone=True), nullable=False)


class EInvoiceRecord(Base):
    __tablename__ = "einvoice_records"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    document_type       = Column(String(20), nullable=False)            # invoice | credit_note | debit_note
    document_id         = Column(Integer, nullable=False)
    seller_gstin        = Column(EncryptedIdentifier, nullable=False)
    seller_gstin_hash   = Column(String(64), nullable=False)
    seller_gstin_last4  = Column(String(4), nullable=True)
    financial_year      = Column(String(7), nullable=False)             # 2026-27
    doc_number          = Column(String(16), nullable=False)
    state               = Column(CaseInsensitiveEnum(EInvoiceState), nullable=False, index=True,
                                 default=EInvoiceState.PENDING)
    payload_json        = Column(EncryptedJSON, nullable=False)         # the frozen statutory payload (never edited)
    payload_digest      = Column(String(64), nullable=False)
    irn                 = Column(String(64), nullable=True)
    ack_no              = Column(String(40), nullable=True)
    ack_date            = Column(DateTime(timezone=True), nullable=True)
    signed_invoice      = Column(EncryptedIdentifier, nullable=True)
    signed_qr           = Column(EncryptedIdentifier, nullable=True)
    response_digest     = Column(String(64), nullable=True)
    attempts            = Column(Integer, nullable=False, default=0)
    last_error_code     = Column(String(60), nullable=True)
    cancelled_at        = Column(DateTime(timezone=True), nullable=True)
    cancel_reason       = Column(String(200), nullable=True)
    operation_id        = Column(String(36), nullable=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), nullable=False)
    updated_at          = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "document_type", "document_id", name="uq_einvoice_records_document"),
        # A document identity (seller GSTIN, FY, type, number) is registered once and never reused, even after cancel.
        UniqueConstraint("organization_id", "seller_gstin_hash", "financial_year", "document_type", "doc_number",
                         name="uq_einvoice_records_identity"),
        Index("ix_einvoice_records_irn", "irn"),
    )
