"""Part 3 (14 Dec, tax): DRAFT UK/AU golden fixtures, run against the code in a test-only mode.

DRAFT - expected values pending Tax Lead signature. A mismatch is a FINDING: expected values are never edited to match the
code without a source. These fixtures are not signed evidence and are never accepted by the signed-fixture slot."""
import json
from datetime import date
from pathlib import Path

import pytest

from app.modules.tax.engines import registered_rule_packs
from app.modules.tax.regression import runner
from app.modules.tax.registry_service import MakerCheckerError, RegistryStateError
from tests.test_golden_signed_fixtures import GOLDEN_DIR, validate_fixture
from tests.test_tax_phase1_registry import _publish, people, registry  # noqa: F401

DRAFT_DIR = Path(__file__).resolve().parent / "fixtures" / "golden_draft"
DOC = json.loads((DRAFT_DIR / "uk_au_draft_v1.json").read_text(encoding="utf-8"))
FIXTURES = {f["id"]: f for f in DOC["fixtures"]}
SPEC_ROWS = {"spec04 T01", "spec04 T02", "spec04 T03", "spec04 T04", "spec04 T05"}


def _publish_rates(reg, people_, fx):
    for r in fx["rates"]:
        _publish(reg, people_, rate=r["rate_percent"], valid_from=date.fromisoformat(r["valid_from"]),
                 valid_to=date.fromisoformat(r["valid_to"]) if r["valid_to"] else None)


def test_every_fixture_is_draft_unsigned_and_cites_register_rows():
    from tests.test_source_register_draft import _rows
    ids = {r["id"] for r in _rows()}
    assert len(FIXTURES) == 12 and DOC["label"].startswith("DRAFT")
    for f in FIXTURES.values():
        assert f["status"].startswith("DRAFT") and f["signed"]["status"] == "UNSIGNED", f["id"]
        assert set(f["sources"]) <= ids, f["id"]
        assert validate_fixture({**f, "scope": "GB", "registry": {}, "case": {}, "expected": {}}), f["id"]   # never valid evidence


def test_the_signed_slot_does_not_pick_up_draft_fixtures():
    assert not any(p.parent == DRAFT_DIR for p in GOLDEN_DIR.glob("*.json"))
    assert DRAFT_DIR != GOLDEN_DIR


def test_spec_rows_are_covered():
    refs = " ".join(f["spec_ref"] for f in FIXTURES.values())
    for row in SPEC_ROWS | {"spec05 T0%d" % n for n in range(1, 10)} | {"spec05 T10"}:
        assert row in refs, row


def test_blocked_fixtures_assert_nothing_and_say_why():
    blocked = [f for f in FIXTURES.values() if f.get("blocked")]
    assert {f["id"] for f in blocked} == {"DRAFT-UK-004", "DRAFT-AU-001", "DRAFT-AU-002", "DRAFT-AU-003"}
    for f in blocked:
        assert f["expected"] is None and f["blocked"].startswith("EMPTY")


@pytest.mark.parametrize("fid", ["DRAFT-UK-001", "DRAFT-UK-003", "DRAFT-UK-009"])
def test_single_case_fixtures_match_the_code(db_session, registry, people, fid):  # noqa: F811
    fx = FIXTURES[fid]
    _publish_rates(registry, people, fx)
    db_session.commit()
    pack = registered_rule_packs()[fx["case"]["pack"]]
    got = runner.run_case(db_session, fx["case"], pack)
    assert got["tax"] == fx["expected"]["tax"], (fid, got)
    assert [(l["outcome"], l["rate"], l["tax"]) for l in got["lines"]] == \
           [(l["outcome"], l["rate"], l["tax"]) for l in fx["expected"]["lines"]], (fid, got)


@pytest.mark.parametrize("fid", ["DRAFT-UK-005", "DRAFT-UK-007"])
def test_date_fixtures_pick_the_rate_of_their_tax_date(db_session, registry, people, fid):  # noqa: F811
    fx = FIXTURES[fid]
    _publish_rates(registry, people, fx)
    db_session.commit()
    pack = registered_rule_packs()[fx["cases"][0]["case"]["pack"]]
    for c in fx["cases"]:
        got = runner.run_case(db_session, c["case"], pack)
        assert got["tax"] == c["expected"]["tax"] and got["lines"][0]["rate"] == c["expected"]["lines"][0]["rate"], (fid, c["case"]["id"], got)


def test_overlapping_rate_is_rejected(db_session, registry, people):  # noqa: F811
    fx = FIXTURES["DRAFT-UK-006"]
    _publish_rates(registry, people, fx)
    db_session.commit()
    o = fx["overlap"]
    with pytest.raises(Exception) as exc:
        _publish(registry, people, rate=o["rate_percent"], valid_from=date.fromisoformat(o["valid_from"]))
    assert "overlap" in str(exc.value).lower() or "conflict" in str(exc.value).lower()


def test_e2e_fixtures_are_reserved_for_the_end_to_end_run():
    assert {f["id"] for f in FIXTURES.values() if f["kind"] == "e2e"} == {"DRAFT-UK-002", "DRAFT-UK-008"}
