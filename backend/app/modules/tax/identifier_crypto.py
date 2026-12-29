"""
app/modules/tax/identifier_crypto.py
------------------------------------
Encryption, keyed lookup hash and masking for tax identifiers at rest
(GAP_MAP P0-2; Doc 02 section 03): CustomerTaxId.value_raw / value_normalized
and EntityTaxRegistration.registration_number.

  * Stored value   = "enc:v1:" + Fernet token under TAX_IDENTIFIER_ENCRYPTION_KEY
                     (optional TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS for rotation).
  * Lookup/equality = HMAC-SHA256(TAX_IDENTIFIER_HASH_KEY, org | kind | normalised value),
                     hex, stored beside the ciphertext. Org-scoped, so equal ids in two
                     tenants never match. Not reversible without the key.
  * Display        = "••••" + last 4 characters (stored in a separate column).

Keys are dedicated: never the MFA, provider-credential or JWT key. Outside
production (DEBUG, or ENVIRONMENT/APP_ENV development/test/ci/local) an unset
key derives a local one from BILLING_SECRET_KEY so development still works;
in production a missing key raises. Nothing here logs a value or a key.
"""
import base64
import hashlib
import hmac
import json
import re
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from app.config import settings

PREFIX = "enc:v1:"
MASK_CHAR = "\u2022"


class IdentifierKeyError(RuntimeError):
    """A tax identifier key is missing or invalid; fail closed."""


def _unset(value) -> bool:
    value = (value or "").strip()
    return not value or (value.startswith("<") and value.endswith(">"))


def _production() -> bool:
    from app.modules.tax.secret_store import is_production

    return is_production()


def _dev_seed(purpose: str) -> bytes:
    return hashlib.sha256(f"{settings.BILLING_SECRET_KEY}::tax-identifier-{purpose}-dev".encode()).digest()


def _fernets() -> MultiFernet:
    keys = []
    for name in ("TAX_IDENTIFIER_ENCRYPTION_KEY", "TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS"):
        raw = getattr(settings, name, "")
        if _unset(raw):
            continue
        try:
            keys.append(Fernet(raw.strip().encode()))
        except (TypeError, ValueError):
            raise IdentifierKeyError(f"{name} is not a valid Fernet key.") from None
    if not keys:
        if _production():
            raise IdentifierKeyError("TAX_IDENTIFIER_ENCRYPTION_KEY is not set; tax identifiers cannot be stored.")
        keys.append(Fernet(base64.urlsafe_b64encode(_dev_seed("encryption"))))
    return MultiFernet(keys)


def _hash_key() -> bytes:
    raw = getattr(settings, "TAX_IDENTIFIER_HASH_KEY", "")
    if _unset(raw):
        if _production():
            raise IdentifierKeyError("TAX_IDENTIFIER_HASH_KEY is not set; tax identifiers cannot be looked up.")
        return _dev_seed("hash")
    return raw.strip().encode()


def _previous_hash_key() -> Optional[bytes]:
    """The key stored hashes were made with before a rotation (R3-10), or None outside a rotation window."""
    raw = getattr(settings, "TAX_IDENTIFIER_HASH_KEY_PREVIOUS", "")
    if _unset(raw):
        return None
    return raw.strip().encode()


def previous_hash_key_configured() -> bool:
    return _previous_hash_key() is not None


def validate_keys_at_startup() -> None:
    """Called at boot in production: both keys present and valid, and distinct
    from the MFA key. Raises IdentifierKeyError."""
    _fernets()
    _hash_key()
    mfa = (getattr(settings, "MFA_ENCRYPTION_KEY", "") or "").strip()
    enc = (getattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", "") or "").strip()
    if mfa and enc and mfa == enc:
        raise IdentifierKeyError("TAX_IDENTIFIER_ENCRYPTION_KEY must be a dedicated key, not the MFA key.")


def is_encrypted(stored: Optional[str]) -> bool:
    return isinstance(stored, str) and stored.startswith(PREFIX)


def encrypt_identifier(value: Optional[str]) -> Optional[str]:
    if value is None or is_encrypted(value):
        return value
    return PREFIX + _fernets().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_identifier(stored: Optional[str]) -> Optional[str]:
    """Plaintext for an encrypted value; legacy (not yet migrated) plaintext passes through."""
    if stored is None or not is_encrypted(stored):
        return stored
    try:
        return _fernets().decrypt(stored[len(PREFIX):].encode("ascii")).decode("utf-8")
    except InvalidToken:
        raise IdentifierKeyError("A tax identifier cannot be decrypted with the configured keys.") from None


def normalize_identifier(value: Optional[str]) -> str:
    """Matching form: drop whitespace, upper-case."""
    return re.sub(r"\s+", "", value or "").upper()


def identifier_hash(organization_id: int, kind: str, value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    return _hash_with(_hash_key(), organization_id, kind, value)


def _hash_with(key: bytes, organization_id: int, kind: str, value: str) -> str:
    msg = f"{int(organization_id)}|{kind}|{normalize_identifier(value)}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def identifier_hash_previous(organization_id: int, kind: str, value: Optional[str]) -> Optional[str]:
    """The hash under TAX_IDENTIFIER_HASH_KEY_PREVIOUS (None when there is no value or no previous key)."""
    key = _previous_hash_key()
    if value is None or key is None:
        return None
    return _hash_with(key, organization_id, kind, value)


def identifier_hash_candidates(organization_id: int, kind: str, value: Optional[str]) -> list:
    """Every hash a stored row for this identifier may carry: the current key's first, plus the previous key's
    while a rotation window is open (R3-10). A lookup that accepts any of them finds rows before and after the
    re-hash job has reached them."""
    if value is None:
        return []
    out = [identifier_hash(organization_id, kind, value)]
    previous = identifier_hash_previous(organization_id, kind, value)
    if previous and previous not in out:
        out.append(previous)
    return out


def identifier_hash_matches(stored_hash: Optional[str], organization_id: int, kind: str, value: Optional[str]) -> bool:
    """True when stored_hash equals the identifier's hash under the current key or, in a rotation window, the
    previous key. Constant-time comparison."""
    if not stored_hash:
        return False
    return any(hmac.compare_digest(stored_hash, candidate)
               for candidate in identifier_hash_candidates(organization_id, kind, value))


def identifier_hash_clause(column, organization_id: int, kind: str, value: Optional[str]):
    """SQLAlchemy filter for a hashed column: column IN (current[, previous]). Always scope the query by
    organization_id as well; the hash is organisation-scoped but the query must be too."""
    return column.in_(identifier_hash_candidates(organization_id, kind, value))


def last4(value: Optional[str]) -> Optional[str]:
    norm = re.sub(r"[^A-Z0-9]", "", normalize_identifier(value))
    return norm[-4:] if norm else None


def mask_from_last4(tail: Optional[str]) -> str:
    return MASK_CHAR * 4 + (tail or "")


def is_masked(value: Optional[str]) -> bool:
    """True for a masked display value a form echoed back (never a new identifier)."""
    return isinstance(value, str) and value.startswith(MASK_CHAR)


def mask_or_none(value: Optional[str]) -> Optional[str]:
    """Pydantic-validator helper: masked form of a stored identifier, None when empty."""
    return mask_identifier(value) if value else None


def mask_identifier(value: Optional[str]) -> str:
    """Masked form of a plaintext identifier, for responses, UI text and logs."""
    return mask_from_last4(last4(value))


class EncryptedIdentifier(TypeDecorator):
    """Transparent encryption column: the attribute is plaintext in Python, the
    database only ever holds the Fernet envelope.

    A stored value that none of the configured keys can decrypt (written under
    another environment's key, or a key that was replaced without rotation)
    loads as None and is logged, instead of raising: raising here failed every
    query that touched the row, so one bad ciphertext took down every
    organization list and picker on the platform. Still closed: nothing of the
    value is returned or logged, and the stored ciphertext is left untouched
    (an unchanged attribute is never written back), so it can be recovered by
    adding the right key as TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS. Find such
    rows with scripts/find_undecryptable_tax_identifiers.py. Code that must
    know (the re-hash job) calls decrypt_identifier, which still raises."""
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt_identifier(value)

    def process_result_value(self, value, dialect):
        try:
            return decrypt_identifier(value)
        except IdentifierKeyError:
            _log_undecryptable()
            return None


class EncryptedJSON(EncryptedIdentifier):
    """A JSON document encrypted as a whole, in the same envelope and under the same key (the India e-invoice form:
    GSTINs today, names and addresses later). The attribute is the parsed document in Python. JSON text stored before
    the encryption migration still reads. An undecryptable value reads as None, as for EncryptedIdentifier, so the
    code that sends the document must refuse a None."""
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else encrypt_identifier(json.dumps(value))

    def process_result_value(self, value, dialect):
        if value is not None and not isinstance(value, str):
            return value                    # a PostgreSQL JSON column not migrated yet: the driver has parsed it
        text = super().process_result_value(value, dialect)
        return None if text is None else json.loads(text)


def _log_undecryptable() -> None:
    import logging

    logging.getLogger("app.tax.identifier_crypto").error(
        "A stored tax identifier cannot be decrypted with the configured keys and was read as empty. "
        "Run scripts/find_undecryptable_tax_identifiers.py to list the rows (ids only)."
    )
