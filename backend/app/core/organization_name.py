"""
core/organization_name.py
-------------------------
Organization and legal name rule (BUG-38: "Acme@@@###" and names with emojis
were accepted). Letters of every script, numbers, spaces and the punctuation
real company names use are fine: AT&T, Moody's, Yahoo!, Smith & Co. (UK) Ltd.
Mirrors organizationNameError in frontend/src/utils/text-validation.js.
"""
import unicodedata
from typing import Optional

# The zero-width (non-)joiners are part of correct spelling in Indic scripts and Persian.
_PUNCTUATION = set(" &.,'()/+!:-\u2010\u2011\u2013\u2014\u2019\u02bc\u200c\u200d")


def validate_organization_name(value: Optional[str], label: str = "Organization name") -> Optional[str]:
    """The trimmed name, or ValueError. An empty value passes through (the
    field's own min_length decides whether it is required)."""
    if not isinstance(value, str) or not value:
        return value
    text = value.strip()
    if not text:
        raise ValueError(f"{label} can't be blank")
    kinds = [unicodedata.category(c)[0] for c in text]
    # L/N/M: letters, numbers and combining marks. U+FE00-FE0F only style emojis.
    allowed = all(
        c in _PUNCTUATION or (kind in "LNM" and not "\ufe00" <= c <= "\ufe0f" and c != "\u20e3")
        for c, kind in zip(text, kinds)
    )
    if not allowed or not any(kind in "LN" for kind in kinds):
        raise ValueError(
            f"{label} can't contain emojis or symbols such as @ or #. "
            "Use letters, numbers, spaces and & . , ' - ( ) / + ! :"
        )
    return text
