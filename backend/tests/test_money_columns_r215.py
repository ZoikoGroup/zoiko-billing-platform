"""R2-15: customer balances, late fee, dunning fee, collections, revenue recognition, analytics rollups and the
new-document currency guard, for JPY (0 decimals), GBP (2) and KWD (3)."""
import importlib.util
import pathlib
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

import pytest
import sqlalchemy as sa

from app.core.exceptions import ZoikoException
from app.modules.billing.models import (
    DunningActionType, Invoice, InvoiceStatus, RecognitionMethod, RevenueRecognitionEntry,
)
from app.modules.billing.services.collection_service import CollectionService
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.dunning_service import DunningService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.metrics import BillingMetrics
from app.modules.billing.services.revenue_service import RevenueRecognitionService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.utils import currency_guard
from app.modules.billing.utils.currency_utils import split_amount
from tests.conftest import make_customer, make_invoice, make_organization

_ROOT = pathlib.Path(__file__).parent.parent
TODAY = date.today()
CURRENCIES = ["JPY", "GBP", "KWD"]
DIGITS = {"JPY": 0, "GBP": 2, "KWD": 3}


def _q(value, currency):
    return Decimal(value).quantize(Decimal(1).scaleb(-DIGITS[currency]), rounding=ROUND_HALF_UP)


def _org(db, currency, code):
    org = make_organization(db, code=f"{code}{currency}", name=f"R215 {currency}")
    cust = make_customer(db, org.id, code=f"C{code}{currency}", currency=currency)
    cfg = BillingConfigurationService(db).get_configuration(org.id)
    cfg.base_currency = currency
    cfg.default_currency = currency
    db.commit()
    try:
        from app.core import cache_service
        cache_service.cache_delete(f"billing:config:{org.id}:currency")
    except Exception:  # noqa: BLE001
        pass
    return org, cust, cfg


# -- split ------------------------------------------------------------------
@pytest.mark.parametrize("currency,total,count", [("JPY", "1000", 3), ("GBP", "100.00", 3), ("KWD", "100.000", 7),
                                                   ("KWD", "0.001", 3), ("JPY", "10", 12)])
def test_split_amount_sums_to_total_and_uses_minor_units(currency, total, count):
    parts = split_amount(Decimal(total), count, currency)
    assert len(parts) == count and sum(parts) == Decimal(total)
    assert all(p == _q(p, currency) for p in parts)
    assert all(p == parts[0] for p in parts[:-1])


# -- revenue recognition ------------------------------------------------------
@pytest.mark.parametrize("currency,total", [("JPY", "10000"), ("GBP", "100.00"), ("KWD", "100.000")])
@pytest.mark.parametrize("method", [RecognitionMethod.MONTHLY_PRORATED, RecognitionMethod.DAILY_PRORATED])
def test_revenue_schedule_entries_sum_to_total(db_session, currency, total, method):
    org, cust, _ = _org(db_session, currency, "RR")
    inv = make_invoice(db_session, org.id, cust.id, total_amount=total, currency=currency,
                       invoice_number=f"RR-{currency}-{method.value}")
    db_session.commit()
    svc = RevenueRecognitionService(db_session)
    sched = svc.create_schedule(org.id, 1, inv.id, method, Decimal(total), date(2026, 1, 15), date(2026, 4, 20))
    db_session.expire_all()
    entries = db_session.query(RevenueRecognitionEntry).filter_by(schedule_id=sched.id).all()
    assert len(entries) > 3 and sum(e.amount for e in entries) == Decimal(total)
    assert all(e.amount == _q(e.amount, currency) for e in entries)
    out = svc.recognize_revenue(sched.id, org.id, date(2027, 1, 1))
    db_session.expire_all()
    assert out["status"] == "completed" and out["remaining"] == 0 and out["recognized"] == float(Decimal(total))
    assert svc.get_total_released(sched.id, org.id) == float(Decimal(total))
    assert svc.get_total_deferred_by_currency(org.id) == [{"currency": currency, "total_deferred": 0.0}]


def test_revenue_total_with_extra_decimals_is_rounded_to_currency(db_session):
    org, cust, _ = _org(db_session, "JPY", "RRX")
    inv = make_invoice(db_session, org.id, cust.id, total_amount="1000", currency="JPY", invoice_number="RRX-1")
    db_session.commit()
    s = RevenueRecognitionService(db_session).create_schedule(
        org.id, 1, inv.id, RecognitionMethod.IMMEDIATE, Decimal("1000.5"), date(2026, 1, 1), date(2026, 1, 1))
    db_session.expire_all()
    assert s.total_amount == Decimal("1001") and s.recognized_amount == Decimal("1001")


# -- customer balance / credit ------------------------------------------------
@pytest.mark.parametrize("currency,amount,exp", [("JPY", "100.7", "101"), ("GBP", "10.005", "10.01"),
                                                  ("KWD", "10.0005", "10.001")])
def test_customer_credit_balance_and_limit_follow_currency(db_session, currency, amount, exp):
    org, cust, _ = _org(db_session, currency, "CB")
    cust.credit_limit = Decimal("1234.5678")
    db_session.commit()
    db_session.refresh(cust)
    assert cust.credit_limit == _q("1234.5678", currency)
    out = CustomerService(db_session).adjust_credit_balance(cust.id, org.id, Decimal(amount), "increase", "t", 1)
    db_session.expire_all()
    assert out["new_balance"] == float(Decimal(exp)) and cust.credit_balance == Decimal(exp)


@pytest.mark.parametrize("currency,total", [("JPY", "12345"), ("GBP", "123.45"), ("KWD", "123.456")])
def test_customer_outstanding_balance_exact(db_session, currency, total):
    org, cust, _ = _org(db_session, currency, "OB")
    make_invoice(db_session, org.id, cust.id, total_amount=total, currency=currency, invoice_number=f"OB-{currency}")
    db_session.commit()
    c = CustomerService(db_session).sync_outstanding_balance(cust.id, org.id)
    db_session.expire_all()
    assert c.outstanding_balance == Decimal(total)


def test_credit_check_message_uses_currency_decimals(db_session):
    org, cust, _ = _org(db_session, "KWD", "CK")
    cust.credit_limit = Decimal("100.500")
    make_invoice(db_session, org.id, cust.id, total_amount="90.125", currency="KWD", invoice_number="CK-1")
    db_session.commit()
    chk = CustomerService(db_session).credit_check(cust.id, org.id, Decimal("20.250"), "KWD")
    assert chk["over_limit"] and chk["after"] == 110.375 and chk["credit_limit"] == 100.5
    assert "110.375 KWD" in chk["message"] and "100.500 KWD" in chk["message"]


# -- late fee -----------------------------------------------------------------
@pytest.mark.parametrize("currency,flat,total,exp", [("JPY", "50", "1000", "83"), ("GBP", "0.50", "100.00", "3.83"),
                                                      ("KWD", "0.500", "100.000", "3.830")])
def test_late_fee_invoice_at_currency_decimals(db_session, currency, flat, total, exp):
    org, cust, cfg = _org(db_session, currency, "LF")
    cfg.late_payment_fee_flat = Decimal(flat)
    cfg.late_payment_fee_percentage = Decimal("3.33")
    cfg.auto_send_invoices = False
    cfg.enable_auto_apply_credits = False
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.OVERDUE, total_amount=total,
                       currency=currency, invoice_number=f"LF-{currency}")
    inv.due_date = TODAY - timedelta(days=3)
    db_session.commit()
    fee = InvoiceService(db_session).apply_late_fee(inv.id, org.id, None)
    assert fee.currency == currency
    assert fee.total_amount == Decimal(exp)


def test_settings_flat_fee_rounded_to_base_currency(db_session):
    org, _c, _ = _org(db_session, "JPY", "SF")
    BillingConfigurationService(db_session).update_configuration(org.id, 1, late_payment_fee_flat=Decimal("12.6"))
    db_session.expire_all()
    assert BillingConfigurationService(db_session).get_configuration(org.id).late_payment_fee_flat == Decimal("13")


# -- dunning ------------------------------------------------------------------
@pytest.mark.parametrize("currency,total,flat", [("JPY", "1000", "10"), ("GBP", "100.00", "1"),
                                                  ("KWD", "100.000", "1")])
def test_dunning_fee_and_case_amount(db_session, currency, total, flat):
    org, cust, _ = _org(db_session, currency, "DN")
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.OVERDUE, total_amount=total,
                       currency=currency, invoice_number=f"DN-{currency}")
    inv.due_date = TODAY - timedelta(days=5)
    db_session.commit()
    svc = DunningService(db_session)
    svc.create_level(org.id, 1, level_number=1, name="L1", min_days_overdue=1,
                     action_type=list(DunningActionType)[0], fee_amount=Decimal(flat) + Decimal("0.0004"),
                     fee_percentage=Decimal("3.33"))
    case = svc.open_dunning_case(org.id, cust.id, inv.id, 1)
    db_session.expire_all()
    assert case.total_overdue_amount == Decimal(total)
    fee = svc.calculate_late_fee(case)
    expected = _q(Decimal(flat), currency) + _q(Decimal(total) * Decimal("3.33") / 100, currency)
    assert fee["total_fee"] == expected and fee["total_fee"] == _q(fee["total_fee"], currency)
    prev = svc.preview_reminder(case.id, org.id)
    assert prev["late_fee"] == float(expected) and prev["overdue_amount"] == float(Decimal(total))


# -- collections --------------------------------------------------------------
# Next batch B3: an amount with more decimals than the currency allows is REFUSED (422), no longer silently rounded; an amount
# within the currency's decimals is stored exactly.
@pytest.mark.parametrize("currency,total,coll,exp,too_many", [("JPY", "1000", "100", "100", "100.4"), ("GBP", "100.00", "10.01", "10.01", "10.005"),
                                                              ("KWD", "100.000", "10.000", "10.000", "10.0004")])
def test_collections_case_amounts(db_session, currency, total, coll, exp, too_many):
    org, cust, _ = _org(db_session, currency, "CO")
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.OVERDUE, total_amount=total,
                       currency=currency, invoice_number=f"CO-{currency}")
    inv.due_date = TODAY - timedelta(days=40)
    db_session.commit()
    svc = CollectionService(db_session)
    case = svc.open_case(org.id, cust.id, inv.id, f"CC-{currency}", 1)
    assert case.total_outstanding == Decimal(total)
    with pytest.raises(ZoikoException) as refused:
        svc.resolve_case(case.id, org.id, "paid", 1, amount_collected=Decimal(too_many))
    assert refused.value.status_code == 422
    db_session.rollback()
    case = svc.resolve_case(case.id, org.id, "paid", 1, amount_collected=Decimal(coll))
    db_session.expire_all()
    assert case.amount_collected == Decimal(exp)
    summary = svc.get_customer_collection_summary(org.id, cust.id)
    assert summary["total_overdue"] == float(Decimal(total))


def test_promise_to_pay_amount_follows_currency_decimals(db_session):
    """B3: JPY has no decimals, so 500.6 is refused (422) and 501 is stored as is."""
    from app.modules.billing.services.promise_to_pay_service import PromiseToPayService
    org, cust, _ = _org(db_session, "JPY", "PP")
    with pytest.raises(ZoikoException) as refused:
        PromiseToPayService(db_session).create_promise(org.id, 1, cust.id, promise_amount=Decimal("500.6"),
                                                       promise_date=TODAY + timedelta(days=3))
    assert refused.value.status_code == 422
    db_session.rollback()
    p = PromiseToPayService(db_session).create_promise(org.id, 1, cust.id, promise_amount=Decimal("501"),
                                                       promise_date=TODAY + timedelta(days=3))
    db_session.expire_all()
    assert p.promise_amount == Decimal("501")


# -- analytics ----------------------------------------------------------------
@pytest.mark.parametrize("currency", CURRENCIES)
def test_analytics_rollup_is_exact_without_float_noise(db_session, currency):
    org, cust, _ = _org(db_session, currency, "AN")
    unit = {"JPY": "1", "GBP": "0.10", "KWD": "0.001"}[currency]
    for i in range(30):                                  # 30 x 0.1 in binary floats is 3.0000000000000004
        make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount=unit, currency=currency,
                     invoice_number=f"AN-{currency}-{i}")
    db_session.commit()
    expected = float(Decimal(unit) * 30)
    m = BillingMetrics(db_session, org.id)
    assert m.billed_revenue() == expected and m.outstanding() == expected
    assert m.aging()["total_outstanding"] == expected
    assert m.billed_by_customer()[0]["revenue"] == expected
    from app.modules.billing.repositories.invoice import InvoiceRepository
    assert InvoiceRepository(db_session).get_invoice_summary_by_status(org.id)["total_amount"] == expected


@pytest.mark.parametrize("currency,rev", [("JPY", "1500"), ("GBP", "10.10"), ("KWD", "10.101")])
def test_pricing_engine_revenue_by_source_decimals(db_session, currency, rev):
    from app.modules.billing.models import InvoiceItem
    from app.modules.billing.services.pricing_engine import PricingEngine
    org, cust, _ = _org(db_session, currency, "PE")
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount=rev, currency=currency,
                       invoice_number=f"PE-{currency}")
    for n in range(3):
        db_session.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=n + 1, description="x",
                                   quantity=1, unit_price=_q(Decimal(rev) / 3, currency),
                                   total=_q(Decimal(rev) / 3, currency), price_source="catalog"))
    db_session.commit()
    out = PricingEngine(db_session).applied_summary(org.id)
    got = out["revenue_by_price_source"][0]["revenue"]
    assert got == float(_q(Decimal(rev) / 3, currency) * 3)


# -- migration ----------------------------------------------------------------
def _migration():
    path = next((_ROOT / "alembic" / "versions").glob("f1a3c5e7b9d2_*.py"))
    spec = importlib.util.spec_from_file_location("m_f1a3_t", path)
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


def test_migration_guard_refuses_third_decimal_and_passes_two_decimals():
    eng, m = _scratch({("dunning_levels", "fee_amount"): 1.5, ("revenue_recognition_entries", "amount"): 3.333})
    with eng.connect() as c:
        with pytest.raises(RuntimeError, match="revenue_recognition_entries.amount"):
            m.refuse_if_third_decimal(c)
    eng2, m2 = _scratch({("dunning_levels", "fee_amount"): 1.5, ("billing_customers", "credit_limit"): 100.25})
    with eng2.connect() as c:
        m2.refuse_if_third_decimal(c)


def test_migration_columns_are_money_in_models():
    m = _migration()
    assert m.revision == "f1a3c5e7b9d2"
    from app.database import Base
    import app.main  # noqa: F401
    for table, column, _n in m.COLUMNS:
        assert type(Base.metadata.tables[table].columns[column].type).__name__ == "Money", (table, column)


# -- currency guard -----------------------------------------------------------
def test_fully_covered_list_contents():
    covered = currency_guard.fully_covered_currencies()
    assert {"JPY", "KWD", "GBP", "USD", "EUR", "INR", "AED"} <= covered
    assert not ({"BHD", "OMR", "JOD", "TND", "CLF", "UYW", "KRW"} & covered)


@pytest.mark.parametrize("currency", ["BHD", "OMR", "JOD", "TND", "CLF", "UYW", "KRW"])
def test_new_documents_blocked_in_uncovered_currencies(db_session, currency):
    from app.modules.billing.services.quote_service import QuoteService
    from app.modules.billing.services.contract_service import ContractService
    from app.modules.billing.models import Contract, CreditNote, Quotation, Subscription
    from app.modules.billing.debit_note_models import DebitNote
    org = make_organization(db_session, code=f"G{currency}", name="guard")
    cust = make_customer(db_session, org.id, code=f"GC{currency}", currency=currency)
    db_session.commit()
    for call in (
        lambda: InvoiceService(db_session).create_invoice(org.id, 1, cust.id, None, currency=currency),
        lambda: QuoteService(db_session).create_quote(org.id, 1, cust.id, currency=currency),
        lambda: ContractService(db_session).create_contract(org.id, 1, cust.id, currency=currency, contract_name="C",
                                                            start_date=TODAY, end_date=TODAY + timedelta(days=30)),
    ):
        with pytest.raises(ZoikoException) as e:
            call()
        assert e.value.status_code == 400 and e.value.error_code == "CURRENCY_NOT_SUPPORTED_YET"
        assert e.value.extra["currency"] == currency and currency in e.value.message
        db_session.rollback()
    for model in (Invoice, Quotation, Contract, CreditNote, Subscription, DebitNote):
        db_session.add(model(organization_id=org.id, currency=currency))
        with pytest.raises(ZoikoException) as e:
            db_session.flush()
        assert e.value.error_code == "CURRENCY_NOT_SUPPORTED_YET"
        db_session.rollback()


@pytest.mark.parametrize("currency", ["JPY", "GBP", "KWD", "USD", "EUR", "INR"])
def test_new_documents_allowed_in_covered_currencies(db_session, currency):
    from app.modules.billing.services.quote_service import QuoteService
    from app.modules.billing.services.contract_service import ContractService
    org = make_organization(db_session, code=f"A{currency}", name="ok")
    cust = make_customer(db_session, org.id, code=f"AC{currency}", currency=currency)
    db_session.commit()
    inv = InvoiceService(db_session).create_invoice(org.id, 1, cust.id, None, currency=currency)
    q = QuoteService(db_session).create_quote(org.id, 1, cust.id, currency=currency)
    c = ContractService(db_session).create_contract(org.id, 1, cust.id, currency=currency, contract_name="C", start_date=TODAY,
                                                    end_date=TODAY + timedelta(days=30))
    assert inv.currency == q.currency == c.currency == currency


def test_existing_documents_in_blocked_currency_stay_readable(db_session):
    org = make_organization(db_session, code="LEGACY", name="legacy")
    cust = make_customer(db_session, org.id, code="LC", currency="BHD")
    db_session.commit()
    db_session.execute(sa.text(
        "INSERT INTO invoices (organization_id, customer_id, invoice_number, invoice_type, status, issue_date, due_date, "
        "total_amount, paid_amount, balance_due, currency, is_active) VALUES "
        f"({org.id}, {cust.id}, 'OLD-1', 'standard', 'SENT', '2026-01-01', '2026-02-01', 12.345, 0, 12.345, 'BHD', 1)"))
    db_session.commit()
    inv = db_session.query(Invoice).filter_by(invoice_number="OLD-1").one()
    assert inv.currency == "BHD" and inv.total_amount == Decimal("12.345")
    inv.notes = "edited"                                  # updating an existing document is not creation
    db_session.commit()
    assert InvoiceService(db_session).get_invoice(inv.id, org.id).id == inv.id


def test_guard_mutation_check(db_session, monkeypatch):
    """With the guard switched off a blocked currency gets through, so the tests above do bite."""
    monkeypatch.setattr(currency_guard, "is_currency_open_for_new_documents", lambda _c: True)
    org = make_organization(db_session, code="MUT", name="mut")
    cust = make_customer(db_session, org.id, code="MC", currency="BHD")
    db_session.commit()
    inv = InvoiceService(db_session).create_invoice(org.id, 1, cust.id, None, currency="BHD")
    assert inv.currency == "BHD"
