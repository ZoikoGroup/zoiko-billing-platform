"""
app/modules/billing/services/accounting_export_contract.py
----------------------------------------------------------
The export-target contract of the accounting export (P1-7). A target receives records one batch at a
time and must treat the per-record idempotency key as the record's identity: sending the same key twice
returns DUPLICATE, never a second entry.

  ExportSink.deliver(batch_ref, records) -> {idempotency_key: SinkResult}

Shipped targets (nothing here talks to a network or holds a credential):
  file_json   writes one JSON file per batch into a configured directory (ACCOUNTING_EXPORT_DIR).
  zoikosuite  maps records to the ZoikoSuite shape and hands them to an injected transport. The default
              transport refuses every call, so there is no live path until a reviewed transport (and a
              real endpoint/credential from the secret store) is added. ACCOUNTING_EXPORT_ZOIKOSUITE_LIVE
              alone can never create one.
Tests use a fake transport (tests/fixtures/zoikosuite_fake_sink.py).
"""
import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

SINK_ACCEPTED = "accepted"
SINK_DUPLICATE = "duplicate"          # target already holds this idempotency key: counts as delivered
SINK_REJECTED = "rejected"            # definite refusal for this record
SINK_UNAVAILABLE = "unavailable"      # target cannot be asked: retry later with the same key


@dataclass(frozen=True)
class ExportRecordPayload:
    idempotency_key: str
    record_type: str
    record_id: int
    currency: str
    amount: str                        # decimal string, 2 places
    data: dict                         # accounting fields only: no customer contact data
    supersedes_key: Optional[str] = None


@dataclass(frozen=True)
class SinkResult:
    status: str
    external_ref: Optional[str] = None
    error_code: Optional[str] = None

    @property
    def delivered(self) -> bool:
        return self.status in (SINK_ACCEPTED, SINK_DUPLICATE)


class SinkUnavailable(Exception):
    """The target cannot be reached or is switched off. No record was delivered."""


class ExportSink(ABC):
    name: str = ""

    def is_connected(self, organization_id: Optional[int] = None) -> bool:
        """True when this target can really receive records for the organization. Fail closed: a target that
        cannot say so must override this; the screen and the run use it to block BEFORE any record is built."""
        return True

    @abstractmethod
    def deliver(self, batch_ref: str, records: List[ExportRecordPayload]) -> Dict[str, SinkResult]:
        ...


# ── file / JSON sink ─────────────────────────────────────────────────────

class FileJsonSink(ExportSink):
    """Writes <dir>/<batch_ref>.json. The file is rewritten from the union of what it already holds and the
    new records keyed by idempotency key, so a re-run never duplicates a line."""
    name = "file_json"

    def __init__(self, directory: Optional[str] = None):
        self.directory = directory or os.getenv("ACCOUNTING_EXPORT_DIR", "")

    def deliver(self, batch_ref: str, records: List[ExportRecordPayload]) -> Dict[str, SinkResult]:
        if not self.directory:
            raise SinkUnavailable("ACCOUNTING_EXPORT_DIR is not configured")
        path = Path(self.directory) / f"{batch_ref}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        held: Dict[str, dict] = {}
        if path.exists():
            held = {r["idempotency_key"]: r for r in json.loads(path.read_text(encoding="utf-8")).get("records", [])}
        results: Dict[str, SinkResult] = {}
        for rec in records:
            if rec.idempotency_key in held:
                results[rec.idempotency_key] = SinkResult(SINK_DUPLICATE, external_ref=batch_ref)
                continue
            held[rec.idempotency_key] = {
                "idempotency_key": rec.idempotency_key, "record_type": rec.record_type, "record_id": rec.record_id,
                "currency": rec.currency, "amount": rec.amount, "supersedes_key": rec.supersedes_key, "data": rec.data,
            }
            results[rec.idempotency_key] = SinkResult(SINK_ACCEPTED, external_ref=batch_ref)
        path.write_text(json.dumps({"batch": batch_ref, "records": list(held.values())}, sort_keys=True, indent=1),
                        encoding="utf-8")
        return results


# ── ZoikoSuite sink (transport injected; default refuses everything) ───────

class ZoikoSuiteTransport(ABC):
    @abstractmethod
    def post_entries(self, batch_ref: str, entries: List[dict]) -> List[dict]:
        """Returns one {"idempotency_key", "status": accepted|duplicate|rejected, "ref"?, "code"?} per entry."""


class _RefusingTransport(ZoikoSuiteTransport):
    def post_entries(self, batch_ref, entries):
        raise SinkUnavailable("no ZoikoSuite transport is configured (live switch off)")


_ZS_TYPE = {"invoice": "SALES_INVOICE", "payment": "RECEIPT", "credit_note": "SALES_CREDIT_NOTE",
            "debit_note": "SALES_DEBIT_NOTE", "tax_component": "TAX_LINE",
            "credit_note_tax_line": "TAX_LINE", "debit_note_tax_line": "TAX_LINE"}


def to_zoikosuite_entry(rec: ExportRecordPayload) -> dict:
    return {"externalId": rec.idempotency_key, "kind": _ZS_TYPE[rec.record_type], "sourceId": rec.record_id,
            "currency": rec.currency, "amount": rec.amount, "replaces": rec.supersedes_key, "fields": rec.data}


class ZoikoSuiteSink(ExportSink):
    name = "zoikosuite"

    def __init__(self, transport: Optional[ZoikoSuiteTransport] = None):
        self.transport = transport or _RefusingTransport()

    def is_connected(self, organization_id: Optional[int] = None) -> bool:
        # only a reviewed live transport counts; the default refusing one means "not connected" (fail closed)
        return not isinstance(self.transport, _RefusingTransport)

    def deliver(self, batch_ref, records):
        replies = self.transport.post_entries(batch_ref, [to_zoikosuite_entry(r) for r in records])
        by_key = {r.get("idempotency_key"): r for r in replies}
        out: Dict[str, SinkResult] = {}
        for rec in records:
            r = by_key.get(rec.idempotency_key)
            if r is None:
                out[rec.idempotency_key] = SinkResult(SINK_UNAVAILABLE, error_code="NO_REPLY")
            else:
                out[rec.idempotency_key] = SinkResult(r.get("status", SINK_REJECTED), r.get("ref"), r.get("code"))
        return out


# ── registry ──────────────────────────────────────────────────────────

_FACTORIES: Dict[str, Callable[[], ExportSink]] = {
    "file_json": FileJsonSink,
    "zoikosuite": ZoikoSuiteSink,
}


def register_sink(name: str, factory: Callable[[], ExportSink]) -> None:
    _FACTORIES[name] = factory


def unregister_sink(name: str) -> None:
    _FACTORIES.pop(name, None)


def available_targets() -> List[str]:
    return sorted(_FACTORIES)


TARGET_LABELS: Dict[str, str] = {"file_json": "JSON file download", "zoikosuite": "ZoikoSuite"}
ZOIKOSUITE_NOT_CONNECTED = "Not connected — available once your ZoikoSuite connection is set up"


def target_label(name: str) -> str:
    return TARGET_LABELS.get(name, name)


def target_capabilities(organization_id: Optional[int] = None) -> List[dict]:
    """What the screen shows per target: readable label, whether it can be used now, and why not."""
    out = []
    for code in available_targets():
        try:
            connected = bool(resolve_sink(code).is_connected(organization_id))
        except Exception:                                       # fail closed
            connected = False
        reason = None if connected else (ZOIKOSUITE_NOT_CONNECTED if code == "zoikosuite" else "Not available")
        out.append({"code": code, "label": target_label(code), "available": connected, "reason": reason,
                    "delivery": "download" if code == "file_json" else "push"})
    return out


def connection_status(organization_id: Optional[int] = None) -> dict:
    """Truthful ZoikoSuite connection card (INT-002 section 05). It is CONNECTED only when the sink says so; any error is
    NOT_CONNECTED. The wording never implies Billing has talked to ZoikoSuite."""
    try:
        connected = bool(resolve_sink("zoikosuite").is_connected(organization_id))
    except Exception:                                           # fail closed
        connected = False
    return {"destination": "ZoikoSuite", "state": "CONNECTED" if connected else "NOT_CONNECTED",
            "headline": "Connected" if connected else "Not connected",
            "detail": None if connected else "Connection unavailable",
            "controls_enabled": connected}


def resolve_sink(name: str) -> ExportSink:
    factory = _FACTORIES.get(name)
    if factory is None:
        raise KeyError(name)
    return factory()
