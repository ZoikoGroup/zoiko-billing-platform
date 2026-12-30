"""UK Part B, B5 (digital services within the UK), B6 (Northern Ireland, Channel Islands, Gibraltar) and B7 (overseas
buyers and foreign currency stay held): rule pack GB-VAT-DOMESTIC-SERVICES version 3.

Version 3 decides every version 2 case the same way, adds standard-rated digital services sold within the UK, and
holds (NOT_DETERMINED, never 0%) goods, non-standard digital scopes, conflicting location evidence, JE/GY/GX
postcodes entered as GB, overseas buyers, foreign currency, non-UK sellers and buyers with no country."""
from datetime import date
from decimal import Decimal

import pytest

from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.engines import RULE_PACKS, rule_pack_class
from app.modules.tax.enums import (
    AddressRole, RateKind, SupplyCategory, TaxOutcome, TaxQuoteStatus, TransactionClass, VerificationStatus,
)
from app.modules.tax.issuance_gate import TaxIssuanceBlocked

from app.modules.tax.policy_service import MarketAvailabilityService, RulePackService, TaxCodeSetService
from app.modules.tax.rule_pack_integrity import compute_hash, pack_sources
from app.modules.tax.rule_packs import UkVatDomesticServicesV2
from app.modules.tax.rule_packs.gb_vat_v3 import UkVatDomesticServicesV3
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.market_gates import draft_market
from tests.pack_signatures import sign_all_fixtures
from tests.conftest import make_customer
from tests.test_tax_phase1_registry import people, registry  # noqa: F401
from tests.test_tax_phase3b_packs import GATES, GOLDEN, NATIVE, _source, build_world, draft, govern, issue, product, quote
from tests.test_tax_treatments import patch_rows, rate_row

CODE = UkVatDomesticServicesV3.code
DIGITAL = (TransactionClass.B2B_DIGITAL, TransactionClass.B2C_DIGITAL)
GOODS = (TransactionClass.B2B_GOODS, TransactionClass.B2C_GOODS)
HELD = (TaxQuoteStatus.NEEDS_EVIDENCE, TaxQuoteStatus.UNSUPPORTED)


def _open_classes(w, classes):
    """Market availability and an approved GB activation for extra transaction classes, so a hold below is the
    pack's decision and not a missing activation."""
    db, gb = w["db"], w["gb"]
    svc = MarketAvailabilityService(db)
    tenant = TenantTaxService(db)
    for cls in classes:
        row = draft_market(svc, actor_id=w["reviewer"].id, jurisdiction_id=gb["jurisdiction"].id, tax_type_id=gb["tax_type"].id,
                        transaction_class=cls, mode=NATIVE, gates=GATES)
        svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
        svc.submit(actor_id=w["reviewer"].id, version_id=row.id, reason="fixture")
        svc.approve(actor_id=w["publisher"].id, version_id=row.id)
        svc.publish(actor_id=w["publisher"].id, version_id=row.id)
        act = tenant.propose_activation(w["org"].id, w["maker"].id, seller_entity_id=w["uk"].id,
                                        jurisdiction_id=gb["jurisdiction"].id, tax_type_id=gb["tax_type"].id,
                                        transaction_class=cls, mode=NATIVE, effective_from=date(2025, 1, 1),
                                        registration_id=w["uk_reg"].id)
        tenant.decide_activation(w["org"].id, w["checker"].id, act.id, approve=True)
    db.commit()


def _publish(w, version):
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
    if not w.get("governed"):                          # governing needs a published pack behind the activation
        govern(w, w["uk"])
        w["governed"] = True
    return row


def buyer(w, code, country, *, postal=None, verified=False, extra=None):
    """A customer with a billing address (country may be None) and optional extra addresses [(role, country, postal)]."""
    db = w["db"]
    c = make_customer(db, w["org"].id, code=code, email=f"{code.lower()}@buyer.example")
    ev = BuyerEvidenceService(db)
    if country is not None or postal is not None:
        ev.record_address(w["org"].id, w["maker"].id, c.id, role=AddressRole.BILLING, country_code=country,
                          postal_code=postal)
    for role, ctry, pc in extra or ():
        ev.record_address(w["org"].id, w["maker"].id, c.id, role=role, country_code=ctry, postal_code=pc)
    if verified:
        tid = ev.add_tax_id(w["org"].id, w["maker"].id, c.id, value=f"{country}123456789")
        ev.record_verification(w["org"].id, w["maker"].id, tid.id, status=VerificationStatus.VERIFIED,
                               method="fixture", response={"valid": True})
    db.commit()
    return c


@pytest.fixture()
def w(db_session):
    w = build_world(db_session, org_code="UKB5")
    db = w["db"]
    codes = TaxCodeSetService(db)
    cs = codes.draft(actor_id=w["reviewer"].id)
    for code, category, scope in (("SVC", SupplyCategory.SERVICES, "GENERAL"),
                                  ("RED", SupplyCategory.SERVICES, "REDUCED"),
                                  ("ZRS", SupplyCategory.SERVICES, "ZERO_RATED"),
                                  ("EXM", SupplyCategory.SERVICES, "EXEMPT"),
                                  ("DIG", SupplyCategory.DIGITAL, "GENERAL"),
                                  ("DRD", SupplyCategory.DIGITAL, "REDUCED"),
                                  ("DZR", SupplyCategory.DIGITAL, "ZERO_RATED"),
                                  ("DEX", SupplyCategory.DIGITAL, "EXEMPT"),
                                  ("GDS", SupplyCategory.GOODS, "GENERAL")):
        codes.upsert_code(actor_id=w["reviewer"].id, version_id=cs.id, code=code, name=code, supply_category=category,
                          registry_product_scope=scope)
    codes.validate(actor_id=w["reviewer"].id, version_id=cs.id)
    codes.submit(actor_id=w["reviewer"].id, version_id=cs.id, reason="ukb5")
    codes.approve(actor_id=w["publisher"].id, version_id=cs.id)
    codes.publish(actor_id=w["publisher"].id, version_id=cs.id)
    db.commit()
    for key in ("SVC", "RED", "ZRS", "EXM", "DIG", "DRD", "DZR", "DEX", "GDS"):
        w[key] = product(w, key + "5", key)
    gb = w["gb"]
    rate_row(db, gb["component"], gb["source"], "REDUCED", "REDUCED", "5", RateKind.REDUCED)
    rate_row(db, gb["component"], gb["source"], "ZERO_RATED", "ZERO_RATED", "0", RateKind.ZERO_RATED)
    rate_row(db, gb["component"], gb["source"], "EXEMPT", "EXEMPT", "0", RateKind.ZERO_RATED)
    authority = gb["component"].authority
    for ref in ("UK-04", "UK-06"):                     # the sources version 3 cites (approved in the fixture only)
        _source(w, authority, ref)
    db.commit()
    _open_classes(w, DIGITAL + GOODS)
    w["fr"] = buyer(w, "FRB", "FR")
    w["us"] = buyer(w, "USB", "US")
    w["au_b"] = buyer(w, "AUB5", "AU")
    w["ni"] = buyer(w, "NIB", "GB", postal="BT1 5GS")
    w["ni_business"] = buyer(w, "NIBB", "GB", postal="bt7 1nn", verified=True)
    w["jersey"] = buyer(w, "JEB", "GB", postal="JE2 4WE")
    w["guernsey"] = buyer(w, "GYB", "GB", postal="gy1 1aa")
    w["gibraltar"] = buyer(w, "GXB", "GB", postal="GX11 1AA")
    w["iom"] = buyer(w, "IMB", "GB", postal="IM1 1AA")
    w["conflict"] = buyer(w, "CFB", "GB", postal="SW1A 1AA", extra=[(AddressRole.SERVICE_LOCATION, "FR", "75001")])
    w["jersey_site"] = buyer(w, "JSB", "GB", postal="SW1A 1AA", extra=[(AddressRole.SERVICE_LOCATION, "GB", "JE1 1AA")])
    w["no_country"] = buyer(w, "NCB", None)
    w["ship_fr"] = buyer(w, "SFB", "GB", postal="M1 1AE", extra=[(AddressRole.SHIPPING, "FR", "75001")])
    w["ni_ship"] = buyer(w, "NSB", "GB", postal="BT1 5GS", extra=[(AddressRole.SHIPPING, "GB", "BT1 5GS")])
    return w


@pytest.fixture()
def v3(w):
    _publish(w, "3")
    return w


def q(w, prod, *, buyer_=None, currency="GBP", entity=None, price=100):
    return quote(w, draft(w, [(prod, price, 1)], buyer=buyer_, currency=currency, entity=entity))


def held(w, prod, **kw):
    inv = draft(w, [(prod, 100, 1)], buyer=kw.pop("buyer_", None), currency=kw.pop("currency", "GBP"),
                entity=kw.pop("entity", None))
    res = quote(w, inv)
    assert res.status in HELD, (res.status, res.refusal_code, res.refusal_reason)
    assert res.tax_amount is None                                       # never 0%, never a guess
    with pytest.raises(TaxIssuanceBlocked):
        issue(w, inv)
    return res


# ── registration ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_version_three_is_registered_by_version_and_is_not_the_default():
    assert rule_pack_class(CODE, "3") is UkVatDomesticServicesV3
    assert RULE_PACKS[CODE].version == "1"
    cov = UkVatDomesticServicesV3.coverage()
    assert cov["supply_categories"] == ["DIGITAL", "SERVICES"]
    assert cov["digital_registry_product_scopes"] == ["GENERAL"]
    assert set(cov["treatments"]) == {"GENERAL", "REDUCED", "ZERO_RATED", "EXEMPT"}


def test_version_three_is_the_only_uk_version_in_retention_with_its_exact_hash():
    """Team decision, 28 Dec 2026: the UK pilot uses version 3. Listing it only lets the approved version be published."""
    from app.modules.tax.rule_pack_retention import load_manifest

    listed = {version: item for (code, version), item in load_manifest().items() if code == CODE}
    assert set(listed) == {"3"} and not listed["3"].get("retired")
    assert listed["3"]["code_hash"] == compute_hash(UkVatDomesticServicesV3)


def test_with_the_retention_gate_on_v3_publishes_after_two_people_and_v1_is_refused(w, monkeypatch):
    from app.config import settings
    from app.modules.tax.registry_service import MakerCheckerError, RegistryStateError

    monkeypatch.setattr(settings, "TAX_RULE_PACK_RETENTION_REQUIRED", True)
    svc, rev, pub = RulePackService(w["db"]), w["reviewer"].id, w["publisher"].id

    def submitted(version):
        row = svc.register(actor_id=rev, code=CODE, version=version)
        svc.amend(actor_id=rev, version_id=row.id, changes={"golden_test_report": GOLDEN})
        svc.validate(actor_id=rev, version_id=row.id)
        svc.submit(actor_id=rev, version_id=row.id, reason="pilot")
        sign_all_fixtures(w["db"], row, w["publisher"])
        return row

    v1 = submitted("1")
    svc.approve(actor_id=pub, version_id=v1.id)
    with pytest.raises(RegistryStateError, match="not in rule_packs/retention.json"):
        svc.publish(actor_id=pub, version_id=v1.id)
    v3 = submitted("3")
    with pytest.raises(RegistryStateError):                                 # listed, but nobody approved it yet
        svc.publish(actor_id=pub, version_id=v3.id)
    with pytest.raises(MakerCheckerError):                                  # the author cannot approve it
        svc.approve(actor_id=rev, version_id=v3.id)
    svc.approve(actor_id=pub, version_id=v3.id)
    svc.publish(actor_id=pub, version_id=v3.id)
    assert v3.status.name == "ACTIVE" and v1.status.name == "APPROVED"


def test_other_packs_do_not_include_the_new_module():
    """Their code hashes cover only the modules in their own class hierarchy, so version 3 cannot change them."""
    from app.modules.tax.rule_packs import (
        AuGstDomesticServices, AuGstDomesticServicesV2, EuB2bReverseCharge, EuOssB2cDigitalServices,
        IndiaGstDomesticServices, UkVatDomesticServices,
    )
    for pack in (UkVatDomesticServices, UkVatDomesticServicesV2, AuGstDomesticServices, AuGstDomesticServicesV2,
                 IndiaGstDomesticServices, EuOssB2cDigitalServices, EuB2bReverseCharge):
        assert not any(m.endswith("gb_vat_v3") for m in pack_sources(pack)), pack
        assert compute_hash(pack)
    assert any(m.endswith("gb_vat_v3") for m in pack_sources(UkVatDomesticServicesV3))


# ── B5: digital services within the UK ───────────────────────────────────────────────────────────────────────────

def test_v3_charges_20_on_100_for_uk_digital_to_a_consumer_and_a_business(v3):
    for b in (v3["gb_consumer"], v3["gb_business"]):
        res = q(v3, v3["DIG"], buyer_=b)
        assert res.status == TaxQuoteStatus.QUOTED, (res.refusal_code, res.refusal_reason)
        assert res.engine_version == "3" and res.tax_amount == Decimal("20.00")
        line = res.lines[0]
        assert line.outcome == TaxOutcome.STANDARD and line.components[0].rate_percent == Decimal("20")
        assert line.components[0].rate_version_id                      # the published registry row is recorded


def test_v1_and_v2_still_hold_digital(w):
    _publish(w, "2")
    held(w, w["DIG"])
    assert q(w, w["SVC"]).tax_amount == Decimal("20.00")


def test_every_v2_result_is_the_same_on_v3(w):
    cases = [(w["SVC"], None), (w["RED"], None), (w["ZRS"], None), (w["EXM"], None), (w["SVC"], w["gb_business"]),
             (w["SVC"], w["fr"]), (w["GDS"], None)]

    def run():
        out = []
        for prod, b in cases:
            r = q(w, prod, buyer_=b)
            out.append((r.status, r.tax_amount, [(l.outcome, [c.rate_percent for c in l.components]) for l in r.lines]))
        out.append(q(w, w["SVC"], currency="EUR").status)
        return out

    _publish(w, "2")
    on_v2 = run()
    _publish(w, "3")                                   # same start date: version 3 replaces version 2
    on_v3 = run()
    assert on_v2 == on_v3


def test_missing_or_zero_digital_rate_row_is_held_never_zero(v3, monkeypatch):
    patch_rows(monkeypatch, lambda items: [i for i in items if i["tax_code"] != "STANDARD"])
    res = held(v3, v3["DIG"])
    assert res.refusal_code in ("NOT_DETERMINED", "NO_APPROVED_RATE") or "rate" in (res.refusal_reason or "").lower()

    def zero(items):
        return [dict(i, rate_percent="0") if i["tax_code"] == "STANDARD" else i for i in items]

    monkeypatch.undo()
    patch_rows(monkeypatch, zero)
    held(v3, v3["DIG"])


@pytest.mark.parametrize("key", ["DRD", "DZR", "DEX"])
def test_reduced_zero_rated_and_exempt_digital_are_held(v3, key):
    res = held(v3, v3[key])
    assert "digital" in (res.refusal_reason or "")


def _messages(res):
    return " ".join([res.refusal_reason or ""] + [i.get("message") or "" for i in (res.issues or [])])


def test_conflicting_location_evidence_is_held(v3):
    # A service location in another country: the context check holds it first, with the reason in its issues
    # (the invoice's tax panel lists each issue message as a blocking reason).
    for prod in (v3["SVC"], v3["DIG"]):
        res = held(v3, prod, buyer_=v3["conflict"])
        assert res.issues and all(i.get("message") for i in res.issues)
    # A shipping address in another country does not reach the context's place of supply for a service: the pack
    # itself refuses to choose between the two countries.
    for prod in (v3["SVC"], v3["DIG"]):
        res = held(v3, prod, buyer_=v3["ship_fr"])
        assert "conflicting location evidence" in _messages(res)


def test_a_mixed_invoice_of_services_and_digital_works(v3):
    inv = draft(v3, [(v3["SVC"], 60, 1), (v3["DIG"], 40, 1), (v3["ZRS"], 50, 1)])
    res = quote(v3, inv)
    assert res.status == TaxQuoteStatus.QUOTED, (res.refusal_code, res.refusal_reason)
    assert res.tax_amount == Decimal("20.00")
    assert [l.outcome for l in sorted(res.lines, key=lambda l: l.line_number)] == \
        [TaxOutcome.STANDARD, TaxOutcome.STANDARD, TaxOutcome.ZERO_RATED]


def test_governed_route_matches_the_manual_route_with_discount_before_tax(v3):
    """B2 cross-check: 60 + 40 at 20% with a 10% invoice discount is 18.00 VAT / 108.00 on both routes."""
    from app.modules.billing.services.calculation_service import CalculationService

    inv = draft(v3, [(v3["SVC"], 60, 1), (v3["DIG"], 40, 1)])
    inv.discount_percentage = Decimal("10")
    v3["db"].commit()
    res = quote(v3, inv)
    assert res.status == TaxQuoteStatus.QUOTED, (res.refusal_code, res.refusal_reason)
    manual = CalculationService.summarize_document_totals(
        [{"quantity": 1, "unit_price": Decimal("60"), "tax_percentage": Decimal("20")},
         {"quantity": 1, "unit_price": Decimal("40"), "tax_percentage": Decimal("20")}],
        Decimal("10"), currency="GBP", discount_before_tax=True)
    assert (res.tax_amount, res.total_amount) == (manual["tax_amount"], manual["total_amount"]) == \
        (Decimal("18.00"), Decimal("108.00"))


# ── B6: Northern Ireland, Channel Islands, Gibraltar, Isle of Man ────────────────────────────────────────────────

def test_belfast_services_and_digital_are_treated_like_the_rest_of_the_uk(v3):
    for prod in (v3["SVC"], v3["DIG"]):
        for b in (v3["ni"], v3["ni_business"]):
            res = q(v3, prod, buyer_=b)
            assert res.status == TaxQuoteStatus.QUOTED, (res.refusal_code, res.refusal_reason)
            assert res.tax_amount == Decimal("20.00")


def test_northern_ireland_goods_are_held(v3):
    held(v3, v3["GDS"], buyer_=v3["ni"])                                # no ship-to: held by the context check
    res = held(v3, v3["GDS"], buyer_=v3["ni_ship"])                     # with a Belfast ship-to: held by the pack
    assert "goods" in _messages(res)
    held(v3, v3["GDS"])                                                 # goods anywhere in the UK


@pytest.mark.parametrize("key", ["jersey", "guernsey", "gibraltar", "jersey_site"])
def test_channel_islands_and_gibraltar_entered_as_gb_are_held(v3, key):
    for prod in (v3["SVC"], v3["DIG"]):
        res = held(v3, prod, buyer_=v3[key])
        assert "outside the UK for VAT" in res.refusal_reason


def test_isle_of_man_is_inside_the_uk_for_vat(v3):
    assert q(v3, v3["DIG"], buyer_=v3["iom"]).tax_amount == Decimal("20.00")


# ── B7: overseas buyers, foreign currency, non-UK sellers, missing country ───────────────────────────────────────

@pytest.mark.parametrize("key", ["fr", "us", "au_b"])
def test_overseas_buyers_are_held(v3, key):
    for prod in (v3["SVC"], v3["DIG"]):
        res = held(v3, prod, buyer_=v3[key])
        assert res.refusal_reason and not res.refusal_reason.isupper()   # a sentence, not only a code


@pytest.mark.parametrize("currency", ["EUR", "USD"])
def test_uk_to_uk_in_a_foreign_currency_is_held(v3, currency):
    for prod in (v3["SVC"], v3["DIG"]):
        res = held(v3, prod, currency=currency)
        assert currency in res.refusal_reason


def test_a_non_uk_seller_entity_with_a_uk_buyer_is_held(v3):
    """A governed seller entity established outside the UK (Ireland) with a GB VAT registration and activations."""
    from app.modules.tax.legal_entity_service import LegalEntityService
    from tests.test_tax_phase3b_packs import _activate

    w = v3
    ie = LegalEntityService(w["db"]).create_entity(w["org"].id, w["maker"].id, entity_code="IE1",
                                                   legal_name="Fixture IE Ltd", country_code="IE")
    w["db"].commit()
    reg = _activate(w, ie, w["gb"])
    tenant = TenantTaxService(w["db"])
    for cls in DIGITAL:
        act = tenant.propose_activation(w["org"].id, w["maker"].id, seller_entity_id=ie.id,
                                        jurisdiction_id=w["gb"]["jurisdiction"].id, tax_type_id=w["gb"]["tax_type"].id,
                                        transaction_class=cls, mode=NATIVE, effective_from=date(2025, 1, 1),
                                        registration_id=reg.id)
        tenant.decide_activation(w["org"].id, w["checker"].id, act.id, approve=True)
    w["db"].commit()
    govern(w, ie)
    for prod in (w["SVC"], w["DIG"]):
        res = held(w, prod, entity=ie)
        assert "not established in GB" in _messages(res)


def test_an_ungoverned_seller_gets_no_governed_quote_at_all(v3):
    """Holds apply only to GOVERNED seller entities: a legacy/manual entity is refused a governed quote outright and
    keeps the manual tax route (its own rates, not this pack)."""
    from app.core.exceptions import BadRequestException

    with pytest.raises(BadRequestException, match="GOVERNED seller entity"):
        q(v3, v3["SVC"], entity=v3["au"])


def test_a_buyer_with_no_country_is_held(v3):
    for prod in (v3["SVC"], v3["DIG"]):
        res = held(v3, prod, buyer_=v3["no_country"])
        assert res.refusal_reason


# ── draft golden cases (never signed evidence) ───────────────────────────────────────────────────────────────────

def _draft_fixtures(name):
    import json
    import pathlib

    path = pathlib.Path(__file__).resolve().parent / "fixtures" / "golden_draft" / f"{name}.json"
    return {f["id"]: f for f in json.loads(path.read_text(encoding="utf-8"))["fixtures"]}


UKB5 = _draft_fixtures("uk_b5_draft_v3")
SHARED = _draft_fixtures("uk_au_draft_v1")


def _run_on_v3(db, reg, people_, fx, case, expected):
    """Run the pack itself on the case and compare outcome, rate and tax. A mismatch is a finding: never edit the file."""
    from app.modules.tax.regression import runner
    from tests.test_golden_draft_uk_au import _publish_rates

    _publish_rates(reg, people_, fx)
    db.commit()
    got = runner.run_case(db, case, UkVatDomesticServicesV3)
    lines = expected.get("lines") or [{"outcome": expected["outcome"], "rate": None, "tax": None}] * len(case["lines"])
    assert got["tax"] == expected["tax"], (case["id"], got)
    assert [(l["outcome"], l["rate"], l["tax"]) for l in got["lines"]] == \
        [(l["outcome"], l["rate"], l["tax"]) for l in lines], (case["id"], got)


@pytest.mark.parametrize("fid", [f"DRAFT-UKB5-00{n}" for n in range(1, 9)])
def test_ukb5_fixture_runs_on_version_three(db_session, registry, people, fid):  # noqa: F811
    fx = UKB5[fid]
    _run_on_v3(db_session, registry, people, fx, fx["case"], fx["expected"])


@pytest.mark.parametrize("fid,index", [("DRAFT-UK-001", None), ("DRAFT-UK-003", None), ("DRAFT-UK-009", None),
                                       ("DRAFT-UK-005", 0), ("DRAFT-UK-005", 1),
                                       ("DRAFT-UK-007", 0), ("DRAFT-UK-007", 1)])
def test_shared_uk_fixture_runs_on_version_three(db_session, registry, people, fid, index):  # noqa: F811
    fx = SHARED[fid]
    c = fx if index is None else fx["cases"][index]
    _run_on_v3(db_session, registry, people, fx, c["case"], c["expected"])


def test_every_ukb5_fixture_is_executed():
    assert set(UKB5) == {f"DRAFT-UKB5-00{n}" for n in range(1, 9)}           # a ninth case must be added to the run above


def test_draft_golden_cases_are_draft_unsigned_and_cite_register_rows():
    import json
    import pathlib
    from tests.test_golden_signed_fixtures import GOLDEN_DIR
    from tests.test_source_register_draft import _rows

    path = pathlib.Path(__file__).resolve().parent / "fixtures" / "golden_draft" / "uk_b5_draft_v3.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    ids = {r["id"] for r in _rows()}
    assert doc["label"].startswith("DRAFT") and len(doc["fixtures"]) == 8
    for f in doc["fixtures"]:
        assert f["status"].startswith("DRAFT") and f["signed"]["status"] == "UNSIGNED", f["id"]
        assert set(f["sources"]) <= ids, f["id"]
        assert f["case"]["pack_version"] == "3"
    assert path.parent != GOLDEN_DIR and not (GOLDEN_DIR / path.name).exists()
