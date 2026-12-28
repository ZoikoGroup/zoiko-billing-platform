"""One rule for every tenant tax decision (28 Dec 2026, items 67, 75 and 78): approving and rejecting both say why, in at least
10 characters. The reason is kept on the record and in the audit log. Decisions made before this rule are unchanged."""
from typing import Optional

from app.core.exceptions import BadRequestException

DECISION_REASON_MIN = 10


def require_decision_reason(reason: Optional[str], approve: bool) -> str:
    text = (reason or "").strip()
    if len(text) < DECISION_REASON_MIN:
        raise BadRequestException(f"A reason of at least {DECISION_REASON_MIN} characters is required to "
                                  f"{'approve' if approve else 'reject'} this request.")
    return text
