"""Migration e7b3d9f1a4c8 (22 Dec 2026): separate Zoiko staff identity. Up, down, and both refusals."""
import importlib.util
import pathlib

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "e7b3d9f1a4c8_separate_staff_identity.py"


def _load():
    spec = importlib.util.spec_from_file_location("mig_e7b3", PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _old_schema(conn):
    conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(200) NOT NULL, role VARCHAR(20) NOT NULL)"))
    conn.execute(sa.text("CREATE UNIQUE INDEX ix_users_email ON users (email)"))
    conn.execute(sa.text("CREATE TABLE security_action_tokens (id INTEGER PRIMARY KEY, email VARCHAR(200) NOT NULL)"))


def _run(conn, fn):
    with Operations.context(MigrationContext.configure(conn)):
        fn()


@pytest.fixture()
def conn():
    e = sa.create_engine("sqlite:///:memory:")
    with e.begin() as c:
        _old_schema(c)
        yield c


def _index_names(conn):
    # SQLAlchemy's SQLite inspector hides expression indexes, so read them from the catalogue.
    return {r[0] for r in conn.execute(sa.text("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'users'"))}


def _add(conn, email, role):
    conn.execute(sa.text("INSERT INTO users (email, role) VALUES (:e, :r)"), {"e": email, "r": role})


def test_upgrade_lowercases_emails_and_allows_one_staff_and_one_tenant_account(conn):
    m = _load()
    _add(conn, "Mixed@Zoiko.com", "ORG_ADMIN")
    _run(conn, m.upgrade)
    assert conn.execute(sa.text("SELECT email FROM users")).scalar() == "mixed@zoiko.com"
    _add(conn, "MIXED@zoiko.com".lower(), "SUPER_ADMIN")                      # same email, other group: now allowed
    with pytest.raises(sa.exc.IntegrityError):
        _add(conn, "mixed@zoiko.com", "AUDITOR")                              # second tenant account: still refused
    cols = {c["name"] for c in sa.inspect(conn).get_columns("security_action_tokens")}
    assert "user_id" in cols


def test_upgrade_refuses_when_two_accounts_of_one_group_collide_ignoring_case(conn):
    m = _load()
    _add(conn, "a@x.com", "ORG_ADMIN")
    _add(conn, "A@x.com", "BILLING_ADMIN")
    with pytest.raises(RuntimeError, match="Refusing to migrate"):
        _run(conn, m.upgrade)
    assert conn.execute(sa.text("SELECT count(*) FROM users")).scalar() == 2      # nothing changed
    assert "uq_users_staff_email_lower" not in _index_names(conn)


def test_downgrade_restores_the_global_unique_when_no_email_is_shared(conn):
    m = _load()
    _run(conn, m.upgrade)
    _add(conn, "only@x.com", "SUPER_ADMIN")
    _run(conn, m.downgrade)
    names = {i["name"]: i for i in sa.inspect(conn).get_indexes("users")}
    assert names["ix_users_email"]["unique"] and "uq_users_staff_email_lower" not in names
    assert "user_id" not in {c["name"] for c in sa.inspect(conn).get_columns("security_action_tokens")}


def test_downgrade_refuses_when_an_email_has_both_a_staff_and_a_tenant_account(conn):
    m = _load()
    _run(conn, m.upgrade)
    _add(conn, "both@x.com", "SUPER_ADMIN")
    _add(conn, "both@x.com", "ORG_ADMIN")
    with pytest.raises(RuntimeError, match="Refusing to downgrade"):
        _run(conn, m.downgrade)
    assert "uq_users_staff_email_lower" in _index_names(conn)   # still in place
