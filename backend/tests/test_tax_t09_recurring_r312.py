"""R3-12 D03-T09: a renewal re-resolves the legal tax facts at its own tax point.

The old invoice and its quote never change; the next period's quote reflects the rate in force
at the new tax point and the customer facts as they are then. Tax fails closed when the facts
no longer fit (never reuses the previous period's tax)."""
from datetime import date
from decimal import Decimal

from sqlalchemy import update

from app.modules.tax.enums import AddressRole, TaxQuoteStatus
from app.modules.tax.registry_models import TaxRateVersion
from tests.test_tax_phase3b_packs import (  # noqa: F401  (fixtures + helpers)
    BuyerEvidenceService, NOW, draft, issue, published_rate, quote, uk, w,
)

PERIOD_1 = date(2026, 6, 15)
PERIOD_2 = date(2026, 7, 15)


def _change_rate_from_july(w, new_rate="22"):
    db = w["db"]
    old = w["gb"]["rate"]
    # published rows are immutable through the ORM; the fixture ends the old rate (valid_to is exclusive) with a Core UPDATE
    db.execute(update(TaxRateVersion.__table__).where(TaxRateVersion.__table__.c.id == old.id)
               .values(valid_to=date(2026, 7, 1)))
    db.expire_all()
    newer = published_rate(db, w["gb"]["component"], w["gb"]["source"], new_rate, date(2026, 7, 1))
    db.commit()
    return old, newer


def test_t09_renewal_across_a_rate_change_uses_the_rate_at_its_own_tax_point(uk):
    w, db = uk, uk["db"]
    first = draft(w, [(w["svc"], 100, 1)], tax_date=PERIOD_1)
    q1 = quote(w, first)
    assert q1.status == TaxQuoteStatus.QUOTED and q1.tax_amount == Decimal("20.00")
    issue(w, first)

    old, newer = _change_rate_from_july(w)

    second = draft(w, [(w["svc"], 100, 1)], tax_date=PERIOD_2)
    q2 = quote(w, second)
    assert q2.status == TaxQuoteStatus.QUOTED, (q2.refusal_code, q2.refusal_reason)
    assert q2.tax_amount == Decimal("22.00")
    assert q2.lines[0].components[0].rate_version_id == newer.id

    # the earlier period is untouched, and a back-dated draft still gets the old rate
    db.refresh(q1)
    db.refresh(first)
    assert q1.tax_amount == first.tax_amount == Decimal("20.00")
    assert q1.lines[0].components[0].rate_version_id == old.id
    again = quote(w, draft(w, [(w["svc"], 100, 1)], tax_date=PERIOD_1))
    assert again.tax_amount == Decimal("20.00")


def test_t09_renewal_before_the_effective_date_does_not_apply_the_new_rule_early(uk):
    w = uk
    _change_rate_from_july(w)
    eve = quote(w, draft(w, [(w["svc"], 100, 1)], tax_date=date(2026, 6, 30)))
    day = quote(w, draft(w, [(w["svc"], 100, 1)], tax_date=date(2026, 7, 1)))
    assert eve.tax_amount == Decimal("20.00"), (eve.refusal_code, eve.refusal_reason)
    assert day.tax_amount == Decimal("22.00")


def test_t09_renewal_after_the_customer_moves_out_of_coverage_is_not_reused(uk):
    w, db = uk, uk["db"]
    buyer = w["gb_consumer"]
    first = draft(w, [(w["svc"], 100, 1)], buyer=buyer, tax_date=PERIOD_1)
    q1 = quote(w, first)
    assert q1.status == TaxQuoteStatus.QUOTED and q1.tax_amount == Decimal("20.00")
    issue(w, first)

    # the customer's billing country changes before the next period
    BuyerEvidenceService(db).record_address(
        w["org"].id, w["maker"].id, buyer.id, role=AddressRole.BILLING, country_code="AU")
    db.commit()

    second = draft(w, [(w["svc"], 100, 1)], buyer=buyer, tax_date=PERIOD_2)
    q2 = quote(w, second)
    assert q2.status != TaxQuoteStatus.QUOTED and q2.tax_amount is None  # fails closed, no copy of 20%
    db.refresh(q1)
    db.refresh(first)
    assert q1.tax_amount == first.tax_amount == Decimal("20.00")


def test_t09_each_renewal_gets_its_own_fresh_quote(uk):
    w = uk
    first = draft(w, [(w["svc"], 100, 1)], tax_date=PERIOD_1)
    q1 = quote(w, first)
    second = draft(w, [(w["svc"], 100, 1)], tax_date=PERIOD_2)
    q2 = quote(w, second)
    assert q2.id != q1.id and second.id != first.id
    assert q1.tax_amount == q2.tax_amount == Decimal("20.00")
