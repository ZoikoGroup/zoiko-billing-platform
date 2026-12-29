"""docs/tax/AU_PRODUCTION_SETUP.md, steps 1 to 5, in the order the page gives them, starting from the registry seed that
the deploy loads. No approval gate is switched off. Everything is approved in this test database only."""
from datetime import date
from decimal import Decimal

import pytest

from app.config import settings
from app.core.exceptions import ConflictException
from app.modules.auth.models import PlatformRole
from app.modules.tax import country_setup, retro_service
from app.modules.tax.enums import (
    AcquisitionMethod, MarketGate, RedistributionPermission, SourceTier, SupplyCategory, TaxOperatingMode, TransactionClass,
)
from app.modules.tax.policy_service import MarketAvailabilityService, RulePackService, TaxCodeSetService
from app.modules.tax.regression import runner
from app.modules.tax.registry_models import (
    TaxAuthority, TaxJurisdiction, TaxLegalSourceRevision, TaxRateStaging, TaxTypeDefinition,
)
from app.modules.tax.registry_seed import seed_registry
from app.modules.tax.registry_service import MakerCheckerError, RegistryStateError, TaxRegistryPipeline
from app.modules.tax.rule_pack_review import sign_all, signable_fixtures
from tests.market_gates import draft_market
from tests.privacy.conftest import make_super_admin

CODE = "AU-GST-DOMESTIC-SERVICES"
GOLDEN = {"suite": "tests/test_au_b5_digital_pack.py", "commit": "8b623792", "passed": 39, "failed": 0}


@pytest.fixture()
def staff(db_session, monkeypatch):
    monkeypatch.setattr(settings, "TAX_RETRO_PREVIEW_REQUIRED", True)       # the test suite's defaults switch these off
    monkeypatch.setattr(settings, "TAX_REGRESSION_REQUIRED", True)
    seed_registry(db_session)
    db_session.commit()
    return (db_session, make_super_admin(db_session, "maker@au.example", PlatformRole.TAX_REVIEWER),
            make_super_admin(db_session, "lead@au.example", PlatformRole.TAX_PUBLISHER))


def sources(db, maker):
    """Step 1: S16 is already registered by the seed; AU-05, AU-06 and AU-10 are not."""
    pipe = TaxRegistryPipeline(db)
    for ref, authority, tier in (("S16", None, None), ("AU-05", "AU-ATO", SourceTier.OFFICIAL_GUIDANCE),
                                 ("AU-06", "AU-ATO", SourceTier.OFFICIAL_GUIDANCE),
                                 ("AU-10", "AU-LEG", SourceTier.PRIMARY_LEGAL_INSTRUMENT)):
        row = db.query(TaxLegalSourceRevision).filter_by(handoff_ref=ref).first()
        if row is None:
            assert ref != "S16"
            row = pipe.register_source_revision(
                actor_id=maker.id, authority_id=db.query(TaxAuthority).filter_by(code=authority).one().id, source_tier=tier,
                acquisition_method=AcquisitionMethod.MANUAL_VERIFIED_EXTRACTION, permanent_url=f"https://example.gov.au/{ref}",
                title=ref, citation=ref, language="en", handoff_ref=ref)
        pipe.attach_evidence(actor_id=maker.id, revision_id=row.id, content=ref.encode(), media_type="application/pdf",
                             filename=f"{ref}.pdf", redistribution_permission=RedistributionPermission.PERMITTED)
    return row                                               # AU-10


def rate(db, maker, lead, source):
    """Step 2: the seeded, empty AU-GST row is filled in; nothing new is staged."""
    pipe = TaxRegistryPipeline(db)
    row = db.query(TaxRateStaging).filter_by(external_ref="seed:AU-GST:STANDARD:GENERAL").one()
    assert row.rate_percent is None and row.valid_from is None
    pipe.amend(actor_id=maker.id, staged_id=row.id, changes={
        "rate_percent": Decimal("10"), "valid_from": date(2000, 7, 1), "source_revision_id": source.id, "owner": "Tax Lead"})
    pipe.validate(actor_id=maker.id, staged_id=row.id)
    assert row.status.name == "VALIDATED", row.validation_errors
    runner.build_report(db, "rate", row.id, maker.id)
    pipe.submit(actor_id=maker.id, staged_id=row.id, reason="AU GST standard rate")
    with pytest.raises(RegistryStateError, match="retroactive analysis preview"):
        pipe.approve(actor_id=lead.id, staged_id=row.id, reason="checked and agreed")
    retro_service.run_preview(db, "rate", row.id, maker.id)
    with pytest.raises(MakerCheckerError):
        pipe.approve(actor_id=maker.id, staged_id=row.id, reason="checked and agreed")
    pipe.approve(actor_id=lead.id, staged_id=row.id, reason="checked and agreed")
    pipe.publish(actor_id=lead.id, staged_id=row.id, reason="checked and agreed")


def pack(db, maker, lead, valid_from=None):
    """Step 3."""
    svc = RulePackService(db)
    row = svc.register(actor_id=maker.id, code=CODE, version="3")
    svc.amend(actor_id=maker.id, version_id=row.id, changes={"golden_test_report": GOLDEN, "valid_from": valid_from})
    svc.validate(actor_id=maker.id, version_id=row.id)
    assert row.validation_errors is None, row.validation_errors
    runner.build_report(db, "rule_pack", row.id, maker.id)
    svc.submit(actor_id=maker.id, version_id=row.id, reason="AU pilot rules")
    with pytest.raises(RegistryStateError, match="needs all fixtures signed"):
        svc.approve(actor_id=lead.id, version_id=row.id, reason="checked and agreed")
    ids = [f["fixture_id"] for f in signable_fixtures(row, db)]
    assert len(ids) == 9
    sign_all(db, actor=lead, version_id=row.id, fixture_ids=ids, reason="checked and agreed", actor_role="super_admin")
    svc.approve(actor_id=lead.id, version_id=row.id, reason="checked and agreed")
    svc.publish(actor_id=lead.id, version_id=row.id, reason="checked and agreed")
    return row


def codes(db, maker, lead):
    """Step 4: in production DIG-STD and SVC-STD are expected to be published already."""
    svc = TaxCodeSetService(db)
    row = svc.draft(actor_id=maker.id)
    for code, category in (("DIG-STD", SupplyCategory.DIGITAL), ("SVC-STD", SupplyCategory.SERVICES)):
        svc.upsert_code(actor_id=maker.id, version_id=row.id, code=code, name=code, supply_category=category)
    svc.validate(actor_id=maker.id, version_id=row.id)
    svc.submit(actor_id=maker.id, version_id=row.id, reason="codes")
    svc.approve(actor_id=lead.id, version_id=row.id, reason="checked and agreed")
    svc.publish(actor_id=lead.id, version_id=row.id, reason="checked and agreed")


#: Step 5, the evidence table of the page.
GATES = {
    "LEGAL_AUTHORITY_AND_USAGE_RIGHTS": "AU-LEG: GST Act 1999 s 9-70 (AU-10)",
    "SOURCE_PROVENANCE_AND_FRESHNESS": "S16, AU-05, AU-06, AU-10: captured 28 Dec 2026",
    "RESOLUTION_AND_DETERMINATION_TESTS": "Regression run 2: 0 differences",
    "GOLDEN_TESTS_SIGNED_OFF": f"{CODE} v3: 9 fixtures signed",
    "UI_AND_AUDIT_EVIDENCE": "Evidence export of rule pack #1, 28 Dec 2026",
    "AVAILABILITY_REGISTRY_UPDATED": "Market availability #1, AU GST",
}


def markets(db, maker, lead):
    svc = MarketAvailabilityService(db)
    gates = {g.name: {"status": "PASSED", "evidence_ref": GATES[g.name]} if g.name in GATES
             else {"status": "NOT_APPLICABLE", "notes": "No tax provider is used."} for g in MarketGate}
    for name in ("B2B_SERVICES", "B2C_SERVICES", "B2B_DIGITAL", "B2C_DIGITAL"):
        row = draft_market(svc, actor_id=maker.id, jurisdiction_id=db.query(TaxJurisdiction).filter_by(code="AU").one().id,
                        tax_type_id=db.query(TaxTypeDefinition).filter_by(code="GST").one().id,
                        transaction_class=TransactionClass[name], mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED, gates=gates)
        svc.validate(actor_id=maker.id, version_id=row.id)
        assert row.validation_errors is None, row.validation_errors
        svc.submit(actor_id=maker.id, version_id=row.id, reason="AU pilot")
        svc.approve(actor_id=lead.id, version_id=row.id, reason="checked and agreed")
        svc.publish(actor_id=lead.id, version_id=row.id, reason="checked and agreed")


def test_the_steps_in_order_make_australia_ready(staff):
    db, maker, lead = staff
    assert country_setup.country_status(db, "AU")["status"] == "preparing"
    rate(db, maker, lead, sources(db, maker))
    pack(db, maker, lead)
    codes(db, maker, lead)
    markets(db, maker, lead)
    db.commit()
    assert country_setup.country_status(db, "AU") == {"country": "AU", "name": "Australia", "status": "ready", "missing": []}
    rows = {r["key"]: r["done"] for r in country_setup.country_launch(db, "AU")["rows"]}
    assert all(rows[k] for k in ("sources", "rates", "rule_pack", "tax_codes", "market"))


def test_a_start_date_cannot_be_published_now_so_the_page_says_leave_it_empty(staff):
    """Australia has several time zones, and "Publish now" doesn't ask for one."""
    db, maker, lead = staff
    rate(db, maker, lead, sources(db, maker))
    with pytest.raises(Exception, match="spans several time zones"):
        pack(db, maker, lead, valid_from=date(2026, 12, 28))


def test_the_fixtures_cannot_be_signed_before_the_rate_is_published(staff):
    """Why the page puts the rate before the rule pack."""
    db, maker, lead = staff
    sources(db, maker)
    with pytest.raises(ConflictException, match="differs from the expected values"):
        pack(db, maker, lead)
