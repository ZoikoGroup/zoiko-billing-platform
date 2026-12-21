"""
core/phone_rules.py
-------------------
The one phone-number rule for every form and API that stores a phone (BUG-23:
the fields accepted numbers of any length, and an over-long one failed as a
database error).

  * With a country code ("+91 98765 43210", or "0091 ...") the digits after the
    code must match that country's length. Codes that are not in the table are
    held to the international limit of 15 digits in all.
  * Without a country code the number may have 7 to 12 digits.

Lengths are for subscriber numbers including area code, and are deliberately
ranges where a country mixes lengths. frontend/src/utils/phone-rules.js holds
the same table and rule; tests/test_phone_rules_bug23.py fails if they differ.
"""
import re
from typing import Optional

# calling code: (country, fewest digits, most digits)
PHONE_LENGTHS = {
    "1": ("United States / Canada", 10, 10),
    "7": ("Russia / Kazakhstan", 10, 10),
    "20": ("Egypt", 8, 10),
    "27": ("South Africa", 9, 9),
    "30": ("Greece", 10, 10),
    "31": ("Netherlands", 9, 9),
    "32": ("Belgium", 8, 9),
    "33": ("France", 9, 9),
    "34": ("Spain", 9, 9),
    "36": ("Hungary", 8, 9),
    "39": ("Italy", 6, 11),
    "40": ("Romania", 9, 9),
    "41": ("Switzerland", 9, 9),
    "43": ("Austria", 7, 13),
    "44": ("United Kingdom", 9, 10),
    "45": ("Denmark", 8, 8),
    "46": ("Sweden", 7, 10),
    "47": ("Norway", 8, 8),
    "48": ("Poland", 9, 9),
    "49": ("Germany", 6, 13),
    "51": ("Peru", 8, 9),
    "52": ("Mexico", 10, 11),
    "54": ("Argentina", 10, 11),
    "55": ("Brazil", 10, 11),
    "56": ("Chile", 9, 9),
    "57": ("Colombia", 8, 10),
    "58": ("Venezuela", 10, 10),
    "60": ("Malaysia", 8, 10),
    "61": ("Australia", 9, 9),
    "62": ("Indonesia", 7, 12),
    "63": ("Philippines", 8, 10),
    "64": ("New Zealand", 8, 10),
    "65": ("Singapore", 8, 8),
    "66": ("Thailand", 8, 9),
    "81": ("Japan", 9, 10),
    "82": ("South Korea", 8, 11),
    "84": ("Vietnam", 9, 10),
    "86": ("China", 9, 11),
    "90": ("Turkey", 10, 10),
    "91": ("India", 10, 10),
    "92": ("Pakistan", 9, 10),
    "93": ("Afghanistan", 9, 9),
    "94": ("Sri Lanka", 9, 9),
    "95": ("Myanmar", 7, 10),
    "98": ("Iran", 10, 10),
    "212": ("Morocco", 9, 9),
    "213": ("Algeria", 8, 9),
    "216": ("Tunisia", 8, 8),
    "233": ("Ghana", 9, 9),
    "234": ("Nigeria", 8, 10),
    "251": ("Ethiopia", 9, 9),
    "254": ("Kenya", 7, 9),
    "255": ("Tanzania", 9, 9),
    "256": ("Uganda", 9, 9),
    "351": ("Portugal", 9, 9),
    "353": ("Ireland", 7, 9),
    "359": ("Bulgaria", 7, 9),
    "370": ("Lithuania", 8, 8),
    "371": ("Latvia", 8, 8),
    "372": ("Estonia", 7, 8),
    "380": ("Ukraine", 9, 9),
    "385": ("Croatia", 8, 9),
    "386": ("Slovenia", 8, 8),
    "420": ("Czech Republic", 9, 9),
    "421": ("Slovakia", 9, 9),
    "852": ("Hong Kong", 8, 8),
    "880": ("Bangladesh", 8, 10),
    "886": ("Taiwan", 8, 9),
    "960": ("Maldives", 7, 7),
    "961": ("Lebanon", 7, 8),
    "962": ("Jordan", 8, 9),
    "964": ("Iraq", 8, 10),
    "965": ("Kuwait", 8, 8),
    "966": ("Saudi Arabia", 9, 9),
    "968": ("Oman", 8, 8),
    "971": ("United Arab Emirates", 8, 9),
    "972": ("Israel", 8, 9),
    "973": ("Bahrain", 8, 8),
    "974": ("Qatar", 8, 8),
    "977": ("Nepal", 8, 10),
}

INVALID_PHONE = "Enter a valid phone number with its country code, e.g. +91 98765 43210."
TOO_LONG_WITHOUT_CODE = (
    "Phone numbers without a country code can have at most 12 digits. "
    "Add the country code, e.g. +91 98765 43210."
)

_ALLOWED = re.compile(r"\+?[0-9\s().\-]+")
# Fits every phone column (the narrowest is String(30)).
_MAX_TEXT = 30


def _calling_code(digits: str) -> Optional[str]:
    for size in (3, 2, 1):
        if digits[:size] in PHONE_LENGTHS:
            return digits[:size]
    return None


def _fits(national: str, low: int, high: int) -> bool:
    # "+44 (0)20 7946 0000": the domestic 0 is commonly left in.
    return low <= len(national) <= high or (national.startswith("0") and low <= len(national) - 1 <= high)


def phone_problem(value: Optional[str]) -> Optional[str]:
    """Why this phone can't be saved, or None when it is fine (blank is fine)."""
    text = (value or "").strip()
    if not text:
        return None
    if not _ALLOWED.fullmatch(text):
        return INVALID_PHONE
    digits = re.sub(r"[^0-9]", "", text)
    international = text.startswith("+")
    if not international and digits.startswith("00"):
        international, digits = True, digits[2:]

    if not international:
        if len(digits) > 12:
            return TOO_LONG_WITHOUT_CODE
        return INVALID_PHONE if len(digits) < 7 or len(text) > _MAX_TEXT else None

    code = _calling_code(digits)
    if code:
        country, low, high = PHONE_LENGTHS[code]
        if not _fits(digits[len(code):], low, high):
            wanted = f"{low}" if low == high else f"{low} to {high}"
            return f"{country} (+{code}) phone numbers must have {wanted} digits after the country code."
    elif len(digits) > 15:
        return "Phone numbers can have at most 15 digits, including the country code."
    elif len(digits) < 7 or digits.startswith("0"):
        return INVALID_PHONE
    return INVALID_PHONE if len(text) > _MAX_TEXT else None


def validate_phone(value: Optional[str]) -> Optional[str]:
    """Pydantic helper: the trimmed phone, or ValueError. Blank passes through."""
    if not isinstance(value, str):
        return value
    problem = phone_problem(value)
    if problem:
        raise ValueError(problem)
    return value.strip()
