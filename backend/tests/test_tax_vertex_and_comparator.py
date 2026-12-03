"""
P2-6: Stripe Tax COMPARATOR (records differences only, never a source of truth) and the Super Admin provider
status (adapters + comparator counts, metadata only). Fake client, no network.
"""
import pathlib
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.tax import stripe_tax_comparator as cmp
from app.modules.tax.enums import TaxQuoteStatus
from app.modules.tax.quote_models import TaxQuote
from tests.conftest import make_organization
from tests.fixtures.stripe_tax_fake_client import FakeStripeTaxClient
from tests.test_tax_phase3a_governed import buyer, draft, quote
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def _flag_on(monkeypatch):
    monkeypatch.setenv(cmp.FLAG, "1")


def _quoted(w, price="100", code="CMP", currency="GBP"):
    return quote(w, draft(w, [(w["svc_product"], price, 1, False)], customer=buyer(w, verified=False, code=code),
                          currency=currency))


def _snapshot(q):
    return (q.status, q.tax_amount, q.total_amount, q.subtotal, q.document_hash)


def test_matching_result_is_recorded_as_match_and_amounts_go_out_in_minor_units(w):
    q = _quoted(w)
    assert q.status == TaxQuoteStatus.QUOTED and q.tax_amount == Decimal("20.00")
    client = FakeStripeTaxClient(rate="20")
    row = cmp.compare_quote(w["db"], w["org"].id, q.id, client)
    assert row.status == cmp.MATCH and row.differences is None and row.difference == 0
    assert client.calls[0]["line_items"][0]["amount"] == 10000 and client.calls[0]["currency"] == "gbp"


def test_a_different_rate_is_recorded_with_codes_and_never_changes_the_quote(w):
    q = _quoted(w, code="CMP2")
    before = _snapshot(q)
    row = cmp.compare_quote(w["db"], w["org"].id, q.id, FakeStripeTaxClient(rate="19"))
    assert row.status == cmp.DIFFERENT and row.comparator_tax == Decimal("19.00") and row.difference == Decimal("-1.00")
    assert {d["code"] for d in row.differences} == {cmp.TOTAL_TAX_DIFFERS, cmp.LINE_TAX_DIFFERS, cmp.RATE_SET_DIFFERS}
    w["db"].expire_all()
    assert _snapshot(w["db"].get(TaxQuote, q.id)) == before            # the engine result is untouched


def test_an_extra_comparator_rate_alone_is_a_rate_set_difference(w):
    q = _quoted(w, code="CMP3")
    row = cmp.compare_quote(w["db"], w["org"].id, q.id, FakeStripeTaxClient(rate="20", extra_rates=["5"]))
    assert row.status == cmp.DIFFERENT and [d["code"] for d in row.differences] == [cmp.RATE_SET_DIFFERS]


def test_outage_is_unavailable_never_match_and_default_client_refuses(w):
    q = _quoted(w, code="CMP4")
    assert cmp.compare_quote(w["db"], w["org"].id, q.id, FakeStripeTaxClient(fail=True)).status == cmp.UNAVAILABLE
    row = cmp.compare_quote(w["db"], w["org"].id, q.id)                 # no client injected: switched off by construction
    assert row.status == cmp.UNAVAILABLE and row.reason_code == "COMPARATOR_UNAVAILABLE"


def test_a_quote_with_no_engine_result_is_not_comparable(w, monkeypatch):
    # R2-15: the document-creation currency guard blocks CLF before tax is asked; open it to test the tax refusal.
    from app.modules.billing.utils import currency_guard
    monkeypatch.setattr(currency_guard, "is_currency_open_for_new_documents", lambda _c: True)
    q = quote(w, draft(w, [(w["svc_product"], 100, 1, False)], currency="CLF"))
    assert q.status == TaxQuoteStatus.UNSUPPORTED
    client = FakeStripeTaxClient()
    row = cmp.compare_quote(w["db"], w["org"].id, q.id, client)
    assert row.status == cmp.NOT_COMPARABLE and row.reason_code == "NO_ENGINE_RESULT" and client.calls == []


def test_three_decimal_amounts_are_compared_exactly_in_minor_units(w):
    from tests.test_tax_phase3a_governed import _approved_fx_jpy_to_gbp
    _approved_fx_jpy_to_gbp(w["db"], currency="KWD", rate="0.4")
    q = _quoted(w, price="1003.337", code="KWDC", currency="KWD")
    client = FakeStripeTaxClient(rate="20")
    row = cmp.compare_quote(w["db"], w["org"].id, q.id, client)
    assert client.calls[0]["line_items"][0]["amount"] == 1003337               # KWD has 3 minor units
    assert row.engine_tax == Decimal("200.667") and row.comparator_tax == Decimal("200.667") and row.status == cmp.MATCH


def test_re_comparing_updates_one_row_per_quote(w):
    q = _quoted(w, code="CMP5")
    cmp.compare_quote(w["db"], w["org"].id, q.id, FakeStripeTaxClient(rate="19"))
    row = cmp.compare_quote(w["db"], w["org"].id, q.id, FakeStripeTaxClient(rate="20"))
    assert row.status == cmp.MATCH
    assert w["db"].query(cmp.TaxComparatorResult).filter(cmp.TaxComparatorResult.tax_quote_id == q.id).count() == 1


def test_other_organizations_quote_is_not_found_and_switch_off_refuses(w, monkeypatch):
    q = _quoted(w, code="CMP6")
    other = make_organization(w["db"], code="OTH", name="Other")
    with pytest.raises(NotFoundException):
        cmp.compare_quote(w["db"], other.id, q.id, FakeStripeTaxClient())
    monkeypatch.delenv(cmp.FLAG)
    with pytest.raises(BadRequestException):
        cmp.compare_quote(w["db"], w["org"].id, q.id, FakeStripeTaxClient())


def test_the_comparator_is_never_used_by_determination_issuance_credit_or_export_code():
    root = pathlib.Path(__file__).parent.parent / "app"
    offenders = []
    for path in root.rglob("*.py"):
        if path.name in ("stripe_tax_comparator.py", "provider_status_router.py", "database.py"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "stripe_tax_comparator" in text or "TaxComparatorResult" in text:
            offenders.append(str(path.relative_to(root)))
    assert offenders == [], f"the comparator must stay out of the money path: {offenders}"
