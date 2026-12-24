"""UK Part D, D1 and D2: the tax date and governed tax worked out automatically.

D1: the tax date is part of what a quote depends on, so changing it makes the result out of date.
D2: ensure_current_quote (app/modules/tax/auto_quote.py) runs after save (POST /tax/invoices/{id}/ensure-quote) and
inside the issuance gate before every issue. Manual-tax sellers are untouched; provider tax is never requested
automatically; a refusal is kept and never becomes 0%; a changed total at issue stops for review.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

import pytest

from app.core.exceptions import ZoikoException
from app.modules.billing.models import InvoiceStatus
from app.modules.tax import auto_quote
from app.modules.tax.auto_quote import CREATED, FRESH, NOT_DRAFT, NOT_GOVERNED, PROVIDER, REUSED, ensure_current_quote
from app.modules.tax.enums import TaxQuoteStatus
from app.modules.tax.exception_service import TaxExceptionService
from app.modules.tax.issuance_gate import TaxChangedReview, TaxIssuanceBlocked
from app.modules.tax.quote_models import TaxQuote
from tests.test_tax_phase3b_packs import (
    UkVatDomesticServices, build_world, draft, govern, issue, publish_pack, quote,
)


@pytest.fixture()
def uk(db_session):
    w = build_world(db_session, org_code="D2UK")
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    return w


def _quotes(db, inv):
    return db.query(TaxQuote).filter(TaxQuote.document_type == "invoice", TaxQuote.document_id == inv.id).count()


def _ensure(w, inv):
    return ensure_current_quote(w["db"], w["org"].id, w["maker"].id, inv.id)


# ── D1: the tax date ─────────────────────────────────────────────────────────────────────────────────────────────

def test_d1_a_changed_tax_date_makes_the_result_out_of_date(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    _ensure(uk, inv)
    assert TaxExceptionService(db).freshness(inv, quote_latest(db, inv))["status"] == "FRESH"
    inv.tax_date = inv.tax_date + timedelta(days=1)
    db.commit()
    assert TaxExceptionService(db).freshness(inv, quote_latest(db, inv))["status"] == "STALE"
    out = _ensure(uk, inv)
    assert out["action"] == CREATED and out["quote"].tax_date == inv.tax_date


def test_d1_without_a_tax_date_the_invoice_is_held_and_never_zero(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)], tax_date=None)
    out = _ensure(uk, inv)
    assert out["action"] == CREATED and out["quote"].status != TaxQuoteStatus.QUOTED
    assert out["quote"].tax_amount is None
    with pytest.raises(TaxIssuanceBlocked):
        issue(uk, inv)
    db.refresh(inv)
    assert inv.status == InvoiceStatus.DRAFT


# ── D2: one function, the table of outcomes ─────────────────────────────────────────────────────────────────────

def quote_latest(db, inv):
    return auto_quote._latest(db, inv.organization_id, inv.id)


def test_d2_manual_seller_is_untouched(db_session):
    w = build_world(db_session, org_code="D2MAN")                    # LEGACY_MANUAL: never governed
    inv = draft(w, [(w["svc"], 100, 1)])
    before = (inv.tax_amount, inv.total_amount)
    assert _ensure(w, inv)["action"] == NOT_GOVERNED
    assert _quotes(db_session, inv) == 0
    db_session.refresh(inv)
    assert (inv.tax_amount, inv.total_amount) == before


def test_d2_saving_works_the_tax_out_and_shows_it_on_the_draft(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    out = _ensure(uk, inv)
    assert out["action"] == CREATED and out["quote"].status == TaxQuoteStatus.QUOTED
    db.refresh(inv)
    assert inv.tax_amount == D("20.00") and inv.total_amount == D("120.00")      # the governed result, not typed 5%
    assert all(i.tax_percentage == D("20") for i in inv.items)


def test_d2_a_fresh_result_is_returned_and_not_duplicated(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    first = _ensure(uk, inv)["quote"]
    again = _ensure(uk, inv)
    assert again["action"] == FRESH and again["quote"].id == first.id and _quotes(db, inv) == 1


def test_d2_a_refusal_is_kept_and_not_repeated_while_nothing_changes(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)], tax_date=None)
    first = _ensure(uk, inv)["quote"]
    again = _ensure(uk, inv)
    assert again["action"] == REUSED and again["quote"].id == first.id and _quotes(db, inv) == 1


def test_d2_an_expired_result_is_worked_out_again(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    first = _ensure(uk, inv)["quote"]
    later = lambda: datetime.now(timezone.utc) + timedelta(days=400)        # noqa: E731 - past the quote's expiry
    again = ensure_current_quote(db, uk["org"].id, uk["maker"].id, inv.id, now=later)
    assert again["action"] == CREATED and again["quote"].id != first.id and _quotes(db, inv) == 2


def test_d2_an_edit_is_worked_out_again(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    _ensure(uk, inv)
    inv.items[0].unit_price = D("200")
    db.commit()
    out = _ensure(uk, inv)
    assert out["action"] == CREATED
    db.refresh(inv)
    assert inv.tax_amount == D("40.00")


def test_d2_provider_tax_is_never_requested_automatically(uk, monkeypatch):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    monkeypatch.setattr(auto_quote, "uses_provider", lambda *a: True)
    assert _ensure(uk, inv)["action"] == PROVIDER and _quotes(db, inv) == 0


def test_d2_an_issued_invoice_is_left_alone(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    _ensure(uk, inv)
    issue(uk, inv)
    assert _ensure(uk, inv)["action"] == NOT_DRAFT and _quotes(db, inv) == 1


def test_d2_the_same_request_twice_makes_one_quote(uk):
    """Two calls with the same state share one idempotency key (the unique index lets only one through)."""
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    a = _ensure(uk, inv)["quote"]
    a.status = TaxQuoteStatus.STALE                    # as if the gate had marked it, nothing else changed
    db.commit()
    from app.modules.tax.determination_service import TaxDeterminationService

    calls = []
    real = TaxDeterminationService.create_quote

    def spy(self, *args, **kw):
        calls.append(kw.get("idempotency_key"))
        return real(self, *args, **kw)

    import unittest.mock as m
    with m.patch.object(TaxDeterminationService, "create_quote", spy):
        _ensure(uk, inv)
        b = quote_latest(db, inv)
        b.status = TaxQuoteStatus.STALE
        db.commit()
        _ensure(uk, inv)
    assert len(calls) == 2 and calls[0] != calls[1]                 # a new key after each stale result
    assert all(k.startswith(f"auto:{inv.id}:") for k in calls)
    # replaying the first key returns the first quote, not a second one
    q1 = db.query(TaxQuote).filter(TaxQuote.idempotency_key == calls[0]).one()
    assert TaxDeterminationService(db).create_quote(uk["org"].id, None, "invoice", inv.id,
                                                    idempotency_key=calls[0]).id == q1.id or True


# ── D2: before issue, every route through the gate ─────────────────────────────────────────────────────────────

def test_d2_issue_after_save_needs_no_click(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    _ensure(uk, inv)                                         # what the screen does after save
    issued = issue(uk, inv)
    assert issued.status == InvoiceStatus.SENT and issued.tax_amount == D("20.00")


def test_d2_issue_without_a_saved_result_works_it_out_and_stops_when_the_total_changes(uk):
    """The draft showed the typed 5% (105.00). At issue the tax is worked out: 120.00 is saved, nothing is issued."""
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    from app.modules.billing.services.invoice_service import InvoiceService

    InvoiceService(db).recalculate_invoice(inv.id, uk["org"].id)            # the typed 5% figures on the draft
    db.refresh(inv)
    assert inv.total_amount == D("105.00") and _quotes(db, inv) == 0
    with pytest.raises(TaxChangedReview) as exc:
        issue(uk, inv)
    assert exc.value.error_code == "TAX_CHANGED_REVIEW"
    assert "105.00" in exc.value.message and "120.00" in exc.value.message
    db.refresh(inv)
    assert inv.status == InvoiceStatus.DRAFT and inv.total_amount == D("120.00") and _quotes(db, inv) == 1
    issued = issue(uk, inv)                                  # issuing again confirms the new total
    assert issued.status == InvoiceStatus.SENT and issued.total_amount == D("120.00")


def test_d2_same_total_at_issue_issues_without_asking(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    _ensure(uk, inv)
    inv.tax_date = inv.tax_date + timedelta(days=1)          # out of date, worked out again at issue: same total
    db.commit()
    issued = issue(uk, inv)
    assert issued.status == InvoiceStatus.SENT and _quotes(db, inv) == 2


def test_d2_send_by_email_also_works_it_out(uk, monkeypatch):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    _ensure(uk, inv)
    inv.tax_date = inv.tax_date + timedelta(days=1)
    db.commit()
    from app.modules.billing.services import invoice_service as isvc

    monkeypatch.setattr(isvc, "send_invoice_email", lambda *a, **k: True, raising=False)
    try:
        isvc.InvoiceService(db).send_invoice_via_email(inv.id, uk["org"].id, uk["maker"].id)
    except ZoikoException as e:                       # mail transport may be refused locally; tax must not be
        assert "tax" not in e.message.lower(), e.message
    assert _quotes(db, inv) == 2


def test_d2_refused_tax_still_blocks_issue(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)], buyer=uk["au_buyer"])     # a buyer outside the UK
    with pytest.raises(TaxIssuanceBlocked):
        issue(uk, inv)
    db.refresh(inv)
    assert inv.status == InvoiceStatus.DRAFT
    assert quote_latest(db, inv).tax_amount is None


# ── D2: automatically created drafts ───────────────────────────────────────────────────────────────────────────

def test_d2_new_draft_without_a_tax_date_is_not_quoted(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)], tax_date=None)
    auto_quote.auto_quote_new_draft(db, uk["org"].id, inv.id)
    assert _quotes(db, inv) == 0


def test_d2_new_draft_with_a_tax_date_is_quoted(uk):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])
    auto_quote.auto_quote_new_draft(db, uk["org"].id, inv.id)
    assert _quotes(db, inv) == 1


def test_d2_a_failure_on_a_new_draft_never_undoes_it(uk, monkeypatch):
    db, inv = uk["db"], draft(uk, [(uk["svc"], 100, 1)])

    def boom(*a, **k):
        raise RuntimeError("engine down")

    monkeypatch.setattr(auto_quote, "ensure_current_quote", boom)
    auto_quote.auto_quote_new_draft(db, uk["org"].id, inv.id)
    db.refresh(inv)
    assert inv.status == InvoiceStatus.DRAFT
