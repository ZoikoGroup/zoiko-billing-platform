"""
modules/billing/utils/validators.py
------------------------------------
Shared Pydantic field-validation logic for the billing schemas.

Each of these was previously copy-pasted verbatim across multiple *Create/
*Update schemas in schemas.py (e.g. CustomerCreate and CustomerUpdate each
had their own byte-identical validate_email/validate_phone/... methods).
Consolidated here so there's one implementation to read and change.

These are plain functions, not decorated validators — each schema still
declares its own `@field_validator(...)` with its own field name(s)/mode,
and the method body simply delegates to the matching function below. That
keeps every schema's validator registration (field names, mode="before",
error format) exactly as it was before consolidation.
"""

import re
from decimal import Decimal
from typing import Optional, Set

from app.core.phone_rules import validate_phone
from app.modules.billing.utils.currency_utils import VALID_CURRENCY_CODES

# Currency codes accepted by the Customer/PriceList/PriceListItem/PricingRule/
# Discount/CurrencyPricing `currency` field validators. This used to be a
# hand-maintained set that had silently diverged from the `CurrencyCode`
# enum (models.py) -- e.g. it rejected SAR/QAR/KWD/NGN/PKR/BDT/LKR/NPR/BHD/OMR
# even though those are fully supported currencies elsewhere (symbol +
# decimal-digit mapping in currency_utils.py, selectable as an org's base
# currency). The frontend's currency picker offered those codes, so any
# customer/product/price-list created with one of them failed validation --
# a real production bug, not an intentional restriction. Now a strict
# superset of the extra legacy codes this set has always accepted (PLN/CZK/
# HUF/RON/BGN/HRK/RUB/TRY/IDR/PHP/VND/TWD) union'd with the canonical
# CurrencyCode enum, so nothing previously valid stops being valid, and
# every currency the platform actually supports elsewhere is accepted here
# too.
LEGACY_SCHEMA_CURRENCY_CODES = {
    "USD", "EUR", "GBP", "INR", "AED", "SGD", "AUD", "CAD", "CHF", "JPY",
    "CNY", "HKD", "NZD", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "RON",
    "BGN", "HRK", "RUB", "TRY", "ZAR", "BRL", "MXN", "THB", "MYR", "IDR",
    "PHP", "VND", "KRW", "TWD",
} | VALID_CURRENCY_CODES

# Ceiling for a single monetary input field. The billing module's money
# columns are Numeric(14,2) / Numeric(16,4) — both cap the integer part at 12
# digits regardless of decimal scale — so any value at or below this is
# guaranteed to fit in either column type. Without this, an oversized amount
# fails as an unhandled DB error at commit instead of a clean 422 at the API
# boundary.
MAX_MONEY_AMOUNT = Decimal("999999999999.99")


def validate_email_format(v: Optional[str]) -> Optional[str]:
    if v is None or v.strip() == "":
        return None
    if not re.match(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$", v.strip()):
        raise ValueError("Invalid email format")
    return v.strip().lower()


def validate_phone_format(v: Optional[str]) -> Optional[str]:
    if v is None or v.strip() == "":
        return None
    return re.sub(r"[\s\-().]", "", validate_phone(v))


def validate_website_format(v: Optional[str]) -> Optional[str]:
    if v is None or v.strip() == "":
        return None
    if not re.match(r"^https?://[\w\-]+(\.[\w\-]+)+(/[\w\-./?#&%=]*)?$", v.strip()):
        raise ValueError("Invalid website URL (must start with http:// or https://)")
    return v.strip()


def validate_gst_format(v: Optional[str]) -> Optional[str]:
    if v is None or v.strip() == "":
        return None
    gst = v.strip().upper()
    if not re.match(r"^\d{2}[A-Z]{5}\d{4}[A-Z]{1}[A-Z\d]{1}[Z]{1}[A-Z\d]{1}$", gst):
        raise ValueError("Invalid GSTIN format (expected: 2 digits + 5 letters + 4 digits + 1 letter + Z + 1 alphanumeric)")
    state_code = gst[:2]
    valid_states = {"01","02","03","04","05","06","07","08","09","10","11","12","13","14","15","16","17","18","19","20","21","22","23","24","25","26","27","28","29","30","31","32","33","34","35","36","37","38"}
    if state_code not in valid_states:
        raise ValueError(f"Invalid GSTIN state code: {state_code}")
    pan_in_gst = gst[2:12]
    if not re.match(r"^[A-Z]{5}\d{4}[A-Z]$", pan_in_gst):
        raise ValueError("GSTIN contains invalid PAN portion")
    return gst


def validate_vat_format(v: Optional[str]) -> Optional[str]:
    if v is None or v.strip() == "":
        return None
    vat = v.strip()
    if len(vat) < 4 or len(vat) > 20:
        raise ValueError("VAT number length must be 4-20 characters")
    return vat


def validate_uk_vat_number(v: Optional[str], country_code: Optional[str]) -> Optional[str]:
    """Format check of a customer's UK VAT number: 9 digits, or 12 for a branch, with or without GB (XI in Northern
    Ireland); GD or HA and 3 digits for a government department or health authority. Checked when the number starts with
    GB or XI, or has no country letters and the customer is in the UK. Any other number is returned unchanged. A number
    that passes is not verified with HMRC."""
    vat = validate_vat_format(v)
    if vat is None:
        return None
    compact = re.sub(r"[\s.\-]", "", vat).upper()
    prefixed = compact[:2] in ("GB", "XI")
    if not prefixed and not (country_code == "GB" and compact[:1].isdigit()):
        return vat
    if not re.fullmatch(r"\d{9}(\d{3})?|(GD|HA)\d{3}", compact[2:] if prefixed else compact):
        raise ValueError("A UK VAT registration number is 9 digits (or 12 for a group branch), optionally starting with GB. "
                         "Check the customer's VAT number and try again.")
    return vat


def validate_pan_format(v: Optional[str]) -> Optional[str]:
    if v is None or v.strip() == "":
        return None
    pan = v.strip().upper()
    if not re.match(r"^[A-Z]{5}\d{4}[A-Z]{1}$", pan):
        raise ValueError("Invalid PAN format (expected: 5 letters + 4 digits + 1 letter)")
    return pan


def validate_currency_format(v: Optional[str], valid_currencies: Set[str] = LEGACY_SCHEMA_CURRENCY_CODES) -> Optional[str]:
    """Optional currency check: blank/None passes through as None."""
    if v is None or (isinstance(v, str) and v.strip() == ""):
        return None
    currency = v.strip().upper()
    if currency not in valid_currencies:
        raise ValueError(f"Unsupported currency code: {currency}")
    return currency


def validate_country_code_format(v: Optional[str]) -> Optional[str]:
    """Optional country check: blank/None passes through as None. Accepts
    either a 2-letter ISO code or a recognized country name (same resolver
    the bulk tax-rate importer already uses) and normalizes to the 2-letter
    code either way."""
    if v is None or (isinstance(v, str) and v.strip() == ""):
        return None
    from app.modules.auth.country_currency import resolve_country_code

    resolved = resolve_country_code(v.strip())
    if not resolved:
        raise ValueError(f"Country '{v.strip()}' is not recognized. Use a valid name or 2-letter ISO code.")
    return resolved


def validate_code_required(v: str) -> str:
    if v is None or v.strip() == "":
        raise ValueError("Code cannot be empty")
    return v.strip().upper()


def validate_code_optional(v: Optional[str]) -> Optional[str]:
    if v is None or v.strip() == "":
        return None
    return v.strip().upper()


def validate_effective_date_range(effective_from, effective_to) -> None:
    """Raise unless effective_to is on/after effective_from (either side may be None)."""
    if effective_from is not None and effective_to is not None and effective_to < effective_from:
        raise ValueError("effective_to must be greater than or equal to effective_from")


def validate_validity_date_range(valid_from, valid_to) -> None:
    """Raise unless valid_to is strictly after valid_from (either side may be None)."""
    if valid_from is not None and valid_to is not None and valid_to <= valid_from:
        raise ValueError("valid_to must be greater than valid_from")


# ---------------------------------------------------------------------------
# Emoji in name fields (BUG-14)
# ---------------------------------------------------------------------------
# Python's `re` has no \p{Extended_Pictographic}, so the emoji blocks are
# listed explicitly. Mirrors frontend/src/utils/text-validation.js. Only
# pictographs, flags (regional indicators), skin-tone modifiers, keycaps and
# the emoji presentation selector (U+FE0F) count; letters of any script
# (Devanagari, CJK, accented Latin, ...) and business punctuation are
# untouched, as are the plain text marks (c) (R) TM, which appear in real
# company names. A zero-width joiner only matters inside an emoji sequence,
# whose pictographs are already caught, and Indic scripts use it on its own.
_EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"  # cards, enclosed alnum suppl. (incl. regional-indicator flags), pictographs, emoticons, transport, skin tones
    "\U0001FC00-\U0001FFFD"  # reserved Extended_Pictographic range
    "\u2600-\u27BF"          # misc symbols + dingbats (sun, hearts, check marks)
    "\u2B00-\u2BFF"          # arrows/stars/squares (e.g. U+2B50 star)
    "\u2300-\u23FF"          # misc technical (watch, hourglass, play buttons)
    "\u203C\u2049\u2139\u2194-\u2199\u21A9\u21AA\u24C2\u25AA\u25AB\u25B6\u25C0\u25FB-\u25FE"
    "\u3030\u303D\u3297\u3299"
    "\uFE0F\u20E3"           # emoji presentation selector, combining keycap
    "\U000E0020-\U000E007F"  # tag characters (subdivision flags)
    "]"
)


def contains_emoji(v: Optional[str]) -> bool:
    if not v:
        return False
    return _EMOJI_RE.search(v) is not None


def validate_name_no_emoji(v: Optional[str], label: str) -> Optional[str]:
    """Reject emoji in a name-like field; returns the value unchanged."""
    if isinstance(v, str) and contains_emoji(v):
        raise ValueError(f"{label} can't contain emojis")
    return v


# Products sold through a plan or a meter may leave the catalog price at 0: the
# plan or the meter's rate is what the customer pays. Everything else needs one.
PLAN_PRICED_PRODUCT_TYPES = {"subscription", "usage"}
MAX_PRODUCT_PRICE = Decimal("999999999999.99")


def product_price_problem(product_type, price) -> Optional[str]:
    """Why this catalog price can't be saved, or None (BUG-47)."""
    kind = getattr(product_type, "value", product_type) or "service"
    if str(kind).lower() in PLAN_PRICED_PRODUCT_TYPES:
        return None
    if price is None or Decimal(str(price)) <= 0:
        return "Price must be greater than 0."
    return None
