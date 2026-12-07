"""
P1-1: statutory FX policy. Approved data only; with no approved policy or rate
the quote is held (REVIEW_REQUIRED), never converted and never 0%. The
commercial exchange-rate service stays fenced (tests/test_tax_fx_fence.py).
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.modules.auth.models import PlatformRole, UserRole
from app.modules.tax import fx_service as fx
from app.modules.tax.determination_service import TaxDeterminationService
from app.modules.tax.enums import RoundingMode, TaxQuoteStatus
from app.modules.tax.fx_models import (
    FxDateRule,
    FxPolicyStatus,
    FxSourceKind,
    FxWeekendRule,
    TaxFxPolicy,
    TaxFxRate,
)
from tests.test_tax_phase3a_governed import TAX_DATE, _user, draft
from tests.test_tax_phase4b_canada import build_canada

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
HASH = "a" * 64


def _policy(db, *, status=FxPolicyStatus.APPROVED, country="CA", frm="USD", to="CAD", base="USD", quote="CAD",
            source="BOC-DAILY", date_rule=FxDateRule.TAX_POINT_DATE, weekend=FxWeekendRule.NONE, lag=0, fallback=0,
            valid_from=date(2026, 1, 1), valid_to=None, cls=None, category=None, version=1):
    p = TaxFxPolicy(version=version, status=status, country_code=country, transaction_class=cls, supply_category=category,
                    from_currency=frm, to_currency=to, source_kind=FxSourceKind.AUTHORITY_FEED, source_code=source,
                    source_name="Fixture authority feed", legal_basis="Fixture method v1 (not law)", date_rule=date_rule,
                    publication_lag_days=lag, weekend_rule=weekend, fallback_days=fallback, rate_base=base, rate_quote=quote,
                    valid_from=valid_from, valid_to=valid_to, created_at=NOW)
    db.add(p)
    db.commit()
    return p


def _rate(db, day, rate="1.25", source="BOC-DAILY", base="USD", quote="CAD", retrieved=None):
    r = TaxFxRate(source_code=source, base_currency=base, quote_currency=quote, rate_date=day, rate=Decimal(rate),
                  retrieved_at=retrieved or NOW - timedelta(days=30), source_hash=HASH, created_at=NOW)
    db.add(r)
    db.commit()
    return r


def resolve(db, tax_date=date(2026, 6, 3), **kw):
    return fx.resolve_statutory_rate(db, country_code="CA", from_currency="USD", to_currency="CAD", tax_date=tax_date,
                                     now=NOW, **kw)


# ── reference date rules ────────────────────────────────────────────────

def test_reference_date_rules():
    sat = date(2026, 6, 6)
    assert fx.reference_date(FxDateRule.TAX_POINT_DATE, FxWeekendRule.NONE, sat) == sat
    assert fx.reference_date(FxDateRule.TAX_POINT_DATE, FxWeekendRule.PRIOR_BUSINESS_DAY, sat) == date(2026, 6, 5)
    assert fx.reference_date(FxDateRule.TAX_POINT_DATE, FxWeekendRule.NEXT_BUSINESS_DAY, sat) == date(2026, 6, 8)
    assert fx.reference_date(FxDateRule.PRIOR_MONTH_END, FxWeekendRule.NONE, date(2026, 6, 10)) == date(2026, 5, 31)
    assert fx.reference_date(FxDateRule.PRIOR_MONTH_END, FxWeekendRule.PRIOR_BUSINESS_DAY, date(2026, 6, 10)) == date(2026, 5, 29)
    assert fx.reference_date(FxDateRule.MONTH_START, FxWeekendRule.NEXT_BUSINESS_DAY, date(2026, 8, 20)) == date(2026, 8, 3)


# ── fail closed ─────────────────────────────────────────────────────────

def test_no_policy_is_a_hold_not_a_rate(db_session):
    _rate(db_session, date(2026, 6, 3))                       # a rate alone authorises nothing
    hold = resolve(db_session)
    assert isinstance(hold, fx.FxHold) and hold.code == fx.HOLD_POLICY_MISSING


def test_draft_and_retired_policies_are_not_used(db_session):
    _policy(db_session, status=FxPolicyStatus.DRAFT)
    _policy(db_session, status=FxPolicyStatus.RETIRED)
    _rate(db_session, date(2026, 6, 3))
    assert resolve(db_session).code == fx.HOLD_POLICY_MISSING


def test_policy_outside_its_dates_is_not_used(db_session):
    _policy(db_session, valid_from=date(2026, 7, 1))
    _rate(db_session, date(2026, 6, 3))
    assert resolve(db_session).code == fx.HOLD_POLICY_MISSING


def test_missing_rate_holds(db_session):
    _policy(db_session)
    assert resolve(db_session).code == fx.HOLD_RATE_MISSING


def test_stale_rate_holds_when_fallback_is_prohibited(db_session):
    _policy(db_session, fallback=0)
    _rate(db_session, date(2026, 6, 2))                       # the day before: not the reference day
    assert resolve(db_session).code == fx.HOLD_RATE_STALE


def test_fallback_within_the_window_is_allowed_and_recorded(db_session):
    _policy(db_session, fallback=3)
    _rate(db_session, date(2026, 6, 1), rate="1.30")
    res = resolve(db_session)
    assert isinstance(res, fx.FxResolution) and res.used_fallback and res.rate.rate_date == date(2026, 6, 1)
    assert fx.snapshot(res, country_code="CA", original_taxable=Decimal("100"), original_tax=Decimal("5"),
                       mode=RoundingMode.HALF_UP)["used_fallback"] is True


def test_fallback_beyond_the_window_is_stale(db_session):
    _policy(db_session, fallback=2)
    _rate(db_session, date(2026, 5, 20))
    assert resolve(db_session).code == fx.HOLD_RATE_STALE


def test_rate_not_yet_published_holds(db_session):
    _policy(db_session, lag=3)
    _rate(db_session, date(2026, 6, 9))
    res = fx.resolve_statutory_rate(db_session, country_code="CA", from_currency="USD", to_currency="CAD",
                                    tax_date=date(2026, 6, 9), now=NOW)          # lag 3: not before 12 June
    assert res.code == fx.HOLD_RATE_NOT_PUBLISHED


def test_a_rate_retrieved_in_the_future_is_never_used(db_session):
    _policy(db_session)
    _rate(db_session, date(2026, 6, 3), retrieved=NOW + timedelta(days=1))
    assert resolve(db_session).code == fx.HOLD_RATE_MISSING


def test_a_rate_for_another_source_is_never_used(db_session):
    _policy(db_session, source="BOC-DAILY")
    _rate(db_session, date(2026, 6, 3), source="OTHER-FEED")
    assert resolve(db_session).code == fx.HOLD_RATE_MISSING


def test_two_equally_specific_approved_policies_conflict(db_session):
    _policy(db_session, source="A")
    _policy(db_session, source="B")
    _rate(db_session, date(2026, 6, 3), source="A")
    assert resolve(db_session).code == fx.HOLD_POLICY_CONFLICT


def test_the_more_specific_policy_wins(db_session):
    from app.modules.tax.enums import SupplyCategory, TransactionClass
    _policy(db_session, source="GENERAL")
    _policy(db_session, source="SERVICES", cls=TransactionClass.B2B_SERVICES, category=SupplyCategory.SERVICES)
    _rate(db_session, date(2026, 6, 3), source="GENERAL", rate="1.10")
    _rate(db_session, date(2026, 6, 3), source="SERVICES", rate="1.50")
    res = resolve(db_session, transaction_class=TransactionClass.B2B_SERVICES, supply_category=SupplyCategory.SERVICES)
    assert res.policy.source_code == "SERVICES" and res.rate.rate == Decimal("1.5")
    assert resolve(db_session, transaction_class=TransactionClass.B2C_GOODS).policy.source_code == "GENERAL"


# ── conversion convention ───────────────────────────────────────────────

def test_multiply_and_divide_directions_with_the_doc_example(db_session):
    """USD 100.00 x 1.25 CAD/USD = CAD 125.00; tax 5.00 -> 6.25 (a fixture, not an official rate)."""
    _policy(db_session)
    _rate(db_session, date(2026, 6, 3), rate="1.25")
    mult = resolve(db_session)
    assert mult.direction == "MULTIPLY"
    assert mult.convert(Decimal("100.00"), RoundingMode.HALF_UP) == Decimal("125.00")
    assert mult.convert(Decimal("5.00"), RoundingMode.HALF_UP) == Decimal("6.25")
    # the reverse: CAD -> USD divides by the same CAD/USD rate
    _policy(db_session, country="US", frm="CAD", to="USD", base="USD", quote="CAD", source="BOC-DAILY")
    rev = fx.resolve_statutory_rate(db_session, country_code="US", from_currency="CAD", to_currency="USD",
                                    tax_date=date(2026, 6, 3), now=NOW)
    assert rev.direction == "DIVIDE" and rev.convert(Decimal("125.00"), RoundingMode.HALF_UP) == Decimal("100.00")


def test_converted_amounts_round_to_the_reporting_currency_minor_units(db_session):
    _policy(db_session, to="JPY", quote="JPY", country="JP", frm="USD", base="USD", source="JP-RATE")
    _rate(db_session, date(2026, 6, 3), rate="150.555", quote="JPY", source="JP-RATE")
    res = fx.resolve_statutory_rate(db_session, country_code="JP", from_currency="USD", to_currency="JPY",
                                    tax_date=date(2026, 6, 3), now=NOW)
    assert res.convert(Decimal("10.00"), RoundingMode.HALF_UP) == Decimal("1506")       # 0 decimal places


# ── lifecycle (maker/checker) ───────────────────────────────────────────

def _users(db):
    return (_user(db, "rev@fxlc.example", UserRole.SUPER_ADMIN, platform_role=PlatformRole.TAX_REVIEWER),
            _user(db, "pub@fxlc.example", UserRole.SUPER_ADMIN, platform_role=PlatformRole.TAX_PUBLISHER))


def _body(**kw):
    body = dict(country_code="CA", from_currency="USD", to_currency="CAD", source_kind=FxSourceKind.AUTHORITY_FEED,
                source_code="BOC-DAILY", source_name="Fixture feed", legal_basis="Fixture method v1",
                date_rule=FxDateRule.TAX_POINT_DATE, rate_base="USD", rate_quote="CAD", valid_from=date(2026, 1, 1))
    body.update(kw)
    return body


def test_maker_cannot_approve_own_policy_and_overlaps_are_refused(db_session):
    from app.core.exceptions import BadRequestException, ForbiddenException
    maker, checker = _users(db_session)
    p = fx.create_policy(db_session, maker, **_body())
    with pytest.raises(ForbiddenException):
        fx.approve_policy(db_session, maker, p.id)
    fx.approve_policy(db_session, checker, p.id)
    assert p.status == FxPolicyStatus.APPROVED and p.approved_by == checker.id
    p2 = fx.create_policy(db_session, maker, **_body())
    assert p2.version == 2
    with pytest.raises(BadRequestException):
        fx.approve_policy(db_session, checker, p2.id)               # overlaps the approved one
    fx.retire_policy(db_session, checker, p.id, "superseded")
    fx.approve_policy(db_session, checker, p2.id)


def test_validation_refuses_bad_currency_pair_and_reporting_currency_mismatch(db_session):
    from app.core.exceptions import BadRequestException
    maker, _ = _users(db_session)
    for bad in (dict(to_currency="USD", rate_quote="USD"),          # same currency both sides
                dict(rate_base="EUR"),                              # rate pair is not the policy pair
                dict(to_currency="EUR", rate_quote="EUR"),          # CA reports in CAD
                dict(legal_basis=" "), dict(from_currency="XXX", rate_base="XXX")):
        with pytest.raises(BadRequestException):
            fx.create_policy(db_session, maker, **_body(**bad))


def test_a_rate_needs_a_live_policy_for_its_source_a_proof_hash_and_is_unique(db_session):
    from app.core.exceptions import BadRequestException
    maker, _ = _users(db_session)
    kw = dict(source_code="BOC-DAILY", base_currency="USD", quote_currency="CAD", rate_date=date(2026, 6, 3),
              rate=Decimal("1.25"), source_document_hash=HASH)
    with pytest.raises(BadRequestException):
        fx.load_rate(db_session, maker, **kw)                       # no policy names this source
    fx.create_policy(db_session, maker, **_body())
    with pytest.raises(BadRequestException):
        fx.load_rate(db_session, maker, **{**kw, "source_document_hash": "short"})
    with pytest.raises(BadRequestException):
        fx.load_rate(db_session, maker, **{**kw, "rate": Decimal("0")})
    fx.load_rate(db_session, maker, **kw, now=NOW)
    with pytest.raises(BadRequestException):
        fx.load_rate(db_session, maker, **kw)


def test_status_flags_a_policy_with_no_recent_rate(db_session):
    _policy(db_session, fallback=1)
    assert fx.policy_status(db_session, today=date(2026, 6, 10))[0]["stale"] is True
    _rate(db_session, date(2026, 6, 9))
    row = fx.policy_status(db_session, today=date(2026, 6, 10))[0]
    assert row["stale"] is False and row["age_days"] == 1


# ── on a real governed quote ────────────────────────────────────────────

@pytest.fixture()
def ca(db_session):
    return build_canada(db_session, code="FXCA")


def usd_quote(w):
    inv = draft(w, [(w["svc"], 100, 1, False)], customer=w["buyer_ON"], currency="USD")
    return TaxDeterminationService(w["db"]).create_quote(w["org"].id, w["maker"].id, "invoice", inv.id)


def test_a_foreign_currency_quote_without_a_policy_is_held_not_zero_and_not_converted(ca):
    q = usd_quote(ca)
    assert q.status == TaxQuoteStatus.REVIEW_REQUIRED and q.refusal_code == fx.HOLD_POLICY_MISSING
    assert q.tax_amount is None and q.fx_snapshot is None


def test_with_a_policy_but_no_rate_the_quote_is_held(ca):
    _policy(ca["db"], valid_from=date(2025, 1, 1))
    q = usd_quote(ca)
    assert q.status == TaxQuoteStatus.REVIEW_REQUIRED and q.refusal_code == fx.HOLD_RATE_MISSING


def test_with_policy_and_rate_the_quote_carries_the_fx_snapshot(ca):
    _policy(ca["db"], valid_from=date(2025, 1, 1))
    _rate(ca["db"], TAX_DATE, rate="1.25", retrieved=datetime(2020, 1, 1, tzinfo=timezone.utc))
    q = usd_quote(ca)
    assert q.status == TaxQuoteStatus.QUOTED, (q.refusal_code, q.refusal_reason)
    assert q.tax_amount == Decimal("13.00") and q.currency == "USD"         # the document stays in USD
    (item,) = q.fx_snapshot["items"]
    assert (item["rate"], item["direction"], item["from_currency"], item["to_currency"]) == ("1.2500000000", "MULTIPLY", "USD", "CAD")
    assert (item["original_taxable"], item["original_tax"]) == ("100.00", "13.00")
    assert (item["converted_taxable"], item["converted_tax"]) == ("125.00", "16.25")
    assert item["policy_id"] and item["rate_id"] and item["source_hash"] == HASH
    from app.modules.tax.determination_service import view_quote
    assert view_quote(q)["fx_snapshot"] == q.fx_snapshot


def test_a_same_currency_quote_needs_no_policy(ca):
    inv = draft(ca, [(ca["svc"], 100, 1, False)], customer=ca["buyer_ON"], currency="CAD")
    q = TaxDeterminationService(ca["db"]).create_quote(ca["org"].id, ca["maker"].id, "invoice", inv.id)
    assert q.status == TaxQuoteStatus.QUOTED and q.fx_snapshot is None


def test_the_commercial_rate_service_is_never_consulted(ca, monkeypatch):
    from app.modules.billing.services.exchange_rate_service import ExchangeRateService
    for name in dir(ExchangeRateService):
        if not name.startswith("_") and callable(getattr(ExchangeRateService, name)):
            monkeypatch.setattr(ExchangeRateService, name, lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("commercial FX used for tax")))
    assert usd_quote(ca).refusal_code == fx.HOLD_POLICY_MISSING
