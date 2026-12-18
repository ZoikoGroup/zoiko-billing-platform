"""APP-FX-UNAVAILABLE-CREDIT-NOTE on the governed credit-note route (18 Dec 2026 decision).

The exchange rate of a credit note never touches its tax: a governed credit note's tax lines come from the original
invoice's statutory snapshot. These tests prove it with the rate live, stale (last saved rate) and unavailable, and that
with no rate the route answers a clear 4xx (FX_RATE_UNAVAILABLE), creates nothing and never returns a 500."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.modules.billing.models import BillingConfiguration, CreditNote, ExchangeRateProvider
from app.modules.billing.services.exchange_rate_service import ExchangeRateService
from app.modules.tax.quote_models import CreditNoteTaxLine
from tests.privacy.test_tax_phase5d1_credit_screen import T, _lines, w  # noqa: F401  (the issued governed invoice)


def _set_saved_rate(db, w, *, saved):
    """Use the live provider for this organisation; the saved rates are either a stale pair or nothing."""
    config = db.query(BillingConfiguration).filter_by(organization_id=w["org"].id).one()
    base = getattr(config.base_currency, "value", config.base_currency)
    doc = w["inv"].currency
    config.exchange_rate_provider = ExchangeRateProvider.OPEN_ER_API
    config.exchange_rates = {base: 1.0, doc: 0.5} if saved else {}
    config.exchange_rate_last_refreshed = datetime.now(timezone.utc) - timedelta(days=3) if saved else None
    if not saved:                                                  # no manual rate in Settings either
        for name in ("usd", "inr", "gbp", "eur", "aed"):
            setattr(config, f"exchange_rate_{name}", None)
    db.flush()
    return base, doc


def _tax_of(db, note_id):
    rows = db.query(CreditNoteTaxLine).filter(CreditNoteTaxLine.credit_note_id == note_id).all()
    return sorted(str(r.credited_tax) for r in rows)


def _preview_tax(client, inv, fractions):
    p = client.post(f"{T}/{inv.id}/credit-notes/preview", json={"lines": _lines(inv, fractions)}).json()
    return p, sorted(str(-Decimal(c["credited_tax"])) for l in p["lines"] for c in l["components"])


def test_no_rate_is_a_clear_4xx_nothing_is_created_and_the_preview_is_unchanged(db_session, client_for, w):
    inv, client = w["inv"], client_for(w["maker"])
    base, doc = _set_saved_rate(db_session, w, saved=False)
    if base == doc:
        pytest.skip("this world's invoice is in the base currency: no rate is needed")
    before_preview, before_tax = _preview_tax(client, inv, (1, 0))
    notes, lines = db_session.query(CreditNote).count(), db_session.query(CreditNoteTaxLine).count()

    # the live source is down (the guard raises) and there is no saved rate
    response = client.post(f"{T}/{inv.id}/credit-notes", json={"lines": _lines(inv, (1, 0)), "reason": "returned"})
    assert response.status_code == 400, response.text
    body = response.json()
    assert body["code"] == "FX_RATE_UNAVAILABLE" and body["retryable"] is True
    assert body["message"] == f"Exchange rate for {doc}->{base} is unavailable. Try again later or add a rate in Settings."
    assert db_session.query(CreditNote).count() == notes and db_session.query(CreditNoteTaxLine).count() == lines

    after_preview, after_tax = _preview_tax(client, inv, (1, 0))                    # the preview never needs a rate
    assert after_preview == before_preview and after_tax == before_tax


def test_tax_lines_are_the_same_whether_the_rate_is_live_or_stale(db_session, client_for, w, monkeypatch):
    inv, client = w["inv"], client_for(w["maker"])
    base, doc = _set_saved_rate(db_session, w, saved=True)
    if base == doc:
        pytest.skip("this world's invoice is in the base currency: no rate is needed")
    first_preview, first_tax = _preview_tax(client, inv, ("0.5", 0))
    second_preview, second_tax = _preview_tax(client, inv, (0, "0.5"))

    # stale: the live call fails (the guard), the last saved rate (3 days old) is used
    stale = client.post(f"{T}/{inv.id}/credit-notes", json={"lines": _lines(inv, ("0.5", 0)), "reason": "stale rate"})
    assert stale.status_code in (200, 201), stale.text
    stale_note = db_session.query(CreditNote).get(stale.json()["credit_note_id"])
    assert stale_note.exchange_rate == Decimal("2.000000")                          # the saved pair: base 1.0 / document 0.5
    assert [Decimal(x) for x in _tax_of(db_session, stale_note.id)] == [Decimal(x) for x in first_tax]

    # live: the provider answers with a different rate
    monkeypatch.setattr(ExchangeRateService, "_fetch_live_rate",
                        lambda self, config, f, t: (Decimal("1.5"), "live_api", datetime.now(timezone.utc)))
    live = client.post(f"{T}/{inv.id}/credit-notes", json={"lines": _lines(inv, (0, "0.5")), "reason": "live rate"})
    assert live.status_code in (200, 201), live.text
    live_note = db_session.query(CreditNote).get(live.json()["credit_note_id"])
    assert live_note.exchange_rate == Decimal("1.5")
    assert [Decimal(x) for x in _tax_of(db_session, live_note.id)] == [Decimal(x) for x in second_tax]
    # and the totals the preview promised are the totals created, under either rate
    assert Decimal(stale.json()["tax_amount"]) == Decimal(first_preview["tax_amount"])
    assert Decimal(live.json()["tax_amount"]) == Decimal(second_preview["tax_amount"])
