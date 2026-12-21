"""Next batch (B3): the remaining money inputs refuse (422) an amount with more decimals than its currency allows,
instead of rounding it silently: credit-note apply, promise to pay, collections amounts, plan prices, invoice shipping
and round-off. JPY has 0 decimals, KWD 3 (a plan price never more than the 2 its column stores)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.exceptions import ZoikoException
from app.modules.billing.models import (
    BillingCustomer, CollectionsCase, CollectionsStatus, CreditNote, CreditNoteStatus, CreditNoteType, Invoice,
    InvoiceItem, InvoiceStatus,
)
from app.modules.billing.services.collection_service import CollectionService
from app.modules.billing.services.credit_note_service import CreditNoteService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.promise_to_pay_service import PromiseToPayService
from app.modules.organizations.models import Organization


def seed(db, currency, status=InvoiceStatus.SENT, total="1000"):
    tag = uuid.uuid4().hex[:8]
    org = Organization(organization_name=f"B3 {tag}", organization_code=f"B3{tag}"[:20])
    db.add(org)
    db.flush()
    cust = BillingCustomer(organization_id=org.id, customer_code=f"C{tag}", company_name="B3", display_name="B3", currency=currency)
    db.add(cust)
    db.flush()
    inv = Invoice(organization_id=org.id, customer_id=cust.id, invoice_number=f"INV-{tag}", status=status,
                  total_amount=Decimal(total), balance_due=Decimal(total), paid_amount=Decimal("0"), currency=currency,
                  issue_date=date.today(), due_date=date.today())
    db.add(inv)
    db.flush()
    db.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description="S", quantity=Decimal("1"),
                       unit_price=Decimal(total), total=Decimal(total)))
    db.commit()
    return org, cust, inv


def _422(excinfo, needle):
    assert excinfo.value.status_code == 422 and needle in str(excinfo.value.detail if hasattr(excinfo.value, "detail") else excinfo.value)


CASES = [("JPY", "10.5", "whole number for JPY"), ("KWD", "10.1234", "at most 3 decimal places for KWD")]
FINE = [("JPY", "10"), ("KWD", "10.123")]


# -- credit-note apply -----------------------------------------------------------

def _credit_note(db, org, cust, inv, currency):
    cn = CreditNote(organization_id=org.id, customer_id=cust.id, invoice_id=inv.id, credit_note_number=f"CN-{uuid.uuid4().hex[:6]}",
                    credit_note_type=CreditNoteType.ADJUSTMENT, status=CreditNoteStatus.ISSUED, total_amount=Decimal("500"),
                    remaining_amount=Decimal("500"), currency=currency, issue_date=date.today())
    db.add(cn)
    db.commit()
    return cn


@pytest.mark.parametrize("currency,amount,needle", CASES)
def test_credit_note_apply_refuses_too_many_decimals(db_session, currency, amount, needle):
    org, cust, inv = seed(db_session, currency)
    cn = _credit_note(db_session, org, cust, inv, currency)
    with pytest.raises(ZoikoException) as e:
        CreditNoteService(db_session).apply_to_invoice(cn.id, org.id, inv.id, Decimal(amount), None)
    _422(e, needle)
    db_session.expire_all()
    assert db_session.get(CreditNote, cn.id).remaining_amount == Decimal("500")


@pytest.mark.parametrize("currency,amount", FINE)
def test_credit_note_apply_accepts_the_currencys_own_decimals(db_session, currency, amount):
    org, cust, inv = seed(db_session, currency)
    cn = _credit_note(db_session, org, cust, inv, currency)
    CreditNoteService(db_session).apply_to_invoice(cn.id, org.id, inv.id, Decimal(amount), None)
    db_session.expire_all()
    assert db_session.get(CreditNote, cn.id).remaining_amount == Decimal("500") - Decimal(amount)


# -- promise to pay and collections ----------------------------------------------

@pytest.mark.parametrize("currency,amount,needle", CASES)
def test_promise_to_pay_refuses_too_many_decimals(db_session, currency, amount, needle):
    org, cust, inv = seed(db_session, currency)
    with pytest.raises(ZoikoException) as e:
        PromiseToPayService(db_session).create_promise(org.id, None, cust.id, invoice_id=inv.id,
                                                       promise_amount=Decimal(amount), promise_date=date.today() + timedelta(days=5))
    _422(e, needle)


@pytest.mark.parametrize("currency,amount", FINE)
def test_promise_to_pay_accepts_the_currencys_own_decimals(db_session, currency, amount):
    org, cust, inv = seed(db_session, currency)
    p = PromiseToPayService(db_session).create_promise(org.id, None, cust.id, invoice_id=inv.id,
                                                       promise_amount=Decimal(amount), promise_date=date.today() + timedelta(days=5))
    assert p.promise_amount == Decimal(amount)


def _case(db, org, cust, inv):
    case = CollectionsCase(organization_id=org.id, customer_id=cust.id, invoice_id=inv.id, case_number=f"COL-{uuid.uuid4().hex[:6]}",
                           status=CollectionsStatus.OPEN, total_outstanding=Decimal("1000"), amount_collected=Decimal("0"), days_overdue=10)
    db.add(case)
    db.commit()
    return case


@pytest.mark.parametrize("currency,amount,needle", CASES)
def test_collections_resolve_and_update_refuse_too_many_decimals(db_session, currency, amount, needle):
    org, cust, inv = seed(db_session, currency)
    case = _case(db_session, org, cust, inv)
    svc = CollectionService(db_session)
    with pytest.raises(ZoikoException) as e:
        svc.resolve_case(case.id, org.id, "paid", None, amount_collected=Decimal(amount))
    _422(e, needle)
    with pytest.raises(ZoikoException):
        svc.update_case(case.id, org.id, None, amount_collected=Decimal(amount))
    db_session.expire_all()
    assert db_session.get(CollectionsCase, case.id).status == CollectionsStatus.OPEN        # nothing changed


@pytest.mark.parametrize("currency,amount", FINE)
def test_collections_resolve_accepts_the_currencys_own_decimals(db_session, currency, amount):
    org, cust, inv = seed(db_session, currency)
    case = _case(db_session, org, cust, inv)
    CollectionService(db_session).resolve_case(case.id, org.id, "paid", None, amount_collected=Decimal(amount))
    db_session.expire_all()
    assert db_session.get(CollectionsCase, case.id).amount_collected == Decimal(amount)


# -- invoice shipping and round-off ----------------------------------------------

@pytest.mark.parametrize("field", ["round_off", "shipping_amount"])
@pytest.mark.parametrize("currency,amount,needle", CASES)
def test_invoice_shipping_and_round_off_refuse_too_many_decimals(db_session, field, currency, amount, needle):
    org, cust, inv = seed(db_session, currency, status=InvoiceStatus.DRAFT)
    with pytest.raises(ZoikoException) as e:
        InvoiceService(db_session).update_invoice(inv.id, org.id, None, **{field: Decimal(amount)})
    _422(e, needle)


@pytest.mark.parametrize("currency,amount", FINE)
def test_invoice_round_off_accepts_the_currencys_own_decimals(db_session, currency, amount):
    org, cust, inv = seed(db_session, currency, status=InvoiceStatus.DRAFT)
    InvoiceService(db_session).update_invoice(inv.id, org.id, None, round_off=Decimal(amount))
    db_session.expire_all()
    assert db_session.get(Invoice, inv.id).round_off == Decimal(amount)


# -- plan prices (super admin) ---------------------------------------------------

def _plan(currency, price):
    from app.modules.commercial.schemas import CommercialPlanCreate

    return CommercialPlanCreate(plan_code="P", plan_name="P", currency=currency, price_amount=price)


@pytest.mark.parametrize("currency,price,needle", [("JPY", "10.5", "whole number for JPY"), ("KWD", "10.123", "at most 2 decimal places"),
                                                   ("USD", "10.555", "at most 2 decimal places")])
def test_plan_price_must_fit_its_currency(currency, price, needle):
    with pytest.raises(ValidationError) as e:
        _plan(currency, price)
    assert needle in str(e.value)


@pytest.mark.parametrize("currency,price", [("JPY", "1500"), ("KWD", "10.12"), ("USD", "49.99"), (None, "49.99"), ("USD", None)])
def test_plan_price_that_fits_is_accepted(currency, price):
    assert _plan(currency, price).price_amount is None if price is None else _plan(currency, price)


def test_the_service_checks_the_stored_currency_when_only_the_price_changes(db_session):
    from app.modules.commercial.models import CommercialPlan
    from app.modules.commercial.service import CommercialPlanService

    plan = CommercialPlan(plan_code="JP", plan_name="JP", status="active", currency="JPY", price_amount=Decimal("1500"))
    db_session.add(plan)
    db_session.commit()
    svc = CommercialPlanService(db_session)
    with pytest.raises(ZoikoException) as e:
        svc.update_plan(plan, price_amount=Decimal("1500.50"), actor_id=None)
    assert e.value.status_code == 422
    with pytest.raises(ZoikoException):
        svc.update_plan(plan, currency="JPY", price_amount=Decimal("10.5"), actor_id=None)
    svc.update_plan(plan, price_amount=Decimal("1600"), actor_id=None)
    assert plan.price_amount == Decimal("1600")
