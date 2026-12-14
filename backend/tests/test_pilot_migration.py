"""Part C migration b6d8f0a2c4e7: two new tables, idempotent, downgrade drops only them (scratch SQLite; PostgreSQL round trip runs in CI)."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa


def _migration():
    path = next((Path(__file__).resolve().parent.parent / "alembic" / "versions").glob("b6d8f0a2c4e7_*.py"))
    spec = importlib.util.spec_from_file_location("pilot_migration", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run(engine, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            fn()


def test_upgrade_is_additive_idempotent_and_downgrade_leaves_other_tables():
    engine, m = sa.create_engine("sqlite://"), _migration()
    with engine.begin() as c:
        for t in ("tax_certification_scopes", "organizations", "users"):
            c.execute(sa.text(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("INSERT INTO tax_certification_scopes VALUES (1)"))
    assert m.down_revision == "a4c6e8b0d2f3"
    _run(engine, m.upgrade)
    _run(engine, m.upgrade)
    tables = set(sa.inspect(engine).get_table_names())
    assert {"tax_pilot_tenants", "tax_pilot_reconciliations"} <= tables
    _run(engine, m.downgrade)
    after = set(sa.inspect(engine).get_table_names())
    assert "tax_pilot_tenants" not in after and "tax_pilot_reconciliations" not in after
    assert {"tax_certification_scopes", "organizations", "users"} <= after
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT COUNT(*) FROM tax_certification_scopes")).scalar() == 1
