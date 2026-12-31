"""tests/test_tax_rule_pack_retention.py
-------------------------------------
ZB-TAX-ARCH-001 Phase 8 PR 3: rule-pack code retention (the CI check).

Every version listed in app/modules/tax/rule_packs/retention.json (and not
marked retired) must still ship, with the code hash recorded there; and no
entry on origin/main may be removed. Removing an old pack module therefore
fails CI. The CI step sets TAX_RETENTION_BASE_REQUIRED=1 after fetching
origin/main, so the comparison can't be skipped there; locally it is skipped
when origin/main isn't available.
"""
import json
import os
import pathlib
import subprocess

import pytest

from app.modules.tax import rule_pack_retention as retention

REPO = pathlib.Path(__file__).resolve().parents[2]
MANIFEST_IN_REPO = "backend/app/modules/tax/rule_packs/retention.json"
KEPT_TABLES_IN_REPO = "backend/app/modules/billing/issued_document_retention.json"      # item 358


def _git(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True)


def test_every_listed_version_still_ships_with_its_hash():
    assert retention.code_problems() == []


def test_every_entry_names_code_version_and_hash():
    for (code, version), item in retention.load_manifest().items():
        assert code and version and len(item.get("code_hash") or "") == 64, (code, version)


def test_no_entry_on_main_was_removed():
    required = os.environ.get("TAX_RETENTION_BASE_REQUIRED") == "1"
    if _git("rev-parse", "--verify", "--quiet", "origin/main").returncode != 0:
        if required:
            pytest.fail("origin/main is not available; fetch it before this check (see .github/workflows/ci.yml).")
        pytest.skip("origin/main is not available locally")
    shown = _git("show", f"origin/main:{MANIFEST_IN_REPO}")
    if shown.returncode != 0:
        return                                            # main has no manifest yet: nothing can have been removed
    removed = retention.removed_entries(retention.load_manifest(shown.stdout), retention.load_manifest())
    assert removed == [], ("Entries removed from rule_packs/retention.json: " + ", ".join(removed)
                           + ". Mark a version retired instead of deleting it.")


# ── tables kept with issued documents (item 358): the same rule, entries are only ever added ─────────────────────────

def _main_or_skip():
    if _git("rev-parse", "--verify", "--quiet", "origin/main").returncode != 0:
        if os.environ.get("TAX_RETENTION_BASE_REQUIRED") == "1":
            pytest.fail("origin/main is not available; fetch it before this check (see .github/workflows/ci.yml).")
        pytest.skip("origin/main is not available locally")


def _kept(text_: str) -> set:
    return set(json.loads(text_)["tables"])


def test_no_table_kept_with_issued_documents_was_removed():
    _main_or_skip()
    shown = _git("show", f"origin/main:{KEPT_TABLES_IN_REPO}")
    if shown.returncode == 0:
        assert _kept(shown.stdout) - _kept((REPO / KEPT_TABLES_IN_REPO).read_text(encoding="utf-8")) == set()


def test_every_kept_table_exists_and_belongs_to_an_organization():
    from app.database import Base
    from app.modules.super_admin.organization_purge_service import retained_document_tables

    tables = retained_document_tables()
    assert {"document_issuer_snapshots", "document_logo_files"} <= set(tables)
    for name in tables:
        assert "organization_id" in Base.metadata.tables[name].c, name
