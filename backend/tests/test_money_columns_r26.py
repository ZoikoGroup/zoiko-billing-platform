"""R2-6: the remaining money columns (quotation, contract, subscription, discount and price tables) follow the same
0 / 2 / 3 decimal model as the invoice columns, end to end through quote -> contract -> invoice.

JPY has 0 decimals, GBP 2 and KWD 3 (ISO 4217). A GBP flow must be exactly what it was before the widening."""
import importlib.util
import pathlib
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.modules.billing.models import ContractItem, ContractStatus, QuoteStatus
from app.modules.billing.services.contract_service import ContractService
from app.modules.billing.services.quote_service import QuoteService
from tests.conftest import make_customer, make_organization, make_quotation

_ROOT = pathlib.Path(__file__).parent.parent


def _flow(db, currency, unit_price, qty="3", tax="20", code="R26"):
    org = make_organization(db, code=f"{code}{currency}", name=f"R26 {currency}")
    cust = make_customer(db, org.id, code=f"{code}C{currency}", currency=currency)
    quote = make_quotation(db, org.id, cust.id, total_amount="0", currency=currency, quote_number=f"QR26-{code}-{currency}")
    db.commit()
    qs = QuoteService(db)
    qs.add_item(quote.id, org.id, description="Service", quantity=Decimal(qty),
                unit_price=Decimal(unit_price), tax_percentage=Decimal(tax))
    quote = qs.get_quote(quote.id, org.id)
    quote.status = QuoteStatus.ACCEPTED
    db.commit()
    cs = ContractService(db)
    contract = cs.convert_quotation_to_contract(org.id, 1, quote.id)
    contract.status = ContractStatus.ACTIVE
    db.commit()
    inv = cs.generate_invoice_from_contract(contract.id, org.id, 1)
    db.commit()
    db.expire_all()
    return org, quote, contract, inv


@pytest.mark.parametrize("currency,exp_sub,exp_tax,exp_total", [
    # 3 x 333.337 = 1000.011 ; 20% = 200.0022
    ("JPY", "1000", "200", "1200"),
    ("GBP", "1000.01", "200.00", "1200.01"),
    ("KWD", "1000.011", "200.002", "1200.013"),
])
def test_quote_contract_invoice_use_the_currency_minor_units(db_session, currency, exp_sub, exp_tax, exp_total):
    _org, quote, contract, inv = _flow(db_session, currency, "333.337")
    assert quote.subtotal == Decimal(exp_sub) and quote.tax_amount == Decimal(exp_tax)
    assert quote.total_amount == Decimal(exp_total)
    assert contract.value == Decimal(exp_total)
    assert inv.currency == currency
    assert inv.subtotal == Decimal(exp_sub) and inv.tax_amount == Decimal(exp_tax) and inv.total_amount == Decimal(exp_total)
    item = inv.items[0]
    assert item.total == Decimal(exp_total) and item.tax_amount == Decimal(exp_tax)
    ci = db_session.query(ContractItem).filter_by(contract_id=contract.id).one()
    assert ci.total_amount == Decimal(exp_total) and ci.tax_amount == Decimal(exp_tax)


def test_gbp_output_is_identical_to_two_decimal_text(db_session):
    """Regression: a 2-decimal tenant sees the same strings and JSON as before the widening."""
    _org, quote, contract, inv = _flow(db_session, "GBP", "49.99", qty="2", tax="20", code="R26B")
    for value, text in [(quote.subtotal, "99.98"), (quote.tax_amount, "20.00"), (quote.total_amount, "119.98"),
                        (contract.value, "119.98"), (inv.subtotal, "99.98"), (inv.tax_amount, "20.00"),
                        (inv.total_amount, "119.98"), (inv.balance_due, "119.98")]:
        assert str(value) == text
    assert str(inv.items[0].total) == "119.98"


def test_amount_typed_with_extra_decimals_is_rounded_to_the_currency(db_session):
    """The column has room for 3 decimals whatever the currency; a GBP/JPY amount written with extra digits is
    rounded to its currency at write (as NUMERIC(14,2) used to), a KWD amount keeps 3."""
    from app.modules.billing.models import Product
    org = make_organization(db_session, code="R26W", name="R26 write")
    rows = {}
    for cur, value in [("GBP", "10.005"), ("JPY", "1000.5"), ("KWD", "10.0005")]:
        p = Product(organization_id=org.id, code=f"P-{cur}", name=f"p {cur}", currency=cur,
                    default_price=Decimal(value))
        db_session.add(p)
        rows[cur] = p
    db_session.commit()
    db_session.expire_all()
    assert str(rows["GBP"].default_price) == "10.01"
    assert rows["JPY"].default_price == Decimal("1001")
    assert rows["KWD"].default_price == Decimal("10.001")


def test_money_columns_declared_match_both_migrations():
    from app.database import Base
    import app.main  # noqa: F401
    mods = {}
    for rev in ("e4a6b8c0d2f5", "d0f2b4c6e8a1", "f1a3c5e7b9d2"):
        path = next((_ROOT / "alembic" / "versions").glob(f"{rev}_*.py"))
        spec = importlib.util.spec_from_file_location(f"m_{rev}", path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        mods[rev] = m
    new = {(t, c) for t, c, _n in mods["d0f2b4c6e8a1"].COLUMNS}
    old = {(t, c) for t, c, _n, _w in mods["e4a6b8c0d2f5"].COLUMNS}
    declared = {(t.name, c.name) for t in Base.metadata.sorted_tables for c in t.columns
                if type(c.type).__name__ == "Money" and t.name != "tax_comparator_results"}
    r215 = {(t, c) for t, c, _n in mods["f1a3c5e7b9d2"].COLUMNS}      # R2-15
    created = {("uk_tax_point_slices", c) for c in ("gross_amount", "net_amount", "vat_amount")}      # c9e4a7b2d6f3 makes them with three decimals
    assert declared == old | new | r215 | created and not (old & new) and not (r215 & (old | new))
    for t in ("quotations", "quotation_items", "contracts", "contract_items", "subscriptions", "subscription_plans",
              "products", "pricing_plans", "plan_tiers", "discounts", "currency_pricing"):
        for c in Base.metadata.tables[t].columns:
            assert not (isinstance(c.type, sa.Numeric) and c.type.scale == 2 and c.type.precision == 14), (t, c.name)


def _migration():
    path = next((_ROOT / "alembic" / "versions").glob("d0f2b4c6e8a1_*.py"))
    spec = importlib.util.spec_from_file_location("m_d0f2", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _scratch(values):
    eng = sa.create_engine("sqlite://")
    m = _migration()
    with eng.begin() as c:
        for table, column, _n in m.COLUMNS:
            c.execute(sa.text(f'CREATE TABLE IF NOT EXISTS "{table}" (id INTEGER PRIMARY KEY)'))
            cols = [r[1] for r in c.execute(sa.text(f'PRAGMA table_info("{table}")'))]
            if column not in cols:
                c.execute(sa.text(f'ALTER TABLE "{table}" ADD COLUMN "{column}" NUMERIC'))
        for (table, column), v in values.items():
            c.execute(sa.text(f'INSERT INTO "{table}" ("{column}") VALUES (:v)'), {"v": v})
    return eng, m


def test_downgrade_guard_refuses_a_third_decimal_and_changes_nothing():
    eng, m = _scratch({("contracts", "value"): 1.5, ("quotations", "total_amount"): 12.345})
    with eng.connect() as c:
        with pytest.raises(RuntimeError, match="quotations.total_amount"):
            m.refuse_if_third_decimal(c)
        assert c.execute(sa.text("SELECT total_amount FROM quotations")).scalar() == 12.345


def test_downgrade_guard_passes_for_two_decimal_data():
    eng, m = _scratch({("contracts", "value"): 1500.5, ("quotations", "total_amount"): 12.34})
    with eng.connect() as c:
        m.refuse_if_third_decimal(c)


def test_downgrade_runs_the_guard_before_any_alter(monkeypatch):
    m = _migration()
    calls = []

    def guard(_bind):
        calls.append("guard")
        raise RuntimeError("refused")

    monkeypatch.setattr(m.op, "get_bind", lambda: "BIND")
    monkeypatch.setattr(m, "refuse_if_third_decimal", guard)
    monkeypatch.setattr(m.op, "alter_column", lambda *a, **k: calls.append("alter"))
    with pytest.raises(RuntimeError):
        m.downgrade()
    assert calls == ["guard"]


def test_format_amount_and_rounding_digits_follow_minor_units():
    from types import SimpleNamespace
    from app.modules.billing.services.calculation_service import rounding_digits
    from app.modules.billing.utils.currency_utils import format_amount
    assert format_amount("1234.5", "GBP") == "1,234.50" and format_amount("1234.5", "USD") == "1,234.50"
    assert format_amount("1234.5", "JPY") == "1,235" and format_amount("1234.5675", "KWD") == "1,234.568"
    assert format_amount("5", None) == "5.00"
    default = SimpleNamespace(rounding_precision=2)
    assert [rounding_digits(c, default) for c in ("GBP", "JPY", "KWD")] == [2, 0, 3]
    assert rounding_digits("KWD", SimpleNamespace(rounding_precision=1)) == 1        # a deliberately coarser setting still wins
    assert rounding_digits("GBP", SimpleNamespace(rounding_precision=None)) == 2
