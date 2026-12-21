"""
modules/commercial/plan_limits.py
---------------------------------
Allowed ranges for a commercial plan's price and limits — one place, shared
by every schema that carries them (plan create/update, plan-version
create/update). The frontend mirrors these in
frontend/src/modules/super-admin/planLimits.js; keep the two in step.

Every field stays optional: blank (None) still means "not set until an
approved catalogue supplies it". These validators only reject values that
are present but nonsensical (negative, absurdly large, too many decimals,
fractional user counts).

Column fit: price_amount is Numeric(14, 2) (max 999,999,999,999.99), and
max_users / max_storage_gb are Integer (max 2,147,483,647) — every bound
below fits well inside those columns.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Optional

from pydantic import BeforeValidator

PLAN_PRICE_MIN = Decimal("0")
PLAN_PRICE_MAX = Decimal("1000000")  # per billing interval
PLAN_PRICE_DECIMAL_PLACES = 2

PLAN_MAX_USERS_MIN = 1
PLAN_MAX_USERS_MAX = 100_000

PLAN_MAX_STORAGE_GB_MIN = 1
PLAN_MAX_STORAGE_GB_MAX = 100_000  # 100 TB


def _fmt(n) -> str:
    return f"{n:,}"


def validate_plan_price(value: Any) -> Optional[Decimal]:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    message = (
        f"Price must be between {_fmt(PLAN_PRICE_MIN)} and {_fmt(PLAN_PRICE_MAX)} "
        f"with at most {PLAN_PRICE_DECIMAL_PLACES} decimal places."
    )
    if isinstance(value, bool):
        raise ValueError(message)
    try:
        amount = Decimal(str(value).strip()) if not isinstance(value, Decimal) else value
    except (InvalidOperation, ValueError):
        raise ValueError(message)
    if not amount.is_finite():
        raise ValueError(message)
    if amount < PLAN_PRICE_MIN or amount > PLAN_PRICE_MAX:
        raise ValueError(f"Price must be between {_fmt(PLAN_PRICE_MIN)} and {_fmt(PLAN_PRICE_MAX)}.")
    quantum = Decimal(1).scaleb(-PLAN_PRICE_DECIMAL_PLACES)
    if amount != amount.quantize(quantum):
        raise ValueError(f"Price can have at most {PLAN_PRICE_DECIMAL_PLACES} decimal places.")
    return amount.quantize(quantum)


def price_decimals_allowed(currency: Optional[str]) -> int:
    """Decimals a plan price may carry in `currency`: the currency's own (JPY 0, KWD 3), but never more than the
    stored column holds (Numeric(14, 2) = 2). No currency given: the column's 2."""
    from app.modules.billing.utils.currency_utils import get_currency_decimal_digits

    if not (currency or "").strip():
        return PLAN_PRICE_DECIMAL_PLACES
    return min(get_currency_decimal_digits(currency), PLAN_PRICE_DECIMAL_PLACES)


def check_price_matches_currency(price: Optional[Decimal], currency: Optional[str]) -> None:
    """Next batch (B3): a price with more decimals than its currency allows is refused (422 through pydantic) instead
    of being stored rounded. Blank price or blank currency is left alone."""
    if price is None:
        return
    allowed = price_decimals_allowed(currency)
    found = max(0, -Decimal(price).normalize().as_tuple().exponent)
    if found <= allowed:
        return
    cur = (currency or "").strip().upper()
    where = f" for {cur}" if cur else ""
    if allowed == 0:
        raise ValueError(f"Price must be a whole number{where}.")
    raise ValueError(f"Price can have at most {allowed} decimal place{'' if allowed == 1 else 's'}{where}.")


def _whole_number(value: Any, label: str, lo: int, hi: int) -> Optional[int]:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    message = f"{label} must be a whole number between {_fmt(lo)} and {_fmt(hi)}."
    if isinstance(value, bool):
        raise ValueError(message)
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(message)
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError(message)
    as_int = int(number)
    if as_int < lo or as_int > hi:
        raise ValueError(message)
    return as_int


def validate_plan_max_users(value: Any) -> Optional[int]:
    return _whole_number(value, "Max users", PLAN_MAX_USERS_MIN, PLAN_MAX_USERS_MAX)


def validate_plan_max_storage_gb(value: Any) -> Optional[int]:
    return _whole_number(value, "Max storage (GB)", PLAN_MAX_STORAGE_GB_MIN, PLAN_MAX_STORAGE_GB_MAX)


# Drop-in field types. BeforeValidator runs ahead of pydantic's own
# int/Decimal coercion, so a fractional user count gets our message instead
# of pydantic's generic "got a number with a fractional part".
PlanPrice = Annotated[Optional[Decimal], BeforeValidator(validate_plan_price)]
PlanMaxUsers = Annotated[Optional[int], BeforeValidator(validate_plan_max_users)]
PlanMaxStorageGb = Annotated[Optional[int], BeforeValidator(validate_plan_max_storage_gb)]
