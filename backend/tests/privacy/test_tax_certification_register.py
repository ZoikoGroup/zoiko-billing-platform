"""P0-10: certification register, six capability flags default OFF, G1-G8 gates
with evidence and expiry, release signatory signs only assigned gates.

Doc 03 rule: any FAIL, BLOCKED, NOT RUN or expired approval = NO-GO for that
scope only."""
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole
from app.modules.tax import certification_service as cs
from app.modules.tax.certification_models import (
    CapabilityFlag,
    ReleaseGate,
    ScopeState,
    TaxCertificationGate,
    TaxCertificationScope,
)
from tests.privacy.conftest import make_super_admin

B = "/api/v1/super-admin/tax-certification"
ALL = [g.name for g in ReleaseGate]


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


_SELLER = {}


@pytest.fixture(autouse=True)
def _seller_entity(db_session):
    """R2-16: a scope needs a real seller legal entity (seller_entity_id is required)."""
    from app.modules.tax.legal_entity_service import LegalEntityService
    from tests.conftest import make_organization

    org = make_organization(db_session, code="CERTREG", name="Cert Register Org")
    entity = LegalEntityService(db_session).create_entity(org.id, None, entity_code="CR1", legal_name="Cert Reg Ltd")
    db_session.commit()
    _SELLER["id"] = entity.id
    yield
    _SELLER.clear()


@pytest.fixture()
def people(db_session):
    p = {"admin": make_super_admin(db_session, "adm@cert.example", PlatformRole.PLATFORM_ADMINISTRATOR)}
    for i, name in enumerate(("a", "b", "c")):
        p[name] = make_super_admin(db_session, f"sig{name}@cert.example", PlatformRole.RELEASE_SIGNATORY)
    p["pub"] = make_super_admin(db_session, "pub@cert.example", PlatformRole.TAX_PUBLISHER)
    p["aud"] = make_super_admin(db_session, "aud@cert.example", PlatformRole.AUDITOR)
    # a: G1-G7 (all the working gates); b: G8 only; c: nothing assigned.
    cs.set_signatory_gates(db_session, p["admin"], p["a"], ALL[:7])
    cs.set_signatory_gates(db_session, p["admin"], p["b"], ["G8"])
    return p


def scope_body(**kw):
    body = dict(title="UK VAT B2B services", seller_ref="GB-FIXTURE-1234", registration_ref="GB123456789",
                seller_entity_id=_SELLER.get("id"),
                jurisdiction_code="GB", scenario="b2c_services", tax_route="native_rule_pack", payment_model="none",
                pack_version="gb-vat-v1")
    body.update(kw)
    return body


def new_scope(client, **kw):
    r = client.post(f"{B}/scopes", json=scope_body(**kw))
    assert r.status_code == 201, r.text
    return r.json()


def sign(client, scope_id, gate, result="PASS", **kw):
    body = {"result": result, "evidence_ref": f"EV-{gate}"} if result == "PASS" else {"result": result}
    body.update(kw)
    return client.post(f"{B}/scopes/{scope_id}/gates/{gate}/sign", json=body)


def clear_all(client_for, p, scope_id):
    for g in ALL[:7]:
        assert sign(client_for(p["a"]), scope_id, g).status_code == 200, g
    assert sign(client_for(p["b"]), scope_id, "G8").status_code == 200


def to_certified(client_for, p, scope_id):
    c = client_for(p["a"])
    for state in ("BUILD_READY", "TESTED", "CERTIFIED"):
        r = c.post(f"{B}/scopes/{scope_id}/transition", json={"to_state": state})
        assert r.status_code == 200, r.text


# ── defaults ────────────────────────────────────────────────────────────

def test_a_new_scope_has_every_flag_off_every_gate_not_run_and_masked_refs(db_session, client_for, people):
    s = new_scope(client_for(people["a"]))
    assert s["state"] == "INVENTORY" and s["decision"] == "NO_GO"
    assert s["flags"] == {f.name: False for f in CapabilityFlag} and len(s["flags"]) == 6
    assert {g["gate"]: g["result"] for g in s["gates"]} == {g: "NOT_RUN" for g in ALL}
    assert "GB-FIXTURE" not in str(s) and "123456789" not in str(s) and s["registration_ref"].endswith("6789")
    dup = client_for(people["a"]).post(f"{B}/scopes", json=scope_body())
    assert dup.status_code == 400                                      # same scope key


# ── who may do what ─────────────────────────────────────────────────────

def test_publisher_and_auditor_are_read_only_and_signatory_signs_only_assigned_gates(db_session, client_for, people):
    s = new_scope(client_for(people["a"]))
    sid = s["id"]
    for who in ("pub", "aud"):
        c = client_for(people[who])
        assert c.get(f"{B}/scopes").status_code == 200 and c.get(f"{B}/scopes/{sid}").status_code == 200
        assert c.post(f"{B}/scopes", json=scope_body(title="x y z")).status_code == 403
        assert sign(c, sid, "G1").status_code == 403
        assert c.post(f"{B}/scopes/{sid}/transition", json={"to_state": "BUILD_READY"}).status_code == 403
        assert c.post(f"{B}/scopes/{sid}/flags/PAYMENTS", json={"enabled": False}).status_code == 403
    # a platform administrator holds no tax certification access at all
    c = client_for(people["admin"])
    assert c.get(f"{B}/scopes").status_code == 403
    # G8 is not assigned to a; G1 is not assigned to b; c has nothing
    assert sign(client_for(people["a"]), sid, "G8").status_code == 403
    assert sign(client_for(people["b"]), sid, "G1").status_code == 403
    assert sign(client_for(people["c"]), sid, "G1").status_code == 403
    assert sign(client_for(people["a"]), sid, "G1").status_code == 200
    mine = client_for(people["a"]).get(f"{B}/scopes/{sid}").json()
    assert [g["gate"] for g in mine["gates"] if g["can_sign"]] == ALL[:7]


def test_only_a_platform_administrator_assigns_gates_and_only_to_signatories(db_session, client_for, people):
    c = client_for(people["a"])
    assert c.put(f"{B}/signatories/{people['c'].id}/gates", json={"gates": ["G1"]}).status_code == 403
    admin = client_for(people["admin"])
    assert admin.put(f"{B}/signatories/{people['pub'].id}/gates", json={"gates": ["G1"]}).status_code == 400
    assert admin.put(f"{B}/signatories/{people['c'].id}/gates", json={"gates": ["G9"]}).status_code == 400
    ok = admin.put(f"{B}/signatories/{people['c'].id}/gates", json={"gates": ["G2", "G5"]})
    assert ok.status_code == 200 and ok.json()["gates"] == ["G2", "G5"]


# ── gate rules ──────────────────────────────────────────────────────────

def test_gate_decisions_need_evidence_rationale_or_notes_and_a_sane_expiry(db_session, client_for, people):
    sid = new_scope(client_for(people["a"]))["id"]
    c = client_for(people["a"])
    assert sign(c, sid, "G1", result="PASS", evidence_ref=" ").status_code == 400       # no evidence
    assert sign(c, sid, "G7", result="NOT_APPLICABLE").status_code == 400               # no rationale
    assert sign(c, sid, "G7", result="NOT_APPLICABLE", na_rationale="short").status_code == 400
    assert sign(c, sid, "G7", result="FAIL").status_code == 400                           # no note
    assert sign(c, sid, "G1", result="NOT_RUN").status_code == 400
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    far = (datetime.now(timezone.utc) + timedelta(days=500)).isoformat()
    assert sign(c, sid, "G1", expires_at=past).status_code == 400
    assert sign(c, sid, "G1", expires_at=far).status_code == 400
    ok = sign(c, sid, "G7", result="NOT_APPLICABLE", na_rationale="No vendor dependency: native rule pack only.")
    assert ok.status_code == 200
    g7 = next(g for g in ok.json()["gates"] if g["gate"] == "G7")
    assert g7["clears"] and g7["expires_at"] and g7["signed_by"] == people["a"].id


def test_g8_is_signed_by_a_different_person_from_every_other_gate(db_session, client_for, people):
    admin = people["admin"]
    cs.set_signatory_gates(db_session, admin, people["a"], ALL)             # a can sign everything
    sid = new_scope(client_for(people["a"]))["id"]
    assert sign(client_for(people["a"]), sid, "G1").status_code == 200
    r = sign(client_for(people["a"]), sid, "G8")
    assert r.status_code == 403 and "different person" in r.text
    assert sign(client_for(people["b"]), sid, "G8").status_code == 200
    again = sign(client_for(people["a"]), sid, "G2")                         # a cannot sign another gate after b's G8?
    assert again.status_code == 200                                          # b signed G8, a is not G8's signer


# ── NO-GO, expiry, isolation ────────────────────────────────────────────

def test_all_eight_gates_make_the_scope_go_and_any_failure_is_no_go(db_session, client_for, people):
    sid = new_scope(client_for(people["a"]))["id"]
    clear_all(client_for, people, sid)
    s = client_for(people["a"]).get(f"{B}/scopes/{sid}").json()
    assert s["decision"] == "GO" and s["blocking"] == {}
    r = sign(client_for(people["a"]), sid, "G5", result="FAIL", notes="tenant isolation test failed")
    assert r.json()["decision"] == "NO_GO" and r.json()["blocking"] == {"G5": "FAIL"}
    r = sign(client_for(people["a"]), sid, "G5", result="BLOCKED", notes="awaiting pen test")
    assert r.json()["blocking"] == {"G5": "BLOCKED"}


def test_an_expired_approval_blocks_and_one_blocked_scope_does_not_block_another(db_session, client_for, people):
    a = new_scope(client_for(people["a"]))["id"]
    b = new_scope(client_for(people["a"]), jurisdiction_code="AU", title="AU GST B2B", pack_version="au-gst-v1")["id"]
    clear_all(client_for, people, a)
    clear_all(client_for, people, b)
    db_session.query(TaxCertificationGate).filter(TaxCertificationGate.scope_id == a,
                                                  TaxCertificationGate.gate == ReleaseGate.G3).update(
        {"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)})
    db_session.commit()
    va = client_for(people["pub"]).get(f"{B}/scopes/{a}").json()
    vb = client_for(people["pub"]).get(f"{B}/scopes/{b}").json()
    assert va["decision"] == "NO_GO" and va["blocking"] == {"G3": "EXPIRED APPROVAL"}
    assert vb["decision"] == "GO"                                              # the other scope is untouched
    assert [g["expired"] for g in va["gates"] if g["gate"] == "G3"] == [True]


# ── flags ───────────────────────────────────────────────────────────────

def test_a_flag_cannot_turn_on_without_every_gate_signed_and_a_certified_state(db_session, client_for, people):
    sid = new_scope(client_for(people["a"]))["id"]
    g8 = client_for(people["b"])
    r = g8.post(f"{B}/scopes/{sid}/flags/PAYMENTS", json={"enabled": True})
    assert r.status_code == 400 and "NO-GO" in r.text and "every gate is signed" in r.text
    for g in ALL[:7]:
        sign(client_for(people["a"]), sid, g)
    assert client_for(people["b"]).post(f"{B}/scopes/{sid}/flags/PAYMENTS", json={"enabled": True}).status_code == 400
    sign(client_for(people["b"]), sid, "G8")                                  # all gates clear, state INVENTORY
    r = client_for(people["b"]).post(f"{B}/scopes/{sid}/flags/PAYMENTS", json={"enabled": True})
    assert r.status_code == 400 and "CERTIFIED" in r.text
    to_certified(client_for, people, sid)
    # only the G8 signatory switches flags
    assert client_for(people["a"]).post(f"{B}/scopes/{sid}/flags/PAYMENTS", json={"enabled": True}).status_code == 403
    r = client_for(people["b"]).post(f"{B}/scopes/{sid}/flags/PAYMENTS", json={"enabled": True})
    assert r.status_code == 200 and r.json()["effective_flags"]["PAYMENTS"] is True
    assert r.json()["flags"]["TAX_NATIVE"] is False


def test_one_tax_engine_per_scope_and_turning_off_is_always_allowed(db_session, client_for, people):
    sid = new_scope(client_for(people["a"]))["id"]
    clear_all(client_for, people, sid)
    to_certified(client_for, people, sid)
    g8 = client_for(people["b"])
    assert g8.post(f"{B}/scopes/{sid}/flags/TAX_NATIVE", json={"enabled": True}).status_code == 200
    r = g8.post(f"{B}/scopes/{sid}/flags/TAX_PROVIDER", json={"enabled": True})
    assert r.status_code == 400 and "One tax engine" in r.text
    assert g8.post(f"{B}/scopes/{sid}/flags/TAX_NATIVE", json={"enabled": False}).status_code == 200
    assert g8.post(f"{B}/scopes/{sid}/flags/TAX_PROVIDER", json={"enabled": True}).status_code == 200
    assert g8.post(f"{B}/scopes/{sid}/flags/NOT_A_FLAG", json={"enabled": True}).status_code == 400


def test_an_expiry_or_failure_switches_the_effective_flag_off_at_once(db_session, client_for, people):
    sid = new_scope(client_for(people["a"]))["id"]
    clear_all(client_for, people, sid)
    to_certified(client_for, people, sid)
    client_for(people["b"]).post(f"{B}/scopes/{sid}/flags/PAYMENTS", json={"enabled": True})
    scope = db_session.get(TaxCertificationScope, sid)
    assert cs.flag_enabled(db_session, sid, CapabilityFlag.PAYMENTS) is True
    db_session.query(TaxCertificationGate).filter(TaxCertificationGate.scope_id == sid,
                                                  TaxCertificationGate.gate == ReleaseGate.G6).update(
        {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)})
    db_session.commit()
    db_session.refresh(scope)
    assert cs.flag_enabled(db_session, sid, CapabilityFlag.PAYMENTS) is False        # stored True, effective False
    assert scope.flag_payments is True
    assert cs.flag_enabled(db_session, 9999, CapabilityFlag.PAYMENTS) is False        # unknown scope: closed


# ── states ──────────────────────────────────────────────────────────────

def test_states_follow_one_ladder_and_certified_needs_go(db_session, client_for, people):
    sid = new_scope(client_for(people["a"]))["id"]
    c = client_for(people["a"])
    assert c.post(f"{B}/scopes/{sid}/transition", json={"to_state": "LIVE"}).status_code == 400   # skipping
    for state in ("BUILD_READY", "TESTED"):
        assert c.post(f"{B}/scopes/{sid}/transition", json={"to_state": state}).status_code == 200
    r = c.post(f"{B}/scopes/{sid}/transition", json={"to_state": "CERTIFIED"})
    assert r.status_code == 400 and "NO-GO" in r.text                      # gates not signed
    clear_all(client_for, people, sid)
    assert c.post(f"{B}/scopes/{sid}/transition", json={"to_state": "CERTIFIED"}).status_code == 200
    assert c.post(f"{B}/scopes/{sid}/transition", json={"to_state": "SUSPENDED"}).status_code == 400  # not live yet
    for state in ("PILOT_LIVE", "LIVE"):
        assert c.post(f"{B}/scopes/{sid}/transition", json={"to_state": state}).status_code == 200


def test_block_suspend_restore_and_flags_drop(db_session, client_for, people):
    sid = new_scope(client_for(people["a"]))["id"]
    clear_all(client_for, people, sid)
    to_certified(client_for, people, sid)
    client_for(people["b"]).post(f"{B}/scopes/{sid}/flags/REPORTING", json={"enabled": True})
    c = client_for(people["a"])
    assert c.post(f"{B}/scopes/{sid}/transition", json={"to_state": "BLOCKED"}).status_code == 400   # reason needed
    r = c.post(f"{B}/scopes/{sid}/transition", json={"to_state": "BLOCKED", "reason": "authority query open"})
    assert r.status_code == 200 and r.json()["state"] == "BLOCKED" and r.json()["doc01_state"] == "BLOCKED"
    assert r.json()["flags"]["REPORTING"] is False
    assert c.post(f"{B}/scopes/{sid}/transition", json={"to_state": "LIVE"}).status_code == 400
    assert c.post(f"{B}/scopes/{sid}/transition", json={"to_state": "CERTIFIED"}).json()["state"] == "CERTIFIED"


def test_a_material_change_reopens_every_approval_and_turns_flags_off(db_session, client_for, people):
    sid = new_scope(client_for(people["a"]))["id"]
    clear_all(client_for, people, sid)
    to_certified(client_for, people, sid)
    client_for(people["b"]).post(f"{B}/scopes/{sid}/flags/PAYMENTS", json={"enabled": True})
    c = client_for(people["a"])
    assert c.post(f"{B}/scopes/{sid}/reopen", json={"reason": ""}).status_code == 422
    r = c.post(f"{B}/scopes/{sid}/reopen", json={"reason": "new pack version"})
    body = r.json()
    assert body["state"] == "BUILD_READY" and body["decision"] == "NO_GO" and not any(body["flags"].values())
    assert all(g["result"] == "NOT_RUN" for g in body["gates"])
    assert any(h["kind"] == "reopen" for h in body["history"])                      # history preserved


def test_register_changes_are_audited_on_the_platform_trail(db_session, client_for, people):
    from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog

    sid = new_scope(client_for(people["a"]))["id"]
    sign(client_for(people["a"]), sid, "G1")
    kinds = [a.entity_type for a in db_session.query(PlatformAuditLog).filter(
        PlatformAuditLog.action == PlatformAuditAction.TAX_CERTIFICATION_CHANGE)]
    assert kinds.count("tax_certification_scope") == 2 and "release_signatory" in kinds
