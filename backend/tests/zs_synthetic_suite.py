"""SYNTHETIC ZoikoSuite double. NOT the real ZoikoSuite and not a statement of how it behaves.

It implements the Billing-side contract logically (OP01-OP08 of the INT-002 register, all still OPEN with the Suite team):
idempotent submit by effect id, conflict on same effect with another hash, status query, read-back, fault injection and a
tiny ledger so the golden fixtures can check closing balances. It lives under tests/ and cannot be configured in
production: ``install_test_transport`` refuses outside pytest, and nothing in app/ imports this module.
"""
from collections import defaultdict
from decimal import Decimal
from typing import Dict, List, Optional

from app.modules.zoikosuite import transport as tp
from app.modules.zoikosuite.effects import payload_hash
from app.modules.zoikosuite.reconciliation import DestinationReader, to_minor

SYNTHETIC = True


class SyntheticSuite(tp.EffectTransport, DestinationReader):
    refuses = False

    def __init__(self):
        self.effects: Dict[str, dict] = {}
        self.balances: Dict[str, Decimal] = defaultdict(lambda: Decimal("0"))      # account -> debit-positive
        self.faults: List[tp.TransportResult] = []                                  # consumed in order, one per submit
        self.lose_reply_next = False                                                # post it, but answer TIMEOUT
        self.submit_count = 0
        self.closed_periods: set = set()                                            # "YYYY-MM" the Suite will refuse

    # ── fault injection ──
    def fail_next(self, *results: tp.TransportResult):
        self.faults.extend(results)

    # ── contract ──
    def submit(self, envelope: dict) -> tp.TransportResult:
        self.submit_count += 1
        if self.faults:
            return self.faults.pop(0)
        if envelope["payloadHash"] != payload_hash(envelope["payload"]):
            return tp.TransportResult(tp.VALIDATION, code="HASH_DOES_NOT_MATCH_PAYLOAD")
        eff = envelope.get("effectiveDate") or ""
        if eff[:7] in self.closed_periods:
            return tp.TransportResult(tp.PERIOD_CLOSED, code="PERIOD_CLOSED")
        eid = envelope["effectId"]
        held = self.effects.get(eid)
        if held is not None:
            if held["payload_hash"] != envelope["payloadHash"]:
                return tp.TransportResult(tp.CONFLICT, code="SAME_EFFECT_DIFFERENT_CONTENT")
            return tp.TransportResult(tp.DUPLICATE, external_ref=held["ref"])
        for dep in envelope.get("dependencyEffectIds") or []:
            if dep not in self.effects:
                return tp.TransportResult(tp.VALIDATION, code="DEPENDENCY_NOT_POSTED")
        ref = f"SYN-{len(self.effects) + 1:05d}"
        f = envelope["payload"]["fields"]
        cur = f.get("currency") or ""
        self.effects[eid] = {"payload_hash": envelope["payloadHash"], "revision": envelope["financialRevision"], "ref": ref,
                             "currency": cur, "kind": envelope["payload"]["effect_kind"], "fields": f}
        self._post(envelope["payload"]["effect_kind"], f)
        if self.lose_reply_next:
            self.lose_reply_next = False
            return tp.TransportResult(tp.TIMEOUT)
        return tp.TransportResult(tp.POSTED, external_ref=ref)

    def query_status(self, effect_id, financial_revision) -> Optional[tp.TransportResult]:
        held = self.effects.get(effect_id)
        return None if held is None else tp.TransportResult(tp.POSTED, external_ref=held["ref"])

    def read_effect(self, effect_id) -> Optional[dict]:
        h = self.effects.get(effect_id)
        if h is None:
            return None
        f = h["fields"]
        gross = f.get("total_amount") if f.get("total_amount") is not None else f.get("amount")
        return {"payload_hash": h["payload_hash"], "revision": h["revision"], "currency": h["currency"],
                "gross_minor": to_minor(gross, h["currency"])}

    def control_totals(self):
        out: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for h in self.effects.values():
            f = h["fields"]
            gross = f.get("total_amount") if f.get("total_amount") is not None else f.get("amount")
            out[h["kind"]][h["currency"]] += to_minor(gross, h["currency"])
        return {k: dict(v) for k, v in out.items()}

    # ── tiny ledger (SYNTHETIC rules, Finance signature pending) ──
    def _post(self, kind: str, f: dict):
        d = lambda k: Decimal(str(f.get(k) or "0"))  # noqa: E731
        b = self.balances
        if kind in ("INVOICE_ISSUED", "DEBIT_NOTE_ISSUED"):
            b["AR"] += d("total_amount"); b["REVENUE"] -= d("subtotal"); b["TAX_PAYABLE"] -= d("tax_amount")
        elif kind == "CREDIT_NOTE_ISSUED":
            b["AR"] -= d("total_amount"); b["REVENUE_ADJUSTMENT"] += d("subtotal"); b["TAX_PAYABLE"] += d("tax_amount")
        elif kind == "PAYMENT_CLEARED":
            b["BANK_IN_TRANSIT"] += d("net_amount"); b["FEE_EXPENSE"] += d("gateway_fee")
            b["AR" if f.get("allocated", True) else "UNALLOCATED_CASH"] -= d("amount")

    def confirm_bank(self, effect_id: str):
        """Simulates the Suite-side bank feed confirming a payment (not a Billing event)."""
        net = Decimal(str(self.effects[effect_id]["fields"]["net_amount"]))
        self.balances["BANK_IN_TRANSIT"] -= net
        self.balances["BANK"] += net

    def closing(self) -> Dict[str, str]:
        return {k: str(v) for k, v in sorted(self.balances.items()) if v != 0}
