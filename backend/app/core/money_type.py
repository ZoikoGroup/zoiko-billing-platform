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
