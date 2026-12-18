"""APP-FX-UNAVAILABLE-CREDIT-NOTE (decided 18 Dec 2026): a document that needs an exchange rate uses the live rate when
there is one; when the live call fails or times out it uses the LAST SAVED rate for the pair (any age) and records
that; with no saved rate it refuses with a clear 4xx (FX_RATE_UNAVAILABLE), never a 500.

Nothing here reaches the internet: the live-FX guard in conftest is on, and the tests that exercise the HTTP code put
the real methods back (real_fx_methods) and fake httpx.Client."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from app.modules.billing.models import (
    BillingAuditLog, BillingConfiguration, CreditNote, CurrencyCode, ExchangeRateProvider,
)
from app.modules.billing.services.credit_note_service import CreditNoteService
from app.modules.billing.services.exchange_rate_service import (
    LIVE_LOOKUP_TIMEOUT, ExchangeRateService, FxRateUnavailable, fx_source_label,
)
from tests.conftest import make_customer, make_org_admin, make_organization


def _config(db, org, *, rates, refreshed):
    config = BillingConfiguration(
        organization_id=org.id, base_currency=CurrencyCode.USD,
        exchange_rate_provider=ExchangeRateProvider.OPEN_ER_API,          # the provider that makes the live call
        exchange_rate_last_refreshed=refreshed, exchange_rates=rates,
    )
    db.add(config)
    db.flush()
    return config


class _Reply:
    def __init__(self, payload=None, bad_json=False):
        self.payload, self.bad_json = payload, bad_json

    def raise_for_status(self):
        pass

    def json(self):
        if self.bad_json:
            raise ValueError("not json")
        return self.payload


def _fake_http(monkeypatch, *, reply=None, raises=None):
    seen = {}

    class FakeClient:
        def __init__(self, *a, **kw):
            seen["timeout"] = kw.get("timeout")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url):
            if raises:
                raise raises
            return reply

    monkeypatch.setattr("app.modules.billing.services.exchange_rate_service.httpx.Client", FakeClient)
    return seen


@pytest.fixture()
def org(db_session):
    return make_organization(db_session, code="FXU", name="FX Unavailable Org")


STALE = datetime.now(timezone.utc) - timedelta(days=3)


def test_live_ok_uses_the_live_rate(db_session, org, monkeypatch, real_fx_methods):
    _config(db_session, org, rates={}, refreshed=None)
    seen = _fake_http(monkeypatch, reply=_Reply({"result": "success", "rates": {"USD": 1.0, "EUR": 0.5}}))
    rate, source, when = ExchangeRateService(db_session).get_rate(org.id, "EUR", "USD")
    assert (rate, source) == (Decimal("2.000000"), "live_api") and when is not None
    assert seen["timeout"] == LIVE_LOOKUP_TIMEOUT == 5                       # a short wait, then the saved rate


def test_live_fails_and_a_saved_rate_exists_uses_it_and_says_it_is_stale(db_session, org):
    _config(db_session, org, rates={"USD": 1.0, "EUR": 0.5}, refreshed=STALE)
    rate, source, when = ExchangeRateService(db_session).get_rate(org.id, "EUR", "USD")   # the guard makes live raise
    assert rate == Decimal("2.000000") and source == "cached_stale"
    assert abs((when.replace(tzinfo=timezone.utc) - STALE).total_seconds()) < 1   # the date of the saved rate
    assert fx_source_label(source) == "saved-stale" and fx_source_label("live_api") == "live"


@pytest.mark.parametrize("failure", ["timeout", "connect", "status", "bad_json", "result_error"])
def test_a_timeout_or_a_bad_reply_behaves_like_a_failed_call(db_session, org, monkeypatch, real_fx_methods, failure):
    _config(db_session, org, rates={"USD": 1.0, "EUR": 0.5}, refreshed=STALE)
    raises = {"timeout": httpx.ReadTimeout("slow"), "connect": httpx.ConnectError("down"),
              "status": httpx.HTTPStatusError("500", request=None, response=None)}.get(failure)
    reply = {"bad_json": _Reply(bad_json=True), "result_error": _Reply({"result": "error"})}.get(failure)
    _fake_http(monkeypatch, reply=reply, raises=raises)
    rate, source, _ = ExchangeRateService(db_session).get_rate(org.id, "EUR", "USD")
    assert rate == Decimal("2.000000") and source == "cached_stale"


def test_live_fails_and_no_saved_rate_is_a_clear_4xx_error(db_session, org):
    _config(db_session, org, rates={}, refreshed=None)
    with pytest.raises(FxRateUnavailable) as caught:
        ExchangeRateService(db_session).get_rate(org.id, "EUR", "USD")
    exc = caught.value
    assert exc.status_code == 400 and exc.error_code == "FX_RATE_UNAVAILABLE" and exc.extra["retryable"] is True
    assert exc.detail == "Exchange rate for EUR->USD is unavailable. Try again later or add a rate in Settings."


def _create_note(db, org, user, customer):
    return CreditNoteService(db).create_credit_note(
        org.id, user.id, customer.id, "auto", "adjustment", Decimal("40"), date(2026, 11, 1),
        subtotal=Decimal("40"), tax_amount=Decimal("0"), currency="EUR")


def test_a_credit_note_is_refused_when_no_rate_exists_and_nothing_is_created(db_session, org):
    _config(db_session, org, rates={}, refreshed=None)
    user, customer = make_org_admin(db_session, org.id), make_customer(db_session, org.id, code="FXC")
    before = db_session.query(CreditNote).count()
    with pytest.raises(FxRateUnavailable):
        _create_note(db_session, org, user, customer)
    assert db_session.query(CreditNote).count() == before


def test_a_credit_note_with_only_a_stale_saved_rate_stores_the_rate_and_audits_its_source_and_date(db_session, org):
    _config(db_session, org, rates={"USD": 1.0, "EUR": 0.5}, refreshed=STALE)
    user, customer = make_org_admin(db_session, org.id), make_customer(db_session, org.id, code="FXC")
    note = _create_note(db_session, org, user, customer)
    assert note.exchange_rate == Decimal("2.000000")
    audit = db_session.query(BillingAuditLog).filter_by(entity_type="CreditNote", entity_id=note.id).one()
    assert audit.new_values["exchange_rate_source"] == "saved-stale"
    assert audit.new_values["exchange_rate_date"].startswith(STALE.date().isoformat())
    assert Decimal(audit.new_values["exchange_rate_applied"]) == Decimal("2")
