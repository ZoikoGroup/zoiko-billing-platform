"""Harness + slot for Tax-Lead-signed golden fixtures (spec 04 s9.1, spec 05 T01-T20 'match approved golden fixtures').

* The harness is proven here with a SYNTHETIC fixture built inside the test (never accepted from the folder).
* The slot test runs every file a person drops into tests/fixtures/golden_signed/ and is skipped while the folder
  holds none: NEEDS PEOPLE (Tax Lead). Nothing here fakes a signature.
"""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.modules.tax.regression import runner
from app.modules.tax.engines import registered_rule_packs, rule_pack_class
from app.modules.tax.enums import RedistributionPermission
from app.modules.tax.registry_models import TaxAuthority, TaxComponent, TaxJurisdiction, TaxTypeDefinition
from tests.test_tax_phase1_registry import EVIDENCE, _publish, _source, people, registry  # noqa: F401 (fixtures)

GOLDEN_DIR = Path(__file__).resolve().parent / "fixtures" / "golden_signed"
TAX_LEAD_ROLES = {"Tax Lead", "Tax Lead deputy"}


def load_signed_fixtures():
    out = []
    for path in sorted(GOLDEN_DIR.glob("*.json")):
        if path.name.startswith("_"):
            continue
        out.append((path.name, json.loads(path.read_text(encoding="utf-8"))))
    return out


def validate_fixture(fx: dict, *, allow_synthetic: bool = False) -> list:
    """Problems that make a fixture unusable as Tax Lead evidence. Empty list = acceptable."""
    problems = []
    for key in ("id", "scope", "signed", "registry", "case", "expected"):
        if key not in fx:
            problems.append(f"missing {key}")
    signed = fx.get("signed") or {}
    if fx.get("synthetic") and not allow_synthetic:
        problems.append("synthetic fixtures are not accepted as signed evidence")
    if not allow_synthetic:
        if signed.get("role") not in TAX_LEAD_ROLES:
            problems.append("signed.role must be a Tax Lead role")
        ref = str(signed.get("signature_ref", ""))
        if not ref or ref.startswith("<"):
            problems.append("signed.signature_ref is empty or still a placeholder")
        if signed.get("status") != "SIGNED":
            problems.append("signed.status must be SIGNED")
        if not signed.get("signed_on") or str(signed["signed_on"]).startswith("<"):
            problems.append("signed.signed_on is empty or still a placeholder")
    return problems


def registry_for(db, reg, people_, component_code: str) -> dict:
    """The registry that holds this tax. The shared fixture is the UK's; Australia is added beside it, with its own source."""
    if component_code == "GB-VAT":
        return reg
    assert component_code == "AU-GST", f"the harness has no registry for {component_code}"
    au = TaxJurisdiction(code="AU", name="Australia", level="country", country_code="AU", timezone="Australia/Sydney")
    gst = TaxTypeDefinition(code="GST", name="Goods and services tax")
    db.add_all([au, gst])
    db.flush()
    authority = TaxAuthority(code="AU-ATO", name="Australian Taxation Office", jurisdiction_id=au.id)
    db.add(authority)
    db.flush()
    component = TaxComponent(code="AU-GST", name="Australian GST", jurisdiction_id=au.id, tax_type_id=gst.id,
                             authority_id=authority.id)
    db.add(component)
    db.flush()
    source = _source(reg["pipeline"], authority.id, url="https://www.ato.gov.au/gst")
    reg["pipeline"].attach_evidence(actor_id=people_["maker"].id, revision_id=source.id, content=EVIDENCE,
                                    media_type="application/pdf", filename="ato.pdf",
                                    redistribution_permission=RedistributionPermission.PERMITTED)
    db.flush()
    return {**reg, "component": component, "source": source}


def check_fixture(db, reg, people_, fx: dict) -> dict:
    """Publish the fixture's assumed rate, run its case through the real pack, compare with expected. Returns diffs."""
    r = fx["registry"]
    assert r["tax_code"] == "standard", "the harness publishes the standard rate only"
    _publish(registry_for(db, reg, people_, r["component_code"]), people_, rate=str(r["rate_percent"]), valid_from=date.fromisoformat(r["valid_from"]))
    db.commit()
    case = fx["case"]
    version = case.get("pack_version")          # the exact version that was signed; the catalogue default without one
    pack = rule_pack_class(case["pack"], version) if version else registered_rule_packs().get(case["pack"])
    assert pack is not None, f"unknown pack {case['pack']} version {version}"
    got = runner.run_case(db, case, pack)
    exp = fx["expected"]
    if "lines" not in exp:                       # a held case: every line NOT_DETERMINED, no rate, no tax (never 0%)
        assert exp == {"tax": None, "outcome": "NOT_DETERMINED"}, "only a held case may leave out its lines"
        exp = {"tax": None, "lines": [{"outcome": "NOT_DETERMINED", "rate": None, "tax": None}] * len(case["lines"])}
    diffs = {}
    if got.get("tax") != exp["tax"]:
        diffs["tax"] = (exp["tax"], got.get("tax"))
    for n, (g, e) in enumerate(zip(got.get("lines", []), exp["lines"]), start=1):
        for k in ("outcome", "rate", "tax"):
            if g.get(k) != e.get(k):
                diffs[f"line{n}.{k}"] = (e.get(k), g.get(k))
    if len(got.get("lines", [])) != len(exp["lines"]):
        diffs["line_count"] = (len(exp["lines"]), len(got.get("lines", [])))
    return diffs


def synthetic_gb_fixture():
    return {
        "id": "SYN-GB-001", "scope": "GB", "synthetic": True,
        "signed": {"role": "none", "signature_ref": "", "status": "SYNTHETIC"},
        "registry": {"component_code": "GB-VAT", "tax_code": "standard", "rate_percent": "20", "valid_from": "2011-01-04"},
        "case": {"id": "SYN-GB-001", "pack": "GB-VAT-DOMESTIC-SERVICES", "seller_country": "GB", "buyer_country": "GB",
                 "business": True, "currency": "GBP", "tax_date": "2026-03-01", "transaction_class": "B2B_SERVICES",
                 "lines": [{"net": "100.00"}]},
        "expected": {"tax": "20.00", "lines": [{"outcome": "STANDARD", "rate": "20", "tax": "20.00"}]},
    }


# ── the harness, proven with a synthetic fixture ───────────────────────────────────────────────

def test_the_harness_passes_a_matching_expectation(db_session, registry, people):  # noqa: F811
    assert check_fixture(db_session, registry, people, synthetic_gb_fixture()) == {}


def test_the_harness_fails_on_a_wrong_expectation(db_session, registry, people):  # noqa: F811
    fx = synthetic_gb_fixture()
    fx["expected"] = {"tax": "21.00", "lines": [{"outcome": "STANDARD", "rate": "21", "tax": "21.00"}]}
    diffs = check_fixture(db_session, registry, people, fx)
    assert diffs["tax"] == ("21.00", "20.00") and diffs["line1.rate"] == ("21", "20")


def test_a_held_expectation_passes_only_when_nothing_is_charged(db_session, registry, people):  # noqa: F811
    fx = synthetic_gb_fixture()
    fx["expected"] = {"tax": None, "outcome": "NOT_DETERMINED"}
    diffs = check_fixture(db_session, registry, people, fx)              # the pack charges 20%: not held
    assert diffs["tax"] == (None, "20.00") and diffs["line1.outcome"] == ("NOT_DETERMINED", "STANDARD")


@pytest.mark.parametrize("version,held", [("1", True), ("3", False)])
def test_the_signed_pack_version_is_the_one_that_runs(db_session, registry, people, version, held):  # noqa: F811
    """Version 1 holds digital services and version 3 charges them, so the two cannot be mistaken for each other."""
    fx = synthetic_gb_fixture()
    fx["case"].update(pack_version=version, transaction_class="B2B_DIGITAL")
    if held:
        fx["expected"] = {"tax": None, "outcome": "NOT_DETERMINED"}
    assert check_fixture(db_session, registry, people, fx) == {}


def test_a_synthetic_or_unsigned_fixture_is_refused_as_evidence():
    fx = synthetic_gb_fixture()
    assert validate_fixture(fx, allow_synthetic=True) == []
    problems = validate_fixture(fx)
    assert any("synthetic" in p for p in problems) and any("Tax Lead" in p for p in problems)
    template = json.loads((GOLDEN_DIR / "_TEMPLATE.json").read_text(encoding="utf-8"))
    assert validate_fixture(template), "the template is never valid evidence"
    assert any("placeholder" in p or "SIGNED" in p for p in validate_fixture(template))


def test_the_template_ships_and_the_loader_skips_it():
    assert (GOLDEN_DIR / "_TEMPLATE.json").exists() and (GOLDEN_DIR / "README.md").exists()
    assert all(not name.startswith("_") for name, _ in load_signed_fixtures())


@pytest.mark.parametrize("draft_file,prefix,count,component", [("uk_b5_draft_v3", "UKB5-", 8, "GB-VAT"),
                                                              ("au_b5_draft_v3", "AUB5-", 9, "AU-GST")])
def test_the_pilot_cases_are_signed_exactly_as_they_were_reviewed(draft_file, prefix, count, component):
    """Case and expected values are the reviewed draft's, unchanged, and each points at the recorded decision."""
    draft = json.loads((GOLDEN_DIR.parent / "golden_draft" / f"{draft_file}.json").read_text(encoding="utf-8"))
    drafts = {f["id"].removeprefix("DRAFT-"): f for f in draft["fixtures"]}
    signed = {fx["id"]: fx for _, fx in load_signed_fixtures() if fx["id"].startswith(prefix)}
    assert set(signed) == set(drafts) == {f"{prefix}00{n}" for n in range(1, count + 1)}
    decisions = (Path(__file__).resolve().parents[2] / "docs" / "tax-implementation" / "DECISIONS.md").read_text(encoding="utf-8")
    for i, fx in signed.items():
        assert (fx["case"], fx["expected"]) == (drafts[i]["case"], drafts[i]["expected"]), i
        assert [fx["registry"][k] for k in ("rate_percent", "valid_from")] == [drafts[i]["rates"][0][k] for k in ("rate_percent", "valid_from")]
        assert fx["registry"]["component_code"] == component, i
        assert f"## {fx['signed']['signature_ref']}:" in decisions, i


def test_the_document_total_is_checked_apart_from_the_lines(db_session, registry, people):  # noqa: F811
    """AUB5-005: the lines add up to 9.99 and the document is 10.00. The sum of the lines is not accepted as the total."""
    fx = next(fx for _, fx in load_signed_fixtures() if fx["id"] == "AUB5-005")
    assert sum(Decimal(l["tax"]) for l in fx["expected"]["lines"]) == Decimal("9.99")
    fx["expected"]["tax"] = "9.99"
    assert check_fixture(db_session, registry, people, fx) == {"tax": ("9.99", "10.00")}


# ── the slot: runs what a person drops in; skipped while empty ─────────────────────────────────

SIGNED = load_signed_fixtures()


@pytest.mark.skipif(not SIGNED, reason="NEEDS PEOPLE (Tax Lead): no signed golden fixture in tests/fixtures/golden_signed/ yet")
@pytest.mark.parametrize("name,fx", SIGNED or [("none", {})], ids=[n for n, _ in SIGNED] or ["none"])
def test_every_signed_fixture_matches_the_engine(db_session, registry, people, name, fx):  # noqa: F811
    assert validate_fixture(fx) == [], f"{name} is not valid signed evidence"
    assert check_fixture(db_session, registry, people, fx) == {}, f"{name}: engine result differs from the signed expectation"
