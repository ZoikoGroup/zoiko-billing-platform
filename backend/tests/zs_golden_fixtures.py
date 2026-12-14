"""Golden fixtures F01-F12 (INT-004). SYNTHETIC. Finance signature pending: the amounts come from the INT-004 worked example;
the posting rules in zs_synthetic_suite.py are NOT approved accounting policy until Finance signs them."""
from app.modules.zoikosuite.effects import PROJECTION_VERSION, payload_hash

STATUS = "SYNTHETIC - Finance signature pending"


def envelope(effect_id, kind, *, net="0.00", tax="0.00", gross="0.00", fee="0.00", pay_net=None, deps=(), allocated=True,
             currency="USD", revision=1, effective="2026-11-05"):
    fields = {"currency": currency, "issue_date": effective, "payment_date": effective, "subtotal": net, "tax_amount": tax,
              "total_amount": gross, "amount": gross, "gateway_fee": fee, "net_amount": pay_net or net, "allocated": allocated}
    payload = {"projection_version": PROJECTION_VERSION, "effect_kind": kind, "fields": fields}
    return {"schemaVersion": "zoiko-billing-envelope/1", "eventId": f"ev-{effect_id}-{revision}", "eventType": "synthetic",
            "correlationId": "synthetic", "causationId": None, "sourceSystem": "zoiko-billing", "tenantId": 1,
            "sellerEntityId": 1, "bindingId": None, "bindingEpoch": None, "sourceType": "synthetic", "sourceId": 1,
            "effectId": effect_id, "financialRevision": revision, "occurredAt": "2026-11-05T00:00:00Z",
            "effectiveDate": effective, "payloadHash": payload_hash(payload), "dependencyEffectIds": sorted(deps),
            "payload": payload}


INV = envelope("ze_inv", "INVOICE_ISSUED", net="100.00", tax="10.00", gross="110.00")
CN = envelope("ze_cn", "CREDIT_NOTE_ISSUED", net="20.00", tax="2.00", gross="22.00", deps=["ze_inv"])
PAY = envelope("ze_pay", "PAYMENT_CLEARED", gross="88.00", fee="3.00", pay_net="85.00", deps=["ze_inv"])
DN = envelope("ze_dn", "DEBIT_NOTE_ISSUED", net="10.00", tax="1.00", gross="11.00", deps=["ze_inv"])
PAY_PARTIAL = envelope("ze_pay40", "PAYMENT_CLEARED", gross="40.00", fee="0.00", pay_net="40.00", deps=["ze_inv"])
PAY_UNALLOC = envelope("ze_pay125", "PAYMENT_CLEARED", gross="125.00", fee="0.00", pay_net="125.00", allocated=False)

# id -> (title, expected closing balances after the steps named in the test). Zero accounts are omitted.
EXPECTED = {
    "F01": ("invoice $110", {"AR": "110.00", "REVENUE": "-100.00", "TAX_PAYABLE": "-10.00"}),
    "F02": ("credit note $22", {"AR": "88.00", "REVENUE": "-100.00", "REVENUE_ADJUSTMENT": "20.00", "TAX_PAYABLE": "-8.00"}),
    "F03": ("payment $88, fee $3, net $85 (in transit)",
            {"BANK_IN_TRANSIT": "85.00", "FEE_EXPENSE": "3.00", "REVENUE": "-100.00", "REVENUE_ADJUSTMENT": "20.00", "TAX_PAYABLE": "-8.00"}),
    "F07": ("bank confirmation",
            {"BANK": "85.00", "FEE_EXPENSE": "3.00", "REVENUE": "-100.00", "REVENUE_ADJUSTMENT": "20.00", "TAX_PAYABLE": "-8.00"}),
    "F08": ("debit note +$11 on its own", {"AR": "121.00", "REVENUE": "-110.00", "TAX_PAYABLE": "-11.00"}),
    "F09": ("partial payment $40", {"AR": "70.00", "BANK_IN_TRANSIT": "40.00", "REVENUE": "-100.00", "TAX_PAYABLE": "-10.00"}),
    "F10": ("unallocated payment $125", {"BANK_IN_TRANSIT": "125.00", "UNALLOCATED_CASH": "-125.00"}),
}
