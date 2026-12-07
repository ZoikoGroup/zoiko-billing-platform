"""The migration graph stays one straight line (Task 1).

Reads the migration FILES (no database): one head, no duplicate revision ids, every down_revision exists, and no two
migrations share a parent unless one of them is an explicit merge migration. A fork like this once reached main (two
migrations with the same parent, then a duplicate id) and made `alembic upgrade head` fail on deploy."""
from collections import defaultdict
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parent.parent


def _revisions():
    script = ScriptDirectory.from_config(Config(str(BACKEND / "alembic.ini")))
    return script, list(script.walk_revisions())


def test_exactly_one_head():
    script, _ = _revisions()
    assert len(script.get_heads()) == 1, f"alembic has several heads: {script.get_heads()}"


def test_no_duplicate_revision_ids_across_files():
    seen = defaultdict(list)
    for path in sorted((BACKEND / "alembic" / "versions").glob("*.py")):
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("revision") and "=" in stripped.split("#")[0]:
                value = stripped.split("=", 1)[1].strip().strip("\"'")
                seen[value].append(path.name)
                break
    dups = {rev: files for rev, files in seen.items() if len(files) > 1}
    assert not dups, f"duplicate revision ids: {dups}"


def test_every_down_revision_exists():
    _, revs = _revisions()
    known = {r.revision for r in revs}
    missing = {r.revision: d for r in revs for d in (r.down_revision if isinstance(r.down_revision, tuple)
                                                     else (r.down_revision,) if r.down_revision else ()) if d not in known}
    assert not missing, f"down_revision points at a missing migration: {missing}"


# The six forks that already exist in history; each was closed again by a merge migration before it reached main. A NEW fork is never added here
# silently: re-parent the new migration onto the latest head instead.
HISTORICAL_FORKS = {"6a17bacad9bb", "73e2ebbe6aad", "b7e2d9c4a1f8", "d4f7a9c2b1e6", "f2b8d4a6c1e3", "f6731b8027fb"}


def test_no_new_migration_fork():
    _, revs = _revisions()
    children = defaultdict(list)
    for r in revs:
        parents = r.down_revision if isinstance(r.down_revision, tuple) else ((r.down_revision,) if r.down_revision else ())
        for p in parents:
            children[p].append(r.revision)
    forks = {p: kids for p, kids in children.items() if len(kids) > 1 and p not in HISTORICAL_FORKS}
    assert not forks, f"several migrations share one parent (a fork), re-parent onto the latest head: {forks}"


def test_historical_forks_are_closed_by_a_merge_migration():
    script, revs = _revisions()
    merges = [r for r in revs if isinstance(r.down_revision, tuple) and len(r.down_revision) > 1]
    assert merges, "the historical fork needs its merge migration"
    assert len(script.get_heads()) == 1
