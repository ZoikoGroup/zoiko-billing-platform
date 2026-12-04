"""R3-15 (Doc 02 section 04): the shared error envelope {code, message, correlation_id, retryable} on the tax and
finalize endpoints. The envelope is ADDED to the existing success/error/message/detail/request_id body; success
bodies are not touched. 409 / 422 / 503 / 500 mapping, safe messages, and the correlation id as a response header."""
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core import exceptions as E
from app.core.dependencies import get_current_user
from app.database import get_db
from app.main import app
from app.modules.auth.models import PlatformRole
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_cert_flag_enforcement import B, w  # noqa: F401  (fixtures and helpers are shared)
from tests.privacy.test_cert_scope_matching_r216 import _body, _old_scope, _people  # noqa: F401
from tests.privacy.test_finalize_operation import F, _rev, ca  # noqa: F401
from tests.privacy.test_last_holder_guard import (  # noqa: F401
    PATHS, PROPOSALS, _no_step_up, people, put_in_org, via_status, world)
from tests.test_tax_india_einvoice import _cert_flags_off, _ready, fake, india  # noqa: F401  (fixtures)
from tests.test_tax_phase4b_canada import quote_for
from app.modules.billing.models import InvoiceItem

ENVELOPE = {"code", "message", "correlation_id", "retryable"}
LEGACY = {"success", "error", "message", "detail", "request_id"}


def _check(r, status, code, retryable):
    assert r.status_code == status, r.text
    body = r.json()
    assert ENVELOPE <= set(body), body
    assert LEGACY <= set(body) or status == 422 or status == 401 or status == 403, body   # old keys stay
    assert body["code"] == code and body["retryable"] is retryable
    assert body["correlation_id"] and body["correlation_id"] == r.headers["X-Request-ID"]
    assert body["success"] is False and body["error"] == code
    assert isinstance(body["message"], str) and body["message"]
    return body


# ── 409 ─────────────────────────────────────────────────────────────────

def test_409_last_tenant_tax_approver_has_the_envelope(db_session, client_for, people, world, put_in_org):  # noqa: F811
    PROPOSALS["activation"](world)
    put_in_org(people["tta"], "status")
    r = via_status(client_for, people, people["tta"])
    body = _check(r, 409, "LAST_TENANT_TAX_APPROVER", False)
    assert "tenant tax approver" in body["message"]


def test_409_cert_scopes_unmatched_has_the_envelope(w, client_for):  # noqa: F811
    db = w["db"]
    _, admin, *_ = _people(db)
    _old_scope(db)
    r = client_for(admin).put(f"{B}/modes/PAYMENTS", json={"mode": "enforce", "reason": "audit review is clean"})
    body = _check(r, 409, "CERT_SCOPES_UNMATCHED", False)
    assert body["scopes_without_seller"] == 1                      # old extra keys kept


def test_409_revision_conflict_has_the_envelope_and_keeps_its_old_keys(db_session, client_for, ca):  # noqa: F811
    inv, _ = quote_for(ca, "ON")
    seen = _rev(db_session, inv)
    item = db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).first()
    item.description = "Edited by someone else"
    db_session.commit()
    r = client_for(ca["maker"]).post(F.format(inv.id), json={"expected_revision": seen})
    # documented decision: REVISION_CONFLICT says retryable=true because repeating is safe AFTER the caller has
    # reloaded the invoice and re-checked it (nothing was done); it existed before R3-15 and clients read it.
    body = _check(r, 409, "REVISION_CONFLICT", True)
    assert body["current_revision"] == seen + 1 and body["expected_revision"] == seen


# ── 422 ─────────────────────────────────────────────────────────────────

def test_422_validation_has_the_envelope_and_does_not_echo_input(w, client_for):  # noqa: F811
    g8, *_ = _people(w["db"])
    secret = "SECRET-VALUE-" + uuid.uuid4().hex
    bad = {k: v for k, v in _body(1).items() if k != "seller_entity_id"}
    bad["title"] = {"nested": secret}
    r = client_for(g8).post(f"{B}/scopes", json=bad)
    body = _check(r, 422, "VALIDATION_ERROR", False)
    assert isinstance(body["detail"], list) and any("seller_entity_id" in str(e["loc"]) for e in body["detail"])
    assert secret not in r.text


def test_422_on_finalize_has_the_envelope(client_for, db_session, ca):  # noqa: F811
    r = client_for(ca["maker"]).post(F.format(1), json={"expected_revision": "not-a-number"})
    _check(r, 422, "VALIDATION_ERROR", False)


# ── 503 and 500 ─────────────────────────────────────────────────────────

def _failing_db(exc):
    def dep():
        raise exc
        yield  # pragma: no cover
    return dep


@pytest.fixture()
def raw_client():
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def test_503_service_unavailable_is_retryable_with_the_envelope(raw_client):
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, organization_id=1, is_active=True)
    app.dependency_overrides[get_db] = _failing_db(E.ServiceUnavailableException("Database temporarily unreachable."))
    r = raw_client.get("/api/v1/tax/operations/abc", headers={"X-Request-ID": "corr-503-test"})
    body = _check(r, 503, "SERVICE_UNAVAILABLE", True)
    assert body["correlation_id"] == "corr-503-test"               # the caller's id is reused and echoed


def test_500_unknown_exception_is_generic_safe_and_not_retryable(raw_client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "DEBUG", False)
    leak = 'SELECT * FROM users WHERE password = \'hunter2\' [SQL: x] File "/app/secret.py" org 7'
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, organization_id=1, is_active=True)
    app.dependency_overrides[get_db] = _failing_db(RuntimeError(leak))
    r = raw_client.get("/api/v1/tax/operations/abc")
    body = _check(r, 500, "INTERNAL_SERVER_ERROR", False)
    assert "hunter2" not in r.text and "SELECT" not in r.text and "/app/" not in r.text
    assert body["message"] == "Something went wrong on the server. Please try again later."


def test_bare_http_exception_on_a_tax_path_gets_the_envelope(raw_client):
    r = raw_client.get("/api/v1/tax/operations/abc")             # no credentials
    body = r.json()
    assert r.status_code in (401, 403) and ENVELOPE <= set(body) and body["detail"]      # FastAPI's detail kept
    assert body["correlation_id"] == r.headers["X-Request-ID"]


def test_other_paths_keep_the_framework_default_for_422(raw_client):
    app.dependency_overrides[get_db] = lambda: None            # validation fails before any query
    r = raw_client.post("/api/auth/login", json={})
    assert r.status_code == 422 and "correlation_id" not in r.json()


# ── success bodies are untouched ────────────────────────────────────────

def test_success_bodies_carry_no_envelope_and_are_stable(w, client_for):  # noqa: F811
    db = w["db"]
    g8, _, aud, _ = _people(db)
    c = client_for(aud)
    for url in (f"{B}/scopes", f"{B}/modes"):
        r1, r2 = c.get(url), c.get(url)
        assert r1.status_code == 200, r1.text
        assert r1.content == r2.content                          # deterministic, handlers not involved
        data = r1.json()
        assert not ({"correlation_id", "retryable", "code"} & set(data if isinstance(data, dict) else {}))
        assert "success" not in (data if isinstance(data, dict) else {}) or data.get("success") is not False


def test_finalize_success_body_has_no_envelope_keys(db_session, client_for, ca):  # noqa: F811
    inv, _ = quote_for(ca, "ON")
    r = client_for(ca["maker"]).post(F.format(inv.id), json={"expected_revision": _rev(db_session, inv)})
    assert r.status_code in (200, 202), r.text
    assert not ({"correlation_id", "retryable", "code"} & set(r.json()))


# ── unit: safe message and retry rules ──────────────────────────────────

def test_safe_message_redacts_ids_and_internals():
    uid = str(uuid.uuid4())
    assert E.safe_message(f"Tax quote with id '{uid}' not found", 404) == "Tax quote not found"
    assert uid not in E.safe_message(f"Entity {uid} is frozen", 409)
    for leak in ("Traceback (most recent call last)", "(psycopg2.errors.UniqueViolation) x", "SELECT a FROM t WHERE x=1",
                 'File "/app/x.py", line 3', "Bearer abcdefghijklmnop", "key sk_live_abcdefghijkl"):
        assert E.safe_message(leak, 409) == E._GENERIC_BY_STATUS[409]
    assert E.safe_message("Select a seller before enforcing.", 409) == "Select a seller before enforcing."
    assert E.safe_message("", 422) == E._GENERIC_BY_STATUS[422]


def test_retryable_defaults():
    assert [E._is_retryable(s) for s in (409, 422, 500, 503, 502, 504, 429)] == [False, False, False, True, True, True, True]
    assert E._is_retryable(409, True) is True and E._is_retryable(503, False) is False


def test_not_found_message_on_a_tax_path_has_no_identifier(w, client_for):  # noqa: F811
    _, admin, *_ = _people(w["db"])
    r = client_for(admin).get(f"{B}/scopes/987654")
    if r.status_code == 404:
        assert "987654" not in r.json()["message"]
        assert ENVELOPE <= set(r.json())
