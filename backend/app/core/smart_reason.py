"""Suggested reasons (item 328, 30 Dec 2026): how the audit log knows whether a person used the suggestion.

The server hands out a suggestion with a signed token (`token`). When the request with the reason comes back, the screen sends the
token in the header X-Reason-Suggestion, with ".1" when the person put the suggestion in the box. The middleware compares the
reason in the request with the suggestion that was signed, so "used unchanged" is a fact and not what a browser says, and every
audit row written by that request gets `reason_suggestion`: {"action", "use"}. Nothing here approves, sends or refuses anything:
a header that is missing or not ours is ignored."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
from contextvars import ContextVar
from typing import Optional

from starlette.datastructures import Headers

HEADER = "X-Reason-Suggestion"
# Item 386: the audit log says one of three things. Rows written before it keep the older words (`FROM_SUGGESTION` knows both).
UNCHANGED, EDITED, TYPED = "suggested, used as-is", "suggested, edited", "typed"
FROM_SUGGESTION = (UNCHANGED, EDITED, "used unchanged", "edited")
KEY = "reason_suggestion"
_MAX_BODY = 256 * 1024
#: where a request carries the typed reason; frontend/src/service/reasonNote.js has the same list
FIELDS = ("reason", "complimentary_reason", "failure_reason", "note")

_current: ContextVar[Optional[dict]] = ContextVar("reason_suggestion", default=None)


def _digest(text: str) -> str:
    return hashlib.sha256(" ".join((text or "").split()).encode()).hexdigest()


def _sign(payload: str) -> str:
    from app.config import settings

    return hmac.new(f"reason-suggestion:{settings.BILLING_SECRET_KEY}".encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def token(action: str, suggestion: Optional[str]) -> str:
    raw = json.dumps({"a": action, "h": _digest(suggestion) if suggestion else None}, separators=(",", ":"))
    payload = base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")
    return f"{payload}.{_sign(payload)}"


def read(header: Optional[str], reason: Optional[str]) -> Optional[dict]:
    """{"action", "use", "reason"} for a header of ours, else None."""
    parts = (header or "").split(".")
    if len(parts) != 3 or not (reason or "").strip() or not hmac.compare_digest(_sign(parts[0]).encode(), parts[1].encode()):
        return None
    data = json.loads(base64.urlsafe_b64decode(parts[0] + "=" * (-len(parts[0]) % 4)))
    use = (TYPED if data["h"] is None else UNCHANGED if data["h"] == _digest(reason) else EDITED if parts[2] == "1" else TYPED)
    return {"action": data["a"], "use": use, "reason": reason.strip()}


def stamp(values: Optional[dict], row_reason: Optional[str] = None) -> Optional[dict]:
    """The audit row's values with how the reason was written. The reason itself is added only where the row does not have it."""
    now = _current.get()
    if now is None:
        return values
    said = {k: now[k] for k in ("action", "use")}
    if now["reason"] not in (row_reason, (values or {}).get("reason")):
        said["reason"] = now["reason"]
    return {**(values or {}), KEY: said}


def in_a_form(header: Optional[str], reason: Optional[str]) -> None:
    """For a request that sends the reason beside a file, which the middleware does not read. Called by its endpoint."""
    try:
        _current.set(read(header, reason))
    except (ValueError, TypeError, KeyError):
        _current.set(None)


class SmartReasonMiddleware:
    """Pure ASGI. Does nothing for a request without the header."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        header = Headers(scope=scope).get(HEADER) if scope["type"] == "http" else None
        if not header:
            return await self.app(scope, receive, send)
        messages, body = [], b""
        while True:                                                 # the body is read here and handed on unchanged
            message = await receive()
            messages.append(message)
            body += message.get("body", b"")
            if message["type"] != "http.request" or not message.get("more_body") or len(body) > _MAX_BODY:
                break

        async def replay():
            return messages.pop(0) if messages else await receive()

        try:
            data = json.loads(body) if len(body) <= _MAX_BODY else None
            typed = next((data[f] for f in FIELDS if data.get(f)), None) if isinstance(data, dict) else None
            said = read(header, typed)
        except (ValueError, TypeError, AttributeError, KeyError):
            said = None                                              # not JSON, or not our token: the endpoint answers as always
        mark = _current.set(said)
        try:
            await self.app(scope, replay, send)
        finally:
            _current.reset(mark)
