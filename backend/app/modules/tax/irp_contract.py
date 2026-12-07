"""
app/modules/tax/irp_contract.py
-------------------------------
The India e-invoice (IRP) gateway contract (P1-5; Doc 02 "IRP workflow"). Separate from the tax
calculation engine: it registers an already-determined, frozen invoice with the authority through an
authorised GSP/IRP (ClearTax preferred, Masters India fallback; no vendor chosen, no credentials).

  generate_irn()          submit the frozen payload; returns IRN, AckNo, AckDt, signed invoice, signed QR
  get_irn_by_document()   what the authority holds for (seller GSTIN, FY, doc type, number): used after a
                          timeout BEFORE any resubmission
  cancel_irn()            cancel inside the authority's window
  verify_signed_qr()      check the authority signature on the QR and that it names this IRN/document

Outcomes: IrpRejected = the authority did not register (definite); IrpAmbiguous / IrpTimeout = it may
have (look up first, never resubmit blindly); IrpDuplicate = already registered (carries the ack).

The live switch is OFF: `resolve_gateway()` returns only a gateway someone registered in code, and this
repository ships no network implementation. IRP_LIVE_ENABLED alone can never create one.
"""
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

#: The authority allows cancellation of an IRN only within 24 hours of acknowledgement.
CANCEL_WINDOW_HOURS = 24


class IrpError(Exception):
    def __init__(self, message: str, code: str = "IRP_ERROR"):
        super().__init__(message)
        self.code = code


class IrpRejected(IrpError):
    """A definite refusal (schema, invalid HSN, invalid GSTIN...): nothing was registered."""


class IrpAmbiguous(IrpError):
    """The request may have been registered (timeout, 5xx after sending). Look up by document first."""


class IrpTimeout(IrpAmbiguous):
    pass


class IrpUnavailable(IrpAmbiguous):
    """The gateway cannot be asked (not configured, switched off, down): no conclusion."""


class IrpCancelRefused(IrpError):
    """Cancellation not allowed (window closed, e-way bill, already cancelled)."""


@dataclass(frozen=True)
class IrpAck:
    irn: str
    ack_no: str
    ack_date: datetime
    signed_invoice: str
    signed_qr: str
    response_digest: str


class IrpDuplicate(IrpError):
    def __init__(self, ack: IrpAck):
        super().__init__("The authority already holds this document.", "IRP_DUPLICATE")
        self.ack = ack


class IrpGateway(ABC):
    name: str = "irp-gateway"
    live: bool = False

    @abstractmethod
    def generate_irn(self, payload: dict) -> IrpAck: ...

    @abstractmethod
    def get_irn_by_document(self, seller_gstin: str, financial_year: str, document_type: str,
                            doc_number: str) -> Optional[IrpAck]: ...

    @abstractmethod
    def cancel_irn(self, irn: str, reason_code: str, remarks: str, now: Optional[datetime] = None) -> datetime: ...

    @abstractmethod
    def verify_signed_qr(self, ack: IrpAck, *, seller_gstin: str, doc_number: str) -> bool: ...


_REGISTERED: dict = {}


def live_switch_on() -> bool:
    return os.environ.get("IRP_LIVE_ENABLED", "").strip().lower() in ("1", "true", "yes")


def register_gateway(gateway: Optional[IrpGateway], key: str = "default") -> None:
    """Install (or, with None, remove) the gateway. Only reviewed code calls this."""
    if gateway is None:
        _REGISTERED.pop(key, None)
        return
    if getattr(gateway, "live", False) and not live_switch_on():
        raise RuntimeError("A live IRP gateway cannot be registered while the live switch is off.")
    _REGISTERED[key] = gateway


def resolve_gateway(key: str = "default") -> IrpGateway:
    """The registered gateway or IrpUnavailable (fail closed): nothing is registered by default."""
    gateway = _REGISTERED.get(key)
    if gateway is None:
        raise IrpUnavailable("No IRP gateway is configured.", "IRP_NOT_CONFIGURED")
    if getattr(gateway, "live", False) and not live_switch_on():
        raise IrpUnavailable("The live IRP switch is off.", "IRP_LIVE_OFF")
    return gateway
