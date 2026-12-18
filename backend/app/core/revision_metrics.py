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
_EDIT_COUNTS = {"with_revision": 0, "without_revision": 0}
edit_logger = logging.getLogger("zoiko_billing.invoice.edit_revision")


def record_finalize(expected_revision, *, organization_id=None, invoice_id=None, via: str = "billing") -> None:
    key = "without_revision" if expected_revision is None else "with_revision"
    with _LOCK:
        _COUNTS[key] += 1
    if expected_revision is None:
        logger.warning("finalize without expected_revision (org=%s invoice=%s via=%s); it will become mandatory",
                       organization_id, invoice_id, via)


def record_edit(expected_revision, *, organization_id=None, invoice_id=None, route: str = "") -> None:
    """Same decision for the invoice edit routes (update, add item, set items): expected_revision is optional for now,
    an edit without it is counted and logged so it can be made mandatory later."""
    key = "without_revision" if expected_revision is None else "with_revision"
    with _LOCK:
        _EDIT_COUNTS[key] += 1
    if expected_revision is None:
        edit_logger.warning("invoice edit without expected_revision (org=%s invoice=%s route=%s); it will become mandatory",
                            organization_id, invoice_id, route)


def edit_snapshot() -> dict:
    with _LOCK:
        total = sum(_EDIT_COUNTS.values())
        return {**_EDIT_COUNTS, "total": total,
                "without_revision_share": None if total == 0 else round(_EDIT_COUNTS["without_revision"] / total, 4)}


def snapshot() -> dict:
    with _LOCK:
        total = sum(_COUNTS.values())
        return {**_COUNTS, "total": total,
                "without_revision_share": None if total == 0 else round(_COUNTS["without_revision"] / total, 4)}


def reset() -> None:
    with _LOCK:
        _COUNTS.update(with_revision=0, without_revision=0)
        _EDIT_COUNTS.update(with_revision=0, without_revision=0)
