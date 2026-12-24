"""Part 1 (14 Dec, tax), extended 23 Dec: the official source register stays DRAFT, never claims a review, never holds a value
from a page that could not be read, and every value taken from an official original is a quote with its page."""
import csv
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "docs" / "tax-implementation" / "sources"
REG = SOURCES / "SOURCE_REGISTER.csv"
INVENTORY = SOURCES / "ORIGINALS_INVENTORY.md"
ORIGINALS = "docs/tax-implementation/specs/originals"

READ = ("VERIFIED", "ORIGINAL_PDF")
#: a fact taken from an original names its page (or, for the HMRC CSV files, the file) and quotes the words.
QUOTE = re.compile(r'(\bp\.\s?\d+|_csv_\d{4}-\d{2})[^"]*"[^"]{10,}"')


def _rows():
    return list(csv.DictReader(REG.open(encoding="utf-8")))


def test_every_row_is_draft_with_no_reviewer_and_a_https_url():
    rows = _rows()
    assert len(rows) >= 30 and len({r["id"] for r in rows}) == len(rows)
    for r in rows:
        assert r["status"] == "DRAFT" and r["reviewer"] == "" and r["url"].startswith("https://"), r["id"]


def test_no_row_has_any_status_other_than_draft():
    assert {r["status"] for r in _rows()} == {"DRAFT"}
    assert not any(r["reviewer"].strip() for r in _rows())


def test_markets_are_covered():
    assert {r["jurisdiction"] for r in _rows()} >= {"GB", "AU", "EU", "IN", "CA", "US"}


def test_retrieval_values_are_known():
    assert {r["retrieval"] for r in _rows()} <= {"VERIFIED", "ORIGINAL_PDF", "NOT_ACCESSIBLE", "NOT_RETRIEVED"}


def test_unreadable_pages_carry_no_date_or_value_only_the_source_to_fetch():
    for r in _rows():
        if r["retrieval"] in ("NOT_ACCESSIBLE", "NOT_RETRIEVED"):
            assert r["effective_date"] == "", r["id"]
            assert "EMPTY" in r["verified_facts"] or "fetch" in r["verified_facts"].lower() or "not read" in r["verified_facts"].lower(), r["id"]


def test_original_pdf_rows_quote_every_value_with_its_page():
    rows = [r for r in _rows() if r["retrieval"] == "ORIGINAL_PDF"]
    assert rows
    for r in rows:
        assert r["retrieved_date"] and r["url"].startswith("https://"), r["id"]
        facts = [f.strip() for f in r["verified_facts"].split("||") if f.strip()]
        assert any(QUOTE.search(f) for f in facts) or "Same original file as" in r["verified_facts"] \
            or "No tax value is taken" in r["verified_facts"], r["id"]
        for f in facts:
            # a number, rate or amount in a fact is only allowed inside a page-referenced quote
            if re.search(r"\d+(\.\d+)?%|[£$₹]\s?\d", f):
                assert QUOTE.search(f), (r["id"], f[:120])
        if r["effective_date"]:
            assert '"' in r["effective_date"], r["id"]


def test_australia_values_come_only_from_official_originals_with_a_quote():
    au = [r for r in _rows() if r["jurisdiction"] == "AU"]
    assert au
    for r in au:
        assert r["retrieval"] in ("ORIGINAL_PDF", "NOT_ACCESSIBLE"), r["id"]
        if r["retrieval"] == "NOT_ACCESSIBLE":
            assert r["effective_date"] == "" and "EMPTY" in r["verified_facts"], r["id"]
    gst = {r["id"]: r for r in au}
    assert "10% of the *value" in gst["AU-10"]["verified_facts"] and "$75,000" in gst["AU-17"]["verified_facts"]


def test_uk_headline_facts_are_quoted_from_the_page():
    uk = {r["id"]: r for r in _rows() if r["jurisdiction"] == "GB"}
    assert "20%" in uk["UK-01"]["verified_facts"] and "90,000" in uk["UK-03"]["verified_facts"]


def _inventory():
    """Rows of the first table of ORIGINALS_INVENTORY.md: id, register rows, file, ..., sha256, pages, accepted, reason."""
    out = []
    for line in INVENTORY.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 11 and re.fullmatch(r"[A-Z]{2}-\w+(-[\w-]+)?", cells[0]):
            out.append(cells)
    return out


def test_every_original_pdf_row_has_an_accepted_file_with_a_sha256_in_the_inventory():
    inv = _inventory()
    assert inv
    covered = {}
    for cells in inv:
        sha, accepted = cells[7], cells[9]
        assert re.fullmatch(r"[0-9a-f]{64}", sha), cells[2]
        for rid in (x.strip() for x in cells[1].split(",")):
            covered.setdefault(rid, []).append(accepted)
    for r in _rows():
        if r["retrieval"] == "ORIGINAL_PDF":
            assert "accepted" in covered.get(r["id"], []), r["id"]


def test_inventory_and_comparison_hold_no_document_files():
    assert not list(SOURCES.glob("ORIGINALS_*.pdf"))
    assert INVENTORY.exists() and (SOURCES / "ORIGINALS_COMPARISON.md").exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_nothing_under_specs_originals_is_tracked_by_git():
    probe = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT, capture_output=True, text=True)
    if probe.returncode != 0:
        pytest.skip("not a git checkout")
    tracked = subprocess.run(["git", "ls-files", "--", ORIGINALS], cwd=ROOT, capture_output=True, text=True, check=True)
    assert tracked.stdout.strip() == ""
    ignored = subprocess.run(["git", "check-ignore", "-q", f"{ORIGINALS}/MANIFEST.csv"], cwd=ROOT)
    assert ignored.returncode == 0, "specs/originals/ must stay in .gitignore"
