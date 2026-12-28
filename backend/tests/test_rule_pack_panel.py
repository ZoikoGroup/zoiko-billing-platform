"""The rule-pack panel (28 Dec 2026, items 24, 25, 26, 28, 31, 33): everything shown belongs to the version under review."""
import json
from datetime import date

import pytest

from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import registry_router as rr
from app.modules.tax import rule_pack_panel as panel
from app.modules.tax import rule_pack_review as rpr
from app.modules.tax.enums import PlatformVersionStatus
from app.modules.tax.policy_service import RulePackService
from app.modules.tax.rule_pack_integrity import compute_hash
from app.modules.tax.rule_packs import UkVatDomesticServices, UkVatDomesticServicesV2, UkVatDomesticServicesV3
from tests.test_rule_pack_review import PACK, _comment, _decide, _no_mfa, packs  # noqa: F401
from tests.test_tax_phase1_registry import people, registry  # noqa: F401

WHY = "Checked against HMRC notices"
V3_SOURCES = ["S11", "UK-04", "UK-06"]


def _refs(deps):
    return [d["handoff_ref"] for d in deps]


def _checks(db, row, who):
    out = rr.rule_pack_checklist(row.id, db=db, _user=who)
    return out, {i["key"]: i for i in out["items"]}


def _sign_all(db, who, row, ids, reason=WHY):
    return rr.sign_all_rule_pack_fixtures(row.id, rr._SignAllRequest(fixture_ids=ids, reason=reason, code="123456"), db=db,
                                          current_user=who)


# ── 24: sources ────────────────────────────────────────────────────────
def test_v3_lists_every_source_it_declares_with_live_status_and_the_row_was_recorded_right(db_session, packs, people):  # noqa: F811
    items = {i["version"]: i for i in rr.list_rule_packs(page=_page(), db=db_session, _user=people["maker"])["items"]}
    assert _refs(items["3"]["live_sources"]) == V3_SOURCES == list(UkVatDomesticServicesV3.source_refs)
    assert _refs(items["1"]["live_sources"]) == list(UkVatDomesticServices.source_refs) == ["S11"]
    assert all(set(s) >= {"approved", "reason", "title"} for s in items["3"]["live_sources"])
    # Registration already stored all three: only the screen showed the catalogue default's (version 1's) list.
    assert _refs(packs["3"].source_dependencies) == V3_SOURCES


def test_the_source_status_is_live_not_the_one_recorded_on_the_row(db_session, packs, people):  # noqa: F811
    recorded = {d["handoff_ref"]: d["approved"] for d in packs["3"].source_dependencies}
    packs["3"].source_dependencies = [{**d, "approved": not d["approved"]} for d in packs["3"].source_dependencies]
    db_session.flush()
    live = {s["handoff_ref"]: s["approved"] for s in panel.live_sources(db_session, packs["3"])}
    assert live == recorded


def test_validation_and_publishing_check_all_three_sources_not_only_s11(db_session, packs):  # noqa: F811
    errors = RulePackService(db_session).errors(packs["3"])
    for s in panel.live_sources(db_session, packs["3"]):
        assert any(e.startswith(f"Source {s['handoff_ref']} is not approved") for e in errors) == (not s["approved"])
    assert {"UK-04", "UK-06"} <= {s["handoff_ref"] for s in panel.live_sources(db_session, packs["3"]) if not s["approved"]}


# ── 25: runs code ──────────────────────────────────────────────────────
def _page():
    from app.modules.tax.pagination import PageParams

    return PageParams(limit=None, cursor=None)


def test_every_response_says_which_code_the_version_runs(db_session, registry, people):  # noqa: F811
    made = rr.register_rule_pack(rr.RulePackRegisterRequest(code=PACK, version="3"), db=db_session, current_user=people["maker"])
    expected = {"class_name": "UkVatDomesticServicesV3", "code_version": "3", "running_code_hash": compute_hash(UkVatDomesticServicesV3)}
    assert made["runs"] == expected                          # this response used to have no "runs": the panel showed a dash
    amended = rr.amend_rule_pack(made["id"], rr.RulePackAmendRequest(notes="x"), db=db_session, current_user=people["maker"])
    validated = rr._rule_pack_action("validate", "tax_registry.write", False)(made["id"], db=db_session, current_user=people["maker"])
    listed = rr.list_rule_packs(page=_page(), db=db_session, _user=people["maker"])["items"][0]
    for body in (amended, validated, listed):
        assert body["runs"] == expected and _refs(body["live_sources"]) == V3_SOURCES and body["newer_code_versions"] == []


# ── 26: names ──────────────────────────────────────────────────────────
def test_comments_and_decisions_name_the_person_with_the_email(db_session, packs, people, monkeypatch):  # noqa: F811
    from app.core.people import person_label

    _no_mfa(monkeypatch)
    new = _comment(db_session, people["maker"], packs["3"])
    listed = rr.list_rule_pack_comments(packs["3"].id, rule_id=None, db=db_session, current_user=people["checker"])["items"]
    assert new["actor_label"] == listed[0]["actor_label"] == person_label(people["maker"])
    assert people["maker"].email in new["actor_label"]
    signed = _decide(db_session, people["checker"], packs["3"], fixture="DRAFT-UKB5-001")
    assert signed["actor_label"] == person_label(people["checker"])
    stored = db_session.query(PlatformAuditLog).filter_by(id=new["id"]).one().new_values
    assert "actor_label" not in stored                        # a label, never written into the audit log


# ── 28: checklist ──────────────────────────────────────────────────────
def test_the_checklist_is_written_from_the_version(db_session, packs, people):  # noqa: F811
    v1, one = _checks(db_session, packs["1"], people["maker"])
    v3, three = _checks(db_session, packs["3"], people["maker"])
    assert [k for k in one if k.startswith("source:")] == ["source:S11"]
    assert [k for k in three if k.startswith("source:")] == [f"source:{r}" for r in V3_SOURCES]
    assert "digital" not in one and "general" in three["digital"]["detail"]
    assert "digital services" in three["scope"]["detail"].lower() and three["scope"]["state"] == "MANUAL"
    assert three["rounding"] == {"key": "rounding", "label": "Rounding declared", "state": "OK", "detail": "Per line, half up"}
    assert three["rate:GB-VAT:STANDARD"]["state"] == "OK" and three["rate:GB-VAT:STANDARD"]["detail"].startswith("20% on ")
    assert three["rate:GB-VAT:REDUCED"]["state"] == "MANUAL" and "held" in three["rate:GB-VAT:REDUCED"]["detail"]
    assert "rate:GB-VAT:REDUCED" not in one
    assert three["market"]["state"] == "FAILED" and "B2B digital" in three["market"]["label"]
    assert (three["golden"]["state"], three["regression"]["state"], three["integrity"]["state"]) == ("FAILED", "FAILED", "OK")
    assert three["retention"]["state"] == "OK" and one["retention"]["state"] == "FAILED"
    assert (v1["fixtures"]["total"], v3["fixtures"]) == (3, {"total": 11, "signed": 0, "rejected": 0, "pending": 11})
    assert three["people"]["state"] == "MANUAL" and people["maker"].email in three["people"]["detail"]
    text = json.dumps(v3)
    assert "TAX_PHASE3B" not in text and "standard-rated services only" not in text


def test_the_checklist_ticks_from_live_data(db_session, packs, people, monkeypatch):  # noqa: F811
    _no_mfa(monkeypatch)
    row = packs["3"]
    rr.amend_rule_pack(row.id, rr.RulePackAmendRequest(golden_test_report={
        "suite": "uk", "commit": "a4e70654", "passed": 47, "failed": 0}), db=db_session, current_user=people["maker"])
    rr.run_regression("rule_pack", row.id, db=db_session, current_user=people["maker"])
    ids = [f["fixture_id"] for f in rpr.signable_fixtures(row)]
    _sign_all(db_session, people["checker"], row, ids)
    row.status, row.maker_user_id, row.checker_user_id = PlatformVersionStatus.APPROVED, people["maker"].id, people["checker"].id
    db_session.flush()
    out, items = _checks(db_session, row, people["maker"])
    assert {k: items[k]["state"] for k in ("golden", "regression", "fixtures", "people")} == dict.fromkeys(
        ("golden", "regression", "fixtures", "people"), "OK")
    assert out["regression_current"] is True and out["fixtures"]["signed"] == 11


@pytest.mark.parametrize("code", sorted(RulePackService.catalogue()))
def test_every_coded_pack_has_a_checklist(db_session, registry, people, code):  # noqa: F811
    row = RulePackService(db_session).register(actor_id=people["maker"].id, code=code)
    out, items = _checks(db_session, row, people["maker"])
    assert out["items"] and all(i["state"] in ("OK", "FAILED", "MANUAL") for i in out["items"])
    assert {"scope", "rounding", "market", "golden", "regression", "people"} <= set(items)


# ── 31: rules ──────────────────────────────────────────────────────────
def test_rules_say_whether_this_version_implements_them(db_session, packs):  # noqa: F811
    v1 = {r["id"]: r["implementation"]["label"] for r in rpr.rules_view(packs["1"])}
    v3 = {r["id"]: r["implementation"]["label"] for r in rpr.rules_view(packs["3"])}
    assert v1["UK-R01"] == "Implemented by v1" and v1["UK-R02"] == "Not in this version"
    assert all(v3[f"UK-R0{n}"] == "Implemented by v3" for n in (1, 2, 3, 4))
    assert v3["UK-R05"] == v3["UK-R08"] == "Not implemented" and v3["UK-R12"] == "Handled outside the pack"
    # The text the labels are read from is true of the code.
    scopes = {"UK-R01": "GENERAL", "UK-R02": "REDUCED", "UK-R03": "ZERO_RATED", "UK-R04": "EXEMPT"}
    assert set(scopes.values()) == set(UkVatDomesticServicesV3.treatments) == set(UkVatDomesticServicesV2.treatments)


# ── 33: sign all pending ───────────────────────────────────────────────
def test_sign_all_writes_one_audit_entry_per_fixture_with_the_one_reason(db_session, packs, people, monkeypatch):  # noqa: F811
    _no_mfa(monkeypatch)
    row = packs["3"]
    ids = [f["fixture_id"] for f in rpr.signable_fixtures(row)]
    before = row.status
    assert len(_sign_all(db_session, people["checker"], row, ids)["items"]) == 11
    entries = db_session.query(PlatformAuditLog).filter_by(entity_type=rpr.FIXTURE_ENTITY, entity_id=row.id).all()
    assert sorted(e.new_values["fixture_id"] for e in entries) == sorted(ids)
    assert {e.reason for e in entries} == {WHY} and all(e.row_hash and e.new_values["code_version"] == "3" for e in entries)
    assert row.status == before                               # a signature still never moves the pack
    with pytest.raises(ConflictException, match="Already decided"):
        _sign_all(db_session, people["checker"], row, ids[:1])


def test_sign_all_is_refused_as_a_whole_and_keeps_every_single_signature_rule(db_session, packs, people, monkeypatch):  # noqa: F811
    row = packs["3"]
    ids = [f["fixture_id"] for f in rpr.signable_fixtures(row)]
    with pytest.raises(BadRequestException, match="at least 10 characters"):
        _sign_all(db_session, people["checker"], row, ids, reason="ok")
    with pytest.raises(BadRequestException, match="step-up is required"):
        rr.sign_all_rule_pack_fixtures(row.id, rr._SignAllRequest(fixture_ids=ids, reason=WHY), db=db_session,
                                       current_user=people["checker"])
    _no_mfa(monkeypatch)
    with pytest.raises(ForbiddenException, match="maker-checker"):
        _sign_all(db_session, people["maker"], row, ids)      # the drafter, even through this route
    with pytest.raises(BadRequestException, match="twice"):
        _sign_all(db_session, people["checker"], row, ids[:1] * 2)
    real = rpr._actual
    monkeypatch.setattr(rpr, "_actual", lambda db, fx, r: {"tax": "1.00", "lines": []} if fx["id"] == ids[-1] else real(db, fx, r))
    db_session.commit()
    with pytest.raises(ConflictException, match="differs from the expected"):
        _sign_all(db_session, people["checker"], row, ids)
    db_session.rollback()                                     # what the request's session does: nothing was committed
    assert rpr.list_decisions(db_session, version_id=row.id) == []


def test_sign_all_needs_the_publisher_role():
    route = next(r for r in rr.admin_router.routes if r.path.endswith("/fixtures/sign-all"))
    single = next(r for r in rr.admin_router.routes if r.path.endswith("/{fixture_id}/decision"))
    from app.core.capabilities import require_capability

    def caps(r):
        return {repr(getattr(d.call, "__closure__", None) and [c.cell_contents for c in d.call.__closure__])
                for d in r.dependant.dependencies if d.call.__qualname__.startswith(require_capability.__name__)}
    assert caps(route) == caps(single) and "tax_registry.approve" in str(caps(route))


# ── the frozen code ────────────────────────────────────────────────────
def test_v3_still_has_the_hash_in_retention_json():
    from app.modules.tax.rule_pack_retention import code_problems, entry

    assert code_problems() == [] and entry(PACK, "3")["code_hash"] == compute_hash(UkVatDomesticServicesV3)
    assert compute_hash(UkVatDomesticServicesV3).startswith("26f2276a")
