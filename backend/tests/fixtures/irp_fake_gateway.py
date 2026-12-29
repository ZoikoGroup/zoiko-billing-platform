"""A fake IRP gateway for tests (P1-5): deterministic, in memory, no network, no credentials.

Modes (set .mode, applies to generate_irn):
  accept                 registers and answers
  reject_hsn             IrpRejected (invalid HSN/SAC)
  timeout_before         raises IrpTimeout, nothing registered
  timeout_after_accept   registers, then raises IrpTimeout (the answer was lost)
  qr_mismatch            registers but the QR names another IRN
  lookup_down            get_irn_by_document is unavailable
The IRN is the SHA-256 of seller GSTIN + FY + document type + number, as the real IRN is."""
import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.modules.tax.einvoice_inv01 import identity
from app.modules.tax.irp_contract import (
    CANCEL_WINDOW_HOURS, IrpAck, IrpAmbiguous, IrpCancelRefused, IrpDuplicate, IrpGateway, IrpRejected, IrpTimeout,
)

_KEY = b"fake-irp-signing-key-not-a-secret"


def make_irn(gstin: str, fy: str, doc_type: str, number: str) -> str:
    return hashlib.sha256(f"{gstin}{fy}{doc_type}{number}".encode()).hexdigest()


def _sign(body: dict) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(body, sort_keys=True).encode()).decode()
    return raw + "." + hmac.new(_KEY, raw.encode(), hashlib.sha256).hexdigest()


def _unsign(token: str) -> Optional[dict]:
    try:
        raw, sig = token.rsplit(".", 1)
    except ValueError:
        return None
    if not hmac.compare_digest(sig, hmac.new(_KEY, raw.encode(), hashlib.sha256).hexdigest()):
        return None
    return json.loads(base64.urlsafe_b64decode(raw.encode()))


class FakeIrpGateway(IrpGateway):
    name = "fake-irp"
    live = False

    def __init__(self, clock=None):
        self.mode = "accept"
        self.store = {}                     # (gstin, fy, type, number) -> IrpAck
        self.cancelled = set()
        self.calls = []                     # (operation, document number or irn)
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _register(self, p: dict) -> IrpAck:
        p = {**identity(p), "Digest": p.get("Digest")}         # either form of the payload
        key = (p["SellerGstin"], p["FinancialYear"], p["DocType"], p["DocNo"])
        if key in self.store:
            raise IrpDuplicate(self.store[key])
        irn = make_irn(*key)
        now = self.clock()
        qr_irn = "0" * 64 if self.mode == "qr_mismatch" else irn
        ack_no = str(100000000000000 + len(self.store) + 1)
        body = {"Irn": irn, "AckNo": ack_no, "DocNo": p["DocNo"], "SellerGstin": p["SellerGstin"]}
        ack = IrpAck(irn=irn, ack_no=ack_no, ack_date=now, signed_invoice=_sign({**body, "Digest": p.get("Digest")}),
                     signed_qr=_sign({**body, "Irn": qr_irn}),
                     response_digest=hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest())
        self.store[key] = ack
        return ack

    def generate_irn(self, payload: dict) -> IrpAck:
        self.calls.append(("generate", identity(payload)["DocNo"]))
        if self.mode == "reject_hsn":
            raise IrpRejected("Invalid HSN/SAC code on an item line.", "IRP_2176")
        if self.mode == "timeout_before":
            raise IrpTimeout("The gateway did not answer in time.", "IRP_TIMEOUT")
        ack = self._register(payload)
        if self.mode == "timeout_after_accept":
            raise IrpTimeout("The gateway did not answer in time.", "IRP_TIMEOUT")
        return ack

    def get_irn_by_document(self, seller_gstin, financial_year, document_type, doc_number):
        self.calls.append(("lookup", doc_number))
        if self.mode == "lookup_down":
            raise IrpAmbiguous("The gateway is unavailable.", "IRP_DOWN")
        return self.store.get((seller_gstin, financial_year, document_type, doc_number))

    def cancel_irn(self, irn, reason_code, remarks, now=None):
        self.calls.append(("cancel", irn))
        ack = next((a for a in self.store.values() if a.irn == irn), None)
        now = now or self.clock()
        if ack is None or irn in self.cancelled:
            raise IrpCancelRefused("No active IRN to cancel.", "IRP_CANCEL_NOT_FOUND")
        if now - ack.ack_date > timedelta(hours=CANCEL_WINDOW_HOURS):
            raise IrpCancelRefused("The cancellation window has closed.", "IRP_CANCEL_WINDOW")
        self.cancelled.add(irn)
        return now

    def verify_signed_qr(self, ack, *, seller_gstin, doc_number):
        body = _unsign(ack.signed_qr)
        return bool(body) and body.get("Irn") == ack.irn and body.get("SellerGstin") == seller_gstin \
            and body.get("DocNo") == doc_number
