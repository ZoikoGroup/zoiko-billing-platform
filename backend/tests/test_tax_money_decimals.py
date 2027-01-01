"""P2-5: 0-, 2- and 3-decimal currencies follow ISO 4217 minor units end to end (D03-T18 nonstandard exponent).

Money columns are NUMERIC(15,3): a KWD/BHD/OMR/JOD/TND amount keeps its third decimal; 2-decimal tenants are
unchanged (rounding happens in code per currency, the column only has room)."""
from decimal import Decimal

import pytest

from app.modules.tax.enums import TaxQuoteStatus
from tests.test_tax_phase3a_governed import (_approved_fx_jpy_to_gbp, buyer, draft, quote)
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)


@pytest.mark.parametrize("currency,digits", [("JPY", 0), ("KRW", 0), ("GBP", 2), ("KWD", 3), ("BHD", 3),
                                             ("OMR", 3), ("JOD", 3), ("TND", 3)])
def test_d03_t18_minor_units_follow_iso_4217(currency, digits):
    from app.modules.billing.utils.currency_utils import get_currency_decimal_digits, round_money
    from app.modules.tax.currencies import governed_currency_decimals
    assert governed_currency_decimals(currency) == digits
    assert get_currency_decimal_digits(currency) == digits
    assert round_money("1.23456", currency) == Decimal("1.23456").quantize(Decimal(1).scaleb(-digits))


def test_d03_t18_three_decimal_quote_keeps_exact_amounts(w):
    unverified = buyer(w, verified=False, code="KWD")
    _approved_fx_jpy_to_gbp(w["db"], currency="KWD", rate="0.4")
    q = quote(w, draft(w, [(w["svc_product"], "1003.337", 1, False)], customer=unverified, currency="KWD"))
    assert q.status == TaxQuoteStatus.QUOTED and q.currency_decimals == 3
    assert q.subtotal == Decimal("1003.337") and q.tax_amount == Decimal("200.667")      # 20% of 1003.337 = 200.6674
    assert q.total_amount == q.subtotal + q.tax_amount
    w["db"].expire_all()
    assert q.lines[0].taxable_base == Decimal("1003.337")


def test_four_decimal_currency_still_unsupported(w, monkeypatch):
    # R2-15: the new-document guard would refuse the CLF draft at creation; open it here to test the tax engine's own refusal
    from app.modules.billing.utils import currency_guard
    monkeypatch.setattr(currency_guard, "is_currency_open_for_new_documents", lambda _c: True)
    q = quote(w, draft(w, [(w["svc_product"], 100, 1, False)], currency="CLF"))
    assert q.status == TaxQuoteStatus.UNSUPPORTED and q.refusal_code == "CURRENCY_MINOR_UNITS_UNSUPPORTED"


def test_two_decimal_currency_unchanged(w):
    unverified = buyer(w, verified=False, code="GBP2")
    q = quote(w, draft(w, [(w["svc_product"], "10", 1, False)], customer=unverified, discount_pct="33.33"))
    assert q.currency_decimals == 2 and q.tax_amount == Decimal("1.33")


def test_money_columns_are_wide_enough_and_match_the_migration():
    import importlib.util, pathlib
    from app.database import Base
    import app.main  # noqa: F401  (registers every model)
    path = next(pathlib.Path(__file__).parent.parent.glob("alembic/versions/e4a6b8c0d2f5_*.py"))
    spec = importlib.util.spec_from_file_location("m_e4a6", path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.down_revision == "d3f5a7b9c1e4"
    declared = {(t.name, c.name) for t in Base.metadata.sorted_tables for c in t.columns
                if type(c.type).__name__ == "Money" and t.name not in ("tax_comparator_results", "uk_tax_point_slices")}   # created later (f6b8d0e2a4c7, c9e4a7b2d6f3) already 15,3
    # R2-6 (d0f2b4c6e8a1) widened the remaining quotation / contract / subscription / price columns the same way
    later = next(pathlib.Path(__file__).parent.parent.glob("alembic/versions/d0f2b4c6e8a1_*.py"))
    spec2 = importlib.util.spec_from_file_location("m_d0f2", later)
    mig2 = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(mig2)
    # R2-15 (f1a3c5e7b9d2) widened customer / dunning / collections / promise / revenue recognition columns
    last = next(pathlib.Path(__file__).parent.parent.glob("alembic/versions/f1a3c5e7b9d2_*.py"))
    spec3 = importlib.util.spec_from_file_location("m_f1a3", last)
    mig3 = importlib.util.module_from_spec(spec3)
    spec3.loader.exec_module(mig3)
    assert declared == ({(t, c) for t, c, _n, _w in mig.COLUMNS} | {(t, c) for t, c, _n in mig2.COLUMNS}
                        | {(t, c) for t, c, _n in mig3.COLUMNS})


def test_invoice_and_payment_store_three_decimals(w):
    from app.modules.billing.models import Invoice
    inv = draft(w, [(w["svc_product"], "1.505", 1, False)], currency="KWD")
    inv.total_amount = Decimal("1.505")
    w["db"].commit()
    w["db"].expire_all()
    assert w["db"].query(Invoice).filter(Invoice.id == inv.id, Invoice.organization_id == w["org"].id).one().total_amount == Decimal("1.505")


def test_export_keeps_third_decimal_and_old_text_for_two_decimals():
    from app.modules.billing.services.accounting_export_service import _money
    assert _money(Decimal("100")) == "100.00" and _money("1.5") == "1.50" and _money(None) == "0.00"
    assert _money(Decimal("1.505")) == "1.505" and _money(Decimal("1.500")) == "1.50"


def test_stripe_minor_units_for_three_decimal_currencies():
    from app.modules.billing.services.stripe_account_link_service import _major
    from app.modules.billing.services.stripe_service import _from_cents, _to_cents
    assert _to_cents(Decimal("1.505"), "KWD") == 1505 and _from_cents(1505, "KWD") == Decimal("1.505")
    assert _major(1505, "KWD") == Decimal("1.505") and _major(1500, "JOD") == Decimal("1.500")
    assert _major(1000, "JPY") == Decimal("1000") and _major(1000, "GBP") == Decimal("10")
    assert _major(1000, "MGA") == Decimal("1000")                                     # Stripe's own zero-decimal list


def test_money_type_reads_two_decimal_values_exactly_as_before():
    from app.core.money_type import Money
    m = Money(15, 3)
    assert str(m.process_result_value(Decimal("120.000"), None)) == "120.00"
    assert str(m.process_result_value(Decimal("120.500"), None)) == "120.50"
    assert str(m.process_result_value(Decimal("0.000"), None)) == "0.00"
    assert str(m.process_result_value(Decimal("1.505"), None)) == "1.505"
    assert m.process_result_value(None, None) is None
    assert m.process_result_value(Decimal("-2.250"), None) == Decimal("-2.25")
