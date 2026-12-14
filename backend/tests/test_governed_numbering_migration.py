"""E02-MODEL migration a4c6e8b0d2f3: additive, idempotent, safe downgrade (scratch SQLite; the PostgreSQL round trip runs in CI)."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa


def _migration():
    path = next((Path(__file__).resolve().parent.parent / "alembic" / "versions").glob("a4c6e8b0d2f3_*.py"))
    spec = importlib.util.spec_from_file_location("governed_numbering_migration", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run(engine, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            fn()


def _engine():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE seller_legal_entities (id INTEGER PRIMARY KEY, organization_id INTEGER)"))
        c.execute(sa.text("CREATE TABLE invoices (id INTEGER PRIMARY KEY, seller_entity_id INTEGER, invoice_number VARCHAR(50))"))
        c.execute(sa.text("CREATE TABLE credit_notes (id INTEGER PRIMARY KEY, credit_note_number VARCHAR(50))"))
        c.execute(sa.text("INSERT INTO invoices VALUES (1, 7, 'INV-2026-0001')"))
        c.execute(sa.text("INSERT INTO credit_notes VALUES (1, 'CN-2026-0001')"))
    return engine


def _cols(engine, table):
    return {c["name"] for c in sa.inspect(engine).get_columns(table)}


def test_upgrade_adds_columns_and_indexes_leaving_existing_numbers_alone_and_is_idempotent():
    engine, m = _engine(), _migration()
    assert m.down_revision == "f9c4e6a8b0d2"
    _run(engine, m.upgrade)
    _run(engine, m.upgrade)                                                    # second run changes nothing
    assert {"invoice_series_code", "credit_note_series_code", "numbering_period",
            "numbering_confirmed_at"} <= _cols(engine, "seller_legal_entities")
    assert {"numbering_series_code", "numbering_period_key", "numbering_sequence"} <= _cols(engine, "invoices")
    assert {"seller_entity_id", "numbering_sequence"} <= _cols(engine, "credit_notes")
    names = {i["name"] for t in ("invoices", "credit_notes") for i in sa.inspect(engine).get_indexes(t)}
    assert {"uq_invoices_seller_series_period_seq", "uq_credit_notes_seller_series_period_seq"} <= names
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT invoice_number, numbering_sequence FROM invoices")).one() == ("INV-2026-0001", None)
        assert c.execute(sa.text("SELECT credit_note_number FROM credit_notes")).scalar() == "CN-2026-0001"


def test_the_unique_index_is_partial_so_legacy_rows_with_no_sequence_never_collide():
    engine, m = _engine(), _migration()
    _run(engine, m.upgrade)
    with engine.begin() as c:
        c.execute(sa.text("INSERT INTO invoices (id, seller_entity_id, invoice_number) VALUES (2, 7, 'X-2')"))
        c.execute(sa.text("INSERT INTO invoices (id, seller_entity_id, invoice_number, numbering_series_code, "
                          "numbering_period_key, numbering_sequence) VALUES (3, 7, 'A', 'INV', '2026', 1)"))
    try:
        with engine.begin() as c:
            c.execute(sa.text("INSERT INTO invoices (id, seller_entity_id, invoice_number, numbering_series_code, "
                              "numbering_period_key, numbering_sequence) VALUES (4, 7, 'B', 'INV', '2026', 1)"))
        raise AssertionError("a duplicate sequence was accepted")
    except sa.exc.IntegrityError:
        pass


def test_downgrade_removes_only_what_the_upgrade_added_and_keeps_numbers():
    engine, m = _engine(), _migration()
    _run(engine, m.upgrade)
    _run(engine, m.downgrade)
    _run(engine, m.downgrade)                                                  # idempotent too
    assert "numbering_sequence" not in _cols(engine, "invoices") and "seller_entity_id" not in _cols(engine, "credit_notes")
    assert "invoice_series_code" not in _cols(engine, "seller_legal_entities")
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT invoice_number FROM invoices")).scalar() == "INV-2026-0001"
