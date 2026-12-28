"""Australia pilot (28 Dec 2026): rule pack AU-GST-DOMESTIC-SERVICES version 3, as test_uk_b5_digital_pack.py is for the
UK. Services and digital services by an Australian company to a buyer billed in Australia, in AUD, get the published
rate, rounded once per document. Buyers outside Australia, external territories, other currencies and goods are held
(NOT_DETERMINED, never 0%). Sources, rates and markets are approved in the test database only."""
import json
import pathlib
from datetime import date
from decimal import Decimal

import pytest

from app.modules.tax.engines import RULE_PACKS, rule_pack_class
from app.modules.tax.enums import AddressRole, RateKind, SupplyCategory, TaxQuoteStatus
from app.modules.tax.policy_service import RulePackService, TaxCodeSetService
from app.modules.tax.rule_pack_integrity import compute_hash
from app.modules.tax.rule_packs.au_gst_v3 import AuGstDomesticServicesV3
from tests.pack_signatures import sign_all_fixtures
from tests.test_tax_phase3b_packs import GOLDEN, _source, build_world, draft, govern, product
from tests.test_tax_treatments import rate_row
from tests.test_uk_b5_digital_pack import DIGITAL, GOODS, _draft_fixtures, _open_classes, buyer, held as _held, q as _q

CODE = AuGstDomesticServicesV3.code
ABN = "51824753556"                # the worked example of the ABR's own page (AU-09)
AUB5 = _draft_fixtures("au_b5_draft_v3")
IDS = [f"DRAFT-AUB5-00{n}" for n in range(1, 10)]


def as_au(w):
    """The same world seen from the Australian side, for the UK test helpers."""
    return {**w, "gb": w["aus"], "uk": w["au"], "uk_reg": w["au_reg"]}


def publish_au(w, version="3"):
    svc = RulePackService(w["db"])
    row = svc.register(actor_id=w["reviewer"].id, code=CODE, version=version)
    svc.amend(actor_id=w["reviewer"].id, version_id=row.id, changes={"golden_test_report": GOLDEN})
    svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
    assert row.validation_errors is None, row.validation_errors
    svc.submit(actor_id=w["reviewer"].id, version_id=row.id, reason="fixture")
    sign_all_fixtures(w["db"], row, w["publisher"])
    svc.approve(actor_id=w["publisher"].id, version_id=row.id)
    svc.publish(actor_id=w["publisher"].id, version_id=row.id)
    w["db"].commit()
    if not w.get("governed"):
        govern(w, w["au"])
        w["governed"] = True
    return row


@pytest.fixture()
def w(db_session):
    w = build_world(db_session, org_code="AUB5")
    db = w["db"]
    codes = TaxCodeSetService(db)
    cs = codes.draft(actor_id=w["reviewer"].id)
    for code, category, scope in (("SVC", SupplyCategory.SERVICES, "GENERAL"), ("FRE", SupplyCategory.SERVICES, "GST_FREE"),
                                  ("INP", SupplyCategory.SERVICES, "INPUT_TAXED"), ("DIG", SupplyCategory.DIGITAL, "GENERAL"),
                                  ("DFR", SupplyCategory.DIGITAL, "GST_FREE"), ("GDS", SupplyCategory.GOODS, "GENERAL")):
        codes.upsert_code(actor_id=w["reviewer"].id, version_id=cs.id, code=code, name=code, supply_category=category,
                          registry_product_scope=scope)
    codes.validate(actor_id=w["reviewer"].id, version_id=cs.id)
    codes.submit(actor_id=w["reviewer"].id, version_id=cs.id, reason="aub5")
    codes.approve(actor_id=w["publisher"].id, version_id=cs.id)
    codes.publish(actor_id=w["publisher"].id, version_id=cs.id)
    db.commit()
    for key in ("SVC", "FRE", "INP", "DIG", "DFR", "GDS"):
        w[key] = product(w, key + "A", key)
    for ref in ("AU-05", "AU-06", "AU-10"):               # approved in the fixture only
        _source(w, w["aus"]["component"].authority, ref)
    db.commit()
    _open_classes(as_au(w), DIGITAL + GOODS)
    e = w["au"]
    e.primary_tax_id, e.primary_tax_id_type = ABN, "ABN"
    e.address_line1, e.city, e.subdivision_code, e.postal_code = "1 George Street", "Sydney", "NSW", "2000"
    db.commit()
    w["sydney"] = buyer(w, "SYD", "AU", postal="2000")
    w["norfolk"] = buyer(w, "NLK", "AU", postal="2899")
    w["nz"] = buyer(w, "NZL", "NZ")
    w["conflict"] = buyer(w, "CFA", "AU", postal="2000", extra=[(AddressRole.SERVICE_LOCATION, "NZ", "6011")])
    return w


@pytest.fixture()
def v3(w):
    publish_au(w)
    return w


def q(w, prod, **kw):
    kw.setdefault("buyer_", w["sydney"])
    kw.setdefault("currency", "AUD")
    return _q(w, prod, entity=w["au"], **kw)


def held(w, prod, **kw):
    kw.setdefault("buyer_", w["sydney"])
    kw.setdefault("currency", "AUD")
    return _held(w, prod, entity=w["au"], **kw)


# ── registration ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_version_three_is_registered_cites_the_act_and_is_not_the_default():
    assert rule_pack_class(CODE, "3") is AuGstDomesticServicesV3 and RULE_PACKS[CODE].version == "1"
    assert {"AU-05", "AU-06", "AU-10"} <= set(AuGstDomesticServicesV3.source_refs)
    d = AuGstDomesticServicesV3.declaration()
    assert (d["rounding_rule"], d["rounding_mode"]) == ("PER_DOCUMENT", "HALF_UP")
    assert d["coverage"]["supply_categories"] == ["DIGITAL", "SERVICES"] and d["coverage"]["currencies"] == ["AUD"]


def test_version_three_is_the_only_au_version_in_retention_with_its_exact_hash():
    from app.modules.tax.rule_pack_retention import load_manifest

    listed = {version: item for (code, version), item in load_manifest().items() if code == CODE}
    assert set(listed) == {"3"} and not listed["3"].get("retired")
    assert listed["3"]["code_hash"] == compute_hash(AuGstDomesticServicesV3)


# ── taxed ────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key", ["SVC", "DIG"])
def test_services_and_saas_in_australia_get_ten_percent(v3, key):
    res = q(v3, v3[key])
    assert res.status == TaxQuoteStatus.QUOTED, (res.refusal_code, res.refusal_reason)
    assert res.tax_amount == Decimal("10.00") and res.total_amount == Decimal("110.00")


def test_gst_is_rounded_once_on_the_document(v3):
    """s 9-90(2)(a) (AU-10): 3 x 33.33 = 99.99 -> 9.999 -> 10.00, where rounding each line would give 9.99."""
    from tests.test_tax_phase3b_packs import quote

    res = quote(v3, draft(v3, [(v3["DIG"], "33.33", 1)] * 3, buyer=v3["sydney"], currency="AUD", entity=v3["au"]))
    assert res.tax_amount == Decimal("10.00") and res.total_amount == Decimal("109.99")
    assert sum(l.tax_amount for l in res.lines) == res.tax_amount


def test_gst_free_and_input_taxed_need_a_published_row(v3):
    for key in ("FRE", "INP"):
        held(v3, v3[key])
    aus = v3["aus"]
    rate_row(v3["db"], aus["component"], aus["source"], "GST_FREE", "GST_FREE", "0", RateKind.ZERO_RATED)
    rate_row(v3["db"], aus["component"], aus["source"], "INPUT_TAXED", "INPUT_TAXED", "0", RateKind.ZERO_RATED)
    v3["db"].commit()
    assert q(v3, v3["FRE"]).lines[0].outcome.name == "ZERO_RATED"
    assert q(v3, v3["INP"]).lines[0].outcome.name == "EXEMPT"


# ── held ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("who", ["nz", "norfolk", "conflict"])
def test_buyers_outside_the_indirect_tax_zone_are_held(v3, who):
    for key in ("SVC", "DIG"):
        held(v3, v3[key], buyer_=v3[who])


def test_other_currencies_goods_and_unpublished_digital_treatments_are_held(v3):
    held(v3, v3["DIG"], currency="USD")
    held(v3, v3["GDS"])
    held(v3, v3["DFR"])


@pytest.mark.parametrize("address,outside", [
    ({"city": "Norfolk Island"}, True), ({"city": "Christmas  Island"}, True), ({"city": "Cocos (Keeling) Islands"}, True),
    ({"postal_code": "2899"}, True), ({"postal_code": "6798"}, True), ({"postal_code": " 67 99 "}, True),
    ({"city": "Sydney", "postal_code": "2000"}, False), ({"city": "Norfolk"}, False), ({}, False)])
def test_external_territories_named_by_the_source_are_recognised(address, outside):
    assert AuGstDomesticServicesV3.is_external_territory(address) is outside


@pytest.mark.parametrize("country", ["NF", "CX", "CC"])
def test_external_territories_entered_under_their_own_country_code_are_held(v3, country):
    b = buyer(v3, f"T{country}", country)
    for key in ("SVC", "DIG"):
        held(v3, v3[key], buyer_=b)


@pytest.mark.parametrize("place,postal", [("Jervis Bay", "2540"), ("Canberra", "2600"), ("Darwin", "0800")])
def test_jervis_bay_the_act_and_the_nt_are_inside_australia_and_taxed(v3, place, postal):
    from app.modules.tax.buyer_evidence_service import BuyerEvidenceService

    b = buyer(v3, f"IN{postal}", None)
    BuyerEvidenceService(v3["db"]).record_address(v3["org"].id, v3["maker"].id, b.id, role=AddressRole.BILLING,
                                                  country_code="AU", postal_code=postal, city=place)
    v3["db"].commit()
    assert q(v3, v3["DIG"], buyer_=b).tax_amount == Decimal("10.00")


# ── issued: mixed lines, credit notes, and who is blocked ────────────────────────────────────────────────────────

@pytest.fixture()
def issued(v3, fixed_fx_rate):
    """3 x 33.33 of SaaS, issued with 10.00 GST."""
    from tests.test_tax_phase3b_packs import issue, quote

    inv = draft(v3, [(v3["DIG"], "33.33", 1)] * 3, buyer=v3["sydney"], currency="AUD", entity=v3["au"])
    assert quote(v3, inv).tax_amount == Decimal("10.00")
    issue(v3, inv)
    v3["db"].refresh(inv)
    return inv


def test_a_partial_credit_note_is_rounded_once_like_the_invoice(v3, issued):
    """s 9-90(2)(a), Tax Lead decision 1c. Half of each line: 3 x 1.6665 = 4.9995 -> 5.00; rounding each line gives 5.01."""
    from app.modules.tax.governed_credit_service import GovernedCreditService

    svc, org = GovernedCreditService(v3["db"]), v3["org"].id
    half = [{"invoice_item_id": i.id, "fraction": "0.5"} for i in issued.items]
    view = svc.preview(org, issued.id, lines=half)
    assert view["tax_amount"] == Decimal("5.00")
    assert sum(c["credited_tax"] for l in view["lines"] for c in l["components"]) == Decimal("5.00")
    first = svc.create(org, v3["maker"].id, issued.id, lines=half, reason="half")
    rest = svc.create(org, v3["maker"].id, issued.id, lines=half, reason="the rest")
    assert (first.tax_amount, rest.tax_amount) == (Decimal("5.00"), Decimal("5.00"))      # together: the 10.00 charged
    assert first.total_amount + rest.total_amount == issued.total_amount


def test_an_invoice_with_taxable_and_gst_free_lines_is_a_tax_invoice_and_says_which_is_which(v3):
    from app.modules.billing.services.pdf_service import generate_invoice_pdf
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from tests.test_tax_phase3b_packs import issue, quote
    from tests.test_uk_vat_documents import _text

    aus = v3["aus"]
    rate_row(v3["db"], aus["component"], aus["source"], "GST_FREE", "GST_FREE", "0", RateKind.ZERO_RATED)
    v3["db"].commit()
    inv = draft(v3, [(v3["DIG"], 100, 1), (v3["FRE"], 50, 1)], buyer=v3["sydney"], currency="AUD", entity=v3["au"])
    quote(v3, inv)
    issue(v3, inv)
    v3["db"].refresh(inv)
    cfg = BillingConfigurationService(v3["db"]).get_configuration(v3["org"].id)
    flat = " ".join(_text(generate_invoice_pdf(inv, v3["sydney"], inv.items, cfg, v3["db"])).split())
    assert "Tax Invoice" in flat and "10%" in flat and "GST-free sales AUD 50.00" in flat and "160.00" in flat


def test_an_approved_activation_alone_already_blocks_a_missing_abn(w):
    """Tax Lead decision C1: automatic tax means governed, or an approved Australian activation."""
    from app.core.exceptions import BadRequestException
    from tests.test_tax_phase3b_packs import issue

    assert w["au"].tax_regime.name == "LEGACY_MANUAL"
    w["au"].primary_tax_id = None
    inv = draft(w, [(w["DIG"], 100, 1)], buyer=w["sydney"], currency="AUD", entity=w["au"])
    inv.tax_amount = Decimal("10")
    w["db"].commit()
    with pytest.raises(BadRequestException, match="valid ABN"):
        issue(w, inv)


# ── draft golden cases (never signed evidence) ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("fid", IDS)
def test_aub5_fixture_runs_on_version_three(db_session, fid):
    from app.modules.tax.regression import runner

    fx = AUB5[fid]
    build_world(db_session, org_code="AUB5FX")             # its AU market has the fixture's row: 10% from 1 July 2000
    assert [(r["rate_percent"], r["valid_from"], r["valid_to"]) for r in fx["rates"]] == [("10", "2000-07-01", None)]
    got, exp = runner.run_case(db_session, fx["case"], AuGstDomesticServicesV3), fx["expected"]
    assert got["tax"] == exp["tax"], got
    if exp.get("lines"):
        assert [(l["outcome"], l["rate"], l["tax"]) for l in got["lines"]] == \
            [(l["outcome"], l["rate"], l["tax"]) for l in exp["lines"]], got
    else:
        assert {l["outcome"] for l in got["lines"]} == {exp["outcome"]}, got


def test_every_aub5_fixture_is_executed_draft_unsigned_and_cites_register_rows():
    from tests.test_golden_signed_fixtures import GOLDEN_DIR
    from tests.test_source_register_draft import _rows

    path = pathlib.Path(__file__).resolve().parent / "fixtures" / "golden_draft" / "au_b5_draft_v3.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert set(AUB5) == set(IDS) and doc["label"].startswith("DRAFT")
    ids = {r["id"] for r in _rows()}
    for f in doc["fixtures"]:
        assert f["status"].startswith("DRAFT") and f["signed"]["status"] == "UNSIGNED", f["id"]
        assert set(f["sources"]) <= ids and f["source_lines"], f["id"]
        assert f["case"]["pack_version"] == "3"
    assert not (GOLDEN_DIR / path.name).exists()


# ── Zoiko's launch checklist ─────────────────────────────────────────────────────────────────────────────────────

def test_the_au_launch_list_follows_the_records(w):
    from app.modules.tax.country_setup import country_launch

    before = {r["key"]: r for r in country_launch(w["db"], "AU")["rows"]}
    assert before["rule_pack"]["done"] is False and before["sources"]["label"].startswith("Sources S16, AU-05, AU-06, AU-10")
    publish_au(w)
    text = json.dumps(country_launch(w["db"], "AU"))
    after = {r["key"]: r["done"] for r in country_launch(w["db"], "AU")["rows"]}
    assert after["rule_pack"] and after["sources"] and after["rates"] and after["market"]
    assert ABN not in text
