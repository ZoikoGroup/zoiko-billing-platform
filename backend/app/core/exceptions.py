"""
core/exceptions.py
------------------
Custom error classes and handlers for the entire application.

Why custom exceptions?
  FastAPI by default returns technical errors. We want clean, consistent
  JSON error responses that the frontend can easily understand.

Standard error response format we use everywhere:
  {
    "success": false,
    "error": "NOT_FOUND",
    "message": "Employee with id 5 not found"
  }
"""

import re
import uuid

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.cors import is_origin_allowed


def _cors_headers(request: Request) -> dict:
    """CORS headers for error responses (ZoikoException / unhandled 500).

    CORSMiddleware (main.py) only ever ADDS an Access-Control-Allow-Origin
    header when the origin is allowed -- it never strips one a response
    already carries. This used to reflect ANY request Origin unconditionally
    with credentials=true, which meant every error response (400/401/403/
    404/409/500) bypassed BILLING_CORS_ORIGINS entirely, in both DEBUG and
    production. Routed through the same is_origin_allowed() check the
    middleware itself uses, so a disallowed origin gets no CORS header here
    either (Phase 6 production-readiness finding)."""
    origin = request.headers.get("origin", "")
    headers = {
        "Access-Control-Allow-Credentials": "true",
        "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
        "Access-Control-Allow-Headers": "*",
        "Access-Control-Expose-Headers": "*",
    }
    if origin and is_origin_allowed(origin):
        headers["Access-Control-Allow-Origin"] = origin
    return headers


def _request_id(request: Request):
    """The per-request correlation ID set by main.py's request-ID middleware.

    Included in every error response (both handlers below) so a user-facing
    "something went wrong" message is still diagnosable: the generic handler
    deliberately never leaks raw exception/DB detail to the browser (correct
    security posture), but pairing the scrubbed message with this ID lets an
    operator find the full server-side log line (which DOES capture
    exc_info=True) without exposing internals to the client."""
    return getattr(request.state, "request_id", None)


# ── Shared error envelope (R3-15, Doc 02 section 04) ─────────────────────────
# Every error body carries, ALONGSIDE the long-standing success/error/message/
# detail/request_id keys (kept so existing clients keep working):
#   code            machine-readable error code (same value as "error")
#   message         safe, human-readable text (never a stack trace, SQL,
#                   internal identifier or secret)
#   correlation_id  the request's X-Request-ID, also returned as a header
#   retryable       true when repeating the SAME request may succeed
#                   (503/502/504/429 and transient faults). 409/422 are false
#                   unless the raising code says otherwise: a ConflictException
#                   may pass extra={"retryable": True}; REVISION_CONFLICT does NOT
#                   (decided 2026-12-04: repeating the same request with the old expected_revision always fails
#                   again; the caller must reload the invoice, re-check it, and send a NEW request).
# Successful responses are never touched.

_GENERIC_BY_STATUS = {
    400: "The request could not be processed.",
    401: "Authentication required.",
    403: "You do not have permission to perform this action.",
    404: "The requested item was not found.",
    405: "This action is not supported.",
    409: "The request conflicts with the current state. Reload and try again.",
    422: "The request contains invalid or missing fields.",
    429: "Too many requests. Please slow down and try again shortly.",
    500: "Something went wrong on the server. Please try again later.",
    502: "A dependent service is temporarily unavailable. Please try again shortly.",
    503: "Service temporarily unavailable. Please try again shortly.",
    504: "A dependent service timed out. Please try again shortly.",
}
_RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
_UNSAFE_RE = re.compile(
    r"traceback|sqlalchemy|psycopg|\[sql:|\bselect\s+(?:\*|[\w.,\s]{1,120}?)\s+from\s+[\w.]+\s+(?:where|join|limit|order|group)\b|\bselect\s+\*|\binsert\s+into\b|\bupdate\s+[\w.]+\s+set\s+\w+\s*=|\bdelete\s+from\b"
    r"|file \"|[/\\]app[/\\]|\b[a-z]:\\|\bbearer\s+\S{8,}|\b(?:sk|rk|pk|whsec)_[A-Za-z0-9_]{8,}|\bapi[_-]?key\s*[:=]",
    re.IGNORECASE | re.DOTALL)
_UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_ID_RE = re.compile(r"\s+with (?:id|identifier|key) '[^']*'")

_ENVELOPE_PREFIXES = ("/api/v1/tax", "/api/v1/super-admin/tax-", "/api/v1/super-admin/tenant-tax-approvals")
_FINALIZE_RE = re.compile(r"^/billing/invoices/[^/]+/finalize/?$")


def is_enveloped_path(path: str) -> bool:
    """The tax routers (reference, registry, tenant approvals, certification, FX, verification, provider status,
    governed debit notes, operations) and the invoice finalize endpoint get the safe-message treatment and the
    envelope on framework errors (422 / bare HTTPException). Zoiko errors and 500s carry the envelope everywhere."""
    return path.startswith(_ENVELOPE_PREFIXES) or bool(_FINALIZE_RE.match(path))


def safe_message(message, status_code: int) -> str:
    """A message safe to show: identifiers redacted; anything that smells like internals replaced by a generic text."""
    generic = _GENERIC_BY_STATUS.get(status_code, "The request could not be completed.")
    if not isinstance(message, str) or not message.strip():
        return generic
    if _UNSAFE_RE.search(message):
        return generic
    out = _UUID_RE.sub("[id]", _ID_RE.sub("", message))
    return out[:500]


def _correlation_id(request: Request) -> str:
    cid = _request_id(request)
    if not cid:
        cid = str(uuid.uuid4())
        try:
            request.state.request_id = cid
        except Exception:  # noqa: BLE001
            pass
    return cid


def _is_retryable(status_code: int, override=None) -> bool:
    if isinstance(override, bool):
        return override
    return status_code in _RETRYABLE_STATUSES


def _envelope_response(request: Request, status_code: int, code: str, message: str, base: dict | None = None,
                       retryable=None, headers: dict | None = None) -> JSONResponse:
    cid = _correlation_id(request)
    content = {"success": False, "error": code, "message": message, "detail": message, "request_id": cid}
    if base:
        content.update(base)
    content.update({"code": code, "message": message, "correlation_id": cid,
                    "retryable": _is_retryable(status_code, retryable)})
    h = _cors_headers(request)
    h["X-Request-ID"] = cid
    h.update(headers or {})
    return JSONResponse(status_code=status_code, content=content, headers=h)


# ── Custom Exception Classes ──────────────────────────────────────────────────

class ZoikoException(HTTPException):
    """Base exception for all Zoiko errors. All custom errors inherit from this."""
    def __init__(self, status_code: int, error_code: str, message: str, extra: dict | None = None):
        super().__init__(status_code=status_code, detail=message)
        self.error_code = error_code
        self.message = message
        # Additive, structured fields merged into the JSON body alongside the
        # standard success/error/message/detail/request_id shape (e.g. a
        # SUBSCRIPTION_LIMIT_REACHED payload's entity/current_usage/limit).
        # Never used to override those standard keys.
        self.extra = extra or {}


class NotFoundException(ZoikoException):
    """Use when a requested resource doesn't exist (404)."""
    def __init__(self, resource: str, identifier=None):
        msg = f"{resource} not found"
        if identifier:
            msg = f"{resource} with id '{identifier}' not found"
        super().__init__(status_code=404, error_code="NOT_FOUND", message=msg)


class AlreadyExistsException(ZoikoException):
    """Use when trying to create something that already exists (409)."""
    def __init__(self, resource: str, field: str = None):
        msg = f"{resource} already exists"
        if field:
            msg = f"{resource} with this {field} already exists"
        super().__init__(status_code=409, error_code="ALREADY_EXISTS", message=msg)


class ConflictException(ZoikoException):
    """Use when the request is well formed but the resource has moved on, for example a stale revision (409)."""
    def __init__(self, message: str, error_code: str = "CONFLICT", extra: dict | None = None):
        super().__init__(status_code=409, error_code=error_code, message=message, extra=extra)


class UnauthorizedException(ZoikoException):
    """Use when user is not logged in or token is invalid (401)."""
    def __init__(self, message: str = "Authentication required. Please log in."):
        super().__init__(status_code=401, error_code="UNAUTHORIZED", message=message)


class ForbiddenException(ZoikoException):
    """Use when user is logged in but doesn't have permission (403)."""
    def __init__(self, message: str = "You do not have permission to perform this action."):
        super().__init__(status_code=403, error_code="FORBIDDEN", message=message)


class BadRequestException(ZoikoException):
    """Use when the request data is invalid or makes no logical sense (400)."""
    def __init__(self, message: str):
        super().__init__(status_code=400, error_code="BAD_REQUEST", message=message)


class PayloadTooLargeException(ZoikoException):
    """413 - an uploaded file is over the limit. The message names the limit."""

    def __init__(self, message: str = "File too large."):
        super().__init__(status_code=413, error_code="FILE_TOO_LARGE", message=message)


class ServiceUnavailableException(ZoikoException):
    """Use when a downstream dependency (e.g. the database) is temporarily
    unreachable (503). Deliberately distinct from a 500: it tells the caller
    the failure is transient/environmental and worth retrying, not a bug —
    e.g. the documented intermittent Neon DNS resolution failures (ISS-012)."""
    def __init__(self, message: str = "Service temporarily unavailable. Please try again shortly."):
        super().__init__(status_code=503, error_code="SERVICE_UNAVAILABLE", message=message)


# ── Global Exception Handlers ─────────────────────────────────────────────────
# These are registered in main.py so every error returns our clean JSON format.

async def zoiko_exception_handler(request: Request, exc: ZoikoException):
    """Handles all our custom ZoikoException errors."""
    extra = dict(getattr(exc, "extra", None) or {})
    message = exc.message
    if is_enveloped_path(request.url.path):
        message = safe_message(message, exc.status_code)
    return _envelope_response(request, exc.status_code, exc.error_code, message, base=extra,
                              retryable=extra.get("retryable"))


async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """422: default FastAPI body ({"detail": [...]}) plus the envelope, on the tax / finalize endpoints only."""
    if not is_enveloped_path(request.url.path):
        from fastapi.exception_handlers import request_validation_exception_handler

        return await request_validation_exception_handler(request, exc)
    from fastapi.encoders import jsonable_encoder

    # Field locations and rules only; the submitted values (input/ctx) are not echoed back.
    detail = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in jsonable_encoder(exc.errors())]
    return _envelope_response(request, 422, "VALIDATION_ERROR", _GENERIC_BY_STATUS[422], base={"detail": detail})


async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Bare HTTPException (auth dependencies, 404/405 routing): default body plus the envelope on enveloped paths."""
    if not is_enveloped_path(request.url.path):
        from fastapi.exception_handlers import http_exception_handler as _default

        return await _default(request, exc)
    status = exc.status_code
    code = {400: "BAD_REQUEST", 401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED",
            409: "CONFLICT", 422: "VALIDATION_ERROR", 429: "RATE_LIMITED", 503: "SERVICE_UNAVAILABLE"}.get(
        status, "HTTP_ERROR")
    message = safe_message(exc.detail if isinstance(exc.detail, str) else None, status)
    return _envelope_response(request, status, code, message, base={"detail": exc.detail},
                              headers=dict(getattr(exc, "headers", None) or {}))


async def data_error_handler(request: Request, exc: Exception):
    """The database refused a VALUE (too long, too large, unreadable characters) that no form rule caught first.
    The request is what has to change, so it is a 422 that says so, not "something went wrong" (BUG-46). Logged as
    an error because the missing rule should be added."""
    import logging

    logging.getLogger("zoiko_billing").error(
        f"Value refused by the database on {request.method} {request.url.path} "
        f"[request_id={_correlation_id(request)}]: {getattr(exc, 'orig', exc)}")
    return _envelope_response(
        request, 422, "VALUE_NOT_STORABLE",
        "One of the values is too long, too large or contains characters that can't be saved. Please shorten it and try again.")


async def pool_timeout_handler(request: Request, exc: Exception):
    """Every database connection of this process was in use for DB_POOL_TIMEOUT seconds (typically the burst after a restart).
    Busy, not broken: 503 and try again, never the 500 of a bug. The pool's own warning in database.py has the numbers."""
    import logging

    logging.getLogger("zoiko_billing").error(
        f"No free database connection for {request.method} {request.url.path} [request_id={_correlation_id(request)}]")
    return _envelope_response(request, 503, "SERVICE_UNAVAILABLE", "The service is busy. Please try again in a moment.",
                              headers={"Retry-After": "5"})


async def generic_exception_handler(request: Request, exc: Exception):
    """Catches any unexpected server error and returns a clean message."""
    import logging
    from app.config import settings as _settings

    request_id = _correlation_id(request)
    logging.getLogger("zoiko_billing").error(
        f"Unhandled error on {request.method} {request.url.path} [request_id={request_id}]: {exc}",
        exc_info=True,
    )
    body: dict = {}
    # DEVELOPMENT diagnostics only: surface the real exception so the browser
    # Network tab / console shows exactly what failed. Never leaked outside
    # DEBUG (production keeps the generic message).
    if bool(getattr(_settings, "DEBUG", False)):
        body["detail"] = f"{type(exc).__name__}: {exc}"
    # Unknown exceptions: 500, generic safe message, never retryable by default (a bug, not a blip).
    return _envelope_response(request, 500, "INTERNAL_SERVER_ERROR", _GENERIC_BY_STATUS[500], base=body)
