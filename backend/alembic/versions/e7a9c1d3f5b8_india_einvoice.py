"""India e-invoice: einvoice_obligations and einvoice_records (P1-5)

New tables only (tenant data, organization_id NOT NULL). Nothing existing is touched. Downgrade drops
both tables; it loses only the e-invoice obligations and IRP records created from this revision on
(the invoices they refer to are unaffected). Back up before downgrading in an environment that has
registered IRNs: the authority-signed data is the evidence of registration.

Revision ID: e7a9c1d3f5b8
Revises: d6f8b0c2e4a7
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e7a9c1d3f5b8"
down_revision: Union[str, Sequence[str], None] = "d6f8b0c2e4a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "einvoice_obligations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("seller_entity_id", sa.Integer(), sa.ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("document_types", sa.JSON(), nullable=False),
        sa.Column("turnover_evidence_ref", sa.String(500), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("proposed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_einvoice_obligations_id", "einvoice_obligations", ["id"])
    op.create_index("ix_einvoice_obligations_organization_id", "einvoice_obligations", ["organization_id"])
    op.create_index("ix_einvoice_obligations_status", "einvoice_obligations", ["status"])

    op.create_table(
        "einvoice_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("document_type", sa.String(20), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("seller_gstin", sa.Text(), nullable=False),
        sa.Column("seller_gstin_hash", sa.String(64), nullable=False),
        sa.Column("seller_gstin_last4", sa.String(4), nullable=True),
        sa.Column("financial_year", sa.String(7), nullable=False),
        sa.Column("doc_number", sa.String(16), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("payload_digest", sa.String(64), nullable=False),
        sa.Column("irn", sa.String(64), nullable=True),
        sa.Column("ack_no", sa.String(40), nullable=True),
        sa.Column("ack_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("signed_invoice", sa.Text(), nullable=True),
        sa.Column("signed_qr", sa.Text(), nullable=True),
        sa.Column("response_digest", sa.String(64), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error_code", sa.String(60), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason", sa.String(200), nullable=True),
        sa.Column("operation_id", sa.String(36), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "document_type", "document_id", name="uq_einvoice_records_document"),
        sa.UniqueConstraint("organization_id", "seller_gstin_hash", "financial_year", "document_type", "doc_number",
                            name="uq_einvoice_records_identity"),
    )
    op.create_index("ix_einvoice_records_id", "einvoice_records", ["id"])
    op.create_index("ix_einvoice_records_organization_id", "einvoice_records", ["organization_id"])
    op.create_index("ix_einvoice_records_state", "einvoice_records", ["state"])
    op.create_index("ix_einvoice_records_irn", "einvoice_records", ["irn"])


def downgrade() -> None:
    for ix in ("ix_einvoice_records_irn", "ix_einvoice_records_state", "ix_einvoice_records_organization_id",
               "ix_einvoice_records_id"):
        op.drop_index(ix, table_name="einvoice_records")
    op.drop_table("einvoice_records")
    for ix in ("ix_einvoice_obligations_status", "ix_einvoice_obligations_organization_id", "ix_einvoice_obligations_id"):
        op.drop_index(ix, table_name="einvoice_obligations")
    op.drop_table("einvoice_obligations")
