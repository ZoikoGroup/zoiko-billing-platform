"""One way to write a tax rate for people (24 Dec 2026): "20%", "5%", "17.5%", never "2E+1%" or "20.000000%".

Used wherever the backend turns a rate into text: the approvals inbox (and the bell built from it), check messages,
audit-log values and retroactive-analysis notes. The frontend has the same rule in src/utils/rateFormat.js."""
from decimal import Decimal, InvalidOperation
from typing import Optional


def plain_rate(value) -> Optional[str]:
    """The number without exponent or trailing zeros: Decimal("20.000000") -> "20", Decimal("17.500") -> "17.5"."""
    if value is None or value == "":
        return None
    try:
        d = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    if not d.is_finite():
        return str(value)
    text = format(d.normalize(), "f")
    return "0" if text in ("-0", "") else text


def rate_text(value, empty: str = "Not set") -> str:
    """ "20%", or `empty` when there is no rate."""
    plain = plain_rate(value)
    return f"{plain}%" if plain is not None else empty
