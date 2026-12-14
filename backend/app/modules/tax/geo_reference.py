"""ISO 3166-2 subdivision and IANA timezone checks for seller entities and customer tax addresses.

Codes and names come from the pycountry and zoneinfo/tzdata packages, never typed in by hand. A subdivision is stored as the
ISO 3166-2 suffix (IN-TS is stored "TS"). A country with no ISO subdivision list keeps free text, at most 6 characters."""
import zoneinfo
from functools import lru_cache
from typing import Dict, Optional

import pycountry

from app.core.exceptions import ZoikoException

FREE_TEXT_MAX = 6


@lru_cache(maxsize=None)
def subdivisions_for(country_code: str) -> Dict[str, str]:
    """{suffix: name} for the country, empty when ISO publishes no subdivisions for it."""
    out: Dict[str, str] = {}
    for s in pycountry.subdivisions.get(country_code=country_code.upper()) or []:
        out[s.code.partition("-")[2]] = s.name
    return out


def _fail(field: str, message: str) -> ZoikoException:
    # `field` lets the screen put the message next to the right input.
    return ZoikoException(400, "BAD_REQUEST", message, extra={"field": field})


def check_subdivision(country_code: Optional[str], value: Optional[str]) -> Optional[str]:
    """Return the normalised subdivision (upper case) or raise a plain-words error naming the field."""
    if value is None:
        return None
    value = value.strip().upper()
    if not value:
        return None
    if not country_code:
        raise _fail("subdivision_code", "Choose a country before choosing a state or province.")
    known = subdivisions_for(country_code)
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
