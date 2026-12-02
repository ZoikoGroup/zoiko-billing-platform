"""P2-1 / P2-2: HMRC, ATO and CRA parsers over recorded fixtures, licence records, and the
revocation / expiry freeze (ARCH-T16). No network."""
import pathlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.auth.models import PlatformRole, UserRole
from app.modules.tax import source_parsers
from app.modules.tax.enums import StagingOrigin, TaxQuoteStatus
from app.modules.tax.registry_models import TaxRateStaging, TaxRateVersion
from app.modules.tax.registry_service import MakerCheckerError, RegistryStateError
from app.modules.tax.rule_packs import UkVatDomesticServices
from app.modules.tax.source_licence_models import LicenceEventImmutableError, TaxSourceLicence, TaxSourceLicenceEvent
from app.modules.tax.source_licence_service import SourceLicenceService, frozen_impact, licence_summary
from app.modules.tax.source_monitor_models import TaxSourceMonitor
from app.modules.tax.source_normalize import normalize
from tests.test_tax_phase3b_packs import _user, build_world, draft, govern, publish_pack, quote

FIX = pathlib.Path(__file__).parent / "fixtures" / "source_parsers"
UTC = timezone.utc
NOW = datetime(2026, 12, 2, tzinfo=UTC)
FUTURE = datetime.now(UTC) + timedelta(days=365)


def text_of(name):
    return normalize((FIX / name).read_bytes(), "text/html")[1]


@pytest.fixture()
def w(db_session):
    w = build_world(db_session, org_code="P2L")
    w["rev2"] = _user(db_session, "rev2@p2l.example", UserRole.SUPER_ADMIN, platform_role=PlatformRole.TAX_REVIEWER)
    db_session.commit()
    return w


def svc(w):
    return SourceLicenceService(w["db"])


def register(w, ref="S11", expires=FUTURE):
    lic = svc(w).register(actor_id=w["reviewer"].id, handoff_ref=ref, licensor="HM Revenue and Customs",
                          terms_url="https://example.test/licence",
                          attribution_text="Contains public sector information", expires_at=expires)
    w["db"].commit()
    return lic


def monitor(w, ref):
    m = TaxSourceMonitor(title=ref, monitoring_url="https://www.gov.uk/x", host="www.gov.uk",
                         risk_tier="NATIONAL_VAT_GST", access_mode="AUTOMATED", enabled=True, handoff_ref=ref,
                         next_check_due=NOW, created_at=NOW)
    w["db"].add(m)
    w["db"].flush()
    return m


# ── parsers over recorded fixtures ──────────────────────────────────────

def test_parsers_read_recorded_fixtures():
    p = source_parsers.SOURCE_PARSERS
    assert set(p) == {"S11", "S16", "S12"}
    hm = p["S11"].parse(None, text_of("hmrc_vat_rates.html"))
    assert [(r.component_code, r.rate_percent, r.valid_from) for r in hm] == [("GB-VAT", Decimal("20"), date(2011, 1, 4))]
    assert p["S16"].parse(None, text_of("ato_gst.html"))[0].rate_percent == Decimal("10")
    cra = {r.component_code: r.rate_percent for r in p["S12"].parse(None, text_of("cra_gst_hst.html"))}
    assert cra == {"CA-GST": Decimal("5"), "CA-ON-HST": Decimal("13"), "CA-NS-HST": Decimal("14")}   # 150% rejected


def test_ambiguous_or_unknown_text_proposes_nothing():
    assert source_parsers.SOURCE_PARSERS["S11"].parse(None, text_of("hmrc_vat_rates_ambiguous.html")) == []
    assert source_parsers.SOURCE_PARSERS["S11"].parse(None, "Standard rate of VAT: 20% soon") == []


def test_no_licence_record_means_nothing_is_staged(w):
    db = w["db"]
    m = monitor(w, "S11")
    assert source_parsers.stage_proposals(db, m, text_of("hmrc_vat_rates_changed.html")) == []
    assert db.query(TaxRateStaging).filter(TaxRateStaging.origin == StagingOrigin.OFFICIAL_FEED).count() == 0


def test_licensed_parse_stages_a_draft_with_attribution_never_publishes(w):
    db = w["db"]
    register(w)
    m = monitor(w, "S11")
    staged = source_parsers.stage_proposals(db, m, text_of("hmrc_vat_rates_changed.html"))
    assert len(staged) == 1
    row = staged[0]
    assert row.origin == StagingOrigin.OFFICIAL_FEED and row.rate_percent == Decimal("22")
    assert row.supersedes_rate_version_id == w["gb"]["rate"].id
    assert "Contains public sector information" in row.reviewer_notes
    assert row.status.name == "PENDING_REVIEW"
    assert db.query(TaxRateVersion).filter(TaxRateVersion.component_id == w["gb"]["component"].id).count() == 1
    assert source_parsers.stage_proposals(db, m, text_of("hmrc_vat_rates_changed.html")) == []   # no duplicate


def test_unchanged_rate_is_not_staged(w):
    register(w)
    m = monitor(w, "S11")
    assert source_parsers.stage_proposals(w["db"], m, text_of("hmrc_vat_rates.html")) == []


def test_ato_unchanged_and_cra_without_licence_stage_nothing(w):
    register(w, "S16")
    assert source_parsers.stage_proposals(w["db"], monitor(w, "S16"), text_of("ato_gst.html")) == []
    assert source_parsers.stage_proposals(w["db"], monitor(w, "S12"), text_of("cra_gst_hst.html")) == []


# ── licence records ─────────────────────────────────────────────────────

def test_register_validates_and_is_unique(w):
    register(w)
    with pytest.raises(RegistryStateError):
        register(w)
    with pytest.raises(BadRequestException):
        svc(w).register(actor_id=1, handoff_ref="S99", licensor="x", terms_url="https://x", attribution_text="a")
    with pytest.raises(BadRequestException):
        svc(w).register(actor_id=1, handoff_ref="S16", licensor="x", terms_url="http://x", attribution_text="a")


def test_events_are_append_only_and_history_kept(w):
    lic = register(w)
    svc(w).revoke(actor_id=w["reviewer"].id, licence_id=lic.id, reason="licensor withdrew")
    w["db"].commit()
    ev = w["db"].query(TaxSourceLicenceEvent).filter(TaxSourceLicenceEvent.licence_id == lic.id).order_by(
        TaxSourceLicenceEvent.id).all()
    assert [e.action for e in ev] == ["REGISTERED", "REVOKED"]
    ev[0].reason = "tampered"
    with pytest.raises(LicenceEventImmutableError):
        w["db"].flush()
    w["db"].rollback()


def test_summary_is_counts_and_metadata_only(w):
    register(w)
    s = licence_summary(w["db"])
    assert s["counts"] == {"ACTIVE": 1}
    blob = str(s).lower()
    assert "organization" not in blob and "customer" not in blob


# ── P2-2: revocation / expiry freeze ────────────────────────────────────

def uk_world(w):
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    return w


def test_arch_t16_revocation_freezes_new_quotes_but_not_committed_snapshots(w):
    db = w["db"]
    uk_world(w)
    lic = register(w)
    q = quote(w, draft(w, [(w["svc"], 100, 1)]))
    assert q.status == TaxQuoteStatus.QUOTED
    before = (q.tax_amount, q.total_amount, q.lines[0].components[0].rate_percent)
    svc(w).revoke(actor_id=w["reviewer"].id, licence_id=lic.id, reason="licensor withdrew")
    db.commit()
    frozen = quote(w, draft(w, [(w["svc"], 100, 1)]))
    assert frozen.status != TaxQuoteStatus.QUOTED and frozen.tax_amount is None
    assert frozen_impact(db)["frozen_markets"] == [{"jurisdiction_code": "GB", "tax_type": "VAT"}]
    db.refresh(q)
    assert (q.tax_amount, q.total_amount, q.lines[0].components[0].rate_percent) == before
    with pytest.raises(MakerCheckerError):
        svc(w).reinstate(actor_id=w["reviewer"].id, licence_id=lic.id, reason="restored")
    svc(w).reinstate(actor_id=w["publisher"].id, licence_id=lic.id, reason="restored")
    db.commit()
    assert quote(w, draft(w, [(w["svc"], 100, 1)])).status == TaxQuoteStatus.QUOTED


def test_expiry_freezes_without_a_job_and_sweep_records_it(w):
    db = w["db"]
    uk_world(w)
    lic = register(w, expires=datetime.now(UTC) - timedelta(days=1))
    assert quote(w, draft(w, [(w["svc"], 100, 1)])).status != TaxQuoteStatus.QUOTED
    assert svc(w).sweep_expired() == 1
    db.commit()
    assert db.get(TaxSourceLicence, lic.id).status == "EXPIRED"
    with pytest.raises(BadRequestException):
        svc(w).reinstate(actor_id=w["publisher"].id, licence_id=lic.id, reason="renew")
    svc(w).reinstate(actor_id=w["publisher"].id, licence_id=lic.id, reason="renew",
                     expires_at=FUTURE + timedelta(days=400))
    db.commit()
    assert quote(w, draft(w, [(w["svc"], 100, 1)])).status == TaxQuoteStatus.QUOTED


def test_active_licence_does_not_change_quotes(w):
    uk_world(w)
    register(w)
    assert quote(w, draft(w, [(w["svc"], 100, 1)])).status == TaxQuoteStatus.QUOTED
