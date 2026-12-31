"""Self-registration in two steps (item 316), so the form never tells anyone whether an email already has an account.

1. `start` answers "Check your email to continue." for every email, after the same work. A new email gets a link; the owner of a
   known one is told that somebody tried to register with it.
2. `confirm` creates the organization when the link is opened, so the email is proven to belong to the person.

Nothing is stored in between: the encrypted link carries the form (with the password already hashed) and lasts 24 hours. It works
once, because the account exists afterwards."""
import base64
import hashlib
import json
import logging
import secrets
import zlib
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import exc as sa_exc
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import BadRequestException
from app.core.security import hash_password
from app.modules.auth.schemas import RegisterRequest

logger = logging.getLogger("zoiko_billing.auth.signup")

CHECK_EMAIL = "Check your email to continue."
BAD_LINK = "This link is not valid or has expired. Register again to get a new one."
ALREADY = "You already have an account with this email. Sign in, or use Forgot password."
NO_TRIAL = "The free trial can't be started at the moment. Choose a paid plan, or contact Zoiko support."
LINK_SECONDS = 24 * 3600
MAX_LINK = 6000                              # mail programs cut very long links


def _box() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"signup-confirm\0" + settings.BILLING_SECRET_KEY.encode()).digest()))


def make_token(data: RegisterRequest, password_hash: str) -> str:
    form = data.model_dump(mode="json", exclude_unset=True, exclude={"password", "google_ticket"})
    return _box().encrypt(zlib.compress(json.dumps({"form": form, "password_hash": password_hash}).encode(), 9)).decode()


def read_token(token: str) -> Optional[tuple]:
    try:
        body = json.loads(zlib.decompress(_box().decrypt((token or "").encode(), ttl=LINK_SECONDS)))
    except (InvalidToken, ValueError, zlib.error):
        return None
    # The form was validated before it was sealed; model_construct also keeps which fields the person really filled in.
    return RegisterRequest.model_construct(_fields_set=set(body["form"]), **body["form"]), body["password_hash"]


def refuse_a_withdrawn_trial(db: Session, data: RegisterRequest) -> None:
    """Item 377: no account is created on the promise of a trial that cannot start. Asked before the email is looked at, so the
    answer is the same for every email."""
    from app.modules.commercial.service import CommercialSubscriptionService

    if data.start_mode == "trial" and CommercialSubscriptionService(db).trial_is_withdrawn():
        raise BadRequestException(NO_TRIAL)


def start(db: Session, data: RegisterRequest, background_tasks) -> dict:
    from app.modules.auth import service

    refuse_a_withdrawn_trial(db, data)
    token = make_token(data, hash_password(data.password))
    if len(token) > MAX_LINK:
        raise BadRequestException("Some of the details are too long. Shorten the address and try again.")
    known = service._account_by_email(db, data.email, "tenant")
    background_tasks.add_task(send_signup_email, data.email, token, known.first_name if known else None, known is not None)
    return {"message": CHECK_EMAIL}


def send_signup_email(email: str, token: str, first_name: Optional[str], known: bool) -> None:
    """After the response, in its own session: which of the two emails is sent never shows in the reply or in its time."""
    from app.database import email_session
    from app.modules.notifications.service import dispatch_email

    base = settings.FRONTEND_URL.rstrip("/")
    db = email_session()
    try:
        if known:
            template, event, context = "ZB-SEC-021", "identity.signup_with_known_email", {
                "recipient_first_name": first_name or "there", "signin_url": f"{base}/login"}
        else:
            # The name typed in the form is not used: anybody can type anything there and have it mailed to a stranger.
            # The link carries the form after "#", which browsers never send to a server.
            template, event, context = "ZB-SEC-001", "identity.email_verification_requested", {
                "recipient_first_name": "there", "verify_url": f"{base}/register/confirm#token={token}"}
        dispatch_email(template_id=template, recipient_email=email, context=context, event_name=event, entity_type="Signup",
                       db=db, idempotency_key=f"{event}:{secrets.token_hex(16)}")
    except Exception:                                                  # noqa: BLE001 - after the response: nobody to tell
        db.rollback()
        logger.warning("The sign-up email could not be sent.", exc_info=True)
    finally:
        db.close()


def confirm(db: Session, token: str, background_tasks=None) -> dict:
    from app.modules.auth import service

    found = read_token(token)
    if found is None:
        raise BadRequestException(BAD_LINK)
    data, password_hash = found
    # Only the owner of the mailbox has this link, so this answer tells nobody else anything.
    if service._account_by_email(db, data.email, "tenant"):
        raise BadRequestException(ALREADY)
    try:
        out = service.register_enterprise(db, data, background_tasks=background_tasks, password_hash=password_hash)
    except sa_exc.IntegrityError:                                      # the link was opened twice at once
        db.rollback()
        raise BadRequestException(ALREADY) from None
    return {**out, "organization_name": data.organization}
