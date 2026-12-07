"""
Alembic c5e7a9b1d3f4: orgs that on-request trial enforcement suspended on
first contact go back to TRIAL_RECOVERY with a full 14-day window. Dunning
or admin suspensions and anything ever paid for are left alone.
"""
import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

from app.modules.commercial.enums import CommercialSubscriptionStatus as S
from app.modules.commercial.models import CommercialAccount, CommercialSubscription
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from tests.conftest import make_organization

_PATH = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "c5e7a9b1d3f4_restore_on_request_trial_suspensions.py"


def _migration():
    spec = importlib.util.spec_from_file_location("mig_c5e7a9b1d3f4", _PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sub(db, code, status, *, paid=False, audit=None, recovery_ends_at=None):
    org = make_organization(db, code=code, name=f"{code} Co")
    acct = CommercialAccount(organization_id=org.id)
    db.add(acct)
    db.flush()
    sub = CommercialSubscription(
        commercial_account_id=acct.id, commercial_plan_id=1, status=status,
        trial_ends_at=datetime.utcnow() - timedelta(days=40), recovery_ends_at=recovery_ends_at,
        current_period_start=datetime.utcnow() - timedelta(days=60) if paid else None,
    )
    db.add(sub)
    db.flush()
    if audit is not None:
        db.add(PlatformAuditLog(
            action=PlatformAuditAction.UPDATE, entity_type="commercial_subscription",
            entity_id=sub.id, new_values=audit,
        ))
    db.commit()
    return sub


def test_repair_restores_only_on_request_trial_suspensions(db_session):
    on_request = {"status": "suspended", "reason": "recovery_window_expired", "enforced": "on_request"}
    hit = _sub(db_session, "RPR1", S.SUSPENDED, audit=on_request, recovery_ends_at=datetime.utcnow() - timedelta(days=26))
    paid = _sub(db_session, "RPR2", S.SUSPENDED, audit=on_request, paid=True)
    dunning = _sub(db_session, "RPR3", S.SUSPENDED, audit={"status": "suspended", "reason": "dunning"})
    short = _sub(db_session, "RPR4", S.TRIAL_RECOVERY, recovery_ends_at=datetime.utcnow() + timedelta(days=2),
                 audit={"status": "trial_recovery", "reason": "trial_expired", "enforced": "on_request"})

    restored, extended = _migration().repair(db_session.connection())
    db_session.commit()
    assert restored == [hit.id] and extended == [short.id]

    for s in (hit, paid, dunning, short):
        db_session.refresh(s)
    assert hit.status == S.TRIAL_RECOVERY and hit.recovery_ends_at > datetime.utcnow() + timedelta(days=13)
    assert short.recovery_ends_at > datetime.utcnow() + timedelta(days=13)
    assert paid.status == S.SUSPENDED and dunning.status == S.SUSPENDED

    # Idempotent.
    assert _migration().repair(db_session.connection()) == ([], [])
