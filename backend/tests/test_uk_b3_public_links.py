"""UK Part B, B3: old-format public links ({id}.{hmac}).

Old invoice and quote links share one signature, so an old link cannot say what it points at: an old quote link for
id 5 would also open invoice 5 of another tenant. They are rejected by default and accepted only while
PUBLIC_INVOICE_LEGACY_TOKEN_UNTIL holds a valid date that is today or later, and then only as version 1 (a revoked
document never opens). Every refusal is the same "not found". v2 links are unchanged."""
import base64
import hashlib
import hmac
import logging
from datetime import date, timedelta

import pytest

from app.config import settings
from app.core.exceptions import NotFoundException
from app.core.security import signing_secret
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.quote_service import QuoteService
from tests.privacy.test_public_links import _seed_test_invoice, _seed_test_quote


def _legacy(doc_id: int) -> str:
    mac = hmac.new(signing_secret().encode(), str(doc_id).encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{doc_id}.{mac}".encode()).decode().rstrip("=")


def _until(monkeypatch, value):
    monkeypatch.setattr(settings, "PUBLIC_INVOICE_LEGACY_TOKEN_UNTIL", value)


def _not_found(call):
    with pytest.raises(NotFoundException) as e:
        call()
    return e.value.message


FUTURE = (date.today() + timedelta(days=30)).isoformat()
PAST = (date.today() - timedelta(days=1)).isoformat()


# ── default: rejected ────────────────────────────────────────────────────────────────────────────────────────────

def test_old_invoice_link_is_rejected_without_a_date(db_session, monkeypatch):
    _until(monkeypatch, None)
    inv = _seed_test_invoice(db_session, org_id=31, inv_id=3101)
    assert _not_found(lambda: InvoiceService(db_session)._resolve_public_invoice(_legacy(inv.id))) == "Invoice not found"


def test_old_quote_link_is_rejected_without_a_date(db_session, monkeypatch):
    _until(monkeypatch, "")
    q = _seed_test_quote(db_session, org_id=32, quote_id=3201)
    assert _not_found(lambda: QuoteService(db_session)._resolve_public_quote(_legacy(q.id))) == "Quotation not found"


def test_old_quote_link_never_opens_the_same_id_invoice_of_another_tenant(db_session, monkeypatch):
    _until(monkeypatch, None)
    q = _seed_test_quote(db_session, org_id=33, quote_id=3301)
    _seed_test_invoice(db_session, org_id=34, inv_id=3301)                    # another tenant, same id
    quote_link = _legacy(q.id)
    _not_found(lambda: InvoiceService(db_session)._resolve_public_invoice(quote_link))
    _not_found(lambda: InvoiceService(db_session).get_public_invoice(quote_link))


def test_old_invoice_link_never_opens_the_same_id_quote_of_another_tenant(db_session, monkeypatch):
    _until(monkeypatch, None)
    inv = _seed_test_invoice(db_session, org_id=35, inv_id=3501)
    _seed_test_quote(db_session, org_id=36, quote_id=3501)
    _not_found(lambda: QuoteService(db_session)._resolve_public_quote(_legacy(inv.id)))


@pytest.mark.parametrize("value", [PAST, "2026-13-45", "next tuesday", "31/12/2099"])
def test_past_or_badly_written_dates_reject(db_session, monkeypatch, caplog, value):
    _until(monkeypatch, value)
    inv = _seed_test_invoice(db_session, org_id=37, inv_id=3701)
    q = _seed_test_quote(db_session, org_id=37, quote_id=3702)
    token_i, token_q = _legacy(inv.id), _legacy(q.id)
    with caplog.at_level(logging.WARNING):
        _not_found(lambda: InvoiceService(db_session)._resolve_public_invoice(token_i))
        _not_found(lambda: QuoteService(db_session)._resolve_public_quote(token_q))
    if value != PAST:
        assert "PUBLIC_INVOICE_LEGACY_TOKEN_UNTIL" in caplog.text
    assert token_i not in caplog.text and token_q not in caplog.text


def test_public_checkout_with_an_old_link_is_not_found(db_session, monkeypatch):
    _until(monkeypatch, None)
    inv = _seed_test_invoice(db_session, org_id=38, inv_id=3801)
    _not_found(lambda: InvoiceService(db_session).create_public_checkout_session(_legacy(inv.id)))


# ── temporarily allowed: version 1 only ──────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value", [FUTURE, date.today().isoformat()])
def test_a_date_today_or_later_allows_old_links(db_session, monkeypatch, value):
    _until(monkeypatch, value)
    inv = _seed_test_invoice(db_session, org_id=39, inv_id=3901)
    q = _seed_test_quote(db_session, org_id=39, quote_id=3902)
    assert InvoiceService(db_session)._resolve_public_invoice(_legacy(inv.id)).id == inv.id
    assert QuoteService(db_session)._resolve_public_quote(_legacy(q.id)).id == q.id


def test_old_links_never_open_a_revoked_document_even_when_allowed(db_session, monkeypatch):
    _until(monkeypatch, FUTURE)
    inv = _seed_test_invoice(db_session, org_id=40, inv_id=4001)
    q = _seed_test_quote(db_session, org_id=40, quote_id=4002)
    InvoiceService(db_session).revoke_public_link(inv.id, inv.organization_id)
    QuoteService(db_session).revoke_public_link(q.id, q.organization_id)
    a = _not_found(lambda: InvoiceService(db_session)._resolve_public_invoice(_legacy(inv.id)))
    b = _not_found(lambda: QuoteService(db_session)._resolve_public_quote(_legacy(q.id)))
    assert a == "Invoice not found" and b == "Quotation not found"


def test_every_refusal_is_the_same_answer(db_session, monkeypatch):
    _until(monkeypatch, FUTURE)
    inv = _seed_test_invoice(db_session, org_id=41, inv_id=4101)
    svc = InvoiceService(db_session)
    v2 = svc._public_invoice_token(inv)
    svc.revoke_public_link(inv.id, inv.organization_id)
    answers = {
        _not_found(lambda: svc._resolve_public_invoice("garbage")),
        _not_found(lambda: svc._resolve_public_invoice(_legacy(999999))),          # unknown id
        _not_found(lambda: svc._resolve_public_invoice(_legacy(inv.id))),         # revoked
        _not_found(lambda: svc._resolve_public_invoice(v2)),                       # revoked v2
    }
    assert answers == {"Invoice not found"}


# ── v2 unchanged ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_v2_links_work_in_both_signature_forms_and_ignore_the_setting(db_session, monkeypatch):
    _until(monkeypatch, None)
    inv = _seed_test_invoice(db_session, org_id=42, inv_id=4201)
    svc = InvoiceService(db_session)
    assert svc._resolve_public_invoice(svc._public_invoice_token(inv)).id == inv.id
    expires = 4102444800                                   # 2100-01-01, a fixed far-future expiry
    scoped = hmac.new(signing_secret().encode(), f"v2|invoice|{inv.id}|1|{expires}".encode(),
                      hashlib.sha256).hexdigest()
    token = base64.urlsafe_b64encode(f"v2.{inv.id}.1.{expires}.{scoped}".encode()).decode().rstrip("=")
    assert svc._resolve_public_invoice(token).id == inv.id
    q = _seed_test_quote(db_session, org_id=42, quote_id=4202)
    qs = QuoteService(db_session)
    assert qs._resolve_public_quote(qs._public_quote_token(q)).id == q.id
