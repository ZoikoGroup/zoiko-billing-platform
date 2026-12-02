"""
app/modules/tax/source_licence_models.py
----------------------------------------
Source licence records (P2-1 / P2-2). Platform data only: no tenant data.

  TaxSourceLicence       one record per source-register entry (handoff ref): licensor, terms URL,
                         attribution text, expiry and status.
  TaxSourceLicenceEvent  append-only history of every status change (who, why, when).

Status ACTIVE | SUSPENDED | REVOKED. An ACTIVE licence past its expiry date is EXPIRED when read
(effective_status), so an expiry freezes dependants at once without waiting for a job.
"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, event
from sqlalchemy.orm import Session

from app.database import Base

LICENCE_STATUSES = ("ACTIVE", "SUSPENDED", "REVOKED", "EXPIRED")
EFFECTIVE_STATUSES = LICENCE_STATUSES


def _user():
    return Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class TaxSourceLicence(Base):
    __tablename__ = "tax_source_licences"

    id               = Column(Integer, primary_key=True, index=True)
    handoff_ref      = Column(String(10), nullable=False, unique=True, index=True)
    licensor         = Column(String(300), nullable=False)
    terms_url        = Column(String(1000), nullable=False)
    attribution_text = Column(Text, nullable=False)
    expires_at       = Column(DateTime(timezone=True), nullable=True)
    status           = Column(String(12), nullable=False, default="ACTIVE")
    status_reason    = Column(Text, nullable=True)
    status_changed_by = _user()
    status_changed_at = Column(DateTime(timezone=True), nullable=True)
    created_by       = _user()
    created_at       = Column(DateTime(timezone=True), nullable=False)
    updated_at       = Column(DateTime(timezone=True), nullable=True)


class TaxSourceLicenceEvent(Base):
    __tablename__ = "tax_source_licence_events"

    id          = Column(Integer, primary_key=True, index=True)
    licence_id  = Column(Integer, ForeignKey("tax_source_licences.id", ondelete="RESTRICT"), nullable=False, index=True)
    action      = Column(String(20), nullable=False)    # REGISTERED | SUSPENDED | REVOKED | REINSTATED | RENEWED | EXPIRED
    from_status = Column(String(12), nullable=True)
    to_status   = Column(String(12), nullable=False)
    reason      = Column(Text, nullable=True)
    actor_id    = _user()
    created_at  = Column(DateTime(timezone=True), nullable=False)


class LicenceEventImmutableError(Exception):
    pass


@event.listens_for(Session, "before_flush")
def _licence_events_append_only(session, flush_context, instances):
    for obj in list(session.dirty) + list(session.deleted):
        if isinstance(obj, TaxSourceLicenceEvent) and (obj in session.deleted or session.is_modified(obj)):
            raise LicenceEventImmutableError(f"Licence event {obj.id} is append-only.")


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def effective_status(licence: TaxSourceLicence, now: Optional[datetime] = None) -> str:
    """The status that decides use: an ACTIVE licence past its expiry reads EXPIRED."""
    now = now or datetime.now(timezone.utc)
    if licence.status == "ACTIVE":
        exp = _aware(licence.expires_at)
        if exp is not None and exp <= now:
            return "EXPIRED"
    return licence.status
