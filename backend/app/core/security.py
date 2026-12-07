"""
core/security.py
----------------
Password hashing + JWT create/verify for the standalone billing platform.

JWT contract (namespaced — never accepted by the main platform):
  - signed with BILLING_SECRET_KEY (own secret, not the main platform's)
  - payload: sub=user email, user_id, role, organization_id (null for
    super_admin), iss=settings.JWT_ISSUER, type=access|refresh, exp
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

# Phase 6 PR 3: PyJWT replaces python-jose (HS256 only; same compact JWS, so
# tokens issued before the change still validate).
import jwt
from jwt import PyJWTError as JWTError
from passlib.context import CryptContext

from app.config import settings


def signing_secret() -> str:
    """The HMAC/JWT signing secret from settings. Never a hardcoded fallback:
    an empty value raises (production boot also refuses it, see
    app/core/startup_guards.py)."""
    raw = settings.BILLING_SECRET_KEY
    secret = raw.strip() if isinstance(raw, str) else ""
    if not secret:
        raise RuntimeError("BILLING_SECRET_KEY is empty; refusing to sign with a built-in default.")
    return secret


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(plain_password: str) -> str:
    return pwd_context.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def _encode(data: dict, expires_delta: timedelta, token_type: str) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + expires_delta
    to_encode.update({
        "exp": expire,
        "iss": settings.JWT_ISSUER,
        "type": token_type,
    })
    return jwt.encode(to_encode, settings.BILLING_SECRET_KEY, algorithm=settings.ALGORITHM)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    delta = expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return _encode(data, delta, "access")


def create_refresh_token(data: dict) -> str:
    return _encode(data, timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS), "refresh")


# NOTE (ZB-SA-CMD-003 v3.0): the former create_mfa_pending_token /
# decode_mfa_pending_token pair was removed together with the login-time MFA
# gate. Login now issues real tokens for every role on a valid password; MFA
# exists only as a step-up factor verified server-side at the moment of a
# privileged action (mfa_service.verify_step_up). There is deliberately no
# half-authenticated token type left in the system.


def decode_access_token(token: str) -> Optional[dict]:
    return _decode(token, expected_type="access")


def decode_refresh_token(token: str) -> Optional[dict]:
    return _decode(token, expected_type="refresh")


def _decode(token: str, expected_type: str) -> Optional[dict]:
    try:
        payload = jwt.decode(
            token,
            settings.BILLING_SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            issuer=settings.JWT_ISSUER,
        )
    except JWTError:
        return None
    if payload.get("type") != expected_type:
        return None
    if payload.get("iss") != settings.JWT_ISSUER:
        return None
    return payload
