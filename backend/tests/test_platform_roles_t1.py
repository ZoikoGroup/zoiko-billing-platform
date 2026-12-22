"""T1 (team task, 22 Dec 2026): several platform roles per person. Covers what the first build did not pin down:
the backfill migration (up, repeat, down), single-role users unchanged after it, the capability union, a move to enforce
that still needs two different people however many roles they hold, and the audit entries."""
import importlib.util
import pathlib

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.core import rollout
from app.core.capabilities import has_capability
from app.core.exceptions import ForbiddenException
from app.modules.auth.models import PlatformRole as R, User, UserPlatformRole, UserRole
from app.modules.super_admin import platform_role_service as prs
from app.modules.super_admin.models import PlatformAuditLog

VERSIONS = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions"
FLAG = "debit_note.approval"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, VERSIONS / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sa(db, email, role=None):
    u = User(email=email, hashed_password="x", role=UserRole.SUPER_ADMIN, organization_id=None, first_name="S",
             last_name="A", is_active=True, is_verified=True, platform_role=role)
    db.add(u)
    db.commit()
    return u


# ── migration ──────────────────────────────────────────────────────────────

def _engine_with_old_data():
    first = _load("mig_a9d3f5b7c1e4", "a9d3f5b7c1e4_user_platform_roles.py")
    engine = sa.create_engine("sqlite:///:memory:")
    md = sa.MetaData()
    sa.Table("users", md, sa.Column("id", sa.Integer, primary_key=True), sa.Column("platform_role", sa.String(50)))
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO users (id, platform_role) VALUES (1,'AUDITOR'),(2,'TAX_REVIEWER'),(3,NULL),(4,'AUDITOR')"))
        with Operations.context(MigrationContext.configure(conn)):
            first.upgrade()
            # an administrator already gave user 4 a second role and recorded who did it
            conn.execute(sa.text("INSERT INTO user_platform_roles (user_id, platform_role, assigned_by) VALUES (4,'SUPPORT_OPERATOR',1)"))
    return engine


def _rows(conn):
    return sorted(conn.execute(sa.text("SELECT user_id, platform_role, assigned_by FROM user_platform_roles")).fetchall())


def test_backfill_copies_each_single_role_once_and_leaves_the_column_alone():
    mig = _load("mig_b4e6a8c0d2f5", "b4e6a8c0d2f5_backfill_user_platform_roles.py")
    assert mig.down_revision == "a9d3f5b7c1e4" and mig.revision == "b4e6a8c0d2f5"
    engine = _engine_with_old_data()
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mig.upgrade()
            mig.upgrade()                                              # repeat: no duplicates, no error
            assert _rows(conn) == [(1, "AUDITOR", None), (2, "TAX_REVIEWER", None), (4, "AUDITOR", None), (4, "SUPPORT_OPERATOR", 1)]
            assert dict(conn.execute(sa.text("SELECT id, platform_role FROM users")).fetchall()) == {
                1: "AUDITOR", 2: "TAX_REVIEWER", 3: None, 4: "AUDITOR"}     # the column is untouched, user 3 has no role and no row


def test_downgrade_removes_only_the_backfilled_rows():
    mig = _load("mig_b4e6a8c0d2f5", "b4e6a8c0d2f5_backfill_user_platform_roles.py")
    engine = _engine_with_old_data()
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mig.upgrade()
            mig.downgrade()
            mig.downgrade()                                            # safe to repeat
            assert _rows(conn) == [(4, "SUPPORT_OPERATOR", 1)]         # the administrator's row stays
            assert conn.execute(sa.text("SELECT platform_role FROM users WHERE id = 4")).scalar() == "AUDITOR"


def test_backfill_does_nothing_when_the_link_table_is_missing():
    mig = _load("mig_b4e6a8c0d2f5", "b4e6a8c0d2f5_backfill_user_platform_roles.py")
    engine = sa.create_engine("sqlite:///:memory:")
    md = sa.MetaData()
    sa.Table("users", md, sa.Column("id", sa.Integer, primary_key=True), sa.Column("platform_role", sa.String(50)))
    md.create_all(engine)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mig.upgrade()
            mig.downgrade()


# ── a backfilled single-role user is exactly what it was ────────────────────

def _backfill(db, user):
    db.add(UserPlatformRole(user_id=user.id, platform_role=user.platform_role, assigned_by=None))
    db.commit()
    db.refresh(user)


@pytest.mark.parametrize("role", [R.PLATFORM_ADMINISTRATOR, R.SUPPORT_OPERATOR, R.AUDITOR, R.TAX_PUBLISHER, R.RELEASE_SIGNATORY])
def test_a_backfilled_user_holds_the_same_role_and_the_same_capabilities(db_session, role):
    from app.core.capabilities import CAPABILITIES

    plain = _sa(db_session, f"plain-{role.value}@t1.example", role)
    filled = _sa(db_session, f"filled-{role.value}@t1.example", role)
    _backfill(db_session, filled)
    assert filled.platform_roles == plain.platform_roles == frozenset({role})
    assert {c for c in CAPABILITIES if has_capability(filled, c)} == {c for c in CAPABILITIES if has_capability(plain, c)}


def test_a_backfilled_user_can_be_given_more_roles_and_back(db_session):
    admin = _sa(db_session, "pa@t1.example", R.PLATFORM_ADMINISTRATOR)
    t = _sa(db_session, "t@t1.example", R.AUDITOR)
    _backfill(db_session, t)
    prs.assign_roles(db_session, admin, t, [R.AUDITOR, R.SUPPORT_OPERATOR])
    assert db_session.query(UserPlatformRole).filter_by(user_id=t.id).count() == 2          # no duplicate AUDITOR row
    prs.assign_roles(db_session, admin, t, [R.SUPPORT_OPERATOR])
    db_session.refresh(t)
    assert t.platform_roles == frozenset({R.SUPPORT_OPERATOR}) and t.platform_role == R.SUPPORT_OPERATOR
    assert not has_capability(t, "platform_role.manage")                                    # the dropped auditor role grants nothing now


# ── capability union ───────────────────────────────────────────────────────

def test_capabilities_are_the_union_and_nothing_extra(db_session):
    from app.core.capabilities import CAPABILITIES

    a = _sa(db_session, "a@t1.example", R.SUPPORT_OPERATOR)
    b = _sa(db_session, "b@t1.example", R.FINANCE_READONLY)
    both = _sa(db_session, "both@t1.example", R.SUPPORT_OPERATOR)
    admin = _sa(db_session, "adm@t1.example", R.PLATFORM_ADMINISTRATOR)
    prs.assign_roles(db_session, admin, both, [R.SUPPORT_OPERATOR, R.FINANCE_READONLY])
    db_session.refresh(both)
    held = lambda u: {c for c in CAPABILITIES if has_capability(u, c)}      # noqa: E731
    assert held(both) == held(a) | held(b)


def test_a_platform_administrator_with_other_roles_still_gets_no_explicit_only_capability(db_session):
    from app.core.capabilities import EXPLICIT_ONLY_CAPABILITIES, _CAPABILITY_ROLE_MAP

    admin = _sa(db_session, "adm2@t1.example", R.PLATFORM_ADMINISTRATOR)
    other = _sa(db_session, "adm3@t1.example", R.PLATFORM_ADMINISTRATOR)
    prs.assign_roles(db_session, admin, other, [R.PLATFORM_ADMINISTRATOR, R.AUDITOR])
    db_session.refresh(other)
    for cap in EXPLICIT_ONLY_CAPABILITIES:
        assert has_capability(other, cap) == bool(other.platform_roles & _CAPABILITY_ROLE_MAP[cap])


# ── enforce still needs two different people ────────────────────────────────

@pytest.fixture()
def rollout_world(db_session, monkeypatch):
    factory = sessionmaker(bind=db_session.get_bind(), autoflush=False)
    monkeypatch.setattr(rollout, "session_factory", lambda: factory())
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", "off")
    rollout.invalidate()
    yield db_session
    rollout.invalidate()


def test_one_person_with_many_roles_cannot_request_and_confirm_an_enforce_move(rollout_world):
    db = rollout_world
    p1 = _sa(db, "p1@t1.example", R.PLATFORM_ADMINISTRATOR)
    helper = _sa(db, "helper@t1.example", R.PLATFORM_ADMINISTRATOR)
    prs.assign_roles(db, helper, p1, [R.PLATFORM_ADMINISTRATOR, R.AUDITOR, R.SUPPORT_OPERATOR])
    out = rollout.request_change(db, p1, FLAG, None, "enforce", "Pilot tenant is ready")
    assert out["state"] == "pending_confirmation"
    with pytest.raises(ForbiddenException):
        rollout.confirm_change(db, p1, out["change"]["id"], approve=True, reason=None)


def test_a_second_administrator_holding_the_role_only_as_an_extra_role_can_confirm(rollout_world):
    db = rollout_world
    p1 = _sa(db, "p1b@t1.example", R.PLATFORM_ADMINISTRATOR)
    p2 = _sa(db, "p2b@t1.example", R.AUDITOR)                         # primary role is not an administrator
    prs.assign_roles(db, p1, p2, [R.AUDITOR, R.PLATFORM_ADMINISTRATOR])
    assert has_capability(p2, "rollout.manage")
    out = rollout.request_change(db, p1, FLAG, None, "enforce", "Pilot tenant is ready")
    done = rollout.confirm_change(db, p2, out["change"]["id"], approve=True, reason=None)
    assert done["state"] == "applied"


def test_other_roles_alone_never_give_the_right_to_confirm(db_session):
    admin = _sa(db_session, "adm4@t1.example", R.PLATFORM_ADMINISTRATOR)
    t = _sa(db_session, "t4@t1.example", R.AUDITOR)
    prs.assign_roles(db_session, admin, t, [R.AUDITOR, R.SUPPORT_OPERATOR, R.SECURITY_OPERATOR, R.RELIABILITY_OPERATOR,
                                           R.FINANCE_READONLY, R.TAX_REVIEWER])
    db_session.refresh(t)
    assert not has_capability(t, "rollout.manage") and not has_capability(t, "platform_role.manage")


# ── audit entries ──────────────────────────────────────────────────────────

def test_every_change_writes_one_audit_entry_with_who_what_added_and_removed(db_session):
    admin = _sa(db_session, "adm5@t1.example", R.PLATFORM_ADMINISTRATOR)
    t = _sa(db_session, "t5@t1.example", R.AUDITOR)
    prs.assign_roles(db_session, admin, t, [R.AUDITOR, R.SUPPORT_OPERATOR], reason="needs both")
    prs.assign_roles(db_session, admin, t, [R.SUPPORT_OPERATOR, R.FINANCE_READONLY])
    rows = db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "User", PlatformAuditLog.entity_id == t.id) \
        .order_by(PlatformAuditLog.id).all()
    assert len(rows) == 2
    m1, m2 = rows[0].metadata_json if hasattr(rows[0], "metadata_json") else rows[0].metadata_, \
        rows[1].metadata_json if hasattr(rows[1], "metadata_json") else rows[1].metadata_
    assert (m1["kind"], m1["actor_user_id"], m1["target_user_id"]) == ("platform_role_change", admin.id, t.id)
    assert m1["old_roles"] == ["auditor"] and m1["new_roles"] == ["auditor", "support_operator"] and m1["added"] == ["support_operator"] and m1["removed"] == []
    assert m2["added"] == ["finance_readonly"] and m2["removed"] == ["auditor"]
    assert rows[0].reason == "needs both"


def test_a_refused_conflict_writes_no_audit_entry_and_changes_nothing(db_session):
    from app.core.exceptions import BadRequestException

    admin = _sa(db_session, "adm6@t1.example", R.PLATFORM_ADMINISTRATOR)
    t = _sa(db_session, "t6@t1.example", R.AUDITOR)
    before = db_session.query(PlatformAuditLog).count()
    with pytest.raises(BadRequestException):
        prs.assign_roles(db_session, admin, t, [R.TAX_REVIEWER, R.TAX_PUBLISHER])
    assert db_session.query(PlatformAuditLog).count() == before
    db_session.refresh(t)
    assert t.platform_roles == frozenset({R.AUDITOR})
