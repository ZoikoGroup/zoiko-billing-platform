"""
app/modules/tax/india_gst.py
----------------------------
India GST helpers (P1-4; Doc 02 "India GST & statutory invoice gateway").

Pure functions, no database and no network:
  * GSTIN syntax and mod-36 checksum (local check only; authoritative status
    needs a GSP lookup, which is a separate, later adapter);
  * state / union-territory table (GST state code, ISO 3166-2 code, whether the
    UT charges UTGST) used for place-of-supply treatment;
  * HSN / SAC syntax.

The state table and the UTGST flags are legal data held in code as a PROPOSAL
for the Tax Lead to confirm at pack sign-off (like the packs' rounding
declarations).

Unavailable is not invalid: `check_gstin` only ever concludes NOT_VALID from
local syntax/checksum failure; a pass is UNVERIFIED, never VERIFIED.
"""
import contextlib
import contextvars
import logging
import re
from dataclasses import dataclass
from typing import Optional

from app.modules.tax.enums import VerificationStatus

logger = logging.getLogger(__name__)

_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_RE = re.compile(r"^(\d{2})([A-Z]{5}\d{4}[A-Z])([1-9A-Z])Z([0-9A-Z])$")

# GST state code -> (ISO 3166-2 suffix, name, charges UTGST instead of SGST)
STATES = {
    "01": ("JK", "Jammu and Kashmir", False), "02": ("HP", "Himachal Pradesh", False),
    "03": ("PB", "Punjab", False), "04": ("CH", "Chandigarh", True), "05": ("UT", "Uttarakhand", False),
    "06": ("HR", "Haryana", False), "07": ("DL", "Delhi", False), "08": ("RJ", "Rajasthan", False),
    "09": ("UP", "Uttar Pradesh", False), "10": ("BR", "Bihar", False), "11": ("SK", "Sikkim", False),
    "12": ("AR", "Arunachal Pradesh", False), "13": ("NL", "Nagaland", False), "14": ("MN", "Manipur", False),
    "15": ("MZ", "Mizoram", False), "16": ("TR", "Tripura", False), "17": ("ML", "Meghalaya", False),
    "18": ("AS", "Assam", False), "19": ("WB", "West Bengal", False), "20": ("JH", "Jharkhand", False),
    "21": ("OD", "Odisha", False), "22": ("CG", "Chhattisgarh", False), "23": ("MP", "Madhya Pradesh", False),
    "24": ("GJ", "Gujarat", False), "26": ("DH", "Dadra and Nagar Haveli and Daman and Diu", True),
    "27": ("MH", "Maharashtra", False), "29": ("KA", "Karnataka", False), "30": ("GA", "Goa", False),
    "31": ("LD", "Lakshadweep", True), "32": ("KL", "Kerala", False), "33": ("TN", "Tamil Nadu", False),
    "34": ("PY", "Puducherry", False), "35": ("AN", "Andaman and Nicobar Islands", True),
    "36": ("TG", "Telangana", False), "37": ("AP", "Andhra Pradesh", False), "38": ("LA", "Ladakh", True),
    "97": ("OT", "Other Territory", True),
}
_ISO_TO_CODE = {v[0]: k for k, v in STATES.items()}
_ISO_TO_CODE.update({"OR": "21", "CT": "22", "TS": "36", "DD": "26", "UK": "05"})   # older ISO spellings


def state_code(value: Optional[str]) -> Optional[str]:
    """GST state code from '27', 'IN-MH' or 'MH'; None if unknown."""
    v = (value or "").strip().upper()
    if v.startswith("IN-"):
        v = v[3:]
    if v in STATES:
        return v
    return _ISO_TO_CODE.get(v)


def is_union_territory_without_legislature(code: str) -> bool:
    return bool(STATES[code][2])


def gstin_check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        value = _CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += value // 36 + value % 36
    return _CHARS[(36 - total % 36) % 36]


@dataclass(frozen=True)
class GstinCheck:
    ok: bool
    reason: Optional[str] = None            # machine code when not ok
    state_code: Optional[str] = None
    pan: Optional[str] = None

    @property
    def status(self) -> VerificationStatus:
        """What the local check alone may conclude: NOT_VALID, or UNVERIFIED (never VERIFIED)."""
        return VerificationStatus.UNVERIFIED if self.ok else VerificationStatus.NOT_VALID


def check_gstin(value: Optional[str]) -> GstinCheck:
    g = re.sub(r"\s+", "", value or "").upper()
    m = _GSTIN_RE.match(g)
    if not m:
        return GstinCheck(False, "GSTIN_SYNTAX")
    if m.group(1) not in STATES and m.group(1) != "99":
        return GstinCheck(False, "GSTIN_STATE_CODE")
    if gstin_check_char(g[:14]) != g[14]:
        return GstinCheck(False, "GSTIN_CHECKSUM")
    return GstinCheck(True, None, m.group(1), m.group(2))


_SAC_RE = re.compile(r"^99\d{4}$")
_HSN_RE = re.compile(r"^\d{4}(\d{2}(\d{2})?)?$")


_SAC4_RE = re.compile(r"^99\d{2}$")

# ── 4-digit SAC for a seller up to Rs 5 crore (23 Dec 2026, flag india_sac_digits_by_turnover, default OFF) ──────────
# Source IN-11, Notification 78/2020-Central Tax, p.1: "Up to rupees five crores 4 / more than rupees five crores 6" and a
# seller up to five crores "may not mention the number of digits of HSN Code ... in a tax invoice issued ... to unregistered
# persons". The relief is request-scoped (set by RulePackEngine.determine) so the India rule pack source, and its code hash,
# are untouched. Without a policy set, check_hsn_sac behaves exactly as before; the e-invoice builder never sets one.
UPTO_5CR, ABOVE_5CR, UNKNOWN_BAND = "upto_5cr", "above_5cr", "unknown"
TURNOVER_BANDS = (UPTO_5CR, ABOVE_5CR, UNKNOWN_BAND)
SAC_FLAG = "india_sac_digits_by_turnover"
_SAC_POLICY: contextvars.ContextVar = contextvars.ContextVar("india_sac_policy", default=None)

SAC_RULE_TEXT = ("A service SAC has 6 digits and starts with 99. 4 digits are accepted only for a company up to Rs 5 crore "
                 "(Notification 78/2020-CT), and only when Zoiko has turned this on for your organization.")


def sac_policy_for(db, facts: dict, line) -> Optional[dict]:
    """The request's SAC policy, or None (today's rule). Mode off, a non-India seller, band above_5cr/unknown: None."""
    seller = (facts or {}).get("seller_entity") or {}
    if seller.get("country_code") != "IN" or not seller.get("id"):
        return None
    try:
        from app.core import rollout
        from app.modules.tax.models import SellerLegalEntity

        entity = db.get(SellerLegalEntity, seller["id"])
        if entity is None or (getattr(entity, "aggregate_turnover_band", None) or UNKNOWN_BAND) != UPTO_5CR:
            return None
        mode, _ = rollout.effective(db, SAC_FLAG, entity.organization_id)
        if mode not in ("audit", "enforce"):
            return None
    except Exception:  # noqa: BLE001  a failure to read a flag never changes a result
        return None
    b2c = str(getattr(getattr(line, "transaction_class", None), "value", getattr(line, "transaction_class", None)) or "").startswith("b2c")
    return {"mode": mode, "entity_id": entity.id, "organization_id": entity.organization_id, "b2c": b2c}


@contextlib.contextmanager
def sac_policy(policy: Optional[dict]):
    token = _SAC_POLICY.set(policy)
    try:
        yield
    finally:
        _SAC_POLICY.reset(token)


def _policy_allows(c: str) -> bool:
    policy = _SAC_POLICY.get()
    if policy is None:
        return False
    would = bool(_SAC4_RE.match(c)) or (not c and policy["b2c"])
    if not would:
        return False
    if policy["mode"] == "audit":
        logger.info("india_sac_digits_by_turnover (audit): would now accept %s for entity %s (organization %s); nothing changed",
                    "a missing SAC on an invoice to an unregistered buyer" if not c else "a 4-digit SAC",
                    policy["entity_id"], policy["organization_id"])
        return False
    return True


def check_hsn_sac(code: Optional[str], is_service: bool, *, allow_four_digit_service: bool = False) -> Optional[str]:
    """None when the code is well-formed for the supply type, else a reason code. Syntax only: whether the
    code exists in the notified schedule is data the Tax Lead approves.
    allow_four_digit_service is passed only by the product classification screen when the tenant flag is enforce."""
    c = (code or "").strip()
    if is_service and _policy_allows(c):
        return None
    if not c:
        return "HSN_SAC_MISSING"
    if is_service:
        if allow_four_digit_service and _SAC4_RE.match(c):
            return None
        return None if _SAC_RE.match(c) else "SAC_INVALID"
    return None if _HSN_RE.match(c) and not c.startswith("99") else "HSN_INVALID"
