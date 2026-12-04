"""app/core/money_type.py
------------------------
P2-5: money column type with room for 3 decimals (KWD, BHD, OMR, JOD, TND) that reads back exactly as the old
NUMERIC(14,2) did for every value that has at most 2 decimals.

Storage is NUMERIC(precision, 3). On read, a value whose third decimal is zero is returned at 2 decimals
(Decimal("120.000") -> Decimal("120.00")), so a tenant that only uses 2-decimal currencies sees the same
strings, JSON and PDFs as before the widening. A value with a real third decimal keeps it. Arithmetic is
unaffected (120.00 == 120.000).
"""
from decimal import Decimal

from sqlalchemy import Numeric
from sqlalchemy.types import TypeDecorator

_TWO = Decimal("0.01")


class Money(TypeDecorator):
    impl = Numeric
    cache_ok = True

    def __init__(self, precision: int = 15, scale: int = 3):
        super().__init__(precision, scale, asdecimal=True)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        d = value if isinstance(value, Decimal) else Decimal(str(value))
        try:
            two = d.quantize(_TWO)
        except Exception:                                   # noqa: BLE001  (out of range: leave as stored)
            return d
        return two if two == d else d


# R2-6: rounding at the write boundary for records that carry their own currency.
#
# The column now has room for 3 decimals whatever the currency, so a 2-decimal currency value that reaches the
# database unrounded (an amount typed in a form, a price taken from a pricing rule) would be stored with its
# extra digits, where NUMERIC(14,2) used to round it. For the models registered below, a before_insert /
# before_update listener rounds every Money column to the minor units of the row's own `currency` (ISO model:
# JPY 0, GBP 2, KWD 3; a row with no currency of its own is left to the services). Half-up, the billing rounding mode. A value already at the
# currency's precision is untouched, so correct code paths see no change at all.
_ROUNDED_COLUMNS: dict = {}


def register_money_rounding(*models, only=None) -> None:
    """`only`: restrict to these column keys (R2-15: BillingCustomer rounds credit_limit / credit_balance to its
    own currency, but its outstanding_balance / total_revenue / lifetime_value are in the org base currency)."""
    from sqlalchemy import event

    for model in models:
        cols = [c.key for c in model.__table__.columns if isinstance(c.type, Money)
                and (only is None or c.key in only)]
        _ROUNDED_COLUMNS[model] = cols
        event.listen(model, "before_insert", _round_money_columns)
        event.listen(model, "before_update", _round_money_columns)


def _round_money_columns(mapper, connection, target) -> None:
    from decimal import ROUND_HALF_UP

    from app.modules.billing.utils.currency_utils import get_currency_decimal_digits

    cols = _ROUNDED_COLUMNS.get(mapper.class_) or ()
    currency = getattr(target, "currency", None)
    if not currency:                                        # no own currency: the services round these rows
        return
    digits = get_currency_decimal_digits(currency)
    quantum = Decimal(1).scaleb(-digits)
    for key in cols:
        value = getattr(target, key, None)
        if value is None:
            continue
        try:
            d = value if isinstance(value, Decimal) else Decimal(str(value))
            if not d.is_finite():
                continue
            rounded = d.quantize(quantum, rounding=ROUND_HALF_UP)
        except Exception:                                   # noqa: BLE001  (leave anything odd to the database)
            continue
        if rounded != d:
            setattr(target, key, rounded)
