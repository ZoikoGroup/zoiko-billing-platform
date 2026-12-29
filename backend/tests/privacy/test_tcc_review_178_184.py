"""Items 178, 182 and 184 (29 Dec 2026): template text and a wrong market number in a launch gate, what the approvals inbox
shows about a market's gates, and which revision of a source a rule pack's own check reads."""
from types import SimpleNamespace

import pytest

from app.modules.tax import source_lifecycle
from app.modules.tax.enums import EvidenceStatus, PlatformVersionStatus, RedistributionPermission, TaxOperatingMode, TransactionClass
from app.modules.tax.gate_sources import own_number_problem, template_text, text_findings
from app.modules.tax.market_pause import MarketPauseService
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion
from app.modules.tax.policy_service import MarketAvailabilityService, RulePackService, source_dependency_status
from app.modules.tax.registry_models import TaxAuthority, TaxLegalSourceRevision, TaxSourceArtifact
from app.modules.tax.registry_service import RegistryStateError
from app.modules.tax.rule_packs import UkVatDomesticServices
from tests.privacy.test_gate_sources import ACT, BASE, G1, NOW, _no_step_up, _validate, market, source, w  # noqa: F401 (fixtures)
from tests.test_tax_phase3b_packs import GOLDEN

G7 = "AVAILABILITY_REGISTRY_UPDATED"


def _amend(w, vid, gate=G7, **entry):  # noqa: F811
    MarketAvailabilityService(w["db"]).amend(actor_id=w["reviewer"].id, version_id=vid,
                                             changes={"gates": {gate: {"status": "PASSED", **entry}}})
    w["db"].commit()


def _in_approval_with(w, vid, evidence):  # noqa: F811
    """Markets #6 and #7 were submitted before item 178; none can be any more, so the text is put there afterwards."""
    svc = MarketAvailabilityService(w["db"])
    svc.validate(actor_id=w["reviewer"].id, version_id=vid)
    svc.submit(actor_id=w["reviewer"].id, version_id=vid, reason="All gates pass")
    _write_gate(w, vid, G7, evidence)


def _write_gate(w, vid, gate, evidence):  # noqa: F811
    """Past the freeze on submitted versions, on this throw-away database only."""
    db, t = w["db"], TaxMarketAvailabilityVersion.__table__
    gates = {**db.get(TaxMarketAvailabilityVersion, vid).gates, gate: {"status": "PASSED", "evidence_ref": evidence, "notes": None}}
    db.commit()
    db.execute(t.update().where(t.c.id == vid).values(gates=gates))
    db.commit()
    db.expire_all()


# ── 178 ─────────────────────────────────────────────────────────────────

def test_the_live_case_template_text_in_gate_07(w, client_for, market):  # noqa: F811
    c, vid = client_for(w["reviewer"]), market()
    _amend(w, vid, evidence_ref="Market availability #<number>, AU GST, <class>")
    got = _validate(c, vid)
    assert got["status"] == "VALIDATION_FAILED"
    assert got["validation_errors"] == [f'Gate {G7} still contains template text: "#<number>".']
    assert c.post(f"{BASE}/market-availability/{vid}/submit", json={"reason": "All gates pass"}).status_code == 409
    _amend(w, vid, evidence_ref=f"Market availability #{vid}, AU GST")
    assert _validate(c, vid)["status"] == "VALIDATED"


@pytest.mark.parametrize("mode", [TaxOperatingMode.NATIVE_RULEPACK_APPROVED, TaxOperatingMode.REFERENCE_ONLY])
def test_template_text_is_refused_in_any_gate_and_in_a_note(w, client_for, market, mode):  # noqa: F811
    c, vid = client_for(w["reviewer"]), market(mode=mode)
    _amend(w, vid, gate="RESOLUTION_AND_DETERMINATION_TESTS", evidence_ref="Regression run 4", notes="for <class>")
    assert _validate(c, vid)["validation_errors"] == [
        'Gate RESOLUTION_AND_DETERMINATION_TESTS still contains template text: "<class>".']


def test_gate_07_must_name_this_market(w, client_for, market):  # noqa: F811
    c, vid = client_for(w["reviewer"]), market()
    for text, why in ((f"Market availability #{vid + 7}, GB VAT", f"names market availability #{vid + 7}, but this market is #{vid}"),
                      ("Done on 20 Dec 2026", f"must name this market's own number: Market availability #{vid}")):
        _amend(w, vid, evidence_ref=text)
        assert _validate(c, vid)["validation_errors"] == [f"Gate {G7} {why}."]


def test_submit_checks_it_again(w, market):  # noqa: F811
    svc, vid = MarketAvailabilityService(w["db"]), market()
    svc.validate(actor_id=w["reviewer"].id, version_id=vid)
    row = svc.get(vid)
    row.gates = {**row.gates, G7: {"status": "PASSED", "evidence_ref": "Market availability #<number>"}}
    with pytest.raises(RegistryStateError, match="template text"):
        svc.submit(actor_id=w["reviewer"].id, version_id=vid, reason="All gates pass")


def test_what_counts_as_template_text_and_as_the_number():
    for text in ("#<number>", "Market #<…>", "<class>", "<...>", "#<", "see < number > x <CLASS NAME>"):
        assert template_text(text), text
    for text in ("", None, "5 < 7 and 9 > 8", "rates <10% or >20%", "a<b", "<https://www.legislation.gov.au/x>", "Rule pack #3"):
        assert template_text(text) is None, text
    for text in ("Market availability #6, AU GST", "market availability 6", "Registry entry #6", "Market availability #6 replaces market availability #3"):
        assert own_number_problem(6, text) is None, text
    for text in ("Market availability #60", "Market availability #7 (gate list #6)", "#61", "Release 6"):
        assert own_number_problem(6, text), text


def test_an_empty_or_not_applicable_gate_07_has_its_own_messages():
    for entry in ({"status": "NOT_STARTED", "evidence_ref": None}, {"status": "PASSED", "evidence_ref": " "},
                  {"status": "NOT_APPLICABLE", "evidence_ref": "Registry", "notes": "Not used"}):
        assert text_findings(SimpleNamespace(id=6, status=PlatformVersionStatus.PENDING_REVIEW, gates={G7: entry})) == []


def test_a_country_can_still_be_paused_and_resumed(w):  # noqa: F811
    """Both repeat the published gates word for word, so gate 07 names the version before: an emergency stop can't wait for that."""
    db, V = w["db"], TaxMarketAvailabilityVersion
    live = db.query(V).filter_by(status=PlatformVersionStatus.ACTIVE).order_by(V.id).first()
    code, first = live.jurisdiction.code, live.id
    _write_gate(w, first, G1, "Act, <class>")                                  # published before item 178
    svc = MarketPauseService(db, code)
    for action, state in (("pause", "PAUSED"), ("resume", "OPEN")):
        svc.request(actor_id=w["reviewer"].id, action=action, reason="Rates are wrong, stop now")
        assert svc.decide(actor_id=w["publisher"].id, approve=True, reason="Agreed with the team")["state"] == state
    now = db.query(V).filter_by(status=PlatformVersionStatus.ACTIVE, transaction_class=live.transaction_class,
                                jurisdiction_id=live.jurisdiction_id).one()
    assert now.id != first and now.gates[G7]["evidence_ref"] == f"Market availability #{first}"
    # Anybody else's draft with the same words is refused.
    copy = MarketAvailabilityService(db).draft(
        actor_id=w["reviewer"].id, jurisdiction_id=live.jurisdiction_id, tax_type_id=live.tax_type_id,
        transaction_class=live.transaction_class, mode=live.mode, gates=live.gates, notes=now.notes)
    MarketAvailabilityService(db).validate(actor_id=w["reviewer"].id, version_id=copy.id)
    assert copy.status == PlatformVersionStatus.VALIDATION_FAILED and len(copy.validation_errors) == 2


# ── 182 ─────────────────────────────────────────────────────────────────

def _inbox_market(c, vid):
    return next(i for i in c.get(f"{BASE}/approvals-inbox").json()["items"] if (i["kind"], i["id"]) == ("market_availability", vid))


def test_the_inbox_shows_the_gate_problems_and_gate_07(w, client_for, market):  # noqa: F811
    good, bad, wrong = market(), market(), market()
    _in_approval_with(w, good, f"Market availability #{good}, GB VAT")
    _in_approval_with(w, bad, "Market availability #<number>")
    _in_approval_with(w, wrong, f"Market availability #{good}")
    c = client_for(w["publisher"])
    item = _inbox_market(c, good)
    assert item["gate_warnings"] == [] and item["gate_07"] == {"status": "PASSED", "evidence_ref": f"Market availability #{good}, GB VAT"}
    item = _inbox_market(c, bad)
    assert item["gate_warnings"] == [{"gate": G7, "message": 'still contains template text: "#<number>"', "refused": True}]
    assert item["gate_07"]["evidence_ref"] == "Market availability #<number>"
    assert [x["message"] for x in _inbox_market(c, wrong)["gate_warnings"]] == [f"names market availability #{good}, but this market is #{wrong}"]
    # Shown, not decided: the same person can approve what they could approve before.
    assert _inbox_market(c, bad)["can_approve"] is True


def test_a_pause_waiting_in_the_inbox_says_which_version_it_repeats(w, client_for):  # noqa: F811
    db = w["db"]
    live = db.query(TaxMarketAvailabilityVersion).filter_by(status=PlatformVersionStatus.ACTIVE).order_by(TaxMarketAvailabilityVersion.id).first()
    waiting = MarketPauseService(db, live.jurisdiction.code).request(actor_id=w["reviewer"].id, action="pause", reason="Rates are wrong")["waiting"]
    db.commit()
    c = client_for(w["publisher"])
    said = [x for vid in waiting["versions"] for x in _inbox_market(c, vid)["gate_warnings"]]
    assert said and all("the earlier version whose gates this one repeats" in x["message"] and not x["refused"] for x in said)


# ── 184 ─────────────────────────────────────────────────────────────────

def _revision(w, number, captured, permission=RedistributionPermission.PERMITTED):  # noqa: F811
    db, sha = w["db"], f"{number:064x}"
    if captured:
        db.add(TaxSourceArtifact(sha256=sha, content=b"x", media_type="text/html", size_bytes=1, uploaded_at=NOW))
        db.flush()
    like = db.query(TaxLegalSourceRevision).first()
    db.add(TaxLegalSourceRevision(
        id=number, authority_id=db.query(TaxAuthority).first().id, handoff_ref="AU-10", title=ACT, citation="s 9-70", language="en",
        source_tier=like.source_tier, acquisition_method=like.acquisition_method, permanent_url="https://www.legislation.gov.au/x", created_at=NOW,
        **({"evidence_status": EvidenceStatus.CAPTURED, "redistribution_permission": permission, "sha256": sha, "retrieved_at": NOW,
            "reviewer_user_id": w["reviewer"].id, "reviewed_at": NOW} if captured else {})))
    db.commit()


def _retire(w, number):  # noqa: F811
    source_lifecycle.retire(w["db"], actor_id=w["reviewer"].id, revision_id=number, reason="Registered twice by mistake")
    w["db"].commit()


@pytest.mark.parametrize("captured, duplicate", [(19, 20), (20, 19)])
def test_au_10_rev_19_beside_rev_20_one_captured_one_retired(w, captured, duplicate):  # noqa: F811
    """The exact case: the same reference registered twice, one of them retired. Either way round, the captured one counts."""
    for number in (19, 20):
        _revision(w, number, captured=number == captured)
    _retire(w, duplicate)
    got = source_dependency_status(w["db"], "AU-10")
    assert (got["source_id"], got["approved"], got["reason"]) == (captured, True, None)


def test_a_retired_duplicate_never_makes_it_pass(w):  # noqa: F811
    _revision(w, 19, captured=False)
    _revision(w, 20, captured=False)
    _retire(w, 20)
    got = source_dependency_status(w["db"], "AU-10")
    assert (got["source_id"], got["approved"], got["reason"]) == (19, False, "evidence not captured and reviewed")
    _retire(w, 19)
    got = source_dependency_status(w["db"], "AU-10")
    assert (got["source_id"], got["approved"], got["reason"]) == (None, False, "retired in the source register")
    assert source_dependency_status(w["db"], "AU-99")["reason"] == "not in the source register"


def test_withdrawing_a_source_with_a_denied_revision_still_works(w):  # noqa: F811
    _revision(w, 19, captured=True)
    _revision(w, 20, captured=True, permission=RedistributionPermission.DENIED)
    _revision(w, 21, captured=False)
    _retire(w, 21)
    got = source_dependency_status(w["db"], "AU-10")
    assert (got["source_id"], got["approved"]) == (20, False) and "DENIED" in got["reason"]


def test_a_rule_pack_reads_the_same_choice(w):  # noqa: F811
    """A retired newer duplicate of the source a pack depends on neither fails its validation nor becomes its source."""
    db, svc = w["db"], RulePackService(w["db"])
    old = db.query(TaxLegalSourceRevision).filter_by(handoff_ref="S11").one()
    copy = TaxLegalSourceRevision(authority_id=old.authority_id, handoff_ref="S11", title=old.title, citation=old.citation, language="en",
                                  source_tier=old.source_tier, acquisition_method=old.acquisition_method,
                                  permanent_url=old.permanent_url, created_at=NOW)
    db.add(copy)
    db.commit()
    assert copy.id > old.id
    _retire(w, copy.id)
    row = svc.register(actor_id=w["reviewer"].id, code=UkVatDomesticServices.code)
    assert [(d["handoff_ref"], d["source_id"], d["approved"]) for d in row.source_dependencies if d["handoff_ref"] == "S11"] == [("S11", old.id, True)]
    svc.amend(actor_id=w["reviewer"].id, version_id=row.id, changes={"golden_test_report": GOLDEN})
    svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
    assert row.validation_errors is None
