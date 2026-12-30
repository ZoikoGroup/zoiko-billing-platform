"""India B5 (29 Dec 2026): rule pack IN-GST-DOMESTIC-SERVICES version 2, as test_au_b5_digital_pack.py is for Australia.
This file is the golden report's suite. The three sourced rates are published in the test database only; there is no SGST row,
because no State notification is in the source register."""
import csv
import hashlib
import json
import pathlib
from datetime import date

import pytest

from app.modules.tax.engines import RULE_PACKS, rule_pack_class
from app.modules.tax.enums import AddressRole, RateKind, SupplyCategory, TaxOutcome, TransactionClass, VerificationStatus
from app.modules.tax.regression import runner
from app.modules.tax.registry_models import TaxAuthority, TaxComponent, TaxJurisdiction, TaxRateStaging, TaxRateVersion
from app.modules.tax.registry_seed import seed_registry
from app.modules.tax.rule_pack_integrity import compute_hash, pack_sources
from app.modules.tax.rule_packs.in_gst import IndiaGstDomesticServices
from app.modules.tax.rule_packs.in_gst_v2 import SOURCE_REFERENCES, IndiaGstDomesticServicesV2
from tests.test_tax_india_gst import VALID, _request
from tests.test_tax_phase3b_packs import _source, build_world
from tests.test_tax_treatments import rate_row

CODE = IndiaGstDomesticServicesV2.code
ROOT = pathlib.Path(__file__).resolve().parents[2]
PATH = pathlib.Path(__file__).resolve().parent / "fixtures" / "golden_draft" / "in_b5_draft_v2.json"
DOC = json.loads(PATH.read_text(encoding="utf-8"))
FX = {f["id"]: f for f in DOC["fixtures"]}
RATES = {"IN-CGST": "9", "IN-UTGST": "9", "IN-IGST": "18"}
START = date(2025, 9, 22)               # 15/2025, p.1: the newest amendment held that touches serial 21(ii) (decision 6)


def publish_india_rates(db, org_code="INB5"):
    w = build_world(db, org_code=org_code)
    seed_registry(db)
    db.flush()
    source = _source(w, db.query(TaxAuthority).filter_by(code="IN-CBIC").one(), "IN-09")
    for code, rate in RATES.items():
        rate_row(db, db.query(TaxComponent).filter_by(code=code).one(), source, "STANDARD", "GENERAL", rate,
                 RateKind.STANDARD, valid_from=START)
    db.commit()
    return w


def check(fx, got):
    exp = fx["expected"]
    assert got["tax"] == exp["tax"], got
    if exp.get("lines"):
        keys = ("outcome", "rate", "tax", "components")
        assert [tuple(l[k] for k in keys) for l in got["lines"]] == [tuple(l[k] for k in keys) for l in exp["lines"]], got
    else:
        assert {l["outcome"] for l in got["lines"]} == {exp["outcome"]}, got


# ── draft golden cases (never signed evidence) ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("fid", [i for i, f in FX.items() if f["expected"]])
def test_inb5_fixture_runs_on_version_two(db_session, fid):
    publish_india_rates(db_session)
    fx = FX[fid]
    assert all(RATES[r["component"]] == r["rate_percent"] and r["valid_from"] == START.isoformat() for r in fx["rates"])
    check(fx, runner.run_case(db_session, fx["case"], IndiaGstDomesticServicesV2))


def test_every_case_is_a_draft_unsigned_and_cites_register_rows():
    from tests.test_golden_signed_fixtures import GOLDEN_DIR
    from tests.test_source_register_draft import _rows

    ids = {r["id"] for r in _rows()}
    assert len(FX) == len(DOC["fixtures"]) == 23 and DOC["label"].startswith("DRAFT")
    for f in DOC["fixtures"]:
        assert f["status"].startswith("DRAFT") and f["signed"]["status"] == "UNSIGNED" and f["case"]["pack_version"] == "2"
        assert f["source_lines"] and set(f["sources"]) <= ids, f["id"]
        assert f["expected"] is not None or f["blocked"].startswith("NOT FOUND"), f["id"]
    assert not (GOLDEN_DIR / PATH.name).exists()


def test_the_same_state_case_has_no_expected_value_and_is_held_without_an_sgst_rate(db_session):
    publish_india_rates(db_session)
    got = runner.run_case(db_session, FX["DRAFT-INB5-005"]["case"], IndiaGstDomesticServicesV2)
    assert got["tax"] is None and got["lines"][0]["explanation"] == "NO_APPROVED_RATE"


def test_the_held_cases_give_their_own_reason(db_session):
    publish_india_rates(db_session)
    why = {n: runner.run_case(db_session, FX[f"DRAFT-INB5-{n}"]["case"], IndiaGstDomesticServicesV2)["lines"][0]["explanation"]
           for n in ("006", "007", "009", "010", "011", "012", "017", "018", "019", "020", "023")}
    assert why == {"006": "HSN_SAC_MISSING", "007": "SAC_INVALID", "009": "INDIA_EXPORT_RULES_NOT_APPROVED",
                   "010": "INDIA_SEZ_RULES_NOT_APPROVED", "011": "INDIA_OIDAR_RULES_NOT_APPROVED",
                   "012": "OUTSIDE_PACK_COVERAGE", "017": "BUYER_GSTIN_UNRESOLVED", "018": "NO_APPROVED_RATE",
                   "019": "SERVICE_RATE_NOT_CONFIRMED", "020": "SERVICE_RATE_NOT_CONFIRMED",
                   "023": "PLACE_OF_SUPPLY_NOT_COVERED"}


# ── the pack ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_version_two_is_registered_not_the_default_and_not_in_retention(monkeypatch):
    from app.config import settings
    from app.modules.tax.rule_pack_retention import entry, publish_problem

    assert rule_pack_class(CODE, "2") is IndiaGstDomesticServicesV2 and RULE_PACKS[CODE] is IndiaGstDomesticServices
    monkeypatch.setattr(settings, "TAX_RULE_PACK_RETENTION_REQUIRED", True)      # the test suite switches it off
    assert entry(CODE, "2") is None and "retention.json" in publish_problem(CODE, "2", compute_hash(IndiaGstDomesticServicesV2))
    assert not any(m.endswith("in_gst_v2") for m in pack_sources(IndiaGstDomesticServices))      # version 1's hash cannot move


def test_the_declaration_names_its_sources_categories_and_place_of_supply():
    d = IndiaGstDomesticServicesV2.declaration()
    assert d["source_refs"] == [r[0] for r in SOURCE_REFERENCES] and all(len(r) <= 10 for r in d["source_refs"])
    assert all(revision and page and used for _, revision, page, used in SOURCE_REFERENCES)
    assert d["coverage"]["supply_categories"] == ["DIGITAL", "SERVICES"] and d["coverage"]["currencies"] == ["INR"]
    assert d["coverage"]["registered_buyer_place_of_supply"] == "State of the buyer's verified GSTIN"
    assert (d["rounding_rule"], d["rounding_mode"]) == ("PER_LINE", "HALF_UP")


@pytest.mark.parametrize("seller,pos", [("MH", "MH"), ("MH", "KA"), ("CH", "CH"), ("DL", "DL"), ("MH", None)])
def test_version_two_decides_a_buyer_without_a_gstin_as_version_one(seller, pos):
    one, two = (p().determine(_request(seller, pos)) for p in (IndiaGstDomesticServices, IndiaGstDomesticServicesV2))
    assert (one.outcome, one.explanation_code, one.components) == (two.outcome, two.explanation_code, two.components)


RATE, PLACE = "SERVICE_RATE_NOT_CONFIRMED", "PLACE_OF_SUPPLY_NOT_COVERED"


@pytest.mark.parametrize("sac,why", [
    ("998314", None), ("998311", None), ("998365", None), ("998363", RATE),       # Heading 9983, print media advertising
    ("998432", None), ("998433", None), ("998434", None), ("998439", None),       # Heading 9984, on-line content
    ("998441", None), ("998453", None),                                           # news agency, archives
    ("998431", RATE), ("9984", RATE),                                             # can be an e-book
    ("998413", PLACE), ("998422", PLACE), ("998465", PLACE), ("998499", RATE),    # telecom, internet, broadcasting, unknown
    ("998599", RATE), ("996511", RATE)])
def test_which_service_codes_are_taxed(sac, why):
    """Tax Lead, 30 Dec 2026: 9983 and 9984 are released, e-books stay held. Engineering holds IGST Act s 12(11) services too."""
    req = _request("MH", "KA")
    req.facts["lines"][0]["hsn_sac"] = sac
    r = IndiaGstDomesticServicesV2().determine(req)
    assert bool(r.components) == (why is None) and (why is None or r.explanation_code == why)
    if why is None:
        assert [(c.component_code, str(c.rate_percent)) for c in r.components] == [("IN-IGST", "18")]


OWN_PLACE = "{} services in India use special place-of-supply rules that aren't set up yet (service code {}, IGST Act s 12(11))"
#: Every code the Annexure lists in Groups 99841, 99842 and 99846 (IN-29 p.11 and p.12), then the codes held for their rate.
HELD_SENTENCES = {
    **{c: OWN_PLACE.format("Telecom", c) for c in ("998411", "998412", "998413", "998414", "998415", "998419")},
    **{c: OWN_PLACE.format("Internet access and other internet telecom", c)
       for c in ("998421", "998422", "998423", "998424", "998429")},
    **{c: OWN_PLACE.format("Broadcasting", c) for c in ("998461", "998462", "998463", "998464", "998465", "998466")},
    "998431": "service code 998431 can be an e-book", "9984": "service code 9984 can be an e-book",
    "998363": "service code 998363, advertising space in print media, has another rate",
    "998599": "no current rate is confirmed for service code 998599"}


@pytest.mark.parametrize("sac", HELD_SENTENCES)
def test_each_held_code_shows_its_own_sentence(sac):
    req = _request("MH", "KA")
    req.facts["lines"][0]["hsn_sac"] = sac
    r = IndiaGstDomesticServicesV2().determine(req)
    assert not r.components and HELD_SENTENCES[sac] in r.legal_reason


def test_goods_stay_held():
    import dataclasses

    req = _request("MH", "KA")
    req.line = dataclasses.replace(req.line, supply_category=SupplyCategory.GOODS, transaction_class=TransactionClass.B2B_GOODS)
    assert IndiaGstDomesticServicesV2().determine(req).outcome == TaxOutcome.NOT_DETERMINED


def _with(req, *registrations):
    req.facts["buyer"]["gst_registrations"] = [{"state_code": s, "verified": v} for s, v in registrations]
    return req


@pytest.mark.parametrize("registrations,component,place,review", [
    ([], "IN-CGST", "27", False), ([("27", True)], "IN-CGST", "27", False), ([("29", True)], "IN-IGST", "29", True),
    ([("29", True), ("29", False)], "IN-IGST", "29", True), ([("27", True), (None, False)], "IN-CGST", "27", False),
    ([("27", False)], None, None, False), ([("29", False)], None, None, False), ([(None, False)], None, None, False),
    ([("27", True), ("29", False)], None, None, False), ([("27", True), ("29", True)], None, None, False)])
def test_the_verified_gstin_decides_the_place_of_supply(registrations, component, place, review):
    """Seller and supply address in Maharashtra (27). An unverified GSTIN is held even in the same State (Tax Lead, decision 1)."""
    r = IndiaGstDomesticServicesV2().determine(_with(_request("MH", "MH"), *registrations))
    if component is None:
        assert r.explanation_code == "BUYER_GSTIN_UNRESOLVED" and not r.components
    else:
        assert r.components[0].component_code == component
    assert r.place_of_supply_state == place and bool(r.review_note) == review
    if review:
        assert "registered in Karnataka" in r.review_note and "address is in Maharashtra" in r.review_note


def test_a_gstin_never_hides_an_export():
    r = IndiaGstDomesticServicesV2().determine(_with(_request("MH", "KA", country="US"), ("29", True)))
    assert r.explanation_code == "INDIA_EXPORT_RULES_NOT_APPROVED"


# ── facts, registry rows and manifest ────────────────────────────────────────────────────────────────────────────

def test_the_engine_gets_the_state_of_a_gstin_and_never_the_number(db_session):
    from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
    from app.modules.tax.context_builder import build_tax_context
    from tests.conftest import make_customer
    from tests.test_tax_phase3b_packs import draft, product

    w = build_world(db_session, org_code="INFACT")
    ev, org, maker = BuyerEvidenceService(db_session), w["org"].id, w["maker"].id
    c = make_customer(db_session, org, code="INF", email="inf@buyer.example")
    ev.record_address(org, maker, c.id, role=AddressRole.BILLING, country_code="IN", subdivision_code="KA")
    tid = ev.add_tax_id(org, maker, c.id, value=VALID, id_type="GSTIN", country_code="IN")
    bad = ev.add_tax_id(org, maker, c.id, value="27AAPFU0939F1ZX", id_type="GSTIN", country_code="IN")      # wrong check digit
    c.gst_number = VALID                                                       # typed on the customer too: the same number, once
    w["uk"].country_code = "IN"
    db_session.commit()
    inv = draft(w, [(product(w, "INP", "SVC"), 100, 1)], buyer=c)
    seen = lambda: build_tax_context(db_session, org, "invoice", inv.id)["facts"]["buyer"].get("gst_registrations")   # noqa: E731
    failed = {"tax_id_id": bad.id, "state_code": None, "verified": False}
    assert seen() == [{"tax_id_id": tid.id, "state_code": "27", "verified": False}, failed]
    assert VALID not in json.dumps(build_tax_context(db_session, org, "invoice", inv.id)["facts"], default=str)
    ev.record_verification(org, maker, tid.id, status=VerificationStatus.VERIFIED, method="fixture", response={"valid": True})
    db_session.commit()
    assert seen() == [{"tax_id_id": tid.id, "state_code": "27", "verified": True}, failed]
    c.gst_number = "29ABCDE1234F1Z5"                                           # typed, and not recorded as evidence
    db_session.commit()
    assert seen()[-1] == {"tax_id_id": None, "state_code": "29", "verified": False}
    w["uk"].country_code = "GB"                                                # another seller's facts never change because of it
    db_session.commit()
    assert seen() is None


def test_the_seed_adds_india_without_any_rate(db_session):
    seed_registry(db_session)
    db_session.flush()
    india = db_session.query(TaxJurisdiction).filter_by(code="IN").one()
    parts = {c.code: c for c in db_session.query(TaxComponent).filter_by(jurisdiction_id=india.id)}
    assert set(parts) == {"IN-CGST", "IN-SGST", "IN-UTGST", "IN-IGST"} and india.timezone == "Asia/Kolkata"
    assert parts["IN-SGST"].authority_id is None and "no rate" in parts["IN-SGST"].notes
    ids = [c.id for c in parts.values()]
    assert not db_session.query(TaxRateStaging).filter(TaxRateStaging.component_id.in_(ids)).count()
    assert not db_session.query(TaxRateVersion).count()
    assert not any(seed_registry(db_session).values())


def test_the_manifest_lists_every_source_of_the_pack():
    rows = list(csv.DictReader((ROOT / "docs/tax-implementation/sources/MANIFEST_IN.csv").open(encoding="utf-8", newline="")))
    rows = [r for r in rows if r["used_for"]]                                   # the originals of the pack and its rates
    assert set(IndiaGstDomesticServicesV2.source_refs) <= {r["id"] for r in rows}
    inventory = (ROOT / "docs/tax-implementation/sources/ORIGINALS_INVENTORY.md").read_text(encoding="utf-8")
    originals = ROOT / "docs/tax-implementation/specs/originals"                # git-ignored: present on some machines only
    for r in rows:
        assert len(r["sha256"]) == 64 and r["sha256"] in inventory and r["file"] in inventory, r["id"]
        assert r["title"] and r["issuing_authority"] and r["tier_proposed"] and r["status"] == "DRAFT", r["id"]
        if (originals / r["file"]).exists():
            assert hashlib.sha256((originals / r["file"]).read_bytes()).hexdigest() == r["sha256"], r["file"]
