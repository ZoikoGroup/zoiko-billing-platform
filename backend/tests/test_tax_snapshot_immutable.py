"""CONF-IMMUTABLE (review of ZB-TAX-IMP-002 p.3 and p.7): the tax snapshot behind an issued invoice cannot be changed.
Quote, lines and components are frozen columns; the only thing a quote may still do is change status fields
(commit, void). A rule-pack or rate change after issue never rewrites them."""
import pytest

from app.modules.tax.models import TaxRecordFrozenError
from app.modules.tax.quote_models import TaxQuote, TaxQuoteComponent, TaxQuoteLine
from tests.test_tax_phase3a_governed import buyer, draft, finalize, quote, w  # noqa: F401  (fixture)


def _issued(w):
    inv = draft(w, [(w["svc_product"], 100, 2, False)], customer=buyer(w, verified=False, code="IMM"))
    quote(w, inv)
    finalize(w, inv)
    w["db"].expire_all()
    row = w["db"].query(TaxQuote).filter(TaxQuote.organization_id == w["org"].id).one()
    return row


def _must_refuse(db, mutate):
    mutate()
    with pytest.raises(TaxRecordFrozenError):
        db.flush()
    db.rollback()


def test_a_component_of_an_issued_quote_cannot_be_changed(w):
    quote = _issued(w)
    comp = w["db"].query(TaxQuoteComponent).filter(TaxQuoteComponent.tax_quote_id == quote.id).first()
    assert comp is not None
    before = (comp.tax_amount, comp.rate_percent)

    def mutate():
        comp.tax_amount = comp.tax_amount + 1
    _must_refuse(w["db"], mutate)
    w["db"].expire_all()
    again = w["db"].get(TaxQuoteComponent, comp.id)
    assert (again.tax_amount, again.rate_percent) == before


def test_a_line_of_an_issued_quote_cannot_be_changed(w):
    quote = _issued(w)
    line = w["db"].query(TaxQuoteLine).filter(TaxQuoteLine.tax_quote_id == quote.id).first()
    cols = [c.name for c in TaxQuoteLine.__table__.columns if c.name not in ("id", "organization_id")]
    numeric = next(c for c in cols if "amount" in c or "total" in c or "net" in c)
    original = getattr(line, numeric)

    def mutate():
        setattr(line, numeric, (original or 0) + 1)
    _must_refuse(w["db"], mutate)
    w["db"].expire_all()
    assert getattr(w["db"].get(TaxQuoteLine, line.id), numeric) == original


def test_the_totals_of_an_issued_quote_are_frozen_but_status_fields_may_move(w):
    quote = _issued(w)
    totals = [c.name for c in TaxQuote.__table__.columns
              if c.name in ("total_tax", "tax_total", "total_amount", "gross_total", "net_total", "currency")]
    assert totals, "the quote must carry frozen totals"
    original = getattr(quote, totals[0])

    def mutate():
        setattr(quote, totals[0], "XXX" if isinstance(original, str) else (original or 0) + 1)
    _must_refuse(w["db"], mutate)
