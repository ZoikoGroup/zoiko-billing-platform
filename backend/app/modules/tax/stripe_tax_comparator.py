"""
app/modules/tax/stripe_tax_comparator.py
----------------------------------------
Stripe Tax COMPARATOR (P2-6). It asks Stripe Tax what it would charge for a quote we already determined and
RECORDS THE DIFFERENCES. It is never a source of truth:

  * nothing here writes to a quote, an invoice, a snapshot or a tax result, and no determination, issuance,
    credit or export code imports this module (tests/test_tax_vertex_and_comparator.py enforces both);
  * the governed engine result is the one that is used; a difference is only a row to look at;
  * the flag STRIPE_TAX_COMPARATOR_ENABLED is OFF by default and the default client refuses every call, so
    nothing reaches Stripe unless a reviewed client is injected (live switch OFF; fake client in tests only).

Rows are tenant data (organization_id NOT NULL, every query scoped by it). Super Admin only ever gets counts
(`comparator_status`): no organization, quote, amount, address or customer.

Amounts go to the comparator in the currency's minor units (ISO 4217 exponent) and are compared exactly
(Decimal, no float). A comparator outage is recorded as UNAVAILABLE, never as MATCH.
"""
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.money_type import Money
from app.database import Base
from app.modules.tax.enums import TaxQuoteStatus
from app.modules.tax.quote_models import TaxQuote

COMPARATOR = "stripe_tax"
FLAG = "STRIPE_TAX_COMPARATOR_ENABLED"

MATCH = "MATCH"
DIFFERENT = "DIFFERENT"
UNAVAILABLE = "UNAVAILABLE"
NOT_COMPARABLE = "NOT_COMPARABLE"
STATUSES = (MATCH, DIFFERENT, UNAVAILABLE, NOT_COMPARABLE)

TOTAL_TAX_DIFFERS = "TOTAL_TAX_DIFFERS"
LINE_TAX_DIFFERS = "LINE_TAX_DIFFERS"
RATE_SET_DIFFERS = "RATE_SET_DIFFERS"
DIFFERENCE_CODES = (TOTAL_TAX_DIFFERS, LINE_TAX_DIFFERS, RATE_SET_DIFFERS)


class ComparatorUnavailable(Exception):
    """The comparator cannot be asked (off, no client, outage). No conclusion."""


@dataclass(frozen=True)
class StripeTaxCalculation:
    """What the comparator returns, in Stripe's shape: minor units, per line and per breakdown row."""
    tax_amount_minor: int
    line_tax_minor: Dict[str, int] = field(default_factory=dict)         # keyed by the line reference we sent
    rates_percent: List[Decimal] = field(default_factory=list)           # percentage_decimal of each breakdown row


class StripeTaxClient:
    """The contract. The default refuses everything (live switch OFF)."""

    def calculate(self, *, currency: str, line_items: List[dict], customer_address: dict) -> StripeTaxCalculation:
        raise ComparatorUnavailable("The Stripe Tax client is switched off; only a fake client may be injected.")


class TaxComparatorResult(Base):
    __tablename__ = "tax_comparator_results"

    id               = Column(Integer, primary_key=True, index=True)
    organization_id  = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    tax_quote_id     = Column(Integer, ForeignKey("tax_quotes.id", ondelete="RESTRICT"), nullable=False, index=True)
    comparator       = Column(String(20), nullable=False, index=True)
    status           = Column(String(20), nullable=False, index=True)
    currency         = Column(String(3), nullable=True)
    engine_tax       = Column(Money(15, 3), nullable=True)
    comparator_tax   = Column(Money(15, 3), nullable=True)
    difference       = Column(Money(15, 3), nullable=True)                 # comparator minus engine
    differences      = Column(JSON, nullable=True)                         # [{code, line_number?, engine, comparator}]
    reason_code      = Column(String(40), nullable=True)
    compared_at      = Column(DateTime(timezone=True), nullable=False, index=True)

    __table_args__ = (UniqueConstraint("organization_id", "tax_quote_id", "comparator", name="uq_tax_comparator_quote"),)


def is_enabled() -> bool:
    return os.environ.get(FLAG, "").strip().lower() in ("1", "true", "yes")


def _minor(amount, decimals: int) -> int:
    return int((Decimal(str(amount)) * (Decimal(10) ** decimals)).to_integral_value())


def _major(minor: int, decimals: int) -> Decimal:
    return Decimal(int(minor)).scaleb(-decimals)


def compare_quote(db: Session, organization_id: int, quote_id: int, client: Optional[StripeTaxClient] = None) -> TaxComparatorResult:
    """Compare one of the organization's quotes with Stripe Tax and record (or refresh) the result.

    Read-only on the quote. Returns the recorded row. A quote that was not determined (NOT_DETERMINED, held,
    unsupported) is NOT_COMPARABLE: there is no engine result to compare."""
    if not is_enabled():
        raise BadRequestException("The Stripe Tax comparator is switched off.")
    quote = (db.query(TaxQuote).filter(TaxQuote.id == quote_id, TaxQuote.organization_id == organization_id).first())
    if quote is None:
        raise NotFoundException("Tax quote not found")
    now = datetime.now(timezone.utc)
    row = (db.query(TaxComparatorResult).filter(TaxComparatorResult.organization_id == organization_id,
                                                TaxComparatorResult.tax_quote_id == quote.id,
                                                TaxComparatorResult.comparator == COMPARATOR).first())
    if row is None:
        row = TaxComparatorResult(organization_id=organization_id, tax_quote_id=quote.id, comparator=COMPARATOR)
        db.add(row)
    row.currency, row.compared_at = quote.currency, now
    row.engine_tax, row.comparator_tax, row.difference, row.differences, row.reason_code = None, None, None, None, None

    if quote.status not in (TaxQuoteStatus.QUOTED, TaxQuoteStatus.VALIDATED, TaxQuoteStatus.COMMITTED) or quote.tax_amount is None \
            or quote.currency_decimals is None or not quote.supply_address:
        row.status, row.reason_code = NOT_COMPARABLE, "NO_ENGINE_RESULT"
        db.commit()
        return row

    decimals = int(quote.currency_decimals)
    row.engine_tax = Decimal(str(quote.tax_amount))
    line_items = [{"amount": _minor(l.taxable_base, decimals), "reference": str(l.line_number),
                   "tax_behavior": "exclusive", "tax_code": l.tax_code} for l in quote.lines]
    try:
        result = (client or StripeTaxClient()).calculate(currency=(quote.currency or "").lower(), line_items=line_items,
                                                         customer_address=dict(quote.supply_address))
    except ComparatorUnavailable:
        row.status, row.reason_code = UNAVAILABLE, "COMPARATOR_UNAVAILABLE"
        db.commit()
        return row

    differences: List[dict] = []
    engine_minor = _minor(quote.tax_amount, decimals)
    if result.tax_amount_minor != engine_minor:
        differences.append({"code": TOTAL_TAX_DIFFERS, "engine": str(_major(engine_minor, decimals)),
                            "comparator": str(_major(result.tax_amount_minor, decimals))})
    for l in quote.lines:
        theirs = result.line_tax_minor.get(str(l.line_number))
        if theirs is not None and theirs != _minor(l.tax_amount, decimals):
            differences.append({"code": LINE_TAX_DIFFERS, "line_number": l.line_number,
                                "engine": str(Decimal(str(l.tax_amount))), "comparator": str(_major(theirs, decimals))})
    ours = sorted(Decimal(str(c.rate_percent)).normalize() for l in quote.lines for c in l.components
                  if Decimal(str(c.rate_percent)) != 0)
    theirs_rates = sorted(Decimal(str(r)).normalize() for r in result.rates_percent if Decimal(str(r)) != 0)
    if ours != theirs_rates:
        differences.append({"code": RATE_SET_DIFFERS, "engine": [str(r) for r in ours],
                            "comparator": [str(r) for r in theirs_rates]})
    row.comparator_tax = _major(result.tax_amount_minor, decimals)
    row.difference = row.comparator_tax - row.engine_tax
    row.differences = differences or None
    row.status = DIFFERENT if differences else MATCH
    db.commit()
    return row


def comparator_status(db: Session, days: int = 30) -> Dict:
    """Super Admin view: on/off, whether a client is configured, and counts by status and by difference code.
    No organization, quote, amount, address or customer."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    by_status = {s: 0 for s in STATUSES}
    for status, n in (db.query(TaxComparatorResult.status, func.count(TaxComparatorResult.id))
                      .filter(TaxComparatorResult.comparator == COMPARATOR, TaxComparatorResult.compared_at >= since)
                      .group_by(TaxComparatorResult.status).all()):
        by_status[status] = n
    by_code = {c: 0 for c in DIFFERENCE_CODES}
    for (diffs,) in (db.query(TaxComparatorResult.differences)
                     .filter(TaxComparatorResult.comparator == COMPARATOR, TaxComparatorResult.compared_at >= since,
                             TaxComparatorResult.status == DIFFERENT).all()):
        for d in diffs or []:
            if d.get("code") in by_code:
                by_code[d["code"]] += 1
    return {"comparator": COMPARATOR, "enabled": is_enabled(), "source_of_truth": False, "window_days": days,
            "compared": sum(by_status.values()), "by_status": by_status, "by_difference_code": by_code}
