"""
core/person_name.py
-------------------
First / last name rule for people invited to or edited in an organization
(BUG-28: "1111111" and "@@####" were accepted). Letters of every script,
spaces, hyphens, apostrophes and full stops are fine.
Mirrors personNameError in frontend/src/utils/text-validation.js.
"""
import unicodedata
from typing import Optional

# The zero-width (non-)joiners are part of correct spelling in Indic scripts and Persian.
_PUNCTUATION = set(" -'.\u2019\u02bc\u200c\u200d")


def validate_person_name(value: Optional[str], label: str) -> Optional[str]:
    """The trimmed name, or ValueError. An empty value passes through (the
    field's own min_length decides whether it is required)."""
    if not isinstance(value, str) or not value:
        return value
    text = value.strip()
    if not text:
        raise ValueError(f"{label} can't be blank")
    if not any(unicodedata.category(c)[0] == "L" for c in text) or not all(
        c in _PUNCTUATION or unicodedata.category(c)[0] in "LM" for c in text
    ):
        raise ValueError(f"{label} can only contain letters, spaces, hyphens, apostrophes and full stops")
    return text
