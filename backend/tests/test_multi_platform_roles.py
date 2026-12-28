"""A Zoiko user may hold several platform roles (21 Dec 2026): allowed combinations, refused conflicts, existing users
unchanged, the additive migration, and the guards that stay (no self-assign of sensitive roles, last holder, maker != checker)."""
import importlib.util
import pathlib

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.core.capabilities import has_capability
from app.core.exceptions import BadRequestException, ForbiddenException
from app.modules.auth.models import PlatformRole as R, User, UserPlatformRole, UserRole
from app.modules.super_admin import platform_role_service as prs

MIGRATION = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions" / "a9d3f5b7c1e4_user_platform_roles.py"


def _sa(db, email, role=None):
    u = User(email=email, hashed_password="x", role=UserRole.SUPER_ADMIN, organization_id=None, first_name="S",
             last_name="A", is_active=True, is_verified=True, platform_role=role)
    db.add(u)
    db.commit()
    return u


@pytest.fixture()
def people(db_session):
    return _sa(db_session, "pa1@multi.example", R.PLATFORM_ADMINISTRATOR), _sa(db_session, "t1@multi.example", R.AUDITOR)


def test_an_existing_single_role_user_is_unchanged(db_session, people):
    _, t = people
    assert t.platform_roles == frozenset({R.AUDITOR}) and t.platform_role == R.AUDITOR
    assert db_session.query(UserPlatformRole).count() == 0           # no backfill: the column is the fallback
    assert not has_capability(t, "platform_role.manage")


@pytest.mark.parametrize("combo", [
    [R.SUPPORT_OPERATOR, R.AUDITOR], [R.TAX_REVIEWER, R.AUDITOR], [R.TAX_PUBLISHER, R.AUDITOR],
    [R.RELIABILITY_OPERATOR, R.SECURITY_OPERATOR, R.FINANCE_READONLY], [R.PLATFORM_ADMINISTRATOR, R.TAX_REVIEWER],
])
def test_allowed_combinations_are_stored_and_the_user_holds_all(db_session, people, combo):
    admin, t = people
    out = prs.assign_roles(db_session, admin, t, combo)
    db_session.refresh(t)
    assert t.platform_roles == frozenset(combo) and set(out["platform_roles"]) == {r.value for r in combo}
    assert t.platform_role == (R.AUDITOR if R.AUDITOR in combo else combo[0])   # the old primary stays when kept


def test_capabilities_add_up_across_held_roles(db_session, people):
    admin, t = people
    only_support = _sa(db_session, "s@multi.example", R.SUPPORT_OPERATOR)
    assert not has_capability(only_support, "tax_registry.write")
    prs.assign_roles(db_session, admin, t, [R.SUPPORT_OPERATOR, R.TAX_REVIEWER])
    db_session.refresh(t)
    assert has_capability(t, "tax_registry.write")          # from tax_reviewer
    assert not has_capability(t, "platform_role.manage")     # nothing holds this but platform_administrator


@pytest.mark.parametrize("combo", [[R.TAX_REVIEWER, R.TAX_PUBLISHER], [R.AUDITOR, R.TAX_PUBLISHER, R.TAX_REVIEWER]])
def test_reviewer_plus_publisher_is_refused_with_the_reason(db_session, people, combo):
    admin, t = people
    with pytest.raises(BadRequestException) as e:
        prs.assign_roles(db_session, admin, t, combo)
    assert e.value.error_code == "ROLE_CONFLICT" and e.value.status_code == 409 and "propose" in e.value.message
    db_session.refresh(t)
    assert t.platform_roles == frozenset({R.AUDITOR})        # nothing changed
    assert db_session.query(UserPlatformRole).count() == 0


def test_adding_the_conflicting_role_to_a_holder_is_refused(db_session, people):
    admin, t = people
    prs.assign_roles(db_session, admin, t, [R.TAX_REVIEWER])
    with pytest.raises(BadRequestException) as e:
        prs.assign_roles(db_session, admin, t, [R.TAX_REVIEWER, R.TAX_PUBLISHER])
    assert e.value.error_code == "ROLE_CONFLICT"


def test_the_single_role_call_replaces_every_role(db_session, people):
    admin, t = people
    prs.assign_roles(db_session, admin, t, [R.SUPPORT_OPERATOR, R.AUDITOR])
    prs.assign(db_session, admin, t, R.SECURITY_OPERATOR)
    db_session.refresh(t)
    assert t.platform_roles == frozenset({R.SECURITY_OPERATOR}) and db_session.query(UserPlatformRole).count() == 1


def test_an_empty_list_is_refused(db_session, people):
    admin, t = people
    with pytest.raises(BadRequestException):
        prs.assign_roles(db_session, admin, t, [])


def test_nobody_gives_themselves_a_sensitive_role_but_can_add_a_plain_one(db_session, people):
    admin, _ = people
    with pytest.raises(ForbiddenException):
        prs.assign_roles(db_session, admin, admin, [R.PLATFORM_ADMINISTRATOR, R.TAX_PUBLISHER])
    prs.assign_roles(db_session, admin, admin, [R.PLATFORM_ADMINISTRATOR, R.AUDITOR])     # not sensitive: allowed
    assert admin.platform_roles == frozenset({R.PLATFORM_ADMINISTRATOR, R.AUDITOR})


def test_sensitive_changes_need_the_step_up_and_a_plain_one_does_not(db_session, people):
    admin, t = people
    calls = []
    prs.assign_roles(db_session, admin, t, [R.AUDITOR, R.SUPPORT_OPERATOR], step_up=lambda: calls.append(1))
    assert calls == []
    prs.assign_roles(db_session, admin, t, [R.AUDITOR, R.TAX_PUBLISHER], step_up=lambda: calls.append(1))
    assert calls == [1]


def test_losing_the_signatory_role_clears_gates_and_the_audit_lists_added_and_removed(db_session, people):
    from app.modules.super_admin.models import PlatformAuditLog

    admin, t = people
    prs.assign_roles(db_session, admin, t, [R.RELEASE_SIGNATORY, R.AUDITOR], gates=["G1", "G2"])
    assert prs.current_gates(db_session, t.id) == ["G1", "G2"]
    prs.assign_roles(db_session, admin, t, [R.AUDITOR])
    assert prs.current_gates(db_session, t.id) == []
    rows = db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_id == t.id).order_by(PlatformAuditLog.id).all()
    meta = rows[-1].metadata_json if hasattr(rows[-1], "metadata_json") else rows[-1].metadata_
    assert meta["removed"] == ["release_signatory"] and meta["new_roles"] == ["auditor"]


def test_queries_find_a_holder_through_either_the_column_or_a_link_row(db_session, people):
    admin, t = people
    prs.assign_roles(db_session, admin, t, [R.AUDITOR, R.TENANT_TAX_APPROVER])
    ids = {u.id for u in db_session.query(User).filter(User.holds_platform_role(R.TENANT_TAX_APPROVER))}
    assert ids == {t.id}
    assert {u.id for u in db_session.query(User).filter(User.holds_platform_role(R.PLATFORM_ADMINISTRATOR))} == {admin.id}


def test_a_secondary_role_holder_counts_for_the_last_approver_guard(db_session, people):
    admin, t = people
    other = _sa(db_session, "o@multi.example", R.AUDITOR)
    prs.assign_roles(db_session, admin, t, [R.AUDITOR, R.TENANT_TAX_APPROVER])
    assert prs.other_active_approvers(db_session, other) == 1


def test_the_role_listing_shows_every_role_and_the_conflict_matrix(db_session, people):
    admin, t = people
    prs.assign_roles(db_session, admin, t, [R.AUDITOR, R.SUPPORT_OPERATOR])
    d = prs.describe(db_session, t)
    assert d["platform_roles"] == ["auditor", "support_operator"]
    assert d["role_conflicts"][0]["roles"] == ["tax_publisher", "tax_reviewer"]


def test_a_rollout_move_to_enforce_still_needs_a_different_person_even_with_many_roles(db_session, people):
    from app.core import rollout

    admin, _ = people
    prs.assign_roles(db_session, admin, admin, [R.PLATFORM_ADMINISTRATOR, R.AUDITOR])
    assert admin.platform_roles >= {R.PLATFORM_ADMINISTRATOR, R.AUDITOR}
    src = pathlib.Path(rollout.__file__).read_text(encoding="utf-8")
    assert "ch.requested_by == actor.id" in src                # compared by user id, never by role


def test_the_migration_is_additive_idempotent_and_downgrade_drops_only_the_table():
    spec = importlib.util.spec_from_file_location("mig_a9d3f5b7c1e4", MIGRATION)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.down_revision == "f7c2a9e4b6d1" and mig.revision == "a9d3f5b7c1e4"
    engine = sa.create_engine("sqlite:///:memory:")
    md = sa.MetaData()
    sa.Table("users", md, sa.Column("id", sa.Integer, primary_key=True), sa.Column("platform_role", sa.String(50)))
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO users (id, platform_role) VALUES (1, 'AUDITOR')"))
        with Operations.context(MigrationContext.configure(conn)):
            mig.upgrade()
            mig.upgrade()
            insp = sa.inspect(conn)
            assert "user_platform_roles" in insp.get_table_names()
            assert {c["name"] for c in insp.get_columns("user_platform_roles")} == {"id", "user_id", "platform_role", "assigned_by", "created_at"}
            conn.execute(sa.text("INSERT INTO user_platform_roles (user_id, platform_role) VALUES (1, 'AUDITOR')"))
            with pytest.raises(Exception):
                conn.execute(sa.text("INSERT INTO user_platform_roles (user_id, platform_role) VALUES (1, 'AUDITOR')"))
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mig.downgrade()
            mig.downgrade()
            assert "user_platform_roles" not in sa.inspect(conn).get_table_names()
            assert conn.execute(sa.text("SELECT platform_role FROM users WHERE id = 1")).scalar() == "AUDITOR"


def test_the_endpoint_sets_several_roles_and_refuses_unknown_or_conflicting_ones(db_session, people):
    from app.modules.super_admin.router import PlatformRolesBody, set_platform_roles

    admin, t = people
    from fastapi import BackgroundTasks

    r = set_platform_roles(t.id, PlatformRolesBody(roles=["support_operator", "auditor"]), BackgroundTasks(), current_user=admin, db=db_session)
    assert r["message"] == f"Roles saved for {t.email}." and r["platform_roles"] == ["auditor", "support_operator"]
    db_session.refresh(t)
    assert t.platform_roles == frozenset({R.SUPPORT_OPERATOR, R.AUDITOR})
    with pytest.raises(BadRequestException):
        set_platform_roles(t.id, PlatformRolesBody(roles=["nonsense"]), BackgroundTasks(), current_user=admin, db=db_session)
    with pytest.raises(BadRequestException) as e:
        set_platform_roles(t.id, PlatformRolesBody(roles=["tax_reviewer", "tax_publisher"]), BackgroundTasks(), current_user=admin, db=db_session)
    assert e.value.error_code == "ROLE_CONFLICT"
