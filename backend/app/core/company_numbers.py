"""Item 381: the one check of a tax or company number, for every place that saves one. The pages show the same messages from
frontend/src/utils/companyNumbers.js; tests/test_company_numbers_381.py and companyNumbers.test.js run the same list of numbers.

A format check only: a number that passes is not verified with HMRC, the ABR or the GST portal. A number is checked when it is
added or changed, never when a form sends back the one already saved.

Rules: UK VAT, HMRC's modulus 97 (weights 8 to 2) and its 9755 variant; ABN, modulus 89 (ABR); GSTIN, modulus 36
(india_gst.py). UK company numbers: Companies House, 8 characters."""
import re
import unicodedata
from typing import Optional

#: Right in shape, and used in our examples, demos and drills. Only a test organization may save them.
TEST_NUMBERS = {"GB": {"GB123456789", "GB987654321"}, "AU": {"80000000001"}, "IN": {"29ABCDE1234F1Z5"}}
TEST_REFUSED = "This is a test number. Only a test organisation can use it. Enter the company's own number."

# What Companies House puts before the 6 digits: Scotland, Northern Ireland, partnerships, overseas companies and the rest.
UK_COMPANY_PREFIXES = ("SC", "NI", "OC", "SO", "NC", "OE", "FC", "SF", "NF", "BR", "LP", "SL", "NL", "GE", "GN", "GS", "IP", "SP",
                       "NP", "RS", "SR", "NR", "NO", "RC", "SZ", "NZ", "CE", "CS", "AC", "SA", "NA", "IC", "SI", "PC", "ES", "SE", "R0")
_UK_COMPANY = re.compile(r"\d{8}|(%s)\d{6}" % "|".join(UK_COMPANY_PREFIXES), re.ASCII)


def _digits(text: str) -> bool:
    return text.isascii() and text.isdigit()


def uk_vat_digits_ok(nine: str) -> bool:
    total = sum(int(d) * w for d, w in zip(nine, range(8, 1, -1))) + int(nine[7:])
    return nine[:7] != "0000000" and (total % 97 == 0 or (total + 55) % 97 == 0)


def _uk_vat(text: str) -> tuple:
    prefix, bare = (text[:2], text[2:]) if text[:2] in ("GB", "XI") else ("GB", text)
    clean = prefix + bare
    if re.fullmatch(r"(GD|HA)\d{3}", bare, re.ASCII):
        return clean, ""
    if not _digits(bare):
        return clean, "A UK VAT number is GB followed by 9 digits."
    if len(bare) not in (9, 12):
        return clean, f"A UK VAT number is GB followed by 9 digits (12 for a branch). This one has {len(bare)}."
    if clean not in TEST_NUMBERS["GB"] and not uk_vat_digits_ok(bare[:9]):
        return clean, "This isn't a valid UK VAT number: its check digits don't match. A digit is probably mistyped."
    return clean, ""


def _abn(text: str) -> tuple:
    from app.modules.tax.verification_services import check_abn

    clean = text[3:] if text.startswith("ABN") else text
    if not _digits(clean):
        return clean, "An ABN is 11 digits."
    if len(clean) != 11:
        return clean, f"An ABN is 11 digits. This one has {len(clean)}."
    return clean, "" if check_abn(clean) else "This isn't a valid ABN: its check digits don't match. A digit is probably mistyped."


def _plain(value: Optional[str]) -> str:
    text = unicodedata.normalize("NFD", str(value or "")).lower().replace("&", "and")
    return "".join(c for c in text if c.isalnum() and c.isascii())


def gst_state(value: Optional[str]) -> Optional[str]:
    """The GST State code of "IN-MH", "MH" or "Maharashtra"; None when it isn't a State."""
    from app.modules.tax.india_gst import STATES, state_code

    if not value:
        return None
    return state_code(value) or next((k for k, v in STATES.items() if _plain(v[1]) == _plain(value)), None)


_GSTIN_WORDS = {
    "GSTIN_SYNTAX": "A GSTIN is a 2-digit State code, a 10-character PAN, an entity number, Z and a check character.",
    "GSTIN_STATE_CODE": "The first two digits of a GSTIN are its State code, and this isn't one.",
    "GSTIN_CHECKSUM": "This isn't a valid GSTIN: its last character doesn't match. A character is probably mistyped.",
}


def _gstin(text: str, state: Optional[str]) -> tuple:
    from app.modules.tax.india_gst import STATES, check_gstin

    if len(text) != 15:
        return text, f"A GSTIN has 15 characters. This one has {len(text)}."
    found = check_gstin(text)
    if not found.ok and text not in TEST_NUMBERS["IN"]:
        return text, _GSTIN_WORDS[found.reason]
    own, want = text[:2], gst_state(state)
    if want and own in STATES and own != want:
        return text, f"This GSTIN is for {STATES[own][1]} ({own}), but the State here is {STATES[want][1]} ({want})."
    return text, ""


def _compact(value) -> str:
    return re.sub(r"[\s.\-]", "", str(value or "")).upper()


def tax_number(value: Optional[str], country: Optional[str], *, test_organization: bool = False, state: Optional[str] = None) -> tuple:
    """(the number without spaces, "" or why it can't be saved). `country` is the 2-letter code; a number of a country we have
    no rule for comes back as it was typed."""
    text = _compact(value)
    if not text or country not in TEST_NUMBERS:
        return str(value or "").strip(), ""
    clean, problem = _uk_vat(text) if country == "GB" else _abn(text) if country == "AU" else _gstin(text, state)
    if not problem and clean in TEST_NUMBERS[country] and not test_organization:
        problem = TEST_REFUSED
    return clean, problem


def company_number(value: Optional[str], country: Optional[str]) -> tuple:
    """The same for the company registration number: checked for the UK only (Companies House)."""
    text = _compact(value)
    if not text or country != "GB":
        return str(value or "").strip(), ""
    if _UK_COMPANY.fullmatch(text):
        return text, ""
    rule = "A UK company number has 8 characters: 8 digits, or 2 letters such as SC or NI and 6 digits."
    return text, rule if len(text) == 8 else f"{rule} This one has {len(text)}."


# ── for the services ────────────────────────────────────────────────────────────────────────────────────────────────

def has_test_classification(db, organization_id: Optional[int]) -> bool:
    """Sandbox, Demo and QA Automation organizations. Internal and Pilot ones are real companies. A sign-up is always real.

    The one rule for both: who may use test numbers, and whose invoices carry the test banner."""
    from app.modules.commercial.enums import BillingClassification as C
    from app.modules.organizations.models import Organization

    if db is None or organization_id is None:
        return False
    found = db.query(Organization.billing_classification).filter(Organization.id == organization_id).scalar()
    return found in (C.SANDBOX, C.DEMO, C.QA_AUTOMATION)


def is_test_organization(db, organization_id: Optional[int]) -> bool:
    """May this organization save official test numbers?"""
    return has_test_classification(db, organization_id)


def country_code(value: Optional[str]) -> Optional[str]:
    from app.modules.auth.country_currency import resolve_country_code

    return resolve_country_code(value) if value else None


def checked(db, organization_id: Optional[int], value: Optional[str], country: Optional[str], *, old: Optional[str] = None,
            state: Optional[str] = None, company: bool = False) -> Optional[str]:
    """The number to save. Refuses a wrong one with a plain 400; the number already saved always passes."""
    from app.core.exceptions import BadRequestException

    if not _compact(value):
        return value
    if old and _compact(value) == _compact(old):
        return old
    code = country_code(country)
    clean, problem = (company_number(value, code) if company else
                      tax_number(value, code, state=state, test_organization=is_test_organization(db, organization_id)))
    if problem:
        raise BadRequestException(problem)
    return clean


_TYPES = {"GB": ("VAT",), "AU": ("ABN", "GST"), "IN": ("GST",)}


def type_is_checked(id_type: Optional[str], country: Optional[str]) -> bool:
    """A number with a type of its own (PAN, TIN, UTR, ACN and so on) isn't a VAT number, an ABN or a GSTIN."""
    text = str(id_type or "").upper()
    return not text or any(word in text for word in _TYPES.get(country or "", ())) or text in ("TAX ID", "TAX_ID")
