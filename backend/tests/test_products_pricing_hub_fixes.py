"""
tests/test_products_pricing_hub_fixes.py
----------------------------------------
Super Admin "Products & Pricing" hub fixes:

* Plan price / max users / max storage are range-checked in every schema
  that carries them (plan create/update, plan-version create/update).
* Evaluation programs report who created/approved them by name + email,
  not just a user id.
* Usage counters can be filtered by period server-side.
"""
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.exceptions import BadRequestException
from app.modules.auth.models import User, UserRole
from app.modules.commercial.enums import EntitlementValueType
from app.modules.commercial.models import CommercialEvaluationProgram, UsageCounter
from app.modules.commercial.plan_limits import (
    PLAN_MAX_STORAGE_GB_MAX,
    PLAN_MAX_USERS_MAX,
    PLAN_PRICE_MAX,
)
from app.modules.commercial.schemas import (
    CommercialPlanCreate,
    CommercialPlanUpdate,
    CommercialPlanVersionUpdate,
)
from app.modules.super_admin.schemas import CommercialPlanVersionCreate
from tests.conftest import make_organization
from tests.test_commercial_entitlements import _definition, _plan


# ── Bug 6: plan price / limit validation ────────────────────────────────────

def _create(**fields):
    return CommercialPlanCreate(plan_code="std", plan_name="Standard", **fields)


def _errors(exc_info) -> str:
    return " | ".join(e["msg"] for e in exc_info.value.errors())


def test_blank_price_and_limits_stay_allowed():
    plan = _create()
    assert plan.price_amount is None and plan.max_users is None and plan.max_storage_gb is None
    plan = _create(price_amount="", max_users="", max_storage_gb="")
    assert plan.price_amount is None and plan.max_users is None and plan.max_storage_gb is None


def test_valid_values_are_accepted_and_normalised():
    plan = _create(price_amount="49.9", max_users=25, max_storage_gb="100")
    assert plan.price_amount == Decimal("49.90")
    assert plan.max_users == 25
    assert plan.max_storage_gb == 100
    edge = _create(price_amount=PLAN_PRICE_MAX, max_users=PLAN_MAX_USERS_MAX, max_storage_gb=PLAN_MAX_STORAGE_GB_MAX)
    assert edge.price_amount == PLAN_PRICE_MAX
    assert _create(price_amount=0).price_amount == Decimal("0.00")
    # Trailing zeros past 2 dp don't change the value, so they are fine.
    assert _create(price_amount="10.500").price_amount == Decimal("10.50")


@pytest.mark.parametrize("price", [-1, "-0.01", "1000000.01", 10**12, "NaN", "Infinity", "abc", True])
def test_price_out_of_range_or_not_a_number_is_rejected(price):
    with pytest.raises(ValidationError) as exc_info:
        _create(price_amount=price)
    assert "Price must be between 0 and 1,000,000" in _errors(exc_info)


def test_price_with_more_than_two_decimals_is_rejected():
    with pytest.raises(ValidationError) as exc_info:
        _create(price_amount="9.99999999999999999999999999999999999999999999999999")
    assert "at most 2 decimal places" in _errors(exc_info)


@pytest.mark.parametrize("users", [0, -5, 100_001, 1.5, "2.5", "ten", True])
def test_max_users_must_be_whole_number_in_range(users):
    with pytest.raises(ValidationError) as exc_info:
        _create(max_users=users)
    assert "Max users must be a whole number between 1 and 100,000" in _errors(exc_info)


@pytest.mark.parametrize("storage", [0, -1, PLAN_MAX_STORAGE_GB_MAX + 1, 0.5])
def test_max_storage_must_be_whole_number_in_range(storage):
    with pytest.raises(ValidationError) as exc_info:
        _create(max_storage_gb=storage)
    assert "Max storage (GB) must be a whole number between 1 and 100,000" in _errors(exc_info)


@pytest.mark.parametrize(
    "factory",
    [
        lambda **kw: CommercialPlanUpdate(**kw),
        lambda **kw: CommercialPlanVersionUpdate(**kw),
        lambda **kw: CommercialPlanVersionCreate(plan_name="Standard v2", **kw),
    ],
)
def test_update_and_version_schemas_apply_the_same_limits(factory):
    assert factory(price_amount="19.99", max_users=10, max_storage_gb=5).price_amount == Decimal("19.99")
    for bad in ({"price_amount": -1}, {"price_amount": "1.234"}, {"max_users": 0}, {"max_storage_gb": 10**9}):
        with pytest.raises(ValidationError):
            factory(**bad)


# ── Bug 7: evaluation program actor names ───────────────────────────────────

def _user(db, email, first, last):
    user = User(
        email=email, hashed_password="x", role=UserRole.SUPER_ADMIN,
        first_name=first, last_name=last, is_active=True, is_verified=True,
    )
    db.add(user)
    db.commit()
    return user


def test_evaluation_program_list_resolves_creator_and_approver(db_session):
    from app.modules.commercial.commercial_billing_router import (
        approve_evaluation_program,
        list_evaluation_programs,
    )

    creator = _user(db_session, "ava.creator@example.com", "Ava", "Creator")
    approver = _user(db_session, "ben.approver@example.com", "Ben", "Approver")
    plan = _plan(db_session, "EVNAMES")
    program = CommercialEvaluationProgram(plan_id=plan.id, duration_days=30, created_by=creator.id)
    db_session.add(program)
    db_session.commit()

    listed = next(p for p in list_evaluation_programs(db=db_session) if p["id"] == program.id)
    assert listed["created_by"] == creator.id
    assert listed["created_by_name"] == "Ava Creator"
    assert listed["created_by_email"] == "ava.creator@example.com"
    assert listed["approved_by_name"] is None and listed["approved_by_email"] is None
    assert listed["plan_name"] == "Evnames"

    approved = approve_evaluation_program(program.id, db=db_session, current_user=SimpleNamespace(id=approver.id))
    assert approved["approved_by_name"] == "Ben Approver"
    assert approved["approved_by_email"] == "ben.approver@example.com"
    assert approved["created_by_name"] == "Ava Creator"


def test_evaluation_program_with_unknown_creator_has_no_name(db_session):
    from app.modules.commercial.commercial_billing_router import list_evaluation_programs

    plan = _plan(db_session, "EVGHOST")
    program = CommercialEvaluationProgram(plan_id=plan.id, duration_days=14, created_by=None)
    db_session.add(program)
    db_session.commit()
    listed = next(p for p in list_evaluation_programs(db=db_session) if p["id"] == program.id)
    assert listed["created_by"] is None and listed["created_by_name"] is None


# ── Bug 8: usage counters period filter ─────────────────────────────────────

def test_usage_counters_filter_by_period(db_session):
    from app.modules.super_admin.router import list_commercial_usage_counters

    org = make_organization(db_session, code="PERIODORG", name="Period Org")
    definition = _definition(db_session, "period.test.key", EntitlementValueType.INTEGER)
    db_session.commit()
    for window_key in ("2026-11", "2026-12", "2026-12-03"):
        db_session.add(UsageCounter(
            organization_id=org.id, entitlement_definition_id=definition.id, window_key=window_key, count=1,
        ))
    db_session.commit()

    def keys(period):
        result = list_commercial_usage_counters(
            organization_id=org.id, entitlement_key="", period=period,
            current_user=SimpleNamespace(id=1), db=db_session,
        )
        return sorted(c.window_key for c in result.counters)

    assert keys("") == ["2026-11", "2026-12", "2026-12-03"]
    assert keys("2026-12") == ["2026-12", "2026-12-03"]  # month includes its daily windows
    assert keys("2026-12-03") == ["2026-12-03"]
    assert keys("2026-10") == []
    with pytest.raises(BadRequestException):
        keys("December")
