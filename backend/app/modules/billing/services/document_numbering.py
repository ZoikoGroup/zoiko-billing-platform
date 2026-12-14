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


# ── E02-MODEL (decided 9 Dec; Tax Lead confirmation of period rules pending): governed invoice and credit note numbers ──
from dataclasses import dataclass  # noqa: E402

PERIOD_CALENDAR_YEAR = "CALENDAR_YEAR"
PERIOD_FINANCIAL_YEAR = "FINANCIAL_YEAR_APR_MAR"
PERIOD_RULES = (PERIOD_CALENDAR_YEAR, PERIOD_FINANCIAL_YEAR)
MAX_STATUTORY_LENGTH = 16          # the Indian e-invoice document number limit; applied to every governed number
GOVERNED_DEFAULT_SERIES = {"invoice": "INV", "credit_note": "CN"}


@dataclass(frozen=True)
class DocumentNumber:
    number: str
    series_code: str
    period_key: str
    sequence: int

    def columns(self) -> dict:
        return {"numbering_series_code": self.series_code, "numbering_period_key": self.period_key,
                "numbering_sequence": self.sequence}


def period_for(entity, day: date) -> str:
    """The period a governed number belongs to: the seller's configured rule, else its country's default."""
    rule = getattr(entity, "numbering_period", None)
    if rule == PERIOD_CALENDAR_YEAR:
        return str(day.year)
    if rule == PERIOD_FINANCIAL_YEAR:
        return period_key("IN", day)
    return period_key(getattr(entity, "country_code", None) or "", day)


def series_for(entity, document_type: str) -> str:
    configured = getattr(entity, "invoice_series_code" if document_type == "invoice" else "credit_note_series_code", None)
    if configured:
        return configured.upper()
    if document_type == "invoice" and (getattr(entity, "country_code", None) or "").upper() == "IN":
        return "IV"                    # "INV/2026-27/00001" is 17 characters; the Indian limit is 16
    return GOVERNED_DEFAULT_SERIES[document_type]


def validate_series(series_code: str) -> str:
    import re

    code = (series_code or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{1,8}", code):
        raise ValueError("A series code is 1 to 8 letters or digits.")
    return code


def allocate_document_number(db: Session, entity, document_type: str, day: date) -> DocumentNumber:
    """Draw the next number of this seller's series for the period of `day`. Never commits: the caller writes the
    document in the same transaction, so a rollback gives the number back (no gap) and two concurrent issuers queue
    on the series row. Raises ValueError when the rendered number would exceed the statutory length."""
    series = series_for(entity, document_type)
    period = period_for(entity, day)
    if len(render_number(series, period, 99999)) > MAX_STATUTORY_LENGTH:
        raise ValueError(f"Series {series} with period {period} gives numbers longer than {MAX_STATUTORY_LENGTH} "
                         "characters; set a shorter series code for this seller.")
    seq = allocate(db, entity.organization_id, entity.id, document_type, series, period)
    return DocumentNumber(render_number(series, period, seq), series, period, seq)
