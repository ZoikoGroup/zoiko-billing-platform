"""Smart round 2, items 243 to 246: the pilot records. Nothing here approves anything; every sign-off and step has a name."""
import io
import zipfile
from datetime import date, timedelta

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole
from app.modules.commercial.enums import BillingClassification
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import finance_approvals_inbox as inbox, go_no_go, pause_drill
from app.modules.tax.models import TaxEvidenceFile
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion as Market
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_less_manual_work_203_235 import WHY
from tests.privacy.test_tcc_readiness_186_192 import _pilot_company
from tests.privacy.test_tax_certification_register import B
from tests.test_uk_b5_digital_pack import _publish, w as uk_world  # noqa: F401
from tests.test_tax_phase3b_packs import draft

DRILL = "/api/v1/super-admin/tax-registry/pause-drills"
URL = f"{B}/pilot/UK/go-no-go"
LONG = "Checked with the records of the app"
PDF = ("check.pdf", b"%PDF-1.4 fixture", "application/pdf")


@pytest.fixture()
def g(uk_world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    w = uk_world
    _publish(w, "3")
    w["signatory"] = make_super_admin(w["db"], "sig@zoiko.example", PlatformRole.RELEASE_SIGNATORY)
    w["pub2"] = make_super_admin(w["db"], "pub2@zoiko.example", PlatformRole.TAX_PUBLISHER)
    w["auditor"] = make_super_admin(w["db"], "aud@zoiko.example", PlatformRole.AUDITOR)
    w["org"].billing_classification = BillingClassification.SANDBOX
    w["db"].commit()
    return w


def _record(client, url=URL):
    r = client.get(url)
    assert r.status_code == 200, r.text
    out = r.json()
    return out, {x["key"]: x for x in out["gates"]}


def _sign(client, gate, decision="GO", **over):
    _, gates = _record(client)
    return client.post(f"{URL}/{gate}/sign", json={"decision": decision, "reason": LONG, "fingerprint": gates[gate]["fingerprint"], **over})


# ── 244: named sign-offs ─────────────────────────────────────────────────────────────────────────────────────────

def test_244_a_sign_off_keeps_who_why_and_the_link(g, client_for):
    client = client_for(g["signatory"])
    r = _sign(client, "rule_pack", evidence_link="https://example.com/record")
    assert r.status_code == 200, r.text
    gate = {x["key"]: x for x in r.json()["gates"]}["rule_pack"]
    s = gate["sign_off"]
    assert gate["state"] == "go" and s["decision"] == "GO" and s["current"] and "sig@zoiko.example" in s["by"]
    assert (s["reason"], s["evidence_link"]) == (LONG, "https://example.com/record") and gate["owner_role"] == "Tax Publisher"
    assert _record(client_for(g["auditor"]))[1]["rule_pack"]["sign_off"]["at"] == s["at"]


def test_244_the_person_behind_the_evidence_cannot_sign_and_is_told_who_can(g, client_for):
    client = client_for(g["publisher"])
    gate = _record(client)[1]["rule_pack"]
    assert gate["can_sign"] is False and "someone else" in gate["reason_if_not"]
    assert any("pub2@" in n for n in gate["who_can_sign"]) and not any("pub@" in n for n in gate["who_can_sign"])
    r = _sign(client, "rule_pack")
    assert r.status_code == 403 and "pub2@zoiko.example" in r.text
    assert _sign(client_for(g["pub2"]), "rule_pack").status_code == 200


def test_244_what_is_refused(g, client_for):
    assert _sign(client_for(g["auditor"]), "rule_pack").status_code == 403
    client = client_for(g["signatory"])
    r = _sign(client, "sources")                                         # open: GO is impossible, NO-GO is fine
    assert r.status_code == 400 and "only be signed NO-GO" in r.text
    assert _sign(client, "sources", "NO-GO").status_code == 200
    assert _sign(client, "rule_pack", fingerprint="0" * 64).status_code == 400
    assert _sign(client, "rule_pack", evidence_link="javascript:alert(1)").status_code == 400
    assert _sign(client, "rule_pack", evidence_link="//evil.example").status_code == 400
    assert _sign(client, "rule_pack", decision="MAYBE").status_code == 422
    assert client.post(f"{URL}/nothing/sign", json={"decision": "GO", "reason": LONG, "fingerprint": "0" * 64}).status_code == 400


def test_244_a_sign_off_stops_counting_when_its_evidence_changes(g, client_for):
    client = client_for(g["signatory"])
    assert _sign(client, "rule_pack").status_code == 200
    from app.modules.super_admin.models import PlatformAuditAction as A
    from app.modules.tax.policy_models import TaxRulePackVersion

    row = g["db"].query(TaxRulePackVersion).filter_by(version="3").first()
    g["db"].add(PlatformAuditLog(actor_id=g["reviewer"].id, actor_role="super_admin", action=A.TAX_EVIDENCE_BUNDLE_EXPORTED,
                                 entity_type="TaxRulePackVersion", entity_id=row.id))
    g["db"].commit()
    out, gates = _record(client)
    assert gates["rule_pack"]["state"] == "unsigned" and gates["rule_pack"]["sign_off"]["current"] is False
    assert any("Sign it again" in i["what"] for i in out["open_items"])


# ── 243: the record ──────────────────────────────────────────────────────────────────────────────────────────────

def _g(state, internal=False, label="x"):
    return {"state": state, "internal": internal, "label": label}


@pytest.mark.parametrize("gates,expected", [
    ([_g("go"), _g("go", True)], "GO"),
    ([_g("go"), _g("open", True)], "CONDITIONAL GO"),
    ([_g("go"), _g("unsigned", True)], "CONDITIONAL GO"),
    ([_g("open"), _g("go", True)], "NO-GO"),
    ([_g("unsigned"), _g("go", True)], "NO-GO"),
    ([_g("go"), _g("no_go", True)], "NO-GO"),
    ([_g("no_go"), _g("go", True)], "NO-GO"),
])
def test_243_the_decision_is_worked_out_from_the_gates(gates, expected):
    assert go_no_go.decide(gates)["decision"] == expected


def test_243_pdf_and_word_say_the_same_as_the_page(g, client_for, monkeypatch):
    from pypdf import PdfReader

    _pilot_company(monkeypatch, g)
    client = client_for(g["signatory"])
    assert _sign(client, "rule_pack").status_code == 200
    out, _ = _record(client)
    assert out["decision"] == "NO-GO" and out["companies"][0]["organization"] == "Pilot Org"
    assert "123456789" not in client.get(URL).text                       # the number stays masked
    pdf = client.get(f"{URL}/export?format=pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and "go-no-go-GB-" in pdf.headers["content-disposition"]
    text = " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages).split())
    word = client.get(f"{URL}/export?format=docx")
    with zipfile.ZipFile(io.BytesIO(word.content)) as z:
        assert z.testzip() is None
        from xml.dom import minidom

        xml = "".join(n.data for t in minidom.parseString(z.read("word/document.xml")).getElementsByTagName("w:t") for n in t.childNodes)
    for doc in (text, xml):
        assert "Decision: NO-GO" in doc and "Mandatory gates without evidence" in doc and "Pilot company" in doc and "sig@zoiko.example" in doc
        assert "Decision: GO" not in doc and "CONDITIONAL" not in doc
        assert "Open items" in doc and "/super-admin/" in doc
    logged = g["db"].query(PlatformAuditLog).filter_by(entity_type=go_no_go.EXPORTED).all()
    assert [e.metadata_["decision"] for e in logged] == ["NO-GO", "NO-GO"] and all(len(e.metadata_["sha256"]) == 64 for e in logged)
    assert client.get(f"{URL}/export?format=xls").status_code == 422
    assert client_for(g["admin"]).get(URL).status_code == 403             # never a tenant


# ── 246: the pause rehearsal ─────────────────────────────────────────────────────────────────────────────────────

def _activation(g):
    from app.modules.tax.models import EntityTaxActivation as Act

    return g["db"].query(Act).filter(Act.seller_entity_id == g["uk"].id).first()


def _step(client, run, step, **body):
    return client.post(f"{DRILL}/runs/{run}/{step}", json=body)


def _start(g, client, org=None):
    return client.post(f"{DRILL}/GB", json={"organization_id": (org or g["org"]).id, "reason": LONG})


def test_246_two_people_pause_check_resume_and_check(g, client_for):
    draft(g, [(g["svc"], 100, 1)])
    markets = [(m.id, m.status, m.mode) for m in g["db"].query(Market).order_by(Market.id)]
    maker, checker = client_for, g["pub2"]
    r = _start(g, maker(g["reviewer"]))
    assert r.status_code == 201, r.text
    run = r.json()["id"]
    assert r.json()["next"] == "pause_approved" and r.json()["can_do_next"] is False
    assert not pause_drill.holds(g["db"], g["org"].id, "GB")
    assert _step(maker(g["reviewer"]), run, "pause_approved", reason=LONG).status_code == 403        # asked for it
    assert _step(maker(checker), run, "resume_approved", reason=LONG).status_code == 409              # not this step yet
    assert _step(maker(checker), run, "pause_approved", reason=LONG).status_code == 200
    assert pause_drill.holds(g["db"], g["org"].id, "GB") and not pause_drill.holds(g["db"], g["org"].id, "AU")
    state = TenantTaxService(g["db"]).effective_state(_activation(g), date(2026, 12, 1))
    assert pause_drill.WORDS in state["reasons"]
    r = _step(maker(g["reviewer"]), run, "checked_refused")
    assert r.status_code == 200 and "refused" in r.json()["log"][-1]["result"], r.text
    assert _step(maker(g["reviewer"]), run, "resume_requested", reason=LONG).status_code == 200
    assert _step(maker(checker), run, "resume_approved", reason=LONG).status_code == 200
    assert not pause_drill.holds(g["db"], g["org"].id, "GB")
    done = _step(maker(g["reviewer"]), run, "checked_working").json()
    assert done["state"] == "done" and [s["step"] for s in done["log"]] == list(pause_drill.STEPS)
    assert all(s["by"] and s["at"] for s in done["log"])
    assert [(m.id, m.status, m.mode) for m in g["db"].query(Market).order_by(Market.id)] == markets   # the real switch never moved
    gate = _record(client_for(g["signatory"]))[1]["pause_drill"]
    assert gate["done"] and len(gate["evidence"]) == 6
    assert not any("pub2@" in n for n in gate["who_can_sign"])                                        # took part in it


def test_246_only_a_test_organization_and_never_another(g, client_for, db_session):
    from tests.conftest import make_organization

    draft(g, [(g["svc"], 100, 1)])
    client = client_for(g["reviewer"])
    other = make_organization(db_session, code="OTHERORG", name="Real customer")
    other.billing_classification = BillingClassification.COMMERCIAL_STANDALONE
    db_session.commit()
    r = _start(g, client, other)
    assert r.status_code == 403 and "only for a test organization" in r.text
    assert [o["id"] for o in client.get(f"{DRILL}/GB").json()["organizations"]] == [g["org"].id]
    run = _start(g, client).json()["id"]
    _step(client_for(g["pub2"]), run, "pause_approved", reason=LONG)
    assert pause_drill.holds(db_session, g["org"].id, "GB") and not pause_drill.holds(db_session, other.id, "GB")
    # An organization that becomes a customer's is not held any more, whatever the log says.
    g["org"].billing_classification = BillingClassification.COMMERCIAL_STANDALONE
    db_session.commit()
    assert not pause_drill.holds(db_session, g["org"].id, "GB")


def test_246_it_ends_by_itself_or_when_somebody_stops_it(g, client_for, monkeypatch):
    draft(g, [(g["svc"], 100, 1)])
    client = client_for(g["reviewer"])
    run = _start(g, client).json()["id"]
    assert _start(g, client).status_code == 409
    _step(client_for(g["pub2"]), run, "pause_approved", reason=LONG)
    real = pause_drill._now
    with monkeypatch.context() as m:
        m.setattr(pause_drill, "_now", lambda: real() + pause_drill.HOLD + timedelta(minutes=1))
        assert not pause_drill.holds(g["db"], g["org"].id, "GB")
    assert client_for(g["auditor"]).post(f"{DRILL}/runs/{run}/stop", json={"reason": LONG}).status_code == 403
    r = client_for(g["reviewer"]).post(f"{DRILL}/runs/{run}/stop", json={"reason": LONG})
    assert r.status_code == 200 and r.json()["state"] == "stopped"
    assert not pause_drill.holds(g["db"], g["org"].id, "GB") and pause_drill.latest_done(g["db"], "GB") is None


def test_246_without_a_draft_that_works_there_is_nothing_to_rehearse(g, client_for):
    assert _start(g, client_for(g["reviewer"])).status_code == 400


# ── 245: a number checked by hand ────────────────────────────────────────────────────────────────────────────────

def _check(client, reg, file=PDF, **over):
    data = {"checked_on": "2026-12-20", "result": "valid", "name": "Fixture UK Ltd", "address": "1 Fixture Street, London", **over}
    return client.post(f"/api/v1/tax/registrations/{reg.id}/number-check", data=data, files={"file": file})


def test_245_the_check_waits_for_the_finance_approver_then_counts(g, client_for, monkeypatch):
    _pilot_company(monkeypatch, g)
    reg = g["uk_reg"]
    r = _check(client_for(g["admin"]), reg)
    assert r.status_code == 200, r.text
    assert r.json()["check_state"] == "pending"
    company = lambda: {f["label"]: f for f in _record(client_for(g["signatory"]))[0]["companies"][0]["fields"]}  # noqa: E731
    assert company()["Number checked"]["verified"] is False
    row = next(i for i in inbox.collect(g["db"], g["org"].id) if i["key"] == f"registration:{reg.id}")
    assert {d["field"]: d["new"] for d in row["diff"]} == {
        "Checked at": "HMRC: check a UK VAT number", "Checked on": "2026-12-20", "Result": "Valid", "Name shown": "Fixture UK Ltd",
        "Address shown": "1 Fixture Street, London", "Screenshot or PDF": "check.pdf"}
    assert client_for(g["admin"]).post(f"/api/v1/approvals/registration/{reg.id}/approve", json={"reason": WHY}).status_code == 403
    assert client_for(g["checker"]).post(f"/api/v1/approvals/registration/{reg.id}/approve", json={"reason": WHY}).status_code == 200
    seen = next(x for x in client_for(g["admin"]).get("/api/v1/tax/registrations").json()["items"] if x["id"] == reg.id)
    assert seen["number_check"]["place"].startswith("HMRC") and seen["number_check"]["name"] == "Fixture UK Ltd"
    assert seen["number_check"]["checked_on"] == "2026-12-20"
    field = company()["Number checked"]
    assert field["verified"] and "HMRC" in field["value"] and "2026-12-20" in field["value"] and "Fixture UK Ltd" in field["value"]
    f = client_for(g["checker"]).get(f"/api/v1/tax/registrations/{reg.id}/number-check/file")
    assert f.status_code == 200 and f.content == PDF[1] and "attachment" in f.headers["content-disposition"]


def test_245_what_is_refused(g, client_for):
    reg, admin = g["uk_reg"], client_for(g["admin"])
    assert _check(admin, reg, name="").status_code == 400
    assert _check(admin, reg, checked_on="2099-01-01").status_code == 400
    assert _check(admin, reg, result="maybe").status_code == 400
    assert _check(admin, reg, file=("x.pdf", b"<script>", "application/pdf")).status_code == 400
    assert _check(client_for(g["maker"]), reg).status_code == 403
    r = _check(client_for(g["checker"]), reg)                              # the only approver could never approve their own record
    assert r.status_code == 403 and "Ask an Org Admin" in r.text
    assert g["db"].query(TaxEvidenceFile).count() == 0 and g["uk_reg"].check_state != "pending"


def test_245_a_finance_approver_cannot_approve_their_own_record(g, client_for):
    from app.modules.auth.models import User, UserRole
    db, reg = g["db"], g["uk_reg"]
    second = User(email="fa2@example.com", hashed_password="x", role=UserRole.FINANCE_APPROVER, organization_id=g["org"].id,
                  first_name="Second", last_name="Approver", is_active=True, is_verified=True)
    db.add(second)
    db.commit()
    assert _check(client_for(g["checker"]), reg).json()["check_state"] == "pending"
    url = f"/api/v1/approvals/registration/{reg.id}/approve"
    assert client_for(g["checker"]).post(url, json={"reason": WHY}).status_code in (400, 403)
    db.refresh(reg)
    assert reg.check_state == "pending"
    assert client_for(second).post(url, json={"reason": WHY}).status_code == 200


def test_245_a_number_that_is_not_valid_is_recorded_as_such(g, client_for):
    assert _check(client_for(g["admin"]), g["uk_reg"], result="not_valid", name="").status_code == 200
    inbox.decide(g["db"], g["org"].id, g["checker"], "registration", g["uk_reg"].id, approve=True, reason=WHY)
    g["db"].refresh(g["uk_reg"])
    assert g["uk_reg"].verification_status.name == "NOT_VALID"
