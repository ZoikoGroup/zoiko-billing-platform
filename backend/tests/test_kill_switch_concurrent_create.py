"""ensure_switch must survive another request creating the same scope first.

CI (PostgreSQL, test_payment_attempts_race_pg) saw two payment requests both find
no 'tenant_payment_attempts' row and both insert it: the loser failed with
"duplicate key value violates unique constraint ix_billing_kill_switches_scope".
Here the race is forced deterministically: the first lookup is made to miss a row
that already exists, exactly what the losing request sees.
"""
from app.modules.super_admin.kill_switch_service import BillingKillSwitchService, TENANT_PAYMENT_ATTEMPTS
from app.modules.super_admin.models import BillingKillSwitch


class _MissFirstLookup:
    """Wraps a Query so the first .first() returns None, as if the row did not exist yet."""

    def __init__(self, query, state):
        self._q, self._state = query, state

    def filter(self, *a, **k):
        return _MissFirstLookup(self._q.filter(*a, **k), self._state)

    def first(self):
        if not self._state["missed"]:
            self._state["missed"] = True
            return None
        return self._q.first()


def test_losing_the_create_race_returns_the_winners_row(db_session, monkeypatch):
    winner = BillingKillSwitch(scope=TENANT_PAYMENT_ATTEMPTS, enabled=False, reason="set by the winner")
    db_session.add(winner)
    db_session.commit()

    state = {"missed": False}
    real_query = db_session.query

    def query(*entities, **kw):
        q = real_query(*entities, **kw)
        return _MissFirstLookup(q, state) if entities and entities[0] is BillingKillSwitch else q

    monkeypatch.setattr(db_session, "query", query)
    got = BillingKillSwitchService(db_session).ensure_switch(TENANT_PAYMENT_ATTEMPTS)
    monkeypatch.setattr(db_session, "query", real_query)

    assert state["missed"]
    assert got.id == winner.id and got.enabled is False      # the winner's state, not a fresh default
    assert db_session.query(BillingKillSwitch).filter_by(scope=TENANT_PAYMENT_ATTEMPTS).count() == 1
    # The caller's transaction is still usable after the lost insert.
    db_session.add(BillingKillSwitch(scope="another_scope", enabled=True))
    db_session.commit()


def test_first_request_still_creates_the_row_enabled(db_session):
    got = BillingKillSwitchService(db_session).ensure_switch("brand_new_scope")
    db_session.commit()
    assert got.id is not None and got.enabled is True
    assert BillingKillSwitchService(db_session).ensure_switch("brand_new_scope").id == got.id
