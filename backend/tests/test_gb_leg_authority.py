"""GB-LEG (26 Dec 2026): UK legislation from legislation.gov.uk as an authority, loaded by the deploy seed like the
other four, so the VAT Act 1994, Finance (No. 2) Act 2010 and VAT Regulations 1995 can be registered as primary legal
instruments with redistribution PERMITTED (Open Government Licence)."""
from app.modules.tax.enums import (
    AcquisitionMethod, EvidenceStatus, RedistributionPermission, SourceTier, StagedRateStatus,
)
from app.modules.tax.registry_models import TaxAuthority, TaxComponent
from app.modules.tax.registry_seed import seed_registry
from app.modules.tax.registry_service import TaxRegistryPipeline, privileged_source_view
from tests.test_tax_phase1_registry import EVIDENCE, _stage, people  # noqa: F401 (fixture)


def test_the_seed_adds_gb_leg_for_the_uk_once(db_session):
    first = seed_registry(db_session)
    db_session.flush()
    gb_leg = db_session.query(TaxAuthority).filter_by(code="GB-LEG").one()
    assert gb_leg.name == "UK Parliament (legislation.gov.uk)"
    assert gb_leg.jurisdiction.code == "GB" and gb_leg.jurisdiction.country_code == "GB"
    assert gb_leg.website_url == "https://www.legislation.gov.uk"
    assert first["authorities"] == 7
    assert seed_registry(db_session)["authorities"] == 0                     # idempotent
    assert {a.code for a in db_session.query(TaxAuthority)} == {"GB-HMRC", "AU-ATO", "CA-CRA", "EU-EC", "GB-LEG", "AU-LEG",
                                                                 "IN-CBIC"}


def test_a_primary_legal_instrument_from_gb_leg_can_back_a_uk_rate_with_ogl_permission(db_session, people):  # noqa: F811
    seed_registry(db_session)
    db_session.flush()
    pipeline = TaxRegistryPipeline(db_session)
    gb_leg = db_session.query(TaxAuthority).filter_by(code="GB-LEG").one()
    source = pipeline.register_source_revision(
        actor_id=people["maker"].id, authority_id=gb_leg.id, source_tier=SourceTier.PRIMARY_LEGAL_INSTRUMENT,
        acquisition_method=AcquisitionMethod.OFFICIAL_PUBLICATION,
        permanent_url="https://www.legislation.gov.uk/ukpga/1994/23/section/2", title="Value Added Tax Act 1994, section 2",
        citation="VATA 1994 s.2 [UK-11]", language="en", handoff_ref="UK-11")
    pipeline.attach_evidence(actor_id=people["maker"].id, revision_id=source.id, content=EVIDENCE + b"-vata-s2",
                             media_type="application/pdf", filename="vata1994_s2.pdf",
                             redistribution_permission=RedistributionPermission.PERMITTED)
    assert source.evidence_status == EvidenceStatus.CAPTURED
    assert source.redistribution_permission == RedistributionPermission.PERMITTED
    view = privileged_source_view(source)
    assert view["country_code"] == "GB" and view["source_tier"] == "PRIMARY_LEGAL_INSTRUMENT"

    component = db_session.query(TaxComponent).filter_by(code="GB-VAT").one()
    reg = {"pipeline": pipeline, "component": component, "source": source}
    row = _stage(reg, people["maker"])
    pipeline.validate(actor_id=people["maker"].id, staged_id=row.id)
    assert row.status == StagedRateStatus.VALIDATED, row.validation_errors
    assert not any("source" in w.lower() for w in (row.validation_warnings or [])), row.validation_warnings
