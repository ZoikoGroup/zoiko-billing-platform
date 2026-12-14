"""core/revision_metrics.py
--------------------------
ARCH-09-API (decided 9 Dec, pending CTO confirmation): expected_revision on finalize is optional for now. Every
finalize that arrives without it is counted here and logged as a warning, so the day it becomes mandatory can be
chosen from data (see RELEASE notes). In-process and resets on restart, like core/api_metrics.py."""
import logging
import threading

logger = logging.getLogger("zoiko_billing.invoice.finalize_revision")
_LOCK = threading.Lock()
_COUNTS = {"with_revision": 0, "without_revision": 0}


def record_finalize(expected_revision, *, organization_id=None, invoice_id=None, via: str = "billing") -> None:
    key = "without_revision" if expected_revision is None else "with_revision"
    with _LOCK:
        _COUNTS[key] += 1
    if expected_revision is None:
        logger.warning("finalize without expected_revision (org=%s invoice=%s via=%s); it will become mandatory",
                       organization_id, invoice_id, via)


def snapshot() -> dict:
    with _LOCK:
        total = sum(_COUNTS.values())
        return {**_COUNTS, "total": total,
                "without_revision_share": None if total == 0 else round(_COUNTS["without_revision"] / total, 4)}


def reset() -> None:
    with _LOCK:
        _COUNTS.update(with_revision=0, without_revision=0)
