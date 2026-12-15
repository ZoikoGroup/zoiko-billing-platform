"""ZoikoSuite reconciliation (Billing side). Layer 1 is per effect id in exact minor units; layers 2 and 3 are interfaces.

Rules: no plug figure, ever. A difference is reported as a difference. Without a way to read the destination the state is
NOT_VERIFIED (never MATCHED). A run is stored once and never edited.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.modules.zoikosuite.models import SETTLED_STATES, ZoikoSuiteEffect, ZoikoSuiteOutbox, ZoikoSuiteReconRun

_EXPONENT = {"JPY": 0, "KRW": 0, "VND": 0, "CLP": 0, "ISK": 0, "KWD": 3, "BHD": 3, "OMR": 3, "JOD": 3, "TND": 3}


def to_minor(amount, currency: str) -> int:
    """Exact integer minor units. An amount with more decimals than the currency allows is refused, not rounded."""
    exp = _EXPONENT.get((currency or "").upper(), 2)
    scaled = Decimal(str(amount)) * (Decimal(10) ** exp)
    if scaled != scaled.to_integral_value():
        raise ValueError(f"{amount} is not a whole number of minor units for {currency}")
    return int(scaled)


class DestinationReader(ABC):
    """Read-back from the destination. Billing has none in production (the refusing transport has no reader)."""

    @abstractmethod
    def read_effect(self, effect_id: str) -> Optional[dict]:
        """{"payload_hash", "revision", "currency", "gross_minor"} for a posted effect, else None."""

    def control_totals(self) -> Dict[str, Dict[str, int]]:                       # layer 2
        raise NotImplementedError("layer 2 control totals are not available from this destination")

    def subledger_balances(self) -> Dict[str, int]:                              # layer 3
        raise NotImplementedError("layer 3 subledger balances are not available from this destination")


def _gross_minor(effect: ZoikoSuiteEffect) -> int:
    f = effect.payload["fields"]
    gross = f.get("total_amount") if f.get("total_amount") is not None else f.get("amount")
    return to_minor(gross, f.get("currency"))


def run_layer1(db: Session, organization_id: int, reader: Optional[DestinationReader], user_id: Optional[int] = None,
               now: Optional[datetime] = None) -> ZoikoSuiteReconRun:
    now = now or datetime.now(timezone.utc)
    effects = (db.query(ZoikoSuiteEffect).filter(ZoikoSuiteEffect.organization_id == organization_id)
               .order_by(ZoikoSuiteEffect.id).all())
    sent = {r.effect_id: r.state for r in db.query(ZoikoSuiteOutbox).filter(ZoikoSuiteOutbox.organization_id == organization_id).all()}
    items: List[dict] = []
    if not effects:
        state, totals = "NOTHING_TO_EXPORT", {"effects": 0}
    elif reader is None:
        state, totals = "NOT_VERIFIED", {"effects": len(effects), "reason": "no read-back from the destination"}
    else:
        matched = mismatch = missing = 0
        for e in effects:
            theirs = reader.read_effect(e.effect_id)
            mine = {"payload_hash": e.payload_hash, "gross_minor": _gross_minor(e), "currency": e.payload["fields"].get("currency")}
            if theirs is None:
                status = "MISSING"
                missing += 1
            elif theirs["payload_hash"] != mine["payload_hash"]:
                status = "HASH_MISMATCH"
                mismatch += 1
            elif theirs["gross_minor"] != mine["gross_minor"]:
                status = "AMOUNT_MISMATCH"
                mismatch += 1
            else:
                status = "MATCHED"
                matched += 1
            items.append({"effect_id": e.effect_id, "status": status, "delivery_state": sent.get(e.effect_id, "NOT_QUEUED"),
                          "billing_gross_minor": mine["gross_minor"],
                          "destination_gross_minor": None if theirs is None else theirs["gross_minor"]})
        state = "MISMATCH" if mismatch else ("MATCHED_AS_OF" if not missing else "PARTIAL")
        totals = {"effects": len(effects), "matched": matched, "mismatch": mismatch, "missing": missing}
    run = ZoikoSuiteReconRun(organization_id=organization_id, layer=1, state=state, as_of=now, totals=totals,
                             details={"items": items, "plug": None}, created_by=user_id)
    db.add(run)
    db.commit()
    return run


def run_layer2(reader: DestinationReader):
    """Control totals per currency and kind. Interface only until the destination offers them (register OP08)."""
    return reader.control_totals()


def run_layer3(reader: DestinationReader):
    """Subledger balances per customer. Interface only until the destination offers them (register OP08)."""
    return reader.subledger_balances()
