"""Restore organizations suspended on first contact by trial enforcement

When on-request trial enforcement (commercial/trial_lifecycle.py) first went
live, an org whose trial had ended long before was moved PENDING/TRIALING ->
TRIAL_RECOVERY -> SUSPENDED in a single request (its stored recovery_ends_at
was already in the past), and an org whose trial subscription had been
closed was given a brand-new SUSPENDED subscription. Their org admins were
locked out with no warning period.

The code now always grants a full recovery window from the moment an org
enters TRIAL_RECOVERY. This migration applies the same rule to the orgs it
already hit: every subscription the on-request enforcer suspended (audit
rows with new_values.enforced == "on_request" and status "suspended"), that
is still SUSPENDED and was never paid for, goes back to TRIAL_RECOVERY with
recovery_ends_at = now + 14 days. Subscriptions it put into TRIAL_RECOVERY
with less than 14 days left are extended to the same deadline.

Dunning suspensions, Super Admin suspensions and anything ever paid for are
not touched. Idempotent: a second run finds nothing to change. No audit row
is written here (platform_audit_logs is hash-chained by the app); the
affected subscription ids are printed to the migration log instead.

Revision ID: c5e7a9b1d3f4
Revises: b4f2d6a8c1e3
Create Date: 2026-12-07
"""
import json
from datetime import datetime, timedelta
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c5e7a9b1d3f4'
down_revision: Union[str, Sequence[str], None] = 'b4f2d6a8c1e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RECOVERY_DAYS = 14


def _as_dict(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes)):
        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def repair(bind, now=None):
    """Returns (restored_ids, extended_ids). Separate from upgrade() so it can be tested."""
    insp = sa.inspect(bind)
    if not (insp.has_table("platform_audit_logs") and insp.has_table("commercial_subscriptions")):
        return [], []

    rows = bind.execute(sa.text(
        "SELECT entity_id, new_values FROM platform_audit_logs "
        "WHERE entity_type = 'commercial_subscription' AND entity_id IS NOT NULL"
    )).fetchall()
    sub_ids = set()
    for entity_id, new_values in rows:
        nv = _as_dict(new_values)
        if nv.get("enforced") == "on_request" and nv.get("status") in ("suspended", "trial_recovery"):
            sub_ids.add(int(entity_id))
    if not sub_ids:
        return [], []

    now = now or datetime.utcnow()
    deadline = now + timedelta(days=RECOVERY_DAYS)
    restored, extended = [], []
    for sub_id in sorted(sub_ids):
        row = bind.execute(sa.text(
            "SELECT status, recovery_ends_at, current_period_start, converted_at "
            "FROM commercial_subscriptions WHERE id = :id"
        ), {"id": sub_id}).fetchone()
        if row is None:
            continue
        status, recovery_ends_at, period_start, converted_at = row
        if period_start is not None or converted_at is not None:
            continue  # paid for at some point: not a trial suspension
        status = (status or "").upper()
        if isinstance(recovery_ends_at, str):  # SQLite returns DateTime columns as text
            recovery_ends_at = datetime.fromisoformat(recovery_ends_at)
        if status == "SUSPENDED":
            bind.execute(sa.text(
                "UPDATE commercial_subscriptions SET status = 'TRIAL_RECOVERY', recovery_ends_at = :d "
                "WHERE id = :id AND status = 'SUSPENDED'"
            ), {"d": deadline, "id": sub_id})
            restored.append(sub_id)
        elif status == "TRIAL_RECOVERY" and (
            recovery_ends_at is None or recovery_ends_at < deadline - timedelta(days=1)
        ):
            bind.execute(sa.text(
                "UPDATE commercial_subscriptions SET recovery_ends_at = :d "
                "WHERE id = :id AND status = 'TRIAL_RECOVERY'"
            ), {"d": deadline, "id": sub_id})
            extended.append(sub_id)

    print(
        f"[c5e7a9b1d3f4] trial-enforcement repair: restored to TRIAL_RECOVERY {restored}; "
        f"recovery window extended {extended}; new recovery_ends_at {deadline.isoformat()}"
    )
    return restored, extended


def upgrade() -> None:
    repair(op.get_bind())


def downgrade() -> None:
    # Data repair only; re-suspending orgs is not something a downgrade should do.
    pass
