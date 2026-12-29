"""Request keys (item 110): the screen sends one key per press of "Send", "Record payment" or "Create credit note". A retry with
the same key, after a timeout for example, gets the first answer and does nothing again. A new press has a new key.

The key is recorded and committed BEFORE the work, so the database's UNIQUE constraint decides between two requests at once. A
refused request (4xx) gives its key back. After an unexpected error the key stays taken: the work may have been done, so the
person is told to look first instead of doing it twice."""
import hashlib
import json
import time
from typing import Any, Callable, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException

SEND_INVOICE, RECORD_PAYMENT, CREATE_CREDIT_NOTE = "send_invoice", "record_payment", "create_credit_note"
_WAIT_SECONDS = 15.0


def run(db: Session, organization_id: int, user_id: int, operation: str, key: Optional[str], request: Any,
        action: Callable[[], Any], reload: Optional[Callable[[int], Any]] = None) -> Any:
    """action() once per key. reload(result_id) builds the answer of a replay from the saved record; without it the first
    answer itself is kept and returned. No key: exactly action()."""
    from app.modules.billing.models import RequestKey

    key = (key or "").strip() or None
    if key is None:
        return action()
    if len(key) > 255:
        raise BadRequestException("Idempotency-Key must be 255 characters or fewer")
    digest = hashlib.sha256(json.dumps(jsonable_encoder(request), sort_keys=True, default=str).encode()).hexdigest()

    def find():
        return db.query(RequestKey).filter(RequestKey.organization_id == organization_id, RequestKey.operation == operation,
                                           RequestKey.request_key == key).populate_existing().first()

    first = find() is None
    if first:
        try:
            db.add(RequestKey(organization_id=organization_id, operation=operation, request_key=key, request_hash=digest,
                              created_by=user_id))
            db.commit()
        except IntegrityError:
            db.rollback()                                        # another request recorded this key first
            first = False
    return _first(db, find, action, reload) if first else _replay(db, find, digest, reload)


def _first(db: Session, find, action, reload) -> Any:
    try:
        result = action()
    except Exception as exc:
        db.rollback()
        if isinstance(exc, HTTPException) and exc.status_code < 500:
            row = find()
            if row is not None:
                db.delete(row)
                db.commit()
        raise
    row = find()
    row.done = True
    if reload is not None:
        row.result_id = result["credit_note_id"] if isinstance(result, dict) else result.id
    else:
        row.answer = jsonable_encoder(result)
    db.commit()
    return result


def _replay(db: Session, find, digest: str, reload) -> Any:
    deadline = time.monotonic() + _WAIT_SECONDS
    while True:
        row = find()
        if row is None:
            raise ConflictException("The first request was refused. Try again.", error_code="FIRST_REQUEST_REFUSED",
                                    extra={"retryable": True})
        if row.request_hash != digest:
            raise ConflictException("This Idempotency-Key was already used with a different request.",
                                    error_code="IDEMPOTENCY_KEY_REUSED", extra={"retryable": False})
        if row.done:
            return reload(row.result_id) if reload is not None else row.answer
        if time.monotonic() > deadline:
            raise ConflictException("Your first request has not answered yet and may have gone through. Reload the page and "
                                    "check before you try again.", error_code="REQUEST_IN_PROGRESS",
                                    extra={"retryable": True})
        db.rollback()                                             # a fresh look
        time.sleep(0.2)
