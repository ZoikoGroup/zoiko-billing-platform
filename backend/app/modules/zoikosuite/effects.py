"""Stable effect identity, canonical envelope and conflict quarantine (INT-002 section 06). Billing side only.

* ``effect_id`` is deterministic from organization, seller, effect kind and source document. It has no content hash,
  batch, period or timestamp in it, so a re-export or a re-run can never create a second effect for one document.
* ``payload_hash`` is SHA-256 of a frozen canonical projection (``PROJECTION_VERSION``). Metadata that does not change
  the books (status, due date, customer code, notes) is not in the projection, so changing it creates no effect.
* Same effect + same hash returns the original. Same effect + different hash is a CONFLICT: quarantined in
  ``zs_exceptions``, the original is untouched, and nothing is reposted automatically.
* Money is exact decimal text. A float anywhere in a projection is refused.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.modules.zoikosuite.models import ZoikoSuiteEffect, ZoikoSuiteEffectKeyMap, ZoikoSuiteException

PROJECTION_VERSION = "proj/1"
# DRAFT, not agreed with the Suite team (INT-002 B08): receipt allocation effects. proj/1 stays frozen and is the default;
# these two kinds exist only in proj/2 and are recorded only while ``zoikosuite.allocation_effects`` is on for the tenant.
PROJECTION_VERSION_ALLOCATION = "proj/2"
ALLOCATION_KINDS = ("RECEIPT_ALLOCATED", "RECEIPT_UNALLOCATED")
SCHEMA_VERSION = "zoiko-billing-envelope/1"
SOURCE_SYSTEM = "zoiko-billing"

EFFECT_KINDS = {"invoice": "INVOICE_ISSUED", "credit_note": "CREDIT_NOTE_ISSUED", "debit_note": "DEBIT_NOTE_ISSUED",
                "payment_cleared": "PAYMENT_CLEARED", "payment_refunded": "PAYMENT_REFUNDED"}
EVENT_TYPES = {"RECEIPT_ALLOCATED": "billing.receipt.allocated", "RECEIPT_UNALLOCATED": "billing.receipt.unallocated",
               "INVOICE_ISSUED": "billing.invoice.issued", "CREDIT_NOTE_ISSUED": "billing.credit_note.issued",
               "DEBIT_NOTE_ISSUED": "billing.debit_note.issued", "PAYMENT_CLEARED": "billing.payment.cleared",
               "PAYMENT_REFUNDED": "billing.payment.refunded"}

# Frozen field lists. Adding or removing a field means a new PROJECTION_VERSION, never an edit in place.
_FIELDS = {
    "INVOICE_ISSUED": ["currency", "issue_date", "tax_date", "subtotal", "discount_amount", "tax_amount", "shipping_amount",
                       "round_off", "total_amount", "exchange_rate", "seller_entity_id"],
    "CREDIT_NOTE_ISSUED": ["currency", "issue_date", "subtotal", "tax_amount", "total_amount", "invoice_id"],
    "DEBIT_NOTE_ISSUED": ["currency", "issue_date", "subtotal", "tax_amount", "total_amount", "invoice_id", "seller_entity_id"],
    "PAYMENT_CLEARED": ["currency", "payment_date", "amount", "gateway_fee", "net_amount", "payment_type", "exchange_rate"],
    "PAYMENT_REFUNDED": ["currency", "payment_date", "amount", "gateway_fee", "net_amount", "payment_type", "exchange_rate"],
    # proj/2 (draft): one allocation row of a receipt (payment) against one invoice, and its full reversal.
    "RECEIPT_ALLOCATED": ["currency", "allocation_date", "amount", "payment_id", "invoice_id", "seller_entity_id"],
    "RECEIPT_UNALLOCATED": ["currency", "allocation_date", "amount", "payment_id", "invoice_id", "seller_entity_id"],
}
_INT_FIELDS = ("seller_entity_id", "invoice_id", "payment_id")


def canonical_json(value: Any) -> bytes:
    """Sorted keys, no whitespace, UTF-8, no floats, no NaN. The same value always gives the same bytes."""
    def check(v):
        if isinstance(v, float):
            raise ValueError("floats are not allowed in a canonical payload; use exact decimal strings")
        if isinstance(v, dict):
            for k, x in v.items():
                if not isinstance(k, str):
                    raise ValueError("canonical payload keys must be strings")
                check(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                check(x)
        elif isinstance(v, (datetime, date)):
            raise ValueError("dates must be ISO strings in a canonical payload")
    check(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def payload_hash(projection: dict) -> str:
    return hashlib.sha256(canonical_json(projection)).hexdigest()


def effect_id_for(organization_id: int, seller_entity_id: Optional[int], effect_kind: str, source_type: str, source_id: int) -> str:
    base = f"{organization_id}|{seller_entity_id or 0}|{effect_kind}|{source_type}|{source_id}"
    return "ze_" + hashlib.sha256(base.encode("utf-8")).hexdigest()[:40]


def effect_kind_of(candidate: dict) -> Optional[str]:
    t = candidate["type"]
    if t == "payment_allocation":
        return "RECEIPT_UNALLOCATED" if candidate["data"].get("reversed") else "RECEIPT_ALLOCATED"
    if t in ("invoice", "credit_note", "debit_note"):
        return EFFECT_KINDS[t]
    if t == "payment":
        return EFFECT_KINDS["payment_refunded"] if candidate["data"].get("status") == "refunded" else EFFECT_KINDS["payment_cleared"]
    return None          # tax components and tax lines are part of their document's effect, not effects of their own


def projection_for(kind: str, candidate: dict, components: Optional[List[dict]] = None) -> dict:
    data = candidate["data"]
    body = {f: (None if data.get(f) is None else (data[f] if f in _INT_FIELDS else str(data[f])))
            for f in _FIELDS[kind]}
    body["currency"] = candidate.get("currency") or ""
    out = {"projection_version": PROJECTION_VERSION_ALLOCATION if kind in ALLOCATION_KINDS else PROJECTION_VERSION,
           "effect_kind": kind, "fields": body}
    if kind in ("INVOICE_ISSUED", "CREDIT_NOTE_ISSUED", "DEBIT_NOTE_ISSUED"):
        out["tax_components"] = sorted(
            ({"component_code": c.get("component_code"), "rate": c.get("rate"), "amount": c.get("amount")} for c in (components or [])),
            key=lambda c: (str(c["component_code"]), str(c["rate"]), str(c["amount"])))
    return out


class EffectRegistry:
    """Records effects and quarantines conflicts. Tenant scoped on every query."""

    def __init__(self, db: Session):
        self.db = db

    def record(self, organization_id: int, candidate: dict, components: Optional[List[dict]] = None,
               legacy_key: Optional[str] = None) -> Tuple[str, Optional[ZoikoSuiteEffect]]:
        """Returns (outcome, effect): CREATED, UNCHANGED or CONFLICT (effect is the ORIGINAL row in every case)."""
        kind = effect_kind_of(candidate)
        if kind is None:
            return "NOT_AN_EFFECT", None
        seller = candidate["data"].get("seller_entity_id")
        eid = effect_id_for(organization_id, seller, kind, candidate["type"], candidate["id"])
        proj = projection_for(kind, candidate, components)
        h = payload_hash(proj)
        existing = (self.db.query(ZoikoSuiteEffect).filter(ZoikoSuiteEffect.organization_id == organization_id,
                                                           ZoikoSuiteEffect.effect_id == eid).first())
        if existing is None:
            existing = ZoikoSuiteEffect(organization_id=organization_id, effect_id=eid, effect_kind=kind,
                                        source_type=candidate["type"], source_id=candidate["id"], seller_entity_id=seller,
                                        financial_revision=1, payload_hash=h, payload=proj)
            self.db.add(existing)
            outcome = "CREATED"
        elif existing.payload_hash == h:
            outcome = "UNCHANGED"
        else:
            self.db.add(ZoikoSuiteException(
                organization_id=organization_id, effect_id=eid, kind="CONFLICT", status="OPEN",
                detail={"recorded_hash": existing.payload_hash, "new_hash": h, "financial_revision": existing.financial_revision,
                        "action": "quarantined; never reposted automatically; a person decides"}))
            outcome = "CONFLICT"
        if legacy_key:
            self.map_legacy_key(organization_id, legacy_key, eid)
        self.db.flush()
        return outcome, existing

    def map_legacy_key(self, organization_id: int, legacy_key: str, eid: str) -> None:
        row = (self.db.query(ZoikoSuiteEffectKeyMap).filter(ZoikoSuiteEffectKeyMap.organization_id == organization_id,
                                                           ZoikoSuiteEffectKeyMap.legacy_key == legacy_key).first())
        if row is None:
            self.db.add(ZoikoSuiteEffectKeyMap(organization_id=organization_id, legacy_key=legacy_key, effect_id=eid))

    def open_exceptions(self, organization_id: int) -> List[ZoikoSuiteException]:
        return (self.db.query(ZoikoSuiteException).filter(ZoikoSuiteException.organization_id == organization_id,
                                                          ZoikoSuiteException.status == "OPEN").order_by(ZoikoSuiteException.id).all())


def build_envelope(effect: ZoikoSuiteEffect, *, occurred_at: str, effective_date: Optional[str], correlation_id: str,
                   causation_id: Optional[str] = None, binding_id: Optional[str] = None, binding_epoch: Optional[int] = None,
                   dependency_effect_ids: Optional[List[str]] = None) -> dict:
    """INT-002 section 06 envelope. ``binding_id`` / ``binding_epoch`` stay None until a binding exists (register B01-B12).
    ``eventId`` is deterministic per effect and revision, so a retry carries the same id."""
    event_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{effect.effect_id}|{effect.financial_revision}"))
    return {
        "schemaVersion": SCHEMA_VERSION, "eventId": event_id, "eventType": f"{EVENT_TYPES[effect.effect_kind]}.v1",
        "correlationId": correlation_id, "causationId": causation_id, "sourceSystem": SOURCE_SYSTEM,
        "tenantId": effect.organization_id, "sellerEntityId": effect.seller_entity_id, "bindingId": binding_id,
        "bindingEpoch": binding_epoch, "sourceType": effect.source_type, "sourceId": effect.source_id,
        "effectId": effect.effect_id, "financialRevision": effect.financial_revision, "occurredAt": occurred_at,
        "effectiveDate": effective_date, "payloadHash": effect.payload_hash,
        "dependencyEffectIds": sorted(dependency_effect_ids or []), "payload": effect.payload,
    }
