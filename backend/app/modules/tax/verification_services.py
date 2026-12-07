"""
app/modules/tax/verification_services.py
----------------------------------------
Authority lookups for buyer tax identifiers (P1-9): HMRC "Check a UK VAT number" and the ABN Lookup web
service. Adapters only, no vendor contract and no credentials in this repository.

  * Each service sits behind a feature flag, default OFF (HMRC_VAT_VERIFY_ENABLED, ABN_LOOKUP_ENABLED).
  * The HTTP layer is an injected transport. The default refuses every call, so a flag alone can never
    produce a network call: a real transport (with a secret-store credential) is a later reviewed change.
  * Results map to VerificationStatus and NEVER to VERIFIED unless the authority answered and agreed:
      flag off / no transport / timeout / 429 / 5xx / unreadable reply -> UNAVAILABLE (no conclusion)
      authority says unknown or malformed number                       -> NOT_VALID
      known number that conflicts with what we hold (cancelled ABN, no
      GST registration, name mismatch)                                 -> REVIEW_REQUIRED
      a stored VERIFIED older than its validity window                 -> EXPIRED (effective_status)
  * An attempt row records service, outcome and time only: never the number, name or the raw reply.
Fixtures in tests/fixtures/verification/ are synthetic replies in the documented shapes (nothing recorded live).
"""
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, Optional

from app.modules.tax.enums import VerificationStatus

VALIDITY_DAYS = 30
HMRC = "hmrc_vat"
ABN = "abn_lookup"
VIES = "vies"
SERVICES = (HMRC, ABN, VIES)
_FLAGS = {HMRC: "HMRC_VAT_VERIFY_ENABLED", ABN: "ABN_LOOKUP_ENABLED", VIES: "VIES_VERIFY_ENABLED"}
#: EU Member States whose VAT IDs VIES checks (Greece uses EL; Northern Ireland XI is not modelled).
VIES_PREFIX = {"GR": "EL"}
EU_VAT_COUNTRIES = frozenset({"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT",
                              "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"})


class VerificationUnavailable(Exception):
    """The service cannot be asked (no transport, outage). No conclusion."""


@dataclass(frozen=True)
class VerificationResult:
    status: VerificationStatus
    service: str
    code: str                      # short reason code, never the number or the reply body

    def response(self) -> dict:
        return {"service": self.service, "code": self.code}


Transport = Callable[[dict], dict]          # request dict -> {"status": int, "json": dict | None}

_TRANSPORTS: Dict[str, Transport] = {}


def register_transport(service: str, transport: Transport) -> None:
    _TRANSPORTS[service] = transport


def unregister_transport(service: str) -> None:
    _TRANSPORTS.pop(service, None)


def is_enabled(service: str) -> bool:
    return os.environ.get(_FLAGS[service], "").strip().lower() in ("1", "true", "yes")


def is_configured(service: str) -> bool:
    return service in _TRANSPORTS


def _call(service: str, request: dict) -> Optional[dict]:
    transport = _TRANSPORTS.get(service)
    if transport is None:
        raise VerificationUnavailable("no transport")
    try:
        return transport(request)
    except VerificationUnavailable:
        raise
    except Exception as exc:                       # timeout, connection error: no conclusion
        raise VerificationUnavailable(type(exc).__name__)


def _unavailable(service, code):
    return VerificationResult(VerificationStatus.UNAVAILABLE, service, code)


# ── HMRC VAT ──────────────────────────────────────────────────────────

def clean_vrn(value: str) -> str:
    v = re.sub(r"[\s\-]", "", (value or "").upper())
    return v[2:] if v.startswith("GB") else v


def verify_hmrc_vat(vrn: str, expected_name: Optional[str] = None) -> VerificationResult:
    if not is_enabled(HMRC):
        return _unavailable(HMRC, "SERVICE_DISABLED")
    v = clean_vrn(vrn)
    if not re.fullmatch(r"\d{9}(\d{3})?", v):
        return VerificationResult(VerificationStatus.NOT_VALID, HMRC, "BAD_FORMAT")
    try:
        reply = _call(HMRC, {"method": "GET", "path": f"/organisations/vat/check-vat-number/lookup/{v}"})
    except VerificationUnavailable as exc:
        return _unavailable(HMRC, "NO_TRANSPORT" if str(exc) == "no transport" else "SERVICE_ERROR")
    code, body = (reply or {}).get("status"), (reply or {}).get("json") or {}
    if code == 200 and isinstance(body.get("target"), dict) and body["target"].get("vatNumber"):
        if body["target"]["vatNumber"] != v:
            return VerificationResult(VerificationStatus.REVIEW_REQUIRED, HMRC, "NUMBER_MISMATCH")
        name = (body["target"].get("name") or "").strip().lower()
        if expected_name and name and expected_name.strip().lower() != name:
            return VerificationResult(VerificationStatus.REVIEW_REQUIRED, HMRC, "NAME_MISMATCH")
        return VerificationResult(VerificationStatus.VERIFIED, HMRC, "FOUND")
    if code == 404 or (code == 400 and body.get("code") == "INVALID_REQUEST"):
        return VerificationResult(VerificationStatus.NOT_VALID, HMRC, "NOT_FOUND")
    return _unavailable(HMRC, "HTTP_%s" % code if code else "NO_REPLY")      # 429, 5xx, anything unknown


# ── ABN Lookup ──────────────────────────────────────────────────────────

def check_abn(value: str) -> bool:
    d = re.sub(r"\s", "", value or "")
    if not re.fullmatch(r"\d{11}", d):
        return False
    nums = [int(c) for c in d]
    nums[0] -= 1
    weights = (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19)
    return sum(n * w for n, w in zip(nums, weights)) % 89 == 0


def verify_abn(abn: str, expected_name: Optional[str] = None) -> VerificationResult:
    if not is_enabled(ABN):
        return _unavailable(ABN, "SERVICE_DISABLED")
    d = re.sub(r"\s", "", abn or "")
    if not check_abn(d):
        return VerificationResult(VerificationStatus.NOT_VALID, ABN, "BAD_CHECKSUM")
    try:
        reply = _call(ABN, {"method": "GET", "path": "/json/AbnDetails.aspx", "params": {"abn": d}})
    except VerificationUnavailable as exc:
        return _unavailable(ABN, "NO_TRANSPORT" if str(exc) == "no transport" else "SERVICE_ERROR")
    code, body = (reply or {}).get("status"), (reply or {}).get("json")
    if code != 200 or not isinstance(body, dict):
        return _unavailable(ABN, "HTTP_%s" % code if code else "NO_REPLY")
    if body.get("Abn") != d:
        if "not a valid" in (body.get("Message") or "").lower() or not body.get("Abn"):
            return VerificationResult(VerificationStatus.NOT_VALID, ABN, "NOT_FOUND")
        return VerificationResult(VerificationStatus.REVIEW_REQUIRED, ABN, "NUMBER_MISMATCH")
    if (body.get("AbnStatus") or "").lower() != "active":
        return VerificationResult(VerificationStatus.REVIEW_REQUIRED, ABN, "ABN_NOT_ACTIVE")
    if not body.get("Gst"):
        return VerificationResult(VerificationStatus.REVIEW_REQUIRED, ABN, "NOT_REGISTERED_FOR_GST")
    name = (body.get("EntityName") or "").strip().lower()
    if expected_name and name and expected_name.strip().lower() != name:
        return VerificationResult(VerificationStatus.REVIEW_REQUIRED, ABN, "NAME_MISMATCH")
    return VerificationResult(VerificationStatus.VERIFIED, ABN, "FOUND")


# ── VIES (EU VAT ID) ────────────────────────────────────────────────────

def clean_eu_vat(country: str, value: str) -> str:
    v = re.sub(r"[\s\-.]", "", (value or "").upper())
    for prefix in {country.upper(), VIES_PREFIX.get(country.upper(), country.upper())}:
        if v.startswith(prefix):
            return v[len(prefix):]
    return v


def verify_vies(country: str, vat_number: str) -> VerificationResult:
    """EU VIES check. valid:true = VERIFIED; valid:false with userError INVALID = NOT_VALID; a Member State
    outage, concurrency limit, timeout or anything unknown = UNAVAILABLE (no conclusion, never a guess)."""
    country = (country or "").upper()
    if not is_enabled(VIES):
        return _unavailable(VIES, "SERVICE_DISABLED")
    if country not in EU_VAT_COUNTRIES:
        return VerificationResult(VerificationStatus.NOT_VALID, VIES, "NOT_EU_MEMBER_STATE")
    v = clean_eu_vat(country, vat_number)
    if not re.fullmatch(r"[0-9A-Z+*]{2,12}", v):
        return VerificationResult(VerificationStatus.NOT_VALID, VIES, "BAD_FORMAT")
    try:
        reply = _call(VIES, {"method": "POST", "path": "/check-vat-number",
                             "json": {"countryCode": VIES_PREFIX.get(country, country), "vatNumber": v}})
    except VerificationUnavailable as exc:
        return _unavailable(VIES, "NO_TRANSPORT" if str(exc) == "no transport" else "SERVICE_ERROR")
    code, body = (reply or {}).get("status"), (reply or {}).get("json")
    if code != 200 or not isinstance(body, dict):
        return _unavailable(VIES, "HTTP_%s" % code if code else "NO_REPLY")
    user_error = (body.get("userError") or "").upper()
    if body.get("valid") is True and user_error in ("", "VALID"):
        return VerificationResult(VerificationStatus.VERIFIED, VIES, "FOUND")
    if body.get("valid") is False and user_error in ("", "INVALID"):
        return VerificationResult(VerificationStatus.NOT_VALID, VIES, "NOT_FOUND")
    return _unavailable(VIES, "VIES_" + (user_error or "UNKNOWN")[:30])     # MS_UNAVAILABLE, TIMEOUT, ...


def service_for(id_type: Optional[str], country: Optional[str]) -> Optional[str]:
    t, c = (id_type or "").lower(), (country or "").upper()
    if c in ("GB", "UK") and t in ("vat", "vat_number", "gb_vat", ""):
        return HMRC
    if c == "AU" and t in ("abn", "gst", "au_abn", ""):
        return ABN
    if c in EU_VAT_COUNTRIES and t in ("vat", "vat_number", "eu_vat", ""):
        return VIES
    return None


def verify(service: str, number: str, expected_name: Optional[str] = None,
           country: Optional[str] = None) -> VerificationResult:
    if service == VIES:
        return verify_vies(country or "", number)
    return verify_hmrc_vat(number, expected_name) if service == HMRC else verify_abn(number, expected_name)


def effective_status(status: VerificationStatus, verified_at: Optional[datetime],
                     now: Optional[datetime] = None, days: int = VALIDITY_DAYS) -> VerificationStatus:
    """A stored VERIFIED past its validity window reads as EXPIRED; every other status is unchanged."""
    if status != VerificationStatus.VERIFIED or verified_at is None:
        return status
    at = verified_at if verified_at.tzinfo else verified_at.replace(tzinfo=timezone.utc)
    return VerificationStatus.EXPIRED if (now or datetime.now(timezone.utc)) - at > timedelta(days=days) else status
