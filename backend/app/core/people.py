"""How a person is named on staff screens (24 Dec 2026).

One rule everywhere a Super Admin screen lists people: "Name (email)", or just the email when the account has no name.
Two accounts that share a display name ("Platform Admin") must still be told apart, so the email is always part of the label.
Tenant-facing screens keep their own rules (names and roles, never emails)."""
from typing import Optional


def display_name(user) -> str:
    """First and last name joined, or "" when the account has none."""
    if user is None:
        return ""
    return " ".join(x.strip() for x in (getattr(user, "first_name", None), getattr(user, "last_name", None)) if x and x.strip())


def person_label(user, missing: Optional[str] = None) -> Optional[str]:
    """ "Ada Lovelace (ada@example.com)", "ada@example.com" when there is no name, `missing` when there is no account."""
    if user is None:
        return missing
    name, email = display_name(user), getattr(user, "email", None)
    if name and email:
        return f"{name} ({email})"
    return name or email or missing
