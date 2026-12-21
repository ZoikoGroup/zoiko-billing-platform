"""BUG-58: one running subscription per customer and plan."""
from datetime import date, timedelta

import pytest

from app.core.exceptions import ConflictException
from app.modules.billing.models import BillingSubscriptionStatus as S, Contract, Subscription
from app.modules.billing.services.subscription_service import SubscriptionService
from tests.conftest import make_customer, make_organization, make_subscription, make_subscription_plan


@pytest.fixture()
def world(db_session):
    org = make_organization(db_session, code="DUP58", name="Dup Org")
    cust = make_customer(db_session, org.id, code="DUP58C")
    plan = make_subscription_plan(db_session, org.id, code="DUP58P")
    db_session.commit()
    return org, cust, plan


def _create(db, world, **kw):
    org, cust, plan = world
    return SubscriptionService(db).create_subscription(org.id, 1, kw.pop("customer_id", cust.id), kw.pop("plan_id", plan.id),
                                                       unit_price=10, **kw)


def _existing(db, world, **kw):
    org, cust, plan = world
    sub = make_subscription(db, org.id, cust.id, plan.id, subscription_number=kw.pop("number", "SUB-00001"), **kw)
    db.commit()
    return sub


@pytest.mark.parametrize("status", [S.ACTIVE, S.PAUSED, S.PAST_DUE])
def test_a_second_running_subscription_is_refused_with_a_clear_message(db_session, world, status):
    _existing(db_session, world, status=status)
    with pytest.raises(ConflictException) as err:
        _create(db_session, world)
    assert "already has a subscription to the Test Plan plan (SUB-00001" in err.value.message
    assert db_session.query(Subscription).count() == 1


@pytest.mark.parametrize("status", [S.CANCELLED, S.EXPIRED])
def test_an_ended_subscription_does_not_block_a_new_one(db_session, world, status):
    _existing(db_session, world, status=status)
    assert _create(db_session, world).id


def test_other_customer_or_other_plan_is_fine(db_session, world):
    org = world[0]
    _existing(db_session, world)
    other_customer = make_customer(db_session, org.id, code="DUP58C2", email="two@example.com")
    other_plan = make_subscription_plan(db_session, org.id, code="DUP58P2")
    db_session.commit()
    assert _create(db_session, world, customer_id=other_customer.id).id
    assert _create(db_session, world, plan_id=other_plan.id).id


def test_retrying_the_same_request_returns_the_first_subscription(db_session, world):
    first = _create(db_session, world, idempotency_key="k1", start_date=date.today())
    assert _create(db_session, world, idempotency_key="k1", start_date=date.today()).id == first.id


def test_different_contracts_are_separate_agreements_but_a_direct_one_is_not(db_session, world):
    org, cust, _ = world
    contracts = [Contract(organization_id=org.id, customer_id=cust.id, contract_number=f"C{i}", contract_name="c",
                          start_date=date.today()) for i in (1, 2)]
    db_session.add_all(contracts)
    db_session.commit()
    _existing(db_session, world, contract_id=contracts[0].id)
    assert _create(db_session, world, contract_id=contracts[1].id).id
    with pytest.raises(ConflictException):
        _create(db_session, world)


def test_a_new_one_may_start_after_the_existing_one_cancels(db_session, world):
    sub = _existing(db_session, world)
    sub.cancel_at_period_end = True
    db_session.commit()
    with pytest.raises(ConflictException):
        _create(db_session, world, start_date=sub.current_term_end - timedelta(days=1))
    assert _create(db_session, world, start_date=sub.current_term_end).id


def test_changing_plan_and_renewing_cannot_create_a_duplicate(db_session, world):
    org, cust, plan = world
    _existing(db_session, world)
    other_plan = make_subscription_plan(db_session, org.id, code="DUP58P3")
    db_session.flush()
    second = make_subscription(db_session, org.id, cust.id, other_plan.id, subscription_number="SUB-00002")
    expired = make_subscription(db_session, org.id, cust.id, plan.id, subscription_number="SUB-00003", status=S.EXPIRED)
    db_session.commit()
    svc = SubscriptionService(db_session)
    with pytest.raises(ConflictException):
        svc.change_plan(second.id, org.id, plan.id, 1)
    with pytest.raises(ConflictException):
        svc.renew_subscription(expired.id, org.id, 1)
    db_session.refresh(second)
    assert second.plan_id == other_plan.id
