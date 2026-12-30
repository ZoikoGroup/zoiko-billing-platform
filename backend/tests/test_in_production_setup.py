"""docs/tax/IN_PRODUCTION_SETUP.md, steps 1 to 5, in the order the page gives them, starting from the registry seed that the
deploy loads. The retention gate is switched off only after showing that it refuses: version 2 is not in retention.json yet.
Everything is approved in this test database only."""
from datetime import date
from decimal import Decimal

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole
from app.modules.tax import retro_service
from app.modules.tax.enums import (
    AcquisitionMethod, MarketGate, RateKind, RedistributionPermission, SourceTier, StagingOrigin, TaxOperatingMode, TransactionClass,
)
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion
from app.modules.tax.policy_service import MarketAvailabilityService, RulePackService
from app.modules.tax.regression import runner
from app.modules.tax.registry_models import TaxAuthority, TaxComponent, TaxJurisdiction, TaxTypeDefinition
from app.modules.tax.registry_seed import seed_registry
from app.modules.tax.registry_service import MakerCheckerError, RegistryStateError, TaxRegistryPipeline
from app.modules.tax.rule_pack_review import sign_all, signable_fixtures
from app.modules.tax.rule_packs.in_gst_v2 import IndiaGstDomesticServicesV2
from tests.privacy.conftest import make_super_admin

CODE = IndiaGstDomesticServicesV2.code
GOLDEN = {"suite": "tests/test_in_b5_pack.py", "commit": "8b623792", "passed": 38, "failed": 0}
RATES = (("IN-IGST", "18", "IN-09"), ("IN-CGST", "9", "IN-04"), ("IN-UTGST", "9", "IN-10"))
WHY = "checked and agreed"


@pytest.fixture()
def staff(db_session, monkeypatch):
    for gate in ("TAX_RETRO_PREVIEW_REQUIRED", "TAX_REGRESSION_REQUIRED", "TAX_RULE_PACK_RETENTION_REQUIRED"):
        monkeypatch.setattr(settings, gate, True)                        # the test suite's defaults switch these off
    seed_registry(db_session)
    db_session.commit()
    return (db_session, make_super_admin(db_session, "maker@in.example", PlatformRole.TAX_REVIEWER),
            make_super_admin(db_session, "lead@in.example", PlatformRole.TAX_PUBLISHER))


def sources(db, maker, permission=RedistributionPermission.PERMITTED):
    """Step 1: nothing of India is registered by the seed."""
    pipe, out = TaxRegistryPipeline(db), {}
    authority = db.query(TaxAuthority).filter_by(code="IN-CBIC").one()
    for ref in IndiaGstDomesticServicesV2.source_refs:
        row = pipe.register_source_revision(
            actor_id=maker.id, authority_id=authority.id, source_tier=SourceTier.PRIMARY_LEGAL_INSTRUMENT,
            acquisition_method=AcquisitionMethod.MANUAL_VERIFIED_EXTRACTION, permanent_url=f"https://example.gov.in/{ref}",
            title=ref, citation=ref, language="en", handoff_ref=ref)
        pipe.attach_evidence(actor_id=maker.id, revision_id=row.id, content=ref.encode(), media_type="application/pdf",
                             filename=f"{ref}.pdf", redistribution_permission=permission)
        out[ref] = row
    return out


def rate(db, maker, lead, code, percent, source):
    """Step 2: a new row per component ("Stage rate")."""
    pipe = TaxRegistryPipeline(db)
    row = pipe.stage(actor_id=maker.id, origin=StagingOrigin.MANUAL, component_id=db.query(TaxComponent).filter_by(code=code).one().id,
                     tax_code="STANDARD", product_scope="GENERAL", rate_kind=RateKind.STANDARD, rate_percent=Decimal(percent),
                     valid_from=date(2025, 9, 22), source_revision_id=source.id, owner="Tax Lead")
    pipe.validate(actor_id=maker.id, staged_id=row.id)
    assert row.status.name == "VALIDATED", row.validation_errors
    runner.build_report(db, "rate", row.id, maker.id)
    retro_service.run_preview(db, "rate", row.id, maker.id)
    pipe.submit(actor_id=maker.id, staged_id=row.id, reason=f"{code} standard rate")
    with pytest.raises(MakerCheckerError):
        pipe.approve(actor_id=maker.id, staged_id=row.id, reason=WHY)
    pipe.approve(actor_id=lead.id, staged_id=row.id, reason=WHY)
    pipe.publish(actor_id=lead.id, staged_id=row.id, reason=WHY)


def pack(db, maker, lead):
    """Step 3, up to approval."""
    svc = RulePackService(db)
    row = svc.register(actor_id=maker.id, code=CODE, version="2")
    svc.amend(actor_id=maker.id, version_id=row.id, changes={"golden_test_report": GOLDEN})
    svc.validate(actor_id=maker.id, version_id=row.id)
    assert row.validation_errors is None, row.validation_errors
    report = runner.build_report(db, "rule_pack", row.id, maker.id)
    assert report.case_count == 0                                        # the page says so: no India regression cases exist
    svc.submit(actor_id=maker.id, version_id=row.id, reason="India pilot rules")
    fixtures = signable_fixtures(row, db)
    ids = [f["fixture_id"] for f in fixtures]
    assert len(ids) == 22 and all(f["matches"] for f in fixtures), [f for f in fixtures if not f["matches"]]
    assert "DRAFT-INB5-005" not in ids                                   # no SGST rate
    with pytest.raises(RegistryStateError, match="needs all fixtures signed"):
        svc.approve(actor_id=lead.id, version_id=row.id, reason=WHY)
    sign_all(db, actor=lead, version_id=row.id, fixture_ids=ids, reason=WHY, actor_role="super_admin")
    svc.approve(actor_id=lead.id, version_id=row.id, reason=WHY)
    return svc, row


#: The two gates that cite sources, as the page words them.
GATE_TEXT = {
    "LEGAL_AUTHORITY_AND_USAGE_RIGHTS": "IN-CBIC: CGST Act s 9(1) (IN-01a), IGST Act s 5(1) (IN-01g)",
    "SOURCE_PROVENANCE_AND_FRESHNESS": "IN-01a, IN-01g, IN-04, IN-09, IN-10, IN-11, IN-15, IN-21, IN-29, IN-44a, IN-45g, IN-46f: "
                                       "captured 30 Dec 2026",
}


def markets(db, maker, lead):
    svc, rows = MarketAvailabilityService(db), []
    gates = {g.name: {"status": "NOT_APPLICABLE", "notes": "No tax provider is used."} if g.name.startswith("PROVIDER")
             else {"status": "PASSED", "evidence_ref": GATE_TEXT.get(g.name, f"India {g.name}")} for g in MarketGate}
    for name in ("B2B_SERVICES", "B2C_SERVICES", "B2B_DIGITAL", "B2C_DIGITAL"):
        row = svc.draft(actor_id=maker.id, jurisdiction_id=db.query(TaxJurisdiction).filter_by(code="IN").one().id,
                        tax_type_id=db.query(TaxTypeDefinition).filter_by(code="GST").one().id,
                        transaction_class=TransactionClass[name], mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED, gates=gates)
        svc.validate(actor_id=maker.id, version_id=row.id)               # gate 07 can't be right before Save draft gives a number
        assert "must name this market's own number" in str(row.validation_errors)
        svc.amend(actor_id=maker.id, version_id=row.id, changes={"gates": {**gates, "AVAILABILITY_REGISTRY_UPDATED": {
            "status": "PASSED", "evidence_ref": f"Market availability #{row.id}, IN GST"}}})
        svc.validate(actor_id=maker.id, version_id=row.id)
        assert row.validation_errors is None, row.validation_errors
        svc.submit(actor_id=maker.id, version_id=row.id, reason="India pilot")
        svc.approve(actor_id=lead.id, version_id=row.id, reason=WHY)
        svc.publish(actor_id=lead.id, version_id=row.id, reason=WHY)
        rows.append(row.id)
    return rows


def test_the_steps_in_order(staff, monkeypatch):
    db, maker, lead = staff
    src = sources(db, maker)
    for code, percent, ref in RATES:
        rate(db, maker, lead, code, percent, src[ref])
    svc, row = pack(db, maker, lead)
    with pytest.raises(RegistryStateError, match="retention.json"):      # today's state: the page says to stop here
        svc.publish(actor_id=lead.id, version_id=row.id, reason=WHY)
    monkeypatch.setattr(settings, "TAX_RULE_PACK_RETENTION_REQUIRED", False)
    svc.publish(actor_id=lead.id, version_id=row.id, reason=WHY)
    ids = markets(db, maker, lead)
    db.commit()
    assert row.status.name == "ACTIVE"
    assert {db.get(TaxMarketAvailabilityVersion, i).status.name for i in ids} == {"ACTIVE"}


def test_an_unknown_redistribution_permission_stops_the_rate(staff):
    """Why the page needs the Tax Lead's answer on permission first."""
    db, maker, lead = staff
    src = sources(db, maker, RedistributionPermission.UNKNOWN)
    with pytest.raises(RegistryStateError, match="redistribution permission is UNKNOWN"):
        rate(db, maker, lead, "IN-IGST", "18", src["IN-09"])


def test_the_fixtures_do_not_match_before_the_rates_are_published(staff):
    """Why the page puts the rates before the rule pack."""
    db, maker, lead = staff
    sources(db, maker)
    with pytest.raises(AssertionError):
        pack(db, maker, lead)

def test_a_market_gate_cannot_cite_a_source_without_evidence(staff):
    """The page: finish step 1 first. A registered source with no captured file stops the market's validation."""
    db, maker, _ = staff
    authority = db.query(TaxAuthority).filter_by(code="IN-CBIC").one()
    TaxRegistryPipeline(db).register_source_revision(
        actor_id=maker.id, authority_id=authority.id, source_tier=SourceTier.PRIMARY_LEGAL_INSTRUMENT,
        acquisition_method=AcquisitionMethod.MANUAL_VERIFIED_EXTRACTION, permanent_url="https://example.gov.in/IN-99",
        title="IN-99", citation="IN-99", language="en", handoff_ref="IN-99")
    gates = {g.name: {"status": "PASSED", "evidence_ref": f"India {g.name}"} for g in MarketGate}
    gates["LEGAL_AUTHORITY_AND_USAGE_RIGHTS"]["evidence_ref"] = "IN-CBIC: IN-99"
    svc = MarketAvailabilityService(db)
    row = svc.draft(actor_id=maker.id, jurisdiction_id=db.query(TaxJurisdiction).filter_by(code="IN").one().id,
                    tax_type_id=db.query(TaxTypeDefinition).filter_by(code="GST").one().id,
                    transaction_class=TransactionClass.B2B_SERVICES, mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED, gates=gates)
    svc.validate(actor_id=maker.id, version_id=row.id)
    assert "cites IN-99, which has no captured evidence" in str(row.validation_errors)
