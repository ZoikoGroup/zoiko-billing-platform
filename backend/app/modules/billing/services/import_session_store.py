"""
Import sessions: the checked rows kept between an import's Preview and Confirm.

They live in the database because the API runs as several worker processes. They
used to sit in one worker's memory, so a Confirm (or the next batch of a large
import) that reached another worker, or came after a restart, was told
"Import session has expired or is invalid" moments after the preview (BUG-43).

A session lasts SESSION_MINUTES from its last use and is deleted once the import
completes. Expired sessions of any kind are cleared whenever one is saved.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.time_utils import utc_now_naive

from app.modules.billing.models import ImportSession

SESSION_MINUTES = 60

_TAGS = {
    "decimal": Decimal,
    "datetime": datetime.fromisoformat,
    "date": date.fromisoformat,
    "time": time.fromisoformat,
}


def _encode(value: Any) -> Any:
    if isinstance(value, Decimal):
        return {"__type__": "decimal", "value": str(value)}
    # datetime first: it is a subclass of date
    for name, kind in (("datetime", datetime), ("date", date), ("time", time)):
        if isinstance(value, kind):
            return {"__type__": name, "value": value.isoformat()}
    raise TypeError(f"Cannot store a {type(value).__name__} in an import session")


def _decode(obj: Dict[str, Any]) -> Any:
    if set(obj) == {"__type__", "value"} and obj["__type__"] in _TAGS:
        return _TAGS[obj["__type__"]](obj["value"])
    return obj


def _expiry() -> datetime:
    return utc_now_naive() + timedelta(minutes=SESSION_MINUTES)


def save_import_session(db: Session, kind: str, organization_id: int, payload: Dict[str, Any]) -> Tuple[str, str]:
    """Store a previewed import. Returns (session_id, expires_at as ISO UTC)."""
    db.query(ImportSession).filter(ImportSession.expires_at <= utc_now_naive()).delete(synchronize_session=False)
    # Confirm never reads the untouched file cells, so they are not kept.
    rows = [{k: v for k, v in row.items() if k != "raw_data"} for row in payload["rows"]]
    session = ImportSession(
        id=str(uuid.uuid4()),
        kind=kind,
        organization_id=organization_id,
        payload=json.dumps({**payload, "rows": rows}, default=_encode),
        expires_at=_expiry(),
    )
    session_id, expires_at = session.id, session.expires_at.isoformat() + "Z"
    db.add(session)
    db.commit()
    return session_id, expires_at


def load_import_session(db: Session, kind: str, organization_id: int, session_id: str) -> Optional[Dict[str, Any]]:
    """The stored payload, or None when it is unknown, expired or another organization's. Renews the timeout."""
    session = (
        db.query(ImportSession)
        .filter(
            ImportSession.id == session_id,
            ImportSession.kind == kind,
            ImportSession.organization_id == organization_id,
            ImportSession.expires_at > utc_now_naive(),
        )
        .first()
    )
    if session is None:
        return None
    payload = json.loads(session.payload, object_hook=_decode)
    session.expires_at = _expiry()
    db.commit()
    return payload


def delete_import_session(db: Session, session_id: str) -> None:
    db.query(ImportSession).filter(ImportSession.id == session_id).delete(synchronize_session=False)
    db.commit()
