"""Writes one golden report per country from a pytest run (item 239). Loaded only when asked for:

    GOLDEN_REPORT_DIR=out GOLDEN_COMMIT=<sha> GOLDEN_RUN_URL=<url> python -m pytest -p tests.golden_report_plugin <the files below>

A Tax Reviewer uploads golden-report-<COUNTRY>.json on the rule-pack version. The numbers are what this run counted; a country
whose tests didn't all run gets no file. The test files themselves need no change."""
import json
import os
from pathlib import Path

SCHEMA = "zoiko.golden_report.v1"
#: country -> (pack code, version, [(test file, what its test id must contain or None for the whole file)])
SUITES = {
    "GB": ("GB-VAT-DOMESTIC-SERVICES", "3", [("tests/test_uk_b5_digital_pack.py", None), ("tests/test_golden_signed_fixtures.py", "[GB_")]),
    "AU": ("AU-GST-DOMESTIC-SERVICES", "3", [("tests/test_au_b5_digital_pack.py", None), ("tests/test_golden_signed_fixtures.py", "[AU_")]),
    "IN": ("IN-GST-DOMESTIC-SERVICES", "1", [("tests/test_tax_india_gst.py", None)]),
}
_collected, _results = set(), {}


def countries(nodeid: str) -> list:
    path = nodeid.replace("\\", "/")
    return [c for c, (_, _, parts) in SUITES.items() if any(path.split("::")[0].endswith(f) and (tag is None or tag in path) for f, tag in parts)]


def build(results: dict, *, commit: str, run_url: str) -> dict:
    """{country: report} from {test id: "passed" | "failed" | "skipped"}."""
    out = {}
    for c, (code, version, parts) in SUITES.items():
        mine = [r for i, r in results.items() if c in countries(i)]
        ran = {f for f, tag in parts for i in results if c in countries(i) and i.replace("\\", "/").split("::")[0].endswith(f)}
        if not mine or len(ran) < len(parts):
            continue
        out[c] = {"schema": SCHEMA, "country": c, "pack": {"code": code, "version": version}, "suite": " + ".join(f for f, _ in parts),
                  "passed": mine.count("passed"), "failed": mine.count("failed"), "skipped": mine.count("skipped"),
                  "commit": commit, "run_url": run_url}
    return out


def pytest_runtest_logreport(report):
    if report.failed:                                    # a broken setup or teardown is a failure too
        _results[report.nodeid] = "failed"
    elif report.skipped:
        _results[report.nodeid] = "skipped"
    elif report.when == "call":
        _results.setdefault(report.nodeid, "passed")


def pytest_collection_modifyitems(items):
    _collected.update(i.nodeid for i in items)


def pytest_sessionfinish(session, exitstatus):
    target = os.environ.get("GOLDEN_REPORT_DIR")
    if not target or not _collected <= set(_results):    # an interrupted run says nothing about the pack
        return
    folder = Path(target)
    folder.mkdir(parents=True, exist_ok=True)
    for c, report in build(_results, commit=os.environ.get("GOLDEN_COMMIT", ""), run_url=os.environ.get("GOLDEN_RUN_URL", "")).items():
        (folder / f"golden-report-{c}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
