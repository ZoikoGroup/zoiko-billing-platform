"""The one rule for a pricing plan's real state."""

from datetime import date
from typing import Optional

from sqlalchemy import and_, or_


def plan_lifecycle(is_active: bool, deleted_at, effective_from: Optional[date], effective_to: Optional[date],
                   today: Optional[date] = None) -> str:
    """archived | inactive | scheduled | expired | live.

    is_active alone said "active" for a plan that only starts next month or
    ended last month, so plan counts never matched what customers could
    actually be billed on."""
    today = today or date.today()
    if deleted_at:
        return "archived"
    if not is_active:
        return "inactive"
    if effective_from and effective_from > today:
        return "scheduled"
    if effective_to and effective_to < today:
        return "expired"
    return "live"


def plan_lifecycle_clause(model, state: str, today: Optional[date] = None):
    """SQL condition for one lifecycle state (non-archived plans)."""
    today = today or date.today()
    if state == "inactive":
        return model.is_active == False  # noqa: E712
    if state == "scheduled":
        return and_(model.is_active == True, model.effective_from > today)  # noqa: E712
    if state == "expired":
        return and_(model.is_active == True, model.effective_to.isnot(None), model.effective_to < today)  # noqa: E712
    if state == "live":
        return and_(
            model.is_active == True,  # noqa: E712
            model.effective_from <= today,
            or_(model.effective_to.is_(None), model.effective_to >= today),
        )
    raise ValueError(state)
