"""A new evaluation program may only configure what the system really does:
the trial ends with the customer paying to continue, and otherwise the account
is suspended. Auto-charge and downgrade do not exist, so they are refused."""

from types import SimpleNamespace

import pytest

from app.core.exceptions import BadRequestException
from app.modules.commercial.commercial_billing_router import EvaluationProgramCreateRequest, create_evaluation_program
from app.modules.commercial.enums import CommercialEvaluationConversionPolicy, CommercialEvaluationExpiryAction
from app.modules.commercial.models import CommercialPlan

ADMIN = SimpleNamespace(id=1)


def _plan(db):
    plan = CommercialPlan(plan_code="EVALP", plan_name="Eval Plan", status="active")
    db.add(plan)
    db.flush()
    return plan


def _create(db, plan, **kw):
    return create_evaluation_program(EvaluationProgramCreateRequest(plan_id=plan.id, duration_days=14, **kw), db, ADMIN)


def test_manual_conversion_and_suspend_is_accepted(db_session):
    out = _create(db_session, _plan(db_session))
    assert out["conversion_policy"] == "manual" and out["expiry_action"] == "suspend"


@pytest.mark.parametrize("kw", [
    {"conversion_policy": CommercialEvaluationConversionPolicy.AUTO_CHARGE_ON_EXPIRY},
    {"expiry_action": CommercialEvaluationExpiryAction.DOWNGRADE},
])
def test_auto_charge_and_downgrade_are_refused_for_new_programs(db_session, kw):
    plan = _plan(db_session)
    with pytest.raises(BadRequestException, match="supported"):
        _create(db_session, plan, **kw)
