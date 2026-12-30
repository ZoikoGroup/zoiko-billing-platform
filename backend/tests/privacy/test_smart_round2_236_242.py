"""Smart round 2, items 236 to 242: launching a country with less typing. Every approval here goes through the real path."""
import hashlib
import json

import pytest

from app.modules.auth.models import PlatformRole
from app.modules.tax import finance_approvals_inbox as inbox, gate_fill, golden_file, source_hints, tenant_migration as tm
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion as Market
from app.modules.tax.registry_models import TaxComponent, TaxJurisdiction, TaxTypeDefinition
from tests import golden_report_plugin as plugin
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_less_manual_work_203_235 import SA, STAFF, WHY, _ask_move, _bundle, _ready_company, w  # noqa: F401
from tests.test_au_production_setup import CODE, codes, markets, pack, rate, sources, staff  # noqa: F401

REG = "/api/v1/super-admin/tax-registry"
FOUR = ["B2B_SERVICES", "B2C_SERVICES", "B2B_DIGITAL", "B2C_DIGITAL"]


# ── 236: the move has the same separation as the sale types ──────────────────────────────────────────────────────

def _waiting_move(w, client_for):  # noqa: F811
    eid = _ready_company(w, client_for(w["admin"]))
    move = _ask_move(w, eid)
    inbox.decide(w["db"], w["org"].id, w["checker"], "regime_migration", move.id, approve=True, reason="Checked and agreed")
    return eid, move


def _approve_sale_types(w, client_for, eid):  # noqa: F811
    parts = [{"kind": p["kind"], "id": p["id"]} for p in _bundle(client_for(w["tta"]), eid)["parts"] if p["kind"] != "regime_migration"]
    r = client_for(w["tta"]).post(f"{SA}/bundles/{eid}/decide", json={"parts": parts, "approve": True, "reason": WHY})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("column", ["created_by_user_id", "maker_user_id", "checker_user_id", "publisher_user_id"])
def test_236_nobody_behind_an_active_market_confirms_or_declines_the_move(w, client_for, monkeypatch, column):  # noqa: F811
    from app.modules.tax import tenant_approvals as ta

    eid, move = _waiting_move(w, client_for)
    make_super_admin(w["db"], "tta2@zoiko.example", PlatformRole.TENANT_TAX_APPROVER)
    w["db"].commit()
    client = client_for(w["tta"])
    # A published market can't be rewritten, so the question "who did this market" is answered with the approver's name.
    real = ta.market_part
    with monkeypatch.context() as m:
        m.setattr(ta, "market_part", lambda row, uid: column if uid == w["tta"].id else real(row, uid))
        part = next(p for p in _bundle(client, eid)["parts"] if p["kind"] == "regime_migration")
        assert part["can_decide"] is False and "tta2@zoiko.example" in part["reason_if_not"]
        r = client.post(f"{SA}/bundles/{eid}/decide", json={"parts": [{"kind": "regime_migration", "id": move.id}], "approve": True, "reason": WHY})
        assert r.status_code != 200 or r.json()["items"][0]["result"] not in ("approved", "confirmed")
    _approve_sale_types(w, client_for, eid)
    monkeypatch.setattr(ta, "market_part", lambda row, uid: column if uid == w["tta"].id else real(row, uid))
    for path in ("confirm", "decline"):
        r = client.post(f"/api/v1/tax/regime-migrations/{move.id}/{path}", json={"reason": WHY})
        assert r.status_code == 403 and "tta2@zoiko.example" in r.text, r.text
    w["db"].expire_all()
    assert w["db"].get(tm.TenantRegimeMigration, move.id).status == "APPROVED"
    row = next(i for i in client.get(STAFF).json()["items"] if i["key"] == f"regime_migration:{move.id}")
    assert row["group"] == "waiting"


def test_236_an_approver_with_no_part_in_the_market_still_confirms(w, client_for):  # noqa: F811
    eid, move = _waiting_move(w, client_for)
    _approve_sale_types(w, client_for, eid)
    r = client_for(w["tta"]).post(f"/api/v1/tax/regime-migrations/{move.id}/confirm", json={"reason": WHY})
    assert r.status_code == 200, r.text


# ── 237: gates from records ──────────────────────────────────────────────────────────────────────────────────────

def _ids(db):
    j, t = db.query(TaxJurisdiction).filter_by(code="AU").one(), db.query(TaxTypeDefinition).filter_by(code="GST").one()
    return {"jurisdiction_id": j.id, "tax_type_id": t.id}


def _fill(client, db, **over):
    r = client.get(f"{REG}/gate-fill", params={**_ids(db), "transaction_class": "B2B_SERVICES", "mode": "NATIVE_RULEPACK_APPROVED", **over})
    assert r.status_code == 200, r.text
    return r.json()


def test_237_missing_records_leave_the_gate_empty_and_say_so(staff, client_for):  # noqa: F811
    db, maker, _ = staff
    gates = _fill(client_for(maker), db)["gates"]
    for name, words in (("LEGAL_AUTHORITY_AND_USAGE_RIGHTS", "No approved primary legal source"), ("GOLDEN_TESTS_SIGNED_OFF", "No rule pack covers"),
                        ("UI_AND_AUDIT_EVIDENCE", "No rule pack covers"), ("AVAILABILITY_REGISTRY_UPDATED", "when the draft is saved")):
        assert gates[name]["evidence_ref"] == "" and gates[name]["status"] == "NOT_STARTED" and words in gates[name]["missing"]
    gate5 = gates["PROVIDER_CONTRACTS_AND_RECOVERY"]
    assert (gate5["status"], gate5["notes"]) == ("NOT_APPLICABLE", gate_fill.NO_PROVIDER)
    assert "no provider contract" in _fill(client_for(maker), db, mode="PROVIDER_APPROVED")["gates"]["PROVIDER_CONTRACTS_AND_RECOVERY"]["missing"]


@pytest.fixture()
def au(staff):  # noqa: F811
    db, maker, lead = staff
    rate(db, maker, lead, sources(db, maker))
    row = pack(db, maker, lead)
    codes(db, maker, lead)
    db.commit()
    return {"db": db, "maker": maker, "lead": lead, "pack": row}


def test_237_each_gate_comes_from_its_record_with_a_link(au, client_for):
    client, db = client_for(au["maker"]), au["db"]
    gates = _fill(client, db)["gates"]
    assert "not been exported yet" in gates["UI_AND_AUDIT_EVIDENCE"]["missing"]
    assert client_for(au["lead"]).get(f"{REG}/evidence-bundles/rule_pack/{au['pack'].id}").status_code == 200
    client = client_for(au["maker"])
    gates = _fill(client, db)["gates"]
    legal, prov, tests = (gates[k] for k in ("LEGAL_AUTHORITY_AND_USAGE_RIGHTS", "SOURCE_PROVENANCE_AND_FRESHNESS", "RESOLUTION_AND_DETERMINATION_TESTS"))
    assert legal["evidence_ref"].startswith("AU-10: AU-10 (rev ")
    assert all(ref in prov["evidence_ref"] for ref in ("S16", "AU-05", "AU-06", "AU-10")) and "captured" in prov["evidence_ref"]
    assert "compared by" not in prov["evidence_ref"] and "not compared with a manifest yet" in prov["missing"]
    assert "39 passed, 0 failed, commit 8b623792" in tests["evidence_ref"] and "Regression run" in tests["evidence_ref"]
    assert f"{CODE} v3: 9 of 9 fixtures signed by" in gates["GOLDEN_TESTS_SIGNED_OFF"]["evidence_ref"]
    export = gates["UI_AND_AUDIT_EVIDENCE"]["evidence_ref"]
    assert f"tax-evidence-rule_pack-{au['pack'].id}.json" in export and "bytes, SHA-256 " in export
    for name, g in gates.items():
        assert g["evidence_ref"] == "" or g["from"], name
        assert len(g["evidence_ref"]) <= 1000


def test_237_the_filled_draft_passes_the_checks_and_gate_07_gets_its_own_number(au, client_for):
    client, db = client_for(au["maker"]), au["db"]
    client_for(au["lead"]).get(f"{REG}/evidence-bundles/rule_pack/{au['pack'].id}")
    client = client_for(au["maker"])
    gates = {k: {"status": g["status"], "evidence_ref": g["evidence_ref"], "notes": g["notes"] or ""} for k, g in _fill(client, db)["gates"].items()}
    body = {**_ids(db), "transaction_class": "B2B_SERVICES", "mode": "NATIVE_RULEPACK_APPROVED", "gates": gates, "fill_own_number": True}
    r = client.post(f"{REG}/market-availability", json=body)
    assert r.status_code == 201, r.text
    row = r.json()
    assert f"Market availability #{row['id']}" in row["gates"]["AVAILABILITY_REGISTRY_UPDATED"]["evidence_ref"] and row["status"] == "PENDING_REVIEW"
    done = client.post(f"{REG}/market-availability/{row['id']}/validate").json()
    assert done["status"] == "VALIDATED" and not done["validation_errors"], done["validation_errors"]
    # A person's own text, and the earlier behaviour without the flag, stay as they are.
    own = {**gates, "AVAILABILITY_REGISTRY_UPDATED": {"status": "NOT_STARTED", "evidence_ref": "my own words"}}
    r = client.post(f"{REG}/market-availability", json={**body, "transaction_class": "B2C_SERVICES", "gates": own})
    assert r.json()["gates"]["AVAILABILITY_REGISTRY_UPDATED"]["evidence_ref"] == "my own words"
    r = client.post(f"{REG}/market-availability", json={**body, "transaction_class": "B2B_DIGITAL", "fill_own_number": False})
    assert r.json()["gates"]["AVAILABILITY_REGISTRY_UPDATED"]["evidence_ref"] == ""


# ── 240: every sale type at once ─────────────────────────────────────────────────────────────────────────────────

def test_240_one_draft_per_sale_type_and_nothing_is_submitted(au, client_for):
    client, db = client_for(au["maker"]), au["db"]
    p = client.get(f"{REG}/draft-all/AU").json()
    assert [i["transaction_class"] for i in p["items"]] and set(FOUR) == {i["transaction_class"] for i in p["items"]} and p["to_draft"] == 4
    assert client_for(au["lead"]).post(f"{REG}/draft-all", json={"country": "AU", "transaction_classes": FOUR}).status_code == 403
    client = client_for(au["maker"])
    r = client.post(f"{REG}/draft-all", json={"country": "AU", "transaction_classes": FOUR})
    assert r.status_code == 201, r.text
    rows = r.json()["items"]
    assert {i["status"] for i in rows} == {"PENDING_REVIEW"} and len(rows) == 4
    for i in rows:
        assert f"Market availability #{i['id']}" in i["gates"]["AVAILABILITY_REGISTRY_UPDATED"]["evidence_ref"]
    assert db.query(Market).filter(Market.maker_user_id.isnot(None)).count() == 0
    assert client.post(f"{REG}/draft-all", json={"country": "XX", "transaction_classes": FOUR}).status_code == 404


def test_240_a_sale_type_that_is_live_is_not_drafted_again(au, client_for):
    markets(au["db"], au["maker"], au["lead"])
    au["db"].commit()
    client = client_for(au["maker"])
    assert client.get(f"{REG}/draft-all/AU").json()["to_draft"] == 0
    assert client.post(f"{REG}/draft-all", json={"country": "AU", "transaction_classes": ["B2B_SERVICES"]}).status_code == 400


# ── 238: the manifest ────────────────────────────────────────────────────────────────────────────────────────────

def _sha(ref):
    return hashlib.sha256(ref.encode()).hexdigest()


def _csv(*rows):
    return ("id,file,url,sha256\n" + "\n".join(",".join(r) for r in rows)).encode()


def _upload(client, content):
    return client.post(f"{REG}/source-manifests", files={"file": ("MANIFEST_AU.csv", content, "text/csv")})


def test_238_match_mismatch_missing_and_only_a_second_person_confirms(staff, client_for):  # noqa: F811
    db, maker, lead = staff
    sources(db, maker)
    db.commit()
    from app.modules.tax.registry_models import TaxLegalSourceRevision as S

    before = [(s.id, s.sha256, s.evidence_status, s.reviewer_user_id) for s in db.query(S).order_by(S.id)]
    client = client_for(maker)
    r = _upload(client, _csv(("AU-10", "a.pdf", "u", _sha("AU-10").upper()), ("AU-05", "b.pdf", "u", "0" * 64), ("ZZ-9", "c.pdf", "u", "1" * 64), ("S16", "d", "u", "nope")))
    assert r.status_code == 201, r.text
    m = r.json()
    assert [x["result"] for x in m["rows"]] == ["match", "mismatch", "missing", "invalid"] and m["state"] == "waiting" and not m["can_decide"]
    assert client.post(f"{REG}/source-manifests/{m['id']}/decide", json={"confirm": True}).status_code == 403
    assert client.get(f"{REG}/gate-fill", params={**_ids(db), "transaction_class": "B2B_SERVICES", "mode": "NATIVE_RULEPACK_APPROVED"}).status_code == 200
    from app.modules.tax import source_manifest

    assert source_manifest.confirmed_matches(db) == {}
    other = client_for(lead)
    mine = next(i for i in other.get(STAFF).json()["items"] if i["key"] == f"manifest:{m['id']}")
    assert mine["group"] == "decide"
    assert other.post(f"{REG}/source-manifests/{m['id']}/decide", json={"confirm": False, "reason": ""}).status_code == 400
    done = other.post(f"{REG}/source-manifests/{m['id']}/decide", json={"confirm": True}).json()
    assert done["state"] == "confirmed" and "lead@au.example" in done["decided_by"]
    assert other.post(f"{REG}/source-manifests/{m['id']}/decide", json={"confirm": True}).status_code == 409
    assert len(source_manifest.confirmed_matches(db)) == 1                       # the mismatch is never cited
    db.expire_all()
    assert before == [(s.id, s.sha256, s.evidence_status, s.reviewer_user_id) for s in db.query(S).order_by(S.id)]


def test_238_gate_02_names_who_compared_and_when(au, client_for):
    refs = ("S16", "AU-05", "AU-06", "AU-10")
    m = _upload(client_for(au["maker"]), _csv(*[(r, f"{r}.pdf", "u", _sha(r)) for r in refs])).json()
    assert client_for(au["lead"]).post(f"{REG}/source-manifests/{m['id']}/decide", json={"confirm": True}).status_code == 200
    g = _fill(client_for(au["maker"]), au["db"])["gates"]["SOURCE_PROVENANCE_AND_FRESHNESS"]
    assert "SHA-256 of " in g["evidence_ref"] and "compared by" in g["evidence_ref"] and g["missing"] is None


@pytest.mark.parametrize("content", [b"", b"a,b\n1,2", b"id,sha256\n", b"\xff\xfe\x00", b"id,sha256\n" + b"A,1\n" * 301, b"x" * (512 * 1024 + 1)])
def test_238_a_file_that_is_not_a_manifest_is_refused(staff, client_for, content):  # noqa: F811
    assert _upload(client_for(staff[1]), content).status_code == 400


def test_238_nothing_matching_cannot_be_confirmed(staff, client_for):  # noqa: F811
    m = _upload(client_for(staff[1]), _csv(("ZZ-9", "c.pdf", "u", "1" * 64))).json()
    r = client_for(staff[2]).post(f"{REG}/source-manifests/{m['id']}/decide", json={"confirm": True})
    assert r.status_code == 400


# ── 239: the golden report ───────────────────────────────────────────────────────────────────────────────────────

SHA40 = "a" * 40
RUN = "https://github.com/ZoikoGroup/zoiko-billing-platform/actions/runs/7"


def _report(**over):
    results = {f"tests/test_au_b5_digital_pack.py::t{n}": "passed" for n in range(3)}
    results["tests/test_golden_signed_fixtures.py::test_every_signed_fixture_matches_the_engine[AU_AUB5-001.json]"] = "passed"
    return {**plugin.build(results, commit=SHA40, run_url=RUN)["AU"], **over}


def _send(client, pack_id, data):
    return client.post(f"{REG}/rule-packs/{pack_id}/golden-file", files={"file": ("golden-report-AU.json", data if isinstance(data, bytes) else json.dumps(data).encode())})


def test_239_the_writer_counts_each_country_apart_and_skips_a_partial_run():
    results = {"tests/test_uk_b5_digital_pack.py::a": "passed", "tests/test_uk_b5_digital_pack.py::b": "failed",
               "tests/test_golden_signed_fixtures.py::x[GB_UKB5-001.json]": "passed", "tests/test_golden_signed_fixtures.py::x[AU_AUB5-001.json]": "passed"}
    out = plugin.build(results, commit=SHA40, run_url=RUN)
    assert set(out) == {"GB"} and (out["GB"]["passed"], out["GB"]["failed"]) == (2, 1)       # AU's own file did not run


def test_239_the_file_prefills_the_form_and_attaches_nothing(au, client_for, monkeypatch):
    monkeypatch.setattr(golden_file, "on_main", lambda c: True)
    client, before = client_for(au["maker"]), dict(au["pack"].golden_test_report)
    r = _send(client, au["pack"].id, _report())
    assert r.status_code == 200, r.text
    assert r.json() == {"report": {"suite": _report()["suite"], "commit": SHA40, "passed": 4, "failed": 0, "ci_run_url": RUN}, "on_main": True, "warnings": []}
    au["db"].expire_all()
    assert au["pack"].golden_test_report == before
    monkeypatch.setattr(golden_file, "on_main", lambda c: None)
    assert "can't tell" in _send(client, au["pack"].id, _report()).json()["warnings"][0]
    assert "no CI run link" in _send(client, au["pack"].id, _report(run_url="javascript:alert(1)")).json()["warnings"][1]
    assert _send(client_for(au["lead"]), au["pack"].id, _report()).status_code == 403


@pytest.mark.parametrize("bad,words", [(b"no", "not a JSON"), ({"schema": "x"}, "not a golden report"), ({"commit": "abc"}, "doesn't name the commit"),
                                       ({"passed": "9"}, "incomplete"), ({"pack": {"code": "GB-VAT-DOMESTIC-SERVICES", "version": "3"}}, "is for GB")])
def test_239_a_wrong_file_is_refused(au, client_for, bad, words):
    r = _send(client_for(au["maker"]), au["pack"].id, _report(**bad) if isinstance(bad, dict) else bad)
    assert r.status_code == 400 and words in r.text


def test_239_a_commit_that_is_not_on_main_is_refused(au, client_for, monkeypatch):
    monkeypatch.setattr(golden_file, "on_main", lambda c: False)
    r = _send(client_for(au["maker"]), au["pack"].id, _report())
    assert r.status_code == 400 and "not on main" in r.text


def test_239_an_unknown_commit_is_never_called_on_main():
    assert golden_file.on_main("f" * 40) is None


# ── 241: what the source says about a rate ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,day,place", [
    ("VAT rates, p.1: The standard rate of VAT increased to 20% on 4 January 2011", "2011-01-04", "page 1"),
    ("GST Act 1999 s 9-70, effective 1 July 2000, page 12", "2000-07-01", "section 9-70, page 12"),
    ("Published: 4 February 2014. Last updated: 10 July 2026", None, None),
    ("Applies from 2020-01-01; applies from 2021-01-01", None, None), ("", None, None)])
def test_241_a_date_is_offered_only_when_the_source_names_one(text, day, place):
    got = source_hints.read(text)
    assert (got["valid_from"], got["place"]) == (day, place) and (day is not None or got["date_note"])


def test_241_the_hint_names_the_place_and_never_a_rate(staff, client_for):  # noqa: F811
    db, maker, _ = staff
    row = sources(db, maker)
    db.commit()
    r = client_for(maker).get(f"{REG}/source-revisions/{row.id}/rate-hints").json()
    assert r["jurisdiction"]["code"] == "AU" and r["component_id"] == db.query(TaxComponent).filter_by(code="AU-GST").one().id
    assert not any("rate" in k for k in r) and "10" not in json.dumps({k: r[k] for k in ("valid_from", "place")})


# ── 242: one page per country ────────────────────────────────────────────────────────────────────────────────────

def test_242_the_steps_say_state_who_and_next(staff, client_for):  # noqa: F811
    db, maker, lead = staff
    client = client_for(maker)
    au_ = next(i for i in client.get(f"{REG}/country-progress").json()["items"] if i["country"] == "AU")
    assert [s["key"] for s in au_["steps"]] == ["sources", "rates", "rule_pack", "tax_codes", "market", "pilots"]
    assert au_["done"] == 0 and au_["next"] == "sources" and au_["steps"][0]["action"]["link"]
    assert au_["steps"][-1]["action"] is None                                    # a page this role can't open is not offered
    rate(db, maker, lead, sources(db, maker))
    db.commit()
    steps = {s["key"]: s for s in client.get(f"{REG}/country-progress", params={"country": "AU"}).json()["items"][0]["steps"]}
    assert steps["sources"]["state"] == steps["rates"]["state"] == "done" and steps["rates"]["done_by"][0]["by"]
    assert steps["rule_pack"]["state"] != "done"


def test_242_reading_it_changes_nothing(au, client_for):
    from app.modules.super_admin.models import PlatformAuditLog

    before = au["db"].query(PlatformAuditLog).count()
    assert client_for(au["lead"]).get(f"{REG}/country-progress").status_code == 200
    assert client_for(au["maker"]).get(f"{REG}/draft-all/AU").status_code == 200
    assert au["db"].query(PlatformAuditLog).count() == before
