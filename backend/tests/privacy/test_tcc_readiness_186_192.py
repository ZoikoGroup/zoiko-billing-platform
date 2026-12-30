"""Items 186 to 192 (29 Dec 2026): the Pilot readiness page explains itself. What counts as done does not change; each row
gets a group, a sentence, the next step and who did it. The tenant test is read from the pilot companies' records, or ticked
by a person; it is never needed to activate a country."""
import json

import pytest

from app.modules.billing.models import CreditNoteStatus
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from app.modules.tax import pilot_service, readiness_view
from app.modules.tax.country_setup import country_launch
from app.modules.tax.governed_credit_service import GovernedCreditService
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion, TaxRulePackVersion
from tests.privacy.test_tax_certification_register import (  # noqa: F401  (fixtures)
    B, _no_step_up, _seller_entity, people,
)
from tests.test_tax_phase3b_packs import build_world, draft, issue, quote
from tests.test_uk_b5_digital_pack import _publish, w  # noqa: F401

COUNTRY = ["sources", "rates", "rule_pack", "tax_codes", "market", "certification"]
GO_LIVE = ["mfa", "stripe_connect", "pilots"]
STEPS = ["company", "sale_types", "invoice", "credit_note", "refusals"]


def _launch(db, country="UK"):
    return pilot_service.readiness(db, country)["launch"]


def _rows(db, country="UK"):
    return {r["key"]: r for r in _launch(db, country)["rows"]}


def _steps(launch):
    return {r["key"]: r for r in launch["tenant_test"]["rows"]}


def _pilot_company(monkeypatch, w):
    """The country's pilot company is the fixture's organization."""
    real = pilot_service._country_launch
    monkeypatch.setattr(pilot_service, "_country_launch", lambda db, country: {**real(db, country), "pilots": [
        {"organization_id": w["org"].id, "organization": "Pilot Org", "status": "ACTIVE", "progress": None}]})


def test_186_country_rows_and_shared_rows_are_two_groups_and_done_is_unchanged(w):
    _publish(w, "3")
    before = {r["key"]: r["done"] for r in country_launch(w["db"], "GB")["rows"]}
    launch = _launch(w["db"])
    assert [r["key"] for r in launch["rows"] if r["group"] == "country"] == COUNTRY
    assert [r["key"] for r in launch["rows"] if r["group"] == "go_live"] == GO_LIVE
    assert [g["label"] for g in launch["groups"]] == ["Country tax setup", "Go-live steps (all countries)"]
    assert {r["key"]: r["done"] for r in launch["rows"]} == before


@pytest.mark.parametrize("country", ["UK", "AU"])
def test_187_188_every_row_has_a_sentence_and_every_open_row_a_next_step_and_a_link(db_session, country):
    build_world(db_session, org_code=f"RV{country}")
    rows = _rows(db_session, country)
    for r in rows.values():
        assert r["detail"] and r["detail"].endswith("."), r
        assert r["owner"] and r["link"].startswith("/super-admin/") and r["link_label"]
        assert bool(r["next"]) is not r["done"]
    assert rows["stripe_connect"]["detail"] == "Not set up yet. Operations adds the Stripe settings before go-live."
    name = "the United Kingdom" if country == "UK" else "Australia"
    assert rows["pilots"]["detail"] == f"No pilot company named for {name} yet."
    assert rows["pilots"]["link"] == "/super-admin/tax-certification"


def test_187_mfa_names_who_it_is_off_for(db_session, monkeypatch):
    from app.modules.auth import mfa_switch

    build_world(db_session, org_code="RVM")
    monkeypatch.setattr(mfa_switch, "tenant_mfa_enabled", lambda: True)
    monkeypatch.setattr(mfa_switch, "staff_mfa_required", lambda: False)
    assert _rows(db_session)["mfa"]["detail"] == "Not switched on yet for Zoiko staff. Operations turns it on before go-live."


def test_189_the_empty_scope_list_is_explained(client_for, people):
    out = client_for(people["aud"]).get(f"{B}/pilot/AU/readiness").json()
    help_ = out["no_scope_help"]
    assert "No AU scope" in out["no_scope"] and help_["what"].startswith("A scope is one company's combination")
    assert "no pilot company" in help_["why"] and "Australia" in help_["why"] and help_["link"] == "/super-admin/tax-certification"


def test_190_done_rows_show_the_records_who_and_when(w):
    db, pack = w["db"], _publish(w, "3")
    rows = _rows(db)
    (published, export) = rows["rule_pack"]["evidence"]
    assert published["text"] == f"Rule pack #{pack.id}: published" and published["link"] == f"/super-admin/tax/rule-packs?open={pack.id}"
    assert w["publisher"].email in published["by"] and published["at"]
    assert export["text"].endswith("not made yet") and export["by"] is None
    db.add(PlatformAuditLog(actor_id=w["reviewer"].id, actor_role="super_admin", action=PlatformAuditAction.TAX_EVIDENCE_BUNDLE_EXPORTED,
                            entity_type="TaxRulePackVersion", entity_id=pack.id))
    db.commit()
    export = _rows(db)["rule_pack"]["evidence"][1]
    assert w["reviewer"].email in export["by"] and export["at"]
    assert rows["rates"]["evidence"] and all("rate version #" in e["text"] and "?open=" in e["link"] for e in rows["rates"]["evidence"])
    active = {m.id for m in db.query(TaxMarketAvailabilityVersion).all() if m.status.name == "ACTIVE" and m.jurisdiction.code == "GB"}
    numbers = {int(e["link"].split("=")[1]) for e in rows["market"]["evidence"]}
    assert numbers and numbers <= active
    assert all(not r["evidence"] for r in rows.values() if not r["done"])
    # settings have no signer, and the page says so instead of leaving it blank
    assert "No name or date" in rows["certification"]["evidence"][0]["text"]


def test_190_approved_sources_name_their_reviewer(db_session, monkeypatch):
    from app.modules.tax import policy_service

    world = build_world(db_session, org_code="RVS")
    src = world["gb"]["source"]
    monkeypatch.setattr(readiness_view, "_person", lambda db, user_id: f"person {user_id}")
    monkeypatch.setattr(policy_service, "source_dependency_status",
                        lambda db, ref: {"handoff_ref": ref, "approved": True, "reason": None, "source_id": src.id})
    row = _rows(db_session)["sources"]
    assert row["done"] and row["detail"] == "Every source has captured, reviewed evidence."
    first = row["evidence"][0]
    assert first == {"text": f"UK-01, revision #{src.id}: evidence reviewed", "by": f"person {src.reviewer_user_id}",
                     "at": src.reviewed_at.isoformat() if src.reviewed_at else None, "link": f"/super-admin/tax/sources?source={src.id}"}


def test_192_with_no_pilot_company_nothing_is_ticked_from_records(w):
    _publish(w, "3")
    issue(w, _quoted(w))
    launch = _launch(w["db"])
    assert [r["key"] for r in launch["tenant_test"]["rows"]] == STEPS
    assert not any(r["done"] for r in launch["tenant_test"]["rows"])
    assert "not needed to activate a country" in launch["tenant_test"]["notice"]


def _quoted(w):
    inv = draft(w, [(w["svc"], 100, 1)])
    quote(w, inv)
    return inv


def test_192_steps_are_ticked_from_the_pilot_companys_own_records(w, monkeypatch):
    _publish(w, "3")
    _pilot_company(monkeypatch, w)
    steps = _steps(_launch(w["db"]))
    assert steps["company"]["how"] == "records" and steps["sale_types"]["how"] == "records"
    assert not steps["invoice"]["done"] and not steps["credit_note"]["done"] and not steps["refusals"]["done"]
    inv = _quoted(w)
    assert not _steps(_launch(w["db"]))["invoice"]["done"]                    # a draft is not an issued invoice
    issued = issue(w, inv)
    step = _steps(_launch(w["db"]))["invoice"]
    assert step["done"] and step["detail"] == "1 governed invoice issued." and step["at"]
    note = GovernedCreditService(w["db"]).create(w["org"].id, w["maker"].id, issued.id,
                                                 lines=[{"invoice_item_id": issued.items[0].id, "fraction": "0.5"}])
    assert not _steps(_launch(w["db"]))["credit_note"]["done"]                # nor is a draft credit note
    note.status = CreditNoteStatus.ISSUED
    w["db"].commit()
    launch = _launch(w["db"])
    assert _steps(launch)["credit_note"]["done"] and not _steps(launch)["refusals"]["done"]
    text = json.dumps(launch["tenant_test"])
    assert w["uk_reg"].registration_number not in text and issued.invoice_number not in text and "buyer.example" not in text


def test_192_a_person_ticks_a_step_and_the_entry_keeps_who_and_when(client_for, people, db_session):
    url = f"{B}/pilot/AU/tenant-test/refusals"
    before = [r["done"] for r in client_for(people["aud"]).get(f"{B}/pilot/AU/readiness").json()["launch"]["rows"]]
    r = client_for(people["pub"]).post(url, json={"done": True, "note": "Goods sale refused as expected"})
    assert r.status_code == 200, r.text
    step = {s["key"]: s for s in r.json()["rows"]}["refusals"]
    assert step["done"] and step["how"] == "person" and people["pub"].email in step["by"] and step["at"]
    assert step["detail"] == "Goods sale refused as expected"
    out = client_for(people["aud"]).get(f"{B}/pilot/AU/readiness").json()["launch"]
    assert [r["done"] for r in out["rows"]] == before                          # what a country needs is unchanged
    uk = client_for(people["aud"]).get(f"{B}/pilot/UK/readiness").json()["launch"]
    assert not _steps(uk)["refusals"]["done"]                                  # one country at a time
    client_for(people["pub"]).post(url, json={"done": True})                   # the same answer adds no entry
    assert db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "TaxTenantTest").count() == 1
    r = client_for(people["a"]).post(url, json={"done": False})                # a release signatory unticks it
    assert not {s["key"]: s for s in r.json()["rows"]}["refusals"]["done"]
    assert db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "TaxTenantTest").count() == 2


def test_192_who_may_tick_and_what_is_refused(client_for, people, w, monkeypatch):
    url = f"{B}/pilot/UK/tenant-test"
    assert client_for(people["aud"]).post(f"{url}/refusals", json={"done": True}).status_code == 403      # an auditor only reads
    assert client_for(people["admin"]).post(f"{url}/refusals", json={"done": True}).status_code == 403
    assert client_for(people["pub"]).post(f"{url}/nothing", json={"done": True}).status_code == 400
    assert client_for(people["pub"]).post(f"{B}/pilot/FR/tenant-test/refusals", json={"done": True}).status_code == 400
    _pilot_company(monkeypatch, w)
    r = client_for(people["pub"]).post(f"{url}/company", json={"done": False})
    assert r.status_code == 400 and "own records" in r.text


def test_reading_the_page_changes_nothing(w):
    _publish(w, "3")
    db = w["db"]
    snap = lambda: ([(p.id, p.status) for p in db.query(TaxRulePackVersion)], db.query(PlatformAuditLog).count())  # noqa: E731
    before = snap()
    _launch(db)
    _launch(db, "AU")
    assert snap() == before
    assert readiness_view.explain(db, None) is None
