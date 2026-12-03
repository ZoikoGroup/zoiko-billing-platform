"""P2-7: the restore-and-replay drill passes on SQLite and notices damage (a lost row, a lost numbering series,
a lost event). The Postgres/CI half is described in docs/tax-implementation/RESTORE_DRILL.md."""
import pytest

from tests.restore_drill import export_dump, restore_dump, run_drill, table_digest


def test_the_drill_passes_end_to_end():
    report = run_drill()
    assert report["passed"] is True and report["failed"] == []
    assert {"tax_snapshot_identical", "operations_identical", "numbering_continues_without_gap_or_duplicate",
            "second_replay_changes_nothing", "replay_processes_pending_and_lost_events_once"} <= set(report["checks"])


def _drop_rows(table):
    def tamper(dump):
        dump["tables"][table]["rows"] = []
    return tamper


@pytest.mark.parametrize("table,expected_failure", [
    ("tax_quote_components", "restore_row_counts_and_content"),       # a snapshot part lost in the backup
    ("document_number_series", "numbering_series_restored"),          # counters lost: numbers would be reissued
    ("tax_operations", "restore_row_counts_and_content"),
])
def test_the_drill_notices_a_damaged_backup(table, expected_failure):
    report = run_drill(tamper=_drop_rows(table))
    assert report["passed"] is False and expected_failure in report["failed"]


def test_export_is_plain_json_and_restore_is_row_for_row(db_session):
    from tests.conftest import make_organization
    make_organization(db_session, code="DUMP", name="Dump Org")
    db_session.commit()
    engine = db_session.get_bind()
    before = table_digest(engine)
    dump = export_dump(engine)
    assert isinstance(dump["tables"]["organizations"]["rows"][0], list)
    from sqlalchemy import create_engine
    fresh = create_engine("sqlite:///:memory:")
    restore_dump(fresh, dump)
    assert table_digest(fresh) == before
