"""ISO 3166-2 subdivision and IANA timezone checks for seller entities and customer tax addresses.

Codes and names come from the pycountry and zoneinfo/tzdata packages, never typed in by hand. A subdivision is stored as the
ISO 3166-2 suffix (IN-TS is stored "TS"). A country with no ISO subdivision list keeps free text, at most 6 characters."""
import json
import zoneinfo
from pathlib import Path
from typing import Dict, Optional

import pycountry

from app.core.exceptions import ZoikoException

FREE_TEXT_MAX = 6
#: Postcodes and territories: a file of the program itself, read once. It holds nothing of any organization.
_POSTCODES = json.loads(Path(__file__).with_name("postcode_reference.json").read_text(encoding="utf-8"))


def subdivisions_for(country_code: str) -> Dict[str, str]:
    """{suffix: name} for the country, empty when ISO publishes no subdivisions for it."""
    out: Dict[str, str] = {}
    for s in pycountry.subdivisions.get(country_code=country_code.upper()) or []:
        out[s.code.partition("-")[2]] = s.name
    return out


def postcode_reference() -> dict:
    """The same file the screens use (frontend/src/utils/postcodeReference.json); a test checks they are identical."""
    return _POSTCODES


def external_territories() -> Dict[str, tuple]:
    """{"NF": ("Norfolk Island", "2899"), ...}: Australia's external territories (item 263). ISO lists them as countries of their
    own; a customer's address is kept as country AU with the territory in the state field."""
    return {code: tuple(v) for code, v in postcode_reference()["AU"]["territories"].items()}


def subdivision_names(country_code: str) -> Dict[str, str]:
    """The states of a customer's address with plain names ("Wales" instead of "Wales [Cymru GB-CYM]"), and Australia's
    external territories."""
    out = {code: name.partition(" [")[0] for code, name in subdivisions_for(country_code).items()}
    return {**out, **{c: n for c, (n, _) in external_territories().items()}} if (country_code or "").upper() == "AU" else out


def territory_postcode(country_code: Optional[str], subdivision: Optional[str], postal_code: Optional[str]) -> Optional[str]:
    """The postcode of a customer's address. An external territory has exactly one, and the tax rules recognise the address by
    it, so a missing one is filled in and any other is refused: such an address can never be taxed as a mainland one."""
    known = external_territories().get((subdivision or "").upper()) if (country_code or "").upper() == "AU" else None
    typed = "".join(str(postal_code or "").split())
    if known is None or typed == known[1]:
        return postal_code
    if typed:
        raise _fail("postal_code", f"The postcode of {known[0]} is {known[1]}.")
    return known[1]


def country_name(code: Optional[str]) -> str:
    found = pycountry.countries.get(alpha_2=(code or "").upper()) if code else None
    return (getattr(found, "common_name", None) or found.name) if found else (code or "an unknown country")


def _fail(field: str, message: str) -> ZoikoException:
    # `field` lets the screen put the message next to the right input.
    return ZoikoException(400, "BAD_REQUEST", message, extra={"field": field})


def check_subdivision(country_code: Optional[str], value: Optional[str], territories: bool = False) -> Optional[str]:
    """Return the normalised subdivision (upper case) or raise a plain-words error naming the field."""
    if value is None:
        return None
    value = value.strip().upper()
    if not value:
        return None
    if not country_code:
        raise _fail("subdivision_code", "Choose a country before choosing a state or province.")
    known = subdivisions_for(country_code)
    if territories and country_code.upper() == "AU":           # customer addresses only, never a company of the organization
        known = {**known, **external_territories()}
    if known:
        if value not in known:
            raise _fail("subdivision_code", "Choose a state or province from the list for this country.")
        return value
    if len(value) > FREE_TEXT_MAX:
        raise _fail("subdivision_code", f"Use the short code for the state or province, at most {FREE_TEXT_MAX} characters.")
    return value


def check_timezone(value: Optional[str]) -> Optional[str]:
    if value is None or not str(value).strip():
        return None
    value = str(value).strip()
    if value not in zoneinfo.available_timezones():
        raise _fail("timezone", "Choose a timezone from the list.")
    return value
