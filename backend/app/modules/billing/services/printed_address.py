"""The seller's address as documents and emails print it (item 275, 30 Dec 2026): each part once and no doubled commas, also when
somebody typed the town again in the street field ("1 George Street, Sydney," + town "sydney").

PDFs are drawn again each time they are opened. A document from before this change keeps the address it was issued with."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Dict, Optional

#: Documents made or dated from this day on (and every draft) print the tidied address.
TIDY_FROM = date(2026, 12, 31)
FIELDS = ("address_line1", "address_line2", "city", "state", "postal_code")


def _parts(value: Any) -> list:
    return [p for p in (" ".join(x.split()) for x in re.split(r"[,\n]", str(value or ""))) if p]


def _words(value: Any) -> set:
    return set(re.findall(r"[^\W_]+", str(value or "").casefold()))


def tidy(line1=None, line2=None, city=None, state=None, postal_code=None, *others) -> Dict[str, Optional[str]]:
    """The same fields without what another field already says. `others` = the country's name and code, the state's name."""
    place = set().union(*(_words(v) for v in (city, state, postal_code, *others)))
    out = {"city": ", ".join(_parts(city)) or None, "state": ", ".join(_parts(state)) or None, "postal_code": " ".join(str(postal_code or "").split()) or None}
    lines = []
    for value, keep in ((line1, 1), (line2, 0)):
        parts = _parts(value)
        while len(parts) > keep and _words(parts[-1]) and _words(parts[-1]) <= place:
            parts.pop()
        lines.append(", ".join(parts) or None)
    if lines[0] and lines[1] and lines[0].casefold() == lines[1].casefold():
        lines[1] = None
    return {"address_line1": lines[0], "address_line2": lines[1], **out}


def _day(value) -> Optional[date]:
    return value.date() if isinstance(value, datetime) else value if isinstance(value, date) else None


def applies_to(document) -> bool:
    """False for a document that was issued before the change."""
    if document is None:
        return True
    status = getattr(document, "status", None)
    if str(getattr(status, "value", status) or "").lower() == "draft":
        return True
    days = [d for d in (_day(getattr(document, f, None)) for f in ("created_at", "issue_date", "issued_at")) if d]
    return not days or max(days) >= TIDY_FROM


def tidy_config(document, config) -> Dict[str, Optional[str]]:
    """The address fields of Billing Settings (or of the issuing company over them) that print differently; {} = none."""
    if config is None or not applies_to(document):
        return {}
    get = lambda f: getattr(config, f, None)  # noqa: E731
    now = {f: get(f) for f in FIELDS}
    if not all(v is None or isinstance(v, str) for v in now.values()):
        return {}
    clean = tidy(*(now[f] for f in FIELDS), get("country"))
    return {f: clean[f] for f in FIELDS if (now[f] or None) != clean[f]}


def one_line(*values) -> str:
    """line1, line2, city, state, postcode, country on one line, for emails."""
    clean = tidy(*values[:5], *values[5:])
    return ", ".join(v for v in (*(clean[f] for f in FIELDS), *(str(v or "").strip() for v in values[5:])) if v)
