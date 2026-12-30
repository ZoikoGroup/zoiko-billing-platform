"""An invitation that can't go to its address (item 317).

One email has one tenant account on the platform, so an Org Admin may invite somebody who already has one elsewhere. Saying so,
or leaving the person out of the user list, would tell the admin that the email is known. The invitation is therefore recorded
like any other, through the same code, and only the stored address differs: it names this organization and carries the typed
email, and mail to it can never be delivered (`.invalid`, RFC 2606). The admin always sees the email they typed. When the email
is free again, Resend turns the row into an ordinary invitation."""
import base64
from typing import Optional

UNDELIVERABLE = "@zoikobilling.invalid"      # also the address of a released account (item 293)
_PREFIX = "held+"
MAX_INVITE_EMAIL = 100                       # longer ones don't fit the column once held; the limit is the same for every email

INVITE_RECORDED = "Invitation recorded. If the person can be invited, they'll get an email."


def held_email(organization_id: int, email: str) -> str:
    packed = base64.b32encode(email.strip().lower().encode("utf-8")).decode("ascii").rstrip("=").lower()
    return f"{_PREFIX}{organization_id}.{packed}{UNDELIVERABLE}"


def is_held(stored: Optional[str]) -> bool:
    return (stored or "").startswith(_PREFIX) and stored.endswith(UNDELIVERABLE)


def shown_email(stored: Optional[str]) -> Optional[str]:
    """The email the admin typed; any other address as it is."""
    if not is_held(stored):
        return stored
    packed = stored[len(_PREFIX):-len(UNDELIVERABLE)].partition(".")[2].upper()
    try:
        return base64.b32decode(packed + "=" * (-len(packed) % 8)).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return stored


def undeliverable(email: Optional[str]) -> bool:
    return (email or "").strip().lower().endswith(UNDELIVERABLE)


def email_matches(db, organization_id: int, search: str):
    """SQL condition: the shown email contains `search`. The stored form of a held address never matches by itself."""
    from sqlalchemy import and_, or_

    from app.modules.auth.models import User

    held = User.email.like(f"{_PREFIX}%{UNDELIVERABLE}")
    ids = [i for i, stored in db.query(User.id, User.email).filter(User.organization_id == organization_id, held)
           if search.strip().lower() in (shown_email(stored) or "")]
    return or_(and_(User.email.ilike(f"%{search}%"), ~held), User.id.in_(ids))
