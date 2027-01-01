"""What people call a company on screen (items 348, 351 and 357, 31 Dec 2026): never an internal code such as PRIMARY, never the "NA"
that was typed only to get past a form."""
from __future__ import annotations

import re
from typing import Optional

PLACEHOLDERS = {"", "na", "n/a", "n.a.", "none", "null", "-", "--", "tbd", "test", "company", "your company"}
SHORTEST = 3                                                                    # item 366: a name with fewer characters counts as missing
_TEST = re.compile(r"(?<![a-z0-9])(test|testing|sandbox|demo|dummy)(?![a-z0-9])", re.I)


def real(value) -> str:
    """The name, or "" when it is empty or was only typed to get past a form (item 366)."""
    text = str(value or "").strip()
    return "" if len(text) < SHORTEST or text.lower() in PLACEHOLDERS else text


_real = real


def shown(entity, organization_name: Optional[str] = None) -> str:
    """The display name, else the legal name, else the organization's name with the country when it isn't the default company."""
    name = _real(entity.display_name) or _real(entity.legal_name)
    if name:
        return name
    from app.modules.tax.geo_reference import country_name

    org, country = _real(organization_name), country_name(entity.country_code) if entity.country_code else ""
    if org:
        return org if entity.is_default or not country else f"{org} {country}"
    return f"Company in {country}" if country else "Your company"


#: How a registered UK company's or partnership's name ends. A name without one of these may be only a brand.
_REGISTERED = re.compile(r"\b(ltd|limited|plc|public limited company|llp|lp|limited partnership|limited liability partnership|cic|"
                         r"community interest company|cio|unlimited|unltd|cyf|cyfyngedig|ccc|pac)$", re.I)


def has_registered_suffix(name) -> bool:
    """"Brightwater Ltd.", "Brightwater P.L.C." and "BRIGHTWATER LIMITED" have one; "Brightwater" does not."""
    return bool(_REGISTERED.search(re.sub(r"[.,()]", "", str(name or "")).strip()))


def brand_only(entity) -> bool:
    """The display name was copied into the legal name (or the other way round) and nothing says it is a registered name. A sole trader, a
    partnership and "other" have no registered name, so they may trade under a plain one."""
    if getattr(entity, "legal_form", None) not in (None, "", "company", "llp"):
        return False
    legal, display = real(entity.legal_name), real(entity.display_name)
    return bool(legal) and legal.casefold() == display.casefold() and not has_registered_suffix(legal)


def is_test(entity) -> bool:
    """There is no such field on a company, so its own names say it: "Test", "Sandbox", "Demo" or "Dummy" as a word of its own."""
    return any(_TEST.search((v or "").replace("_", " ")) for v in (entity.display_name, entity.legal_name, entity.entity_code))
