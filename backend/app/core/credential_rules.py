"""
core/credential_rules.py
------------------------
Email and new-password rules for the public auth forms (registration, forgot
password, reset, invite). Mirrors frontend/src/utils/credential-rules.js.

EmailStr already rejects malformed addresses. What it cannot catch is an
address that is well formed but can't be right: a misspelled provider
(s@ggmail.com) or a domain nobody can own (x@g.com). BUG-17 / BUG-18.
"""
import re
from typing import Optional

_PROVIDERS = (
    "gmail.com", "googlemail.com", "yahoo.com", "hotmail.com", "outlook.com",
    "icloud.com", "live.com", "rediffmail.com", "protonmail.com",
)
# Exact misspellings only. Near matches are not guessed, because real
# providers sit one letter apart (mail.com, ymail.com, email.com).
_DOMAIN_TYPOS = {
    **dict.fromkeys(("gmial.com", "gmai.com", "gmal.com", "gamil.com", "gmil.com", "gnail.com", "gmaik.com",
                     "gmaio.com", "gimail.com", "gemail.com", "gmali.com", "gmail.co", "gmail.cm", "gmail.om"),
                    "gmail.com"),
    **dict.fromkeys(("yaho.com", "yhoo.com", "yahoo.cm", "yahoo.om", "yaoo.com", "yhaoo.com"), "yahoo.com"),
    **dict.fromkeys(("hotmial.com", "hotmai.com", "hotmal.com", "hotmil.com", "hotamil.com", "hotmail.cm"),
                    "hotmail.com"),
    **dict.fromkeys(("outlok.com", "outloo.com", "outlok.co", "outlook.cm", "oulook.com", "outllok.com"),
                    "outlook.com"),
    **dict.fromkeys(("iclod.com", "icoud.com", "icloud.cm"), "icloud.com"),
}
_TLD_TYPOS = {"con": "com", "cmo": "com", "ocm": "com", "comm": "com", "vom": "com", "xom": "com"}
# One-letter .com/.net/.org names are reserved by IANA, except these six.
_SINGLE_LETTER_DOMAINS = {"i.net", "q.com", "q.net", "x.com", "x.org", "z.com"}


def _collapse(text: str) -> str:
    """ggmail / gmaill -> gmail (runs of one letter become a single letter)."""
    return re.sub(r"(.)\1+", r"\1", text)


_COLLAPSED_PROVIDERS = {_collapse(p): p for p in _PROVIDERS}


def suggest_email_domain(domain: str) -> Optional[str]:
    """The domain the user most likely meant, or None when it looks fine."""
    domain = domain.lower()
    if domain in _PROVIDERS:
        return None
    if domain in _DOMAIN_TYPOS:
        return _DOMAIN_TYPOS[domain]
    name, _, tld = domain.rpartition(".")
    if tld in _TLD_TYPOS:
        fixed = f"{name}.{_TLD_TYPOS[tld]}"
        return suggest_email_domain(fixed) or fixed
    return _COLLAPSED_PROVIDERS.get(_collapse(domain))


def validate_public_email(email: str) -> str:
    local, _, domain = email.rpartition("@")
    suggestion = suggest_email_domain(domain)
    if suggestion:
        raise ValueError(f"This email address looks misspelled. Did you mean {local}@{suggestion}?")
    lowered = domain.lower()
    if re.fullmatch(r"[a-z0-9]\.(com|net|org)", lowered) and lowered not in _SINGLE_LETTER_DOMAINS:
        raise ValueError(f"{domain} is not a valid email domain. Check the address and try again.")
    return email


def validate_new_password(password: Optional[str]) -> Optional[str]:
    """Rules for a password being SET. Never used at sign-in, so accounts with
    an older password keep working."""
    if password is None:
        return None
    if re.search(r"\s", password):
        raise ValueError("Password can't contain spaces")
    missing = [label for pattern, label in (
        (r"[A-Z]", "an uppercase letter"), (r"[a-z]", "a lowercase letter"), (r"[0-9]", "a number"),
    ) if not re.search(pattern, password)]
    if missing:
        raise ValueError("Password must include " + ", ".join(missing))
    return password
