"""The suggested UK tax point of a monthly subscription invoice (spec v2.0 §5, Zoiko policy, pending Tax approval): T05, T06, T07,
T08, T21 and the two clock changes. Everything goes through the real tax calculation and the real issue path. All data is made up."""
import json
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.config import Settings, settings
from app.core.exceptions import ConflictException, ZoikoException
from app.modules.billing.models import (
    BillingAuditLog, BillingPeriod, InvoiceItem, InvoiceStatus, Payment, PaymentAllocation, PaymentStatus, PaymentType,
)
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.tax import uk_tax_point as rules, uk_tax_point_confirm as tp
from app.modules.tax.auto_quote import ensure_current_quote
from app.modules.tax.exception_service import TaxExceptionService
from app.modules.tax.issuance_gate import TaxIssuanceBlocked
from app.modules.tax.models import TaxRecordFrozenError
from app.modules.tax.quote_models import TaxQuote
from app.modules.tax.uk_tax_point_models import UkTaxPointConfirmation, UkTaxPointSlice
from tests.conftest import make_subscription, make_subscription_plan
from tests.test_tax_phase3b_packs import UkVatDomesticServices, build_world, draft, govern, issue, publish_pack, published_rate

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")
ISSUED = date(2026, 12, 31)


@pytest.fixture()
def uk(db_session, monkeypatch):
    monkeypatch.setattr(settings, "UK_CONTINUOUS_TAX_POINT", "suggest")
    w = build_world(db_session, org_code="TAXPT")
    w["uk"].legal_name = w["uk"].display_name = "Brightwater UK Ltd"
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    w["plan"] = make_subscription_plan(db_session, w["org"].id)
    w["sub"] = make_subscription(db_session, w["org"].id, w["gb_consumer"].id, w["plan"].id, currency="GBP", unit_price="19.79")
    w["sub"].product_id, w["sub"].start_date = w["svc"].id, date(2026, 12, 1)
    db_session.commit()
    return w


def bill(w, prices=("19.79",), *, inclusive=True, issued=ISSUED, due=date(2027, 1, 30), products=None, tax_date=None):
    inv = draft(w, [(p, price, 1) for p, price in zip(products or [w["svc"]] * len(prices), prices)], tax_date=tax_date)
    inv.subscription_id, inv.issue_date, inv.due_date = w["sub"].id, issued, due
    for i in inv.items:
        i.is_tax_inclusive = inclusive
    w["db"].commit()
    return inv


def pay(w, amount, received, *, status=PaymentStatus.CLEARED, **more):
    n = w["db"].query(Payment).count() + 1
    p = Payment(organization_id=w["org"].id, customer_id=w["gb_consumer"].id, payment_number=f"PAY-{n}", amount=D(amount), currency="GBP",
                payment_type=PaymentType.MANUAL, status=status, payment_date=received, **more)
    w["db"].add(p)
    w["db"].commit()
    return p


def given(inv, *pairs):
    return [{"payment_id": p.id, "line_id": inv.items[0].id if D(a) else None, "amount": D(a)} for p, a in pairs]


def confirm(w, inv, answers=()):
    now = rules.suggest(w["db"], inv, list(answers))
    assert now["can_confirm"], now["reasons"]
    return tp.confirm(w["db"], w["org"].id, w["maker"].id, inv.id, basis=now["basis"], payments=list(answers))


def figures(slices):
    return [(s.kind, s.tax_point, s.gross, s.net, s.vat) for s in slices]


def codes(result):
    return [r["code"] for r in result["reasons"]]


def summary(w, inv):
    return TaxExceptionService(w["db"]).invoice_tax_summary(w["org"].id, inv.id)


# ── the setting ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_it_is_off_by_default_and_then_nothing_changes(uk, monkeypatch):
    assert Settings.model_fields["UK_CONTINUOUS_TAX_POINT"].default == "off"
    monkeypatch.setattr(settings, "UK_CONTINUOUS_TAX_POINT", "off")
    inv = bill(uk)
    ensure_current_quote(uk["db"], uk["org"].id, uk["maker"].id, inv.id)
    s = summary(uk, inv)
    assert s["tax_point"] is None and s["held"]["fix"]["kind"] == "tax_date" and inv.tax_date is None
    with pytest.raises(ZoikoException, match="Type it instead"):
        tp.confirm(uk["db"], uk["org"].id, uk["maker"].id, inv.id, basis="0" * 64, payments=[])
    InvoiceService(uk["db"]).update_invoice(inv.id, uk["org"].id, uk["maker"].id, tax_date=ISSUED)
    assert issue(uk, inv).status == InvoiceStatus.SENT
    assert uk["db"].query(UkTaxPointConfirmation).count() == uk["db"].query(UkTaxPointSlice).count() == 0


def test_the_rules_are_marked_as_policy_waiting_for_tax():
    assert rules.SOURCE_REFS == ("SPEC-UK-TEL-2.0",) and rules.POLICY == "spec v2.0 §5, Zoiko policy, pending Tax approval"


# ── T05 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("due", [date(2026, 12, 31), date(2027, 1, 30), date(2027, 6, 30)])
def test_t05_a_normal_month_takes_the_invoice_date_whatever_the_due_date(uk, due):
    inv = bill(uk, due=due)
    now = rules.suggest(uk["db"], inv)
    assert now["tax_date"] == ISSUED and figures(now["slices"]) == [("INVOICE", ISSUED, D("19.79"), D("16.49"), D("3.30"))]
    assert "The due date doesn't change it." in now["slices"][0].reason


def test_a_person_confirms_and_only_then_the_date_is_set(uk):
    db, inv = uk["db"], bill(uk)
    ensure_current_quote(db, uk["org"].id, uk["maker"].id, inv.id)
    s = summary(uk, inv)
    assert s["held"] and s["tax_point"]["state"] == "suggested" and s["tax_point"]["tax_date"] == ISSUED
    db.refresh(inv)
    assert inv.tax_date is None                                                          # shown, not set
    with pytest.raises(TaxIssuanceBlocked):
        issue(uk, inv)
    shown = confirm(uk, inv)
    db.refresh(inv)
    assert shown["state"] == "confirmed" and inv.tax_date == ISSUED and inv.tax_amount == D("3.30")
    row = db.query(UkTaxPointConfirmation).one()
    assert (row.confirmed_by, row.source_refs) == (uk["maker"].id, ["SPEC-UK-TEL-2.0"])
    log = [a.new_values for a in db.query(BillingAuditLog).filter(BillingAuditLog.entity_id == inv.id) if a.new_values and "tax_point_suggestion" in a.new_values]
    assert len(log) == 1 and log[0]["tax_point_suggestion"]["use"] == "suggested, used as-is" and json.dumps(log[0])
    assert issue(uk, inv).status == InvoiceStatus.SENT
    after = summary(uk, inv)["tax_point"]
    assert after["state"] == "confirmed" and [x["tax_point"] for x in after["slices"]] == [ISSUED]


def test_a_typed_date_wins_and_the_audit_log_says_so(uk):
    db, inv = uk["db"], bill(uk)
    InvoiceService(db).update_invoice(inv.id, uk["org"].id, uk["maker"].id, tax_date=date(2026, 12, 15))
    log = [a.new_values for a in db.query(BillingAuditLog).filter(BillingAuditLog.entity_id == inv.id) if a.new_values and "tax_point_suggestion" in a.new_values]
    assert log == [{"tax_date": "2026-12-15", "tax_point_suggestion": {"use": "typed", "suggested": "2026-12-31"}}]
    ensure_current_quote(db, uk["org"].id, uk["maker"].id, inv.id)
    assert summary(uk, inv)["tax_point"] is None
    assert issue(uk, inv).tax_date == date(2026, 12, 15) and db.query(UkTaxPointSlice).count() == 0


# ── T06 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_t06_the_paid_part_takes_the_date_it_was_received(uk):
    db, inv = uk["db"], bill(uk)
    p = pay(uk, "6.00", date(2026, 12, 20))
    assert codes(rules.suggest(db, inv)) == ["PAYMENT_NOT_LINKED"]                        # nobody said it is for this line
    answers = given(inv, (p, "6.00"))
    confirm(uk, inv, answers)
    db.refresh(inv)
    assert issue(uk, inv).status == InvoiceStatus.SENT
    rows = db.query(UkTaxPointSlice).order_by(UkTaxPointSlice.id).all()
    assert [(r.kind, r.payment_id, r.tax_point, r.gross_amount, r.vat_amount) for r in rows] == [
        ("PAYMENT", p.id, date(2026, 12, 20), D("6.00"), D("1.00")), ("INVOICE", None, ISSUED, D("13.79"), D("2.30"))]
    assert {r.tax_quote_id for r in rows} == {inv.tax_quote_id} and inv.tax_date == ISSUED
    assert (inv.tax_amount, inv.total_amount) == (D("3.30"), D("19.79"))                  # counted once
    assert sum(r.net_amount for r in rows) == D("16.49") and sum(r.vat_amount for r in rows) == D("3.30")


def test_t06_a_payment_for_the_whole_line_leaves_one_slice(uk):
    inv = bill(uk)
    p = pay(uk, "19.79", date(2026, 12, 20))
    now = rules.suggest(uk["db"], inv, given(inv, (p, "19.79")))
    assert figures(now["slices"]) == [("PAYMENT", date(2026, 12, 20), D("19.79"), D("16.49"), D("3.30"))] and now["tax_date"] == date(2026, 12, 20)


@pytest.mark.parametrize("price, inclusive", [("19.79", True), ("0.07", True), ("16.49", False), ("33.33", False), ("99.99", True)])
def test_t06_slices_always_add_up_to_the_line(uk, price, inclusive):
    db, inv = uk["db"], bill(uk, (price,), inclusive=inclusive)
    whole = rules.suggest(db, inv)["slices"][0]
    for parts in (("0.01",), ("0.02", "0.03"), ("0.01", "0.01", "0.01")):
        paid = [pay(uk, a, date(2026, 12, 10 + n)) for n, a in enumerate(parts)]
        now = rules.suggest(db, inv, given(inv, *zip(paid, parts)))
        assert len(now["slices"]) == len(parts) + 1
        for field in ("gross", "net", "vat"):
            assert sum(getattr(s, field) for s in now["slices"]) == getattr(whole, field)
        assert all(s.vat >= 0 and s.net >= 0 for s in now["slices"])
        for p in paid:
            p.status = PaymentStatus.FAILED
        db.commit()


def test_a_payment_is_never_used_twice(uk):
    db = uk["db"]
    first, second = bill(uk), bill(uk)
    p = pay(uk, "20.00", date(2026, 12, 20))
    confirm(uk, first, given(first, (p, "15.00")))
    assert codes(rules.suggest(db, second, given(second, (p, "6.00")))) == ["PAYMENT_MORE_THAN_FREE"]
    assert rules.suggest(db, second, given(second, (p, "5.00")))["can_confirm"]
    other = bill(uk)
    other.status = InvoiceStatus.SENT
    db.add(PaymentAllocation(organization_id=uk["org"].id, payment_id=p.id, invoice_id=other.id, amount=D("5.00")))
    db.commit()
    assert rules.suggest(db, second)["can_confirm"] and not rules.suggest(db, second)["payments"]      # nothing of it is left


def test_not_for_this_invoice_is_an_answer(uk):
    inv = bill(uk)
    p = pay(uk, "50.00", date(2026, 12, 20))
    now = rules.suggest(uk["db"], inv, given(inv, (p, "0")))
    assert now["can_confirm"] and [s.kind for s in now["slices"]] == ["INVOICE"]


def test_a_second_quote_keeps_the_slices_and_a_change_asks_again(uk):
    db, inv = uk["db"], bill(uk)
    p = pay(uk, "6.00", date(2026, 12, 20))
    confirm(uk, inv, given(inv, (p, "6.00")))
    first = db.query(TaxQuote).order_by(TaxQuote.id.desc()).first()
    first.status = type(first.status).STALE
    db.commit()
    ensure_current_quote(db, uk["org"].id, uk["maker"].id, inv.id)
    assert db.query(UkTaxPointSlice).count() == 4 and summary(uk, inv)["tax_point"]["state"] == "confirmed"
    pay(uk, "3.00", date(2026, 12, 22))                                                  # an earlier payment turns up
    s = summary(uk, inv)["tax_point"]
    assert s["state"] == "held" and s["again"] is True
    with pytest.raises(TaxIssuanceBlocked, match="confirm the tax date again"):
        issue(uk, inv)
    db.rollback()
    db.refresh(inv)
    assert inv.status == InvoiceStatus.DRAFT


def test_what_the_person_saw_must_still_be_true(uk):
    db, inv = uk["db"], bill(uk)
    seen = rules.suggest(db, inv)["basis"]
    db.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).update({"unit_price": D("29.79")})
    db.commit()
    with pytest.raises(ConflictException):
        tp.confirm(db, uk["org"].id, uk["maker"].id, inv.id, basis=seen, payments=[])
    db.rollback()
    db.refresh(inv)
    assert inv.tax_date is None


def test_confirmed_slices_are_never_changed_or_deleted(uk):
    db, inv = uk["db"], bill(uk)
    confirm(uk, inv)
    for change in (lambda r: setattr(r, "vat_amount", D("9")), db.delete):
        change(db.query(UkTaxPointSlice).first())
        with pytest.raises(TaxRecordFrozenError):
            db.flush()
        db.rollback()


# ── T07 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("status", [s for s in PaymentStatus if s != PaymentStatus.CLEARED])
def test_t07_money_that_did_not_arrive_has_no_tax_point(uk, status):
    inv = bill(uk)
    p = pay(uk, "6.00", date(2026, 12, 20), status=status)
    assert rules.received_on(p) is None
    assert [s.kind for s in rules.suggest(uk["db"], inv)["slices"]] == ["INVOICE"]


def test_t07_a_quotation_has_no_tax_point():
    r = rules.for_quotation(object())
    assert r["state"] == "no_tax_point" and r["tax_date"] is None and not r["slices"] and not r["can_confirm"]


# ── T08 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _annual(w, inv):
    w["plan"].billing_period = BillingPeriod.ANNUAL


def _quarterly(w, inv):
    w["plan"].billing_period = BillingPeriod.QUARTERLY


def _gap(w, inv):
    w["sub"].start_date = date(2025, 12, 30)


def _one_off(w, inv):
    inv.subscription_id = None


def _device(w, inv):
    inv.items[0].product_id = w["dig"].id


def _unlinked(w, inv):
    pay(w, "6.00", date(2026, 12, 20))


@pytest.mark.parametrize("change, code", [(_annual, "ANNUAL_SCHEDULE"), (_quarterly, "NOT_MONTHLY"), (_gap, "BILLING_GAP"),
                                          (_one_off, "NOT_A_SUBSCRIPTION"), (_device, "ONE_OFF_CHARGE"), (_unlinked, "PAYMENT_NOT_LINKED")])
def test_t08_anything_unclear_is_held_with_a_reason(uk, change, code):
    db, inv = uk["db"], bill(uk)
    change(uk, inv)
    db.commit()
    now = rules.suggest(db, inv)
    assert (now["state"], codes(now), now["can_confirm"]) == ("held", [code], False) and len(now["reasons"][0]["message"]) > 20
    with pytest.raises(ZoikoException) as refused:
        tp.confirm(db, uk["org"].id, uk["maker"].id, inv.id, basis="0" * 64, payments=[])
    assert refused.value.error_code == "TAX_POINT_HELD"
    db.rollback()
    db.refresh(inv)
    assert inv.tax_date is None


def test_t08_exactly_12_months_is_not_a_gap(uk):
    uk["sub"].start_date = date(2025, 12, 31)
    assert rules.suggest(uk["db"], bill(uk))["can_confirm"]
    assert rules.year_later(date(2024, 2, 29)) == date(2025, 2, 28)


def test_t08_a_payment_older_than_12_months_and_one_larger_than_the_line(uk):
    inv = bill(uk)
    old = pay(uk, "6.00", date(2025, 12, 30))
    assert codes(rules.suggest(uk["db"], inv, given(inv, (old, "6.00")))) == ["BILLING_GAP"]
    big = pay(uk, "50.00", date(2026, 12, 20))
    assert codes(rules.suggest(uk["db"], inv, given(inv, (old, "0"), (big, "19.80")))) == ["PAYMENT_MORE_THAN_LINE"]


# ── T21 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _new_rate(w, rate, start):
    db = w["db"]
    db.execute(text("UPDATE tax_rate_versions SET valid_to = :d WHERE id = :i"), {"d": start, "i": w["gb"]["rate"].id})
    published_rate(db, w["gb"]["component"], w["gb"]["source"], rate, start)
    db.commit()
    db.expire_all()


@pytest.mark.parametrize("inclusive, price, rest", [(True, "19.79", ("13.79", "2.76")), (False, "16.49", ("14.36", "2.87"))])
def test_t21_each_slice_uses_the_rate_of_its_own_date_and_is_held(uk, inclusive, price, rest):
    db = uk["db"]
    _new_rate(uk, "25", date(2026, 12, 25))
    inv = bill(uk, (price,), inclusive=inclusive)
    p = pay(uk, "6.00", date(2026, 12, 20))
    now = rules.suggest(db, inv, given(inv, (p, "6.00")))
    assert [(s.rate, s.gross, s.vat) for s in now["slices"]] == [(D("20"), D("6.00"), D("1.00")), (D("25"), D(rest[0]), D(rest[1]))]
    assert codes(now) == ["RATES_DIFFER"] and not now["can_confirm"]                      # one quote can't hold two rates


def test_t21_a_rate_change_before_the_payment_changes_nothing(uk):
    _new_rate(uk, "25", date(2026, 12, 10))
    inv = bill(uk)
    p = pay(uk, "6.00", date(2026, 12, 20))
    now = rules.suggest(uk["db"], inv, given(inv, (p, "6.00")))
    assert now["can_confirm"] and {s.rate for s in now["slices"]} == {D("25")}


def test_t21_held_when_the_company_was_not_registered_on_the_payment_date(uk):
    db = uk["db"]
    db.execute(text("UPDATE entity_tax_registrations SET valid_from = '2026-12-25' WHERE id = :i"), {"i": uk["uk_reg"].id})
    db.commit()
    db.expire_all()
    inv = bill(uk)
    p = pay(uk, "6.00", date(2026, 12, 20))
    now = rules.suggest(db, inv, given(inv, (p, "6.00")))
    assert codes(now) == ["RATE_UNKNOWN"] and "20 Dec 2026" in now["reasons"][0]["message"]


# ── UK dates ─────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("moment, uk_date", [
    (datetime(2026, 3, 31, 22, 59), date(2026, 3, 31)), (datetime(2026, 3, 31, 23, 30), date(2026, 4, 1)),       # summer time
    (datetime(2026, 12, 31, 23, 59, 59), date(2026, 12, 31)), (datetime(2027, 1, 1, 0, 0), date(2027, 1, 1)),   # winter: UTC
])
def test_a_card_payment_takes_the_uk_date_it_cleared(uk, moment, uk_date):
    # payment_date is the server's date; for a card payment the moment it cleared decides
    p = pay(uk, "6.00", date(2020, 1, 1), cleared_at=moment, stripe_payment_intent_id="pi_test")
    assert rules.london_date(moment) == uk_date and rules.received_on(p) == uk_date


def test_2330_utc_on_31_march_is_not_before_an_invoice_of_1_april(uk):
    uk["sub"].start_date = date(2026, 3, 1)
    inv = bill(uk, issued=date(2026, 4, 1))
    pay(uk, "6.00", date(2026, 3, 31), cleared_at=datetime(2026, 3, 31, 23, 30), stripe_payment_intent_id="pi_1")
    now = rules.suggest(uk["db"], inv)
    assert now["can_confirm"] and [s.tax_point for s in now["slices"]] == [date(2026, 4, 1)]
