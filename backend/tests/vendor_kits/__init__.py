"""
Vendor readiness kit (Task 5). One place that says, per vendor, what a contract run needs and how to record real replies.

SANDBOX MODE. A contract suite always runs against the repo's fake. It runs against the vendor's SANDBOX only when
ALL of these hold, and is skipped cleanly (never failed) otherwise:
  * VENDOR_SANDBOX=1
  * every environment variable listed in Vendor.env is set (names only here; values are never in the repo)
  * VENDOR_FACTORY_<VENDOR> names a factory ("package.module:function") that returns the real client; this repo
    ships no network client, so the factory is added at go-live and no code here needs to change.
No test in this kit makes a network call by itself.

RECORDER. `Recorder(vendor).record(scenario, request, reply)` saves a REDACTED copy of a real sandbox exchange under
tests/fixtures/vendor_recordings/<VENDOR>/<scenario>.json, only when VENDOR_SANDBOX=1 and VENDOR_RECORD=1 and the
sandbox is ready. Secrets, personal data, tax identifiers and addresses are masked before anything is written.
"""
import importlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

RECORDINGS = Path(__file__).resolve().parents[1] / "fixtures" / "vendor_recordings"

#: What to record for every vendor, in this order (Task 5).
SCENARIOS = ("success", "invalid_input", "duplicate", "timeout", "outage")


@dataclass(frozen=True)
class Vendor:
    key: str
    title: str
    family: str                 # tax_adapter | irp | verification | export
    env: tuple                  # environment variable NAMES a sandbox run needs
    owner: str                  # a role, never a person


VENDORS = {v.key: v for v in (
    Vendor("AVATAX", "Avalara AvaTax", "tax_adapter", ("VENDOR_AVATAX_CREDENTIALS",), "Tax Lead (unassigned) + Procurement"),
    Vendor("VERTEX", "Vertex", "tax_adapter", ("VENDOR_VERTEX_CREDENTIALS",), "Tax Lead (unassigned) + Procurement"),
    Vendor("IRP", "India IRP provider (ClearTax or Masters India)", "irp",
           ("VENDOR_IRP_CLIENT_ID", "VENDOR_IRP_CLIENT_SECRET", "VENDOR_IRP_TEST_GSTIN"), "Tax Lead (unassigned) + Procurement"),
    Vendor("HMRC", "HMRC VAT API", "verification", ("VENDOR_HMRC_CLIENT_ID", "VENDOR_HMRC_CLIENT_SECRET", "VENDOR_HMRC_TEST_VRN"),
           "Tax Lead (unassigned)"),
    Vendor("ABN", "ABN Lookup", "verification", ("VENDOR_ABN_GUID", "VENDOR_ABN_TEST_ABN"), "Tax Lead (unassigned)"),
    Vendor("VIES", "EU VIES", "verification", ("VENDOR_VIES_TEST_COUNTRY", "VENDOR_VIES_TEST_NUMBER"), "Tax Lead (unassigned)"),
    Vendor("ZOIKOSUITE", "ZoikoSuite accounting endpoint", "export", ("VENDOR_ZOIKOSUITE_ENDPOINT", "VENDOR_ZOIKOSUITE_TOKEN"),
           "Finance owner (unassigned) + CTO"),
)}


def sandbox_state(key: str, environ=None) -> tuple:
    """(ready, reason). Ready only with VENDOR_SANDBOX=1, every named variable set, and a factory named."""
    env = os.environ if environ is None else environ
    v = VENDORS[key]
    if (env.get("VENDOR_SANDBOX") or "").strip() != "1":
        return False, "VENDOR_SANDBOX is not 1"
    missing = [n for n in v.env if not (env.get(n) or "").strip()]
    if missing:
        return False, "missing sandbox settings: " + ", ".join(missing)
    if not (env.get(f"VENDOR_FACTORY_{key}") or "").strip():
        return False, f"VENDOR_FACTORY_{key} is not set (the real client is added at go-live)"
    return True, "ready"


def load_factory(key: str, environ=None) -> Callable:
    env = os.environ if environ is None else environ
    path = (env.get(f"VENDOR_FACTORY_{key}") or "").strip()
    module, _, name = path.partition(":")
    return getattr(importlib.import_module(module), name)


# ── redaction ───────────────────────────────────────────────────────────

_SECRET_KEY = re.compile(r"(authori[sz]ation|license|secret|token|password|passwd|api[-_]?key|credential|guid|client[-_]?id|signature)", re.I)
_PERSONAL_KEY = re.compile(r"(^|_|-)(name|legal|trade|email|phone|address|line\d?|street|city|postal|zip|contact|buyer|seller)(_|-|$)", re.I)
_ID_KEY = re.compile(r"(gstin|vrn|vat|abn|acn|tin|pan|tax[-_]?id|registration|irn|ackno)", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_LONG_ID = re.compile(r"\b[A-Z0-9]{9,}\b")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
MASK = "REDACTED"


def redact(value, key: str = ""):
    """A copy with secrets, personal data, identifiers and addresses masked. Structure and non-sensitive values stay."""
    if isinstance(value, dict):
        return {k: redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, key) for v in value]
    if value is None or isinstance(value, bool):
        return value
    if key and _SECRET_KEY.search(key):
        return MASK
    if key and (_PERSONAL_KEY.search(key) or _ID_KEY.search(key)):
        return MASK if str(value).strip() else value
    if isinstance(value, str):
        text = _BEARER.sub(r"\1 " + MASK, value)
        text = _EMAIL.sub(MASK, text)
        return _LONG_ID.sub(MASK, text)
    return value


class Recorder:
    def __init__(self, key: str, environ=None, root: Optional[Path] = None):
        self.key = key
        self.env = os.environ if environ is None else environ
        self.root = Path(root) if root else RECORDINGS

    def enabled(self) -> bool:
        return (self.env.get("VENDOR_RECORD") or "").strip() == "1" and sandbox_state(self.key, self.env)[0]

    def path(self, scenario: str) -> Path:
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown scenario {scenario!r}; record one of {', '.join(SCENARIOS)}.")
        return self.root / self.key / f"{scenario}.json"

    def record(self, scenario: str, request, reply) -> Optional[Path]:
        if not self.enabled():
            return None
        target = self.path(scenario)
        target.parent.mkdir(parents=True, exist_ok=True)
        body = {"vendor": self.key, "scenario": scenario, "request": redact(request), "reply": redact(reply)}
        target.write_text(json.dumps(body, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
        return target

    def missing(self) -> list:
        return [s for s in SCENARIOS if not self.path(s).exists()]
