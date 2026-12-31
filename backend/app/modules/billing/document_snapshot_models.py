"""
app/modules/billing/document_snapshot_models.py
-----------------------------------------------
What an issued invoice, credit note or debit note said about the seller and the customer (item 358, 31 Dec 2026).

  document_issuer_snapshots  one row per issued document, written in the transaction that issues it.
  document_logo_files        the logo pictures those documents print; one picture is stored once per organization.

A row is never changed and never deleted: the ORM guard and the database triggers below refuse both, for everybody, also inside
the tenant erasure purge (the purge refuses the organization first, see issued_document_retention.json). Both details columns
hold tax numbers and a customer's personal data, so they are encrypted as a whole.
"""
from sqlalchemy import CheckConstraint, Column, DateTime, DDL, ForeignKey, Integer, LargeBinary, String, UniqueConstraint, event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictException
from app.database import Base
from app.modules.tax.identifier_crypto import EncryptedJSON


class DocumentLogoFile(Base):
    __tablename__ = "document_logo_files"

    id              = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    token           = Column(String(64), nullable=False)          # the unguessable part of its public address
    sha256          = Column(String(64), nullable=False)
    media_type      = Column(String(20), nullable=False)
    content         = Column(LargeBinary, nullable=False)
    size_bytes      = Column(Integer, nullable=False)
    created_at      = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "sha256", name="uq_document_logo_files_org_sha"),
        UniqueConstraint("token", name="uq_document_logo_files_token"),
    )


class DocumentIssuerSnapshot(Base):
    __tablename__ = "document_issuer_snapshots"

    id                   = Column(Integer, primary_key=True)
    organization_id      = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id           = Column(Integer, ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True)
    credit_note_id       = Column(Integer, ForeignKey("credit_notes.id", ondelete="RESTRICT"), nullable=True)
    debit_note_id        = Column(Integer, ForeignKey("debit_notes.id", ondelete="RESTRICT"), nullable=True)
    format_version       = Column(Integer, nullable=False)
    seller               = Column(EncryptedJSON, nullable=False)
    buyer                = Column(EncryptedJSON, nullable=False)
    logo_file_id         = Column(Integer, ForeignKey("document_logo_files.id", ondelete="RESTRICT"), nullable=True)   # on the PDF
    company_logo_file_id = Column(Integer, ForeignKey("document_logo_files.id", ondelete="RESTRICT"), nullable=True)   # in the emails
    taken_at             = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("invoice_id", name="uq_document_issuer_snapshots_invoice"),
        UniqueConstraint("credit_note_id", name="uq_document_issuer_snapshots_credit_note"),
        UniqueConstraint("debit_note_id", name="uq_document_issuer_snapshots_debit_note"),
        CheckConstraint("(CASE WHEN invoice_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN credit_note_id IS NULL THEN 0 ELSE 1 END)"
                        " + (CASE WHEN debit_note_id IS NULL THEN 0 ELSE 1 END) = 1", name="ck_document_issuer_snapshots_one_document"),
    )


KEPT = (DocumentLogoFile, DocumentIssuerSnapshot)

# The migration carries its own frozen copy of these statements.
PG_GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION issued_document_keep() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION '% rows belong to an issued document: they are never changed or deleted', TG_TABLE_NAME
    USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql
"""


def pg_guard_trigger(table: str) -> str:
    return (f"CREATE TRIGGER trg_{table}_keep BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION issued_document_keep()")


def sqlite_guard_trigger(table: str, action: str) -> str:
    return (f"CREATE TRIGGER trg_{table}_keep_{action.lower()} BEFORE {action} ON {table} BEGIN "
            f"SELECT RAISE(ABORT, '{table} rows belong to an issued document: they are never changed or deleted'); END")


for _model in KEPT:
    _t = _model.__table__
    event.listen(_t, "after_create", DDL(PG_GUARD_FUNCTION.replace("%", "%%")).execute_if(dialect="postgresql"))
    event.listen(_t, "after_create", DDL(pg_guard_trigger(_t.name)).execute_if(dialect="postgresql"))
    for _action in ("UPDATE", "DELETE"):
        event.listen(_t, "after_create", DDL(sqlite_guard_trigger(_t.name, _action)).execute_if(dialect="sqlite"))


@event.listens_for(Session, "before_flush")
def _keep_issued_details(session, flush_context, instances):
    """A clear answer before the database refuses."""
    for obj in session.deleted:
        if isinstance(obj, KEPT):
            raise ConflictException("The details of an issued document are kept and cannot be deleted.", "ISSUED_DETAILS_KEPT")
    for obj in session.dirty:
        if isinstance(obj, KEPT) and any(a.history.has_changes() for a in sa_inspect(obj).attrs):
            raise ConflictException("The details of an issued document cannot be changed.", "ISSUED_DETAILS_KEPT")
