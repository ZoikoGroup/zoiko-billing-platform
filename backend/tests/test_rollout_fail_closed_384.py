"""Item 384 (a): when the rollout switches can't be read, a rule is never loosened. The last known values stay in use; without
them each switch takes its strict side, and a switch that changes an amount answers 503 instead of guessing."""
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.core import role_alignment, rollout
from app.core.exceptions import ForbiddenException, ServiceUnavailableException
from app.core.role_alignment import aligned_gate, capabilities_for, current_mode, guard, must_hold
from app.modules.auth.models import User, UserRole
from app.modules.tax.approval_thresholds import APPROVED, ApprovalLimit, below_limit
from tests.conftest import make_organization

ROLE_FLAG = "customer.hard_delete"


@pytest.fixture()
def world(db_session, monkeypatch):
    """`read()` makes the switches readable, `fail()` makes every read time out like a full connection pool."""
    factory = sessionmaker(bind=db_session.get_bind(), autoflush=False)
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", "off")
    monkeypatch.setattr(rollout, "_cache", {"at": float("-inf"), "rows": None, "loaded_at": 0.0})
    org = make_organization(db_session, code="FC1", name="Fail Closed")
    db_session.commit()
    tries = []

    def full():
        tries.append(1)
        raise PoolTimeout("QueuePool limit of size 5 overflow 5 reached, connection timed out")

    def store(key, mode, organization_id=None):
        db_session.add(rollout.RolloutSetting(flag_key=key, organization_id=organization_id, mode=mode, updated_at=datetime.now(timezone.utc)))
        db_session.commit()
        rollout.invalidate()

    return SimpleNamespace(db=db_session, org=org, store=store, tries=tries,
                           read=lambda: monkeypatch.setattr(rollout, "session_factory", lambda: factory()),
                           fail=lambda: monkeypatch.setattr(rollout, "session_factory", full))


def _gate(action=ROLE_FLAG):
    before = role_alignment.GATE_RULES.get(action)
    gate = aligned_gate(action, legacy={"org_admin", "billing_admin"}, aligned={"org_admin"})
    if before is not None:
        role_alignment.GATE_RULES[action] = before
    return gate


def _user(role, org):
    return SimpleNamespace(role=UserRole(role), organization_id=org.id)


def test_every_switch_says_what_it_counts_as_when_it_cannot_be_read():
    assert set(rollout.WHEN_UNKNOWN) == set(rollout.REGISTRY)
    for key, mode in rollout.WHEN_UNKNOWN.items():
        assert mode == rollout.BUSY or mode in rollout.REGISTRY[key]["modes"], key
    for key, d in rollout.REGISTRY.items():
        if d["kind"] in ("role", "approval"):
            assert rollout.WHEN_UNKNOWN[key] == "enforce", key


def test_enforce_stays_enforced_when_the_read_fails(world):
    world.read()
    world.store(ROLE_FLAG, "enforce", world.org.id)
    gate = _gate()
    with pytest.raises(ForbiddenException):
        gate(current_user=_user("billing_admin", world.org))
    world.fail()
    rollout.invalidate()
    with pytest.raises(ForbiddenException):                                  # was allowed for 10 seconds before 384
        gate(current_user=_user("billing_admin", world.org))
    assert gate(current_user=_user("org_admin", world.org))
    assert world.tries


def test_last_known_off_and_the_environment_stay_as_they_were(world, monkeypatch):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"debit_note.approval": "audit"})
    world.read()
    world.store(ROLE_FLAG, "off", world.org.id)
    assert current_mode(ROLE_FLAG, world.org.id) == "off"
    world.fail()
    rollout.invalidate()
    assert current_mode(ROLE_FLAG, world.org.id) == "off" and current_mode("debit_note.approval", world.org.id) == "audit"
    assert rollout.is_on("billing.discount_before_tax", world.org.id, False) is False      # known, so no 503


def test_a_first_read_that_fails_takes_the_strict_side(world):
    world.fail()
    world.db.add(User(email="fa384@example.com", hashed_password="x", role=UserRole.FINANCE_APPROVER, organization_id=world.org.id,
                      first_name="F", last_name="A", is_active=True, is_verified=True))
    world.db.commit()
    with pytest.raises(ForbiddenException):
        _gate()(current_user=_user("billing_admin", world.org))
    assert must_hold(world.db, "debit_note.approval", world.org.id) is True                 # waits for the Finance Approver
    with pytest.raises(ForbiddenException):
        guard(world.db, "org_users.last_admin_guard", world.org.id, True, "The last Org Admin stays")
    assert current_mode("tenant_period_close", world.org.id) == "enforce"


def test_an_approval_is_never_skipped_on_a_guess(world, monkeypatch):
    monkeypatch.setattr(settings, "APPROVAL_THRESHOLD_MODE", "enforce", raising=False)     # even with the environment on
    world.db.add(ApprovalLimit(organization_id=world.org.id, currency="GBP", amount=100, state=APPROVED, reason="Small amounts",
                               proposed_by=1, proposed_at=datetime.now(timezone.utc)))
    world.db.commit()
    world.read()
    assert below_limit(world.db, world.org.id, "GBP", 5) is True
    world.fail()
    rollout._cache.update(at=float("-inf"), rows=None)
    assert below_limit(world.db, world.org.id, "GBP", 5) is False
    assert not rollout.is_on("tax_policy_approval.GB", world.org.id, True) and not rollout.is_on("tenant_regime_migration", world.org.id, True)


@pytest.mark.parametrize("ask", ["discount", "contract", "outbox"])
def test_an_amount_or_a_financial_record_is_never_guessed(world, ask):
    from app.modules.billing.services.calculation_service import discount_before_tax_enabled
    from app.modules.billing.services.subscription_service import contract_lines_enabled
    from app.modules.zoikosuite.recording import enabled

    world.fail()
    with pytest.raises(ServiceUnavailableException) as err:
        {"discount": discount_before_tax_enabled, "contract": contract_lines_enabled, "outbox": enabled}[ask](world.org.id)
    assert err.value.status_code == 503


def test_old_values_are_not_trusted_for_ever_and_recovery_is_quick(world):
    world.read()
    assert current_mode(ROLE_FLAG, world.org.id) == "off"
    world.fail()
    rollout.invalidate()
    rollout._cache["loaded_at"] = time.monotonic() - rollout.LAST_KNOWN_SECONDS - 1
    assert current_mode(ROLE_FLAG, world.org.id) == "enforce"
    world.read()
    assert current_mode(ROLE_FLAG, world.org.id) == "enforce"                # the next try waits a few seconds
    rollout._cache["at"] -= rollout.RETRY_SECONDS
    assert current_mode(ROLE_FLAG, world.org.id) == "off"


def test_a_failed_read_is_not_repeated_by_every_request(world):
    world.fail()
    for _ in range(20):
        current_mode(ROLE_FLAG, world.org.id)
    assert len(world.tries) == 1


def test_a_failed_read_is_logged_as_an_error(world, caplog):
    world.fail()
    current_mode(ROLE_FLAG, world.org.id)
    assert any(r.levelname == "ERROR" and "[ROLLOUT] could not read rollout_settings" in r.getMessage() for r in caplog.records)


def test_the_capability_list_answers_with_the_strict_roles(world, monkeypatch):
    # other test files add made-up gates ("t.org") to this list, in the same process; only the real switches have a strict side
    import app.main  # noqa: F401  (loads every route, and with it every real gate)

    real = {k: v for k, v in role_alignment.GATE_RULES.items() if k in rollout.REGISTRY}
    monkeypatch.setattr(role_alignment, "GATE_RULES", real)
    assert len(real) >= 11
    world.fail()
    caps = capabilities_for("billing_admin", world.org.id)
    for action, (_legacy, aligned) in role_alignment.GATE_RULES.items():
        assert caps[action] == ("billing_admin" in aligned), action
    assert caps["approval_threshold.decide"] is False


def test_the_outbox_worker_skips_a_run_instead_of_failing(world):
    from app.modules.zoikosuite.worker_job import recording_is_on_anywhere

    world.fail()
    assert recording_is_on_anywhere(world.db) is False
