"""Transport interface for the outbox worker. Billing never writes to ZoikoSuite: the only transport selectable outside
tests is ``RefusingEffectTransport``. A test double may be installed only inside a pytest run (see ``install_test_transport``).
"""
from __future__ import annotations

import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

# Outcome kinds a transport can report (INT-002 section 05 error classes).
POSTED, DUPLICATE, RETRYABLE, TIMEOUT = "POSTED", "DUPLICATE", "RETRYABLE", "TIMEOUT"
UNAUTHORIZED, VALIDATION, PERIOD_CLOSED, CONFLICT = "UNAUTHORIZED", "VALIDATION", "PERIOD_CLOSED", "CONFLICT"


@dataclass
class TransportResult:
    kind: str
    external_ref: Optional[str] = None
    retry_after_seconds: Optional[int] = None
    code: Optional[str] = None


class EffectTransport(ABC):
    @abstractmethod
    def submit(self, envelope: dict) -> TransportResult: ...

    @abstractmethod
    def query_status(self, effect_id: str, financial_revision: int) -> Optional[TransportResult]:
        """What the destination holds for this effect revision (POSTED or DUPLICATE), or None when it holds nothing."""


class RefusingEffectTransport(EffectTransport):
    """Production default and the only transport selectable outside tests: refuses everything."""
    refuses = True

    def submit(self, envelope):
        raise RuntimeError("no ZoikoSuite transport is configured (live switch off)")

    def query_status(self, effect_id, financial_revision):
        raise RuntimeError("no ZoikoSuite transport is configured (live switch off)")


_test_transport: Optional[EffectTransport] = None


def install_test_transport(transport: Optional[EffectTransport]) -> None:
    """Tests only. Refused unless pytest is running, so no production configuration can select a double."""
    global _test_transport
    if transport is not None and "pytest" not in sys.modules:
        raise RuntimeError("a test transport can only be installed inside a test run")
    _test_transport = transport


def get_effect_transport() -> EffectTransport:
    return _test_transport or RefusingEffectTransport()


def transport_can_activate_binding(transport: Optional[EffectTransport] = None) -> bool:
    return not getattr(transport or get_effect_transport(), "refuses", False)
