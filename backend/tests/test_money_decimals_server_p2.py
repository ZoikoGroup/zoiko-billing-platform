"""Part 2 follow-up: the API refuses (422) a money amount with more decimals than its currency allows.

Payment amount, gateway fee, allocation amount and the flat penalty used to be stored as sent (the Money column holds
3 decimals whatever the currency). The other Part 2 fields are rounded half-up at write time by the models' own
listener (customer credit limit, contract / quotation / subscription values), pinned here for JPY and KWD.
Synthetic data only."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import ZoikoException
from app.modules.billing.models import BillingCustomer
from app.modules.billing.services.payment_service import PaymentService
from app.modules.billing.services.settings_service import BillingConfigurationService as SettingsService
from app.modules.billing.utils.currency_utils import amount_decimals_message, check_amount_decimals
from tests.test_stripe_plane2_gap1 import _customer, _invoice, _org, db  # noqa: F401  (fixture + seed helpers)


def _seed(db, currency):
    _org(db, 1)
    cust = _customer(db, 1, 1)
    cust.currency = currency
    db.commit()
    return cust


def _record(db, amount, currency, **extra):
    return PaymentService(db).record_payment(
        organization_id=1, customer_id=1, payment_number=None, amount=Decimal(str(amount)),
        payment_date=date.today(), created_by=1, currency=currency, **extra,
    )


def _refused(call, text):
    with pytest.raises(ZoikoException) as err:
        call()
    assert err.value.status_code == 422
    assert text in err.value.message


# -- the helper -------------------------------------------------------------

def test_helper_wording_matches_the_screens():
    assert amount_decimals_message("100.5", "JPY", "Amount") == "Amount must be a whole number for JPY."
    assert amount_decimals_message("10.1234", "KWD", "Amount") == "Amount can have at most 3 decimal places for KWD."
    assert amount_decimals_message("10.123", "GBP", "Fee") == "Fee can have at most 2 decimal places for GBP."
    assert amount_decimals_message("10.00", "GBP") is None          # trailing zeros are not extra decimals
    assert amount_decimals_message("", "JPY") is None and amount_decimals_message(None, "JPY") is None
    check_amount_decimals("100", "JPY")


# -- payment amount / gateway fee -------------------------------------------

def test_payment_amount_with_extra_decimals_is_refused_for_jpy_and_kwd(db):
    _seed(db, "JPY")
    _refused(lambda: _record(db, "100.5", "JPY"), "whole number for JPY")
    _refused(lambda: _record(db, "10.1234", "KWD"), "at most 3 decimal places for KWD")
    _refused(lambda: _record(db, "10.001", "GBP"), "at most 2 decimal places for GBP")


def test_payment_gateway_fee_with_extra_decimals_is_refused(db):
    _seed(db, "JPY")
    _refused(lambda: _record(db, "1000", "JPY", gateway_fee=Decimal("1.5")), "Gateway fee must be a whole number")
    _refused(lambda: _record(db, "10", "KWD", gateway_fee=Decimal("0.0001")), "Gateway fee can have at most 3")


def test_a_payment_that_fits_the_currency_is_recorded(db):
    _seed(db, "JPY")
    assert _record(db, "100", "JPY", gateway_fee=Decimal("3")).amount == Decimal("100")
    assert _record(db, "10.123", "KWD").amount == Decimal("10.123")


# -- allocation amount -------------------------------------------------------

def test_allocation_amount_with_extra_decimals_is_refused(db):
    _seed(db, "JPY")
    _invoice(db, 1, 1, 1, total=1000, currency="JPY")
    pay = _record(db, "1000", "JPY")
    _refused(lambda: PaymentService(db).allocate_payment(pay.id, 1, 1, Decimal("10.5"), 1),
             "Allocation amount must be a whole number for JPY")


def test_allocation_amount_that_fits_is_allocated(db):
    _seed(db, "JPY")
    _invoice(db, 1, 1, 1, total=1000, currency="JPY")
    pay = _record(db, "1000", "JPY")
    assert PaymentService(db).allocate_payment(pay.id, 1, 1, Decimal("400"), 1).amount == Decimal("400")


# -- flat penalty (settings) -------------------------------------------------

def test_flat_penalty_with_extra_decimals_is_refused_but_percentage_is_not(db):
    _org(db, 1)
    svc = SettingsService(db)
    _refused(lambda: svc.update_configuration(1, 1, base_currency="JPY",
                                              penalty_settings={"type": "flat", "value": "1.5", "max_cap": None}),
             "Flat penalty must be a whole number for JPY")
    _refused(lambda: svc.update_configuration(1, 1, base_currency="KWD",
                                              penalty_settings={"type": "flat", "value": "1.2345", "max_cap": None}),
             "at most 3 decimal places for KWD")
    svc.update_configuration(1, 1, base_currency="JPY", penalty_settings={"type": "percentage", "value": "1.5", "max_cap": None})
    svc.update_configuration(1, 1, base_currency="KWD", penalty_settings={"type": "flat", "value": "1.234", "max_cap": None})


# -- rounded at write time by the models' listener (no change) ---------------

@pytest.mark.parametrize("currency,sent,stored", [("JPY", "100.5", "101"), ("KWD", "10.12345", "10.123"), ("GBP", "10.005", "10.01")])
def test_customer_credit_limit_is_rounded_half_up_to_the_currency(db, currency, sent, stored):
    _org(db, 1)
    db.add(BillingCustomer(id=1, organization_id=1, customer_code="C1", company_name="Co", display_name="Co",
                           currency=currency, credit_limit=Decimal(sent)))
    db.commit()
    assert db.query(BillingCustomer).one().credit_limit == Decimal(stored)
