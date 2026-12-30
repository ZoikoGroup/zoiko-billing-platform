"""Item 176 (29 Dec 2026): a required launch gate can't rest on a source with no evidence, a retired one or a replaced
revision. Seen live: market #5 validated while gate 01 cited AU-10 rev 19, which nobody had captured evidence for."""
from datetime import datetime, timezone

import pytest

from app.config import settings
from app.modules.tax import source_lifecycle
from app.modules.tax.enums import (
    AcquisitionMethod, EvidenceStatus, PlatformVersionStatus, RedistributionPermission, SourceTier, TaxOperatingMode, TransactionClass,
)
from app.modules.tax.gate_sources import GateSources
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion
from app.modules.tax.policy_service import MarketAvailabilityService
from app.modules.tax.registry_models import TaxAuthority, TaxLegalSourceRevision, TaxSourceArtifact
from app.modules.tax.registry_service import RegistryStateError
from tests.market_gates import draft_market
from tests.test_tax_phase3b_packs import GATES, w  # noqa: F401 (fixture)

BASE = "/api/v1/super-admin/tax-registry"
G1, G2, G3 = "LEGAL_AUTHORITY_AND_USAGE_RIGHTS", "SOURCE_PROVENANCE_AND_FRESHNESS", "RESOLUTION_AND_DETERMINATION_TESTS"
ACT = "A New Tax System (Goods and Services Tax) Act 1999"
NOW = datetime(2026, 12, 20, 9, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


@pytest.fixture()
def source(w):  # noqa: F811
    db = w["db"]

    def make(ref="AU-10", title=ACT, captured=True, permission=RedistributionPermission.PERMITTED):
        sha = f"{db.query(TaxLegalSourceRevision).count() + 1:064x}"
        if captured:
            db.add(TaxSourceArtifact(sha256=sha, content=b"x", media_type="text/html", size_bytes=1, uploaded_at=NOW))
            db.flush()
        row = TaxLegalSourceRevision(
            authority_id=db.query(TaxAuthority).first().id, handoff_ref=ref, title=title, citation="s 9-70", language="en",
            source_tier=SourceTier.PRIMARY_LEGAL_INSTRUMENT, acquisition_method=AcquisitionMethod.OFFICIAL_PUBLICATION,
            permanent_url="https://www.legislation.gov.au/x", created_at=NOW,
            **({"evidence_status": EvidenceStatus.CAPTURED, "redistribution_permission": permission, "sha256": sha, "retrieved_at": NOW,
                "reviewer_user_id": w["reviewer"].id, "reviewed_at": NOW} if captured else {}))
        db.add(row)
        db.commit()
        return row.id
    return make


@pytest.fixture()
def market(w):  # noqa: F811
    """A draft whose gates all pass, except for what `gates` changes."""
    def make(mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED, **gates):
        live = w["db"].query(TaxMarketAvailabilityVersion).filter_by(status=PlatformVersionStatus.ACTIVE).first()
        row = draft_market(MarketAvailabilityService(w["db"]), actor_id=w["reviewer"].id, jurisdiction_id=live.jurisdiction_id, tax_type_id=live.tax_type_id,
            transaction_class=TransactionClass.B2C_GOODS, mode=mode,
            gates={**GATES, **{g: {"status": "PASSED", "evidence_ref": ref} for g, ref in gates.items()}})
        w["db"].commit()
        return row.id
    return make


def _validate(c, version_id):
    res = c.post(f"{BASE}/market-availability/{version_id}/validate", json={})
    assert res.status_code == 200, res.text
    return res.json()


def test_the_case_seen_live_is_refused_and_says_why(w, client_for, source, market):  # noqa: F811
    good, bad = source(), source(captured=False)
    c = client_for(w["reviewer"])
    vid = market(**{G1: f"AU-10: {ACT} (rev {bad})"})
    got = _validate(c, vid)
    assert got["status"] == "VALIDATION_FAILED"
    assert got["validation_errors"] == [f"Gate {G1} cites AU-10 rev {bad}, which has no captured evidence."]
    assert got["gate_warnings"] == [{"gate": G1, "message": f"cites AU-10 rev {bad}, which has no captured evidence", "refused": True}]
    fixed = c.patch(f"{BASE}/market-availability/{vid}", json={"gates": {G1: {"status": "PASSED", "evidence_ref": f"AU-10: {ACT} (rev {good}), captured 20 Dec 2026"}}})
    assert fixed.status_code == 200 and fixed.json()["gate_warnings"] == []
    assert _validate(c, vid)["status"] == "VALIDATED"


def test_a_retired_source_and_a_replaced_revision_are_refused(w, client_for, source, market):  # noqa: F811
    old, unused = source(), source(ref="AU-05", captured=False)
    source_lifecycle.retire(w["db"], actor_id=w["reviewer"].id, revision_id=unused, reason="Registered twice by mistake")
    new = source()
    c = client_for(w["reviewer"])
    got = _validate(c, market(**{G1: f"AU-10 rev {old}", G2: f"AU-10 (rev {new}); AU-05: {ACT} (rev {unused})"}))
    assert got["validation_errors"] == [
        f"Gate {G1} cites AU-10 rev {old}, which is not the latest revision: rev {new} replaced it.",
        f"Gate {G2} cites AU-05 rev {unused}, which is retired."]


def test_a_gate_that_is_not_required_only_warns(w, client_for, source, market):  # noqa: F811
    bad = source(captured=False)
    c = client_for(w["reviewer"])
    got = _validate(c, market(**{G3: f"AU-10 rev {bad}"}))
    assert got["status"] == "VALIDATED"
    assert [(x["gate"], x["refused"]) for x in got["gate_warnings"]] == [(G3, False)]
    got = _validate(c, market(mode=TaxOperatingMode.REFERENCE_ONLY, **{G1: f"AU-10 rev {bad}"}))        # requires no gate
    assert got["status"] == "VALIDATED" and [x["refused"] for x in got["gate_warnings"]] == [False]


def test_it_is_checked_again_when_the_draft_is_submitted(w, source, market):  # noqa: F811
    svc, rev = MarketAvailabilityService(w["db"]), source()
    vid = market(**{G1: f"AU-10 rev {rev}"})
    assert svc.validate(actor_id=w["reviewer"].id, version_id=vid).status == PlatformVersionStatus.VALIDATED
    source()                                                                   # a newer revision is captured meanwhile
    with pytest.raises(RegistryStateError, match="not the latest revision"):
        svc.submit(actor_id=w["reviewer"].id, version_id=vid, reason="All gates pass")


def test_a_market_already_submitted_can_still_be_decided(w, client_for, source, market):  # noqa: F811
    """Only drafts are held: approving and publishing check what they checked before."""
    svc, rev = MarketAvailabilityService(w["db"]), source()
    vid = market(**{G1: f"AU-10 rev {rev}"})
    svc.validate(actor_id=w["reviewer"].id, version_id=vid)
    svc.submit(actor_id=w["reviewer"].id, version_id=vid, reason="All gates pass")
    source()
    w["db"].commit()
    c = client_for(w["publisher"])
    for action, warned in (("approve", 1), ("publish", 0)):                    # once live, a newer revision is no news about it
        res = c.post(f"{BASE}/market-availability/{vid}/{action}", json={"reason": "Checked every gate"})
        assert res.status_code == 200, res.text
        assert len(res.json()["gate_warnings"]) == warned
    listed = {m["id"]: m for m in c.get(f"{BASE}/market-availability").json()["items"]}
    assert "gate_warnings" in listed[vid]


def test_how_a_reference_is_read(w, source):  # noqa: F811
    a, b = source(ref="AU-10"), source(ref="S1", title="Another Act")
    unref, none = source(ref=None, title="Ruling GSTR 2001/1", captured=False), source(ref="AU-06", captured=False)
    s = GateSources(w["db"])
    cited = lambda t: [(ref, rev) for ref, rev, _ in s.cited(t)]               # noqa: E731
    assert cited(f"AU-10: {ACT} (rev {a}), captured 20 Dec 2026; S1: Another Act (rev {b})") == [("AU-10", a), ("S1", b)]
    assert cited("AU-10 and S1") == [("AU-10", None), ("S1", None)]
    assert cited("S1x, AU-100, AU-10-gst-act.html") == []                      # another reference, or a file name
    assert cited(f"Source: Ruling GSTR 2001/1 (rev {unref})") == [("Ruling GSTR 2001/1", unref)]
    for text in ("", None, "Provider contract 7, rev 2", f"Regression run {a}: 0 differences", "GB-VAT v3: 9 of 9 fixtures signed", "see the wiki"):
        assert s.problems(text) == []
    assert s.problems("AU-06") == [("cites AU-06, which has no captured evidence in the source register", True)]
    assert s.problems("AU-10") == []                                           # its captured revision is the one meant
    # Uncertain: said, never refused.
    assert s.problems(f"AU-10 rev {b}") == [(f"cites AU-10 rev {b}, but rev {b} is not a revision of AU-10 in the source register", False)]
    denied = source(ref="AU-07", permission=RedistributionPermission.DENIED)
    assert GateSources(w["db"]).problems("AU-07") == [(f"cites AU-07 rev {denied}, whose usage rights are recorded as denied", False)]
    assert none and s.problems(f"AU-06 (rev {none})")[0][1] is True


def test_the_sealed_evidence_bundle_is_unchanged(w, client_for, market):  # noqa: F811
    res = client_for(w["publisher"]).get(f"{BASE}/evidence-bundles/market_availability/{market()}")
    assert res.status_code == 200 and "gate_warnings" not in res.text


def test_the_picker_offers_only_usable_sources_of_the_country(w, client_for, source):  # noqa: F811
    old, new, bad = source(), source(), source(ref="AU-05", captured=False)
    denied = source(ref="AU-07", permission=RedistributionPermission.DENIED)
    where = w["db"].query(TaxAuthority).first().jurisdiction
    home = where.code.split("-")[0]
    pick = lambda c: {g["key"]: g["items"] for g in client_for(w["publisher"]).get(  # noqa: E731
        f"{BASE}/market-availability/gate-references", params={"country": c}).json()["groups"]}
    got = pick(home)
    assert f"AU-10: {ACT} (rev {new}), captured 20 Dec 2026" in got["primary_sources"]
    text = " ".join(got["primary_sources"] + got["sources"])
    for gone in (old, bad, denied):
        assert f"(rev {gone})" not in text
    assert not any(ACT in t for t in pick("JP")["primary_sources"])
