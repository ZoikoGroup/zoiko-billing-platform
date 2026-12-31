"""Item 387: a migration must not break the version of the app that is still running. Reads files only."""
import textwrap

import pytest

from scripts import check_migration_safety as check

HEAD = "import sqlalchemy as sa\nfrom alembic import op\nrevision = 'n1'\ndown_revision = 'b7d2f6a4c8e1'\n"


def problems(body, extra="", down="pass"):
    return check.check_source(HEAD + extra + "\ndef upgrade():\n" + textwrap.indent(textwrap.dedent(body).strip(), "    ")
                              + "\n\ndef downgrade():\n    " + down + "\n")


def test_every_new_migration_is_safe():
    assert check.main() == 0


def test_what_is_live_is_not_checked_again():
    names = " ".join(p.name for p in check.new_migrations())
    for live in ("b7d2f6a4c8e1", "f4c8e2b6a0d3", "e7b3d9f1a4c8"):
        assert live in check._revisions(check.VERSIONS) and live not in names


@pytest.mark.parametrize("line, finding", [
    ("op.drop_table('invoices')", "drop_table invoices"),
    ("op.rename_table('invoices', 'bills')", "rename_table invoices.bills"),
    ("op.drop_column('invoices', 'notes')", "drop_column invoices.notes"),
    ("op.alter_column('invoices', 'notes', new_column_name='memo')", "rename_column invoices.notes"),
    ("op.alter_column('invoices', 'notes', type_=sa.Text())", "change_type invoices.notes"),
    ("op.alter_column('invoices', 'notes', nullable=False)", "make_required invoices.notes"),
    ("op.add_column('invoices', sa.Column('kind', sa.String(9), nullable=False))", "add_required_column invoices.kind"),
    ("op.create_unique_constraint('uq_x', 'invoices', ['a'])", "add_rule invoices.uq_x"),
    ("op.create_check_constraint('ck_x', 'invoices', 'a > 0')", "add_rule invoices.ck_x"),
    ("op.create_index(op.f('ix_x'), 'invoices', ['a'], unique=True)", "add_rule invoices.ix_x"),
    ("with op.batch_alter_table('invoices') as b:\n    b.drop_column('notes')", "drop_column invoices.notes"),
    ("with op.batch_alter_table('invoices') as b:\n    b.create_unique_constraint('uq_x', ['a'])", "add_rule invoices.uq_x"),
    ("op.execute('DROP TABLE IF EXISTS invoices')", "drop_table invoices"),
    ("op.execute('ALTER TABLE invoices RENAME TO bills')", "rename_table invoices.bills"),
    ("op.execute('ALTER TABLE public.invoices ADD COLUMN a int, DROP COLUMN notes')", "drop_column invoices.notes"),
    ("op.execute('alter table invoices rename column notes to memo')", "rename_column invoices.notes"),
    ("op.execute(sa.text('ALTER TABLE invoices ALTER COLUMN total TYPE numeric(20, 4)'))", "change_type invoices.total"),
    ("op.execute('ALTER TABLE invoices ALTER notes SET NOT NULL')", "make_required invoices.notes"),
    ("op.execute('ALTER TABLE invoices ADD COLUMN kind text NOT NULL')", "add_required_column invoices.kind"),
    ("op.execute('ALTER TABLE invoices ADD CONSTRAINT ck_x CHECK (a > 0) NOT VALID')", "add_rule invoices.ck_x"),
    ("op.execute('CREATE UNIQUE INDEX CONCURRENTLY ix_x ON invoices (a)')", "add_rule invoices.ix_x"),
    ("op.get_bind().execute(sa.text(f'ALTER TABLE {TABLE} DROP COLUMN notes'))", "drop_column invoices.notes"),
    ("op.execute(SQL)", "drop_table invoices"),
])
def test_what_breaks_the_running_version_is_refused(line, finding):
    said = problems(line, extra="TABLE, SQL = 'invoices', 'DROP TABLE invoices'\n")
    assert [p.split(":")[0] for p in said] == [finding]


@pytest.mark.parametrize("body", [
    "op.create_table('new_one', sa.Column('id', sa.Integer(), primary_key=True))\nop.create_unique_constraint('uq', 'new_one', ['id'])",
    "op.add_column('invoices', sa.Column('kind', sa.String(9), nullable=True))",
    "op.add_column('invoices', sa.Column('kind', sa.String(9), nullable=False, server_default='x'))",
    "op.alter_column('invoices', 'notes', nullable=True)",
    "op.create_index('ix_x', 'invoices', ['a'])",
    "op.drop_index('ix_x', table_name='invoices')",
    "op.execute('ALTER TABLE invoices ADD COLUMN kind text NOT NULL DEFAULT 1')",
    "op.execute('ALTER TABLE invoices DROP CONSTRAINT ck_x')",
    "op.execute(\"SET LOCAL lock_timeout = '5s'\")",
    "op.execute('CREATE FUNCTION f() RETURNS trigger AS $$ BEGIN DROP TABLE invoices; END; $$ LANGUAGE plpgsql')",
    "op.get_bind().execute(sa.select(sa.literal(1)))",
])
def test_adding_things_is_fine(body):
    assert problems(body, down="op.drop_table('invoices')") == []           # going back is not checked


def test_a_helper_called_by_upgrade_is_read_too_and_sql_nobody_can_read_is_refused():
    assert problems("helper()", extra="def helper():\n    op.drop_table('invoices')\n")
    for hidden in ("op.execute(build())", "for s in rows:\n    op.execute(s)", "op.execute(' '.join(parts))"):
        assert "unreadable_sql" in problems(hidden)[0], hidden


def test_an_exception_needs_a_written_reason_for_exactly_that_change():
    drop = "op.drop_column('invoices', 'notes')"
    reason = "MIGRATION_SAFETY_REASONS = {'drop_column invoices.%s': '%s'}\n"
    assert problems(drop, extra=reason % ("notes", "Unused since the last release; nothing reads it.")) == []
    assert "at least 20 characters" in problems(drop, extra=reason % ("notes", "ok"))[0]
    other = problems(drop, extra=reason % ("total", "Unused since the last release; nothing reads it."))
    assert len(other) == 2 and any("doesn't do this" in p for p in other)


def test_the_script_stops_a_bad_migration(tmp_path, capsys):
    (tmp_path / "a.py").write_text("revision = 'a'\ndown_revision = None\n")
    (tmp_path / "b.py").write_text("from alembic import op\nrevision = 'b'\ndown_revision = 'a'\ndef upgrade():\n    op.drop_table('t')\n")
    assert check.main(tmp_path, "a") == 1 and "b.py: drop_table t" in capsys.readouterr().out
    assert check.main(tmp_path, "b") == 0
