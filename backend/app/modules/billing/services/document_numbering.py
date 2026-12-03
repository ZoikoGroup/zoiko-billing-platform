"""
app/modules/billing/services/document_numbering.py
--------------------------------------------------
Gap-free, race-safe numbering per seller entity, document type, series and period (P1-6).

`allocate()` NEVER commits. It locks the series row (SELECT ... FOR UPDATE; SQLite's file lock serializes
writers in tests), increments it and flushes inside the CALLER's transaction. The document that uses the
number is written in that same transaction, so:
  * a rollback undoes the increment too: the number is handed out again, no gap;
  * two concurrent issuers queue on the row lock and get consecutive numbers;
  * the first number of a new series is created under a savepoint so a concurrent first issuer resolves
    to the same row instead of failing.
A number that was issued and later voided stays used: it is never reallocated.
Period key: India sellers number per financial year (April to March), everyone else per calendar year.
"""
from datetime import date, datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.billing.debit_note_models import DocumentNumberSeries

DEFAULT_SERIES = {"debit_note": "DN", "credit_note": "CN", "invoice": "INV"}


def period_key(country_code: str, day: date) -> str:
    if (country_code or "").upper() == "IN":
        start = day.year if day.month >= 4 else day.year - 1
        return f"{start}-{str(start + 1)[2:]}"
    return str(day.year)


def render_number(series_code: str, period: str, sequence: int) -> str:
    """DN/2026-27/00001: at most 16 characters of letters, digits, / and - (the Indian e-invoice limit)."""
    return f"{series_code}/{period}/{sequence:05d}"


def _locked(db: Session, organization_id, seller_entity_id, document_type, series_code, period):
    return (db.query(DocumentNumberSeries)
            .filter(DocumentNumberSeries.organization_id == organization_id,
                    DocumentNumberSeries.seller_entity_id == seller_entity_id,
                    DocumentNumberSeries.document_type == document_type,
                    DocumentNumberSeries.series_code == series_code,
                    DocumentNumberSeries.period_key == period)
            .with_for_update().first())


def allocate(db: Session, organization_id: int, seller_entity_id: int, document_type: str, series_code: str,
             period: str) -> int:
    row = _locked(db, organization_id, seller_entity_id, document_type, series_code, period)
    if row is None:
        try:
            with db.begin_nested():
                db.add(DocumentNumberSeries(organization_id=organization_id, seller_entity_id=seller_entity_id,
                                            document_type=document_type, series_code=series_code, period_key=period,
                                            last_number=0, updated_at=datetime.now(timezone.utc)))
                db.flush()
        except IntegrityError:
            pass                                             # another issuer created it first: lock theirs
        row = _locked(db, organization_id, seller_entity_id, document_type, series_code, period)
    row.last_number += 1
    row.updated_at = datetime.now(timezone.utc)
    db.flush()
    return row.last_number
