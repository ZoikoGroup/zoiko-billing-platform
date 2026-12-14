"""Part 1 (14 Dec, tax): the official source register stays DRAFT, never claims a review, and never holds a value from a page
that could not be read."""
import csv
from pathlib import Path

REG = Path(__file__).resolve().parents[2] / "docs" / "tax-implementation" / "sources" / "SOURCE_REGISTER.csv"


def _rows():
    return list(csv.DictReader(REG.open(encoding="utf-8")))


def test_every_row_is_draft_with_no_reviewer_and_a_https_url():
    rows = _rows()
    assert len(rows) >= 30 and len({r["id"] for r in rows}) == len(rows)
    for r in rows:
        assert r["status"] == "DRAFT" and r["reviewer"] == "" and r["url"].startswith("https://"), r["id"]


def test_markets_are_covered():
    assert {r["jurisdiction"] for r in _rows()} >= {"GB", "AU", "EU", "IN", "CA", "US"}


def test_unreadable_pages_carry_no_date_or_value_only_the_source_to_fetch():
    for r in _rows():
        if r["retrieval"] in ("NOT_ACCESSIBLE", "NOT_RETRIEVED"):
            assert r["effective_date"] == "", r["id"]
            assert "EMPTY" in r["verified_facts"] or "fetch" in r["verified_facts"].lower() or "not read" in r["verified_facts"].lower(), r["id"]


def test_australia_values_are_all_empty_because_the_ato_refused():
    au = [r for r in _rows() if r["jurisdiction"] == "AU"]
    assert au and all(r["retrieval"] == "NOT_ACCESSIBLE" for r in au)


def test_uk_headline_facts_are_quoted_from_the_page():
    uk = {r["id"]: r for r in _rows() if r["jurisdiction"] == "GB"}
    assert "20%" in uk["UK-01"]["verified_facts"] and "90,000" in uk["UK-03"]["verified_facts"]
