"""Item 234 (30 Dec 2026): provider connections, test runs, corrections of old records and tax locations set by hand are decided
in the Approvals inbox. Each decision runs in its own service, so the tests check that every old rule still refuses."""
from datetime import timedelta

import pyotp
import pytest

from app.core.mfa_crypto import encrypt_secret
from app.modules.auth.models import SuperAdminMFA, UserRole
from app.modules.billing.models import CreditNote, CreditNoteStatus
from app.modules.tax import approval_fallback, connection_service as conn_mod, finance_approvals_inbox as inbox
from app.modules.tax.address_resolver import ADDRESS_RESOLVERS, ManualResolutionService, latest_resolution
from app.modules.tax.connection_service import ProviderConnectionService
from app.modules.tax.enums import EntityTaxRegime, ProviderEnvironment
from app.modules.tax.provider_contract import ProviderMode
from app.modules.tax.remediation_service import RemediationService
from app.modules.tax.shadow_service import ShadowEnrolmentService
from tests.conftest import make_organization
from tests.privacy.test_tax_phase3a_reports_access import _tenant_user
from tests.privacy.test_tax_phase7_remediation import on, t  # noqa: F401  (fixtures)
from tests.test_tax_phase3a_governed import build_world
from tests.test_tax_phase4c_us import COUNTY, D2, STATE, build_us, buyer

A = "/api/v1/approvals"
WHY = "checked against the contract"
PDF = b"%PDF-1.7\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"


@pytest.fixture()
def w(db_session, monkeypatch):
    from datetime import datetime, timezone

    start, calls = datetime.now(timezone.utc), iter(range(1, 1_000_000))
    monkeypatch.setattr(conn_mod, "_now", lambda: start + timedelta(seconds=next(calls)))      # coarse Windows clock, see phase 5c3
    w = build_world(db_session, org_code="I234")
    secret = pyotp.random_base32()
    db_session.add(SuperAdminMFA(user_id=w["checker"].id, secret_encrypted=encrypt_secret(secret), is_enabled=True))
    w["admin"] = _tenant_user(db_session, w["org"], UserRole.ORG_ADMIN, "admin@i234.example")
    db_session.commit()
    w["totp"], w["svc"] = pyotp.TOTP(secret), ProviderConnectionService(db_session)
    return w


def _items(client, *types):
    return [i for i in client.get(A).json()["items"] if i["type"] in types]


def _post(client, item, verb="approve", **body):
    return client.post(f"{A}/{item['type']}/{item['id']}/{verb}", json={"reason": WHY, "version": item.get("version"), **body})


def _decided(client, *types):
    return [(i["type"], i["status"], i["decided_by"], i["decision_reason"]) for i in client.get(f"{A}/history").json()["items"]
            if i["type"] in types]


# ── tax provider connections: new, change of mode, resume ────────────────────────────────────────────────────────

def test_a_new_connection_is_decided_in_the_inbox(w, client_for):
    row = w["svc"].propose(w["org"].id, w["admin"].id, seller_entity_id=w["entity"].id, provider_name="fake-provider",
                           environment=ProviderEnvironment.SANDBOX, mode=ProviderMode.ESTIMATE_ONLY)
    fa = client_for(w["checker"])
    item, = _items(fa, "provider_connection")
    assert item["can_decide"] and not item["needs_mfa"] and item["link"] == "/billing/tax/governance/providers"
    assert {d["field"]: d["new"] for d in item["diff"]} == {"Environment": "Test", "Mode": "Estimates only (nothing is recorded)"}
    assert _post(client_for(w["admin"]), item).status_code == 403                                  # an Org Admin never decides it
    assert _post(client_for(w["checker"]), item).status_code == 200
    w["db"].refresh(row)
    assert (row.status.name, row.approved_by, row.decision_reason) == ("APPROVED", w["checker"].id, WHY)
    assert _post(client_for(w["checker"]), item).status_code == 409                                # already decided
    assert ("provider_connection", "approved", w["checker"].full_name or w["checker"].email, WHY) in _decided(
        client_for(w["checker"]), "provider_connection")


def test_a_change_of_mode_still_needs_the_code_and_another_person(w, client_for):
    conn, org = w["connection"], w["org"].id
    w["svc"].request_mode_change(org, w["maker"].id, conn.id, ProviderMode.ESTIMATE_ONLY, "pause for the pilot")
    fa = client_for(w["checker"])
    item, = _items(fa, "provider_mode_change")
    assert item["needs_mfa"] is True and {"field": "Reason given", "old": None, "new": "pause for the pilot"} in item["diff"]
    assert _post(fa, item).json()["error"] == "TAX_REGISTRY_STEP_UP_REQUIRED"                       # no code
    assert _post(fa, item, code="000000").status_code in (400, 401, 403)                            # a wrong code
    w["db"].refresh(conn)
    assert conn.mode == "COMMIT" and conn.mode_change_to == "ESTIMATE_ONLY"                         # nothing changed
    assert _post(fa, item, code=w["totp"].now()).status_code == 200
    w["db"].refresh(conn)
    assert (conn.mode, conn.mode_changed_by, conn.mode_change_to) == ("ESTIMATE_ONLY", w["checker"].id, None)
    decided = [i for i in fa.get(f"{A}/history").json()["items"] if i["type"] == "provider_mode_change"]
    assert [(i["status"], i["created_by_id"], i["decision_reason"]) for i in decided] == [("approved", w["maker"].id, WHY)]


def test_the_one_who_asked_for_the_mode_is_refused_before_a_code_is_used(w, client_for, monkeypatch):
    from app.modules.tax import tenant_step_up

    w["svc"].request_mode_change(w["org"].id, w["checker"].id, w["connection"].id, ProviderMode.ESTIMATE_ONLY, "pause")
    monkeypatch.setattr(tenant_step_up, "require_tenant_tax_step_up", lambda *a, **k: pytest.fail("the code was read first"))
    fa = client_for(w["checker"])
    item, = _items(fa, "provider_mode_change")
    assert item["can_decide"] is False and "different Finance Approver" in item["cannot_decide_reason"]
    assert _post(fa, item, code=w["totp"].now()).status_code == 403


def test_no_code_is_asked_for_when_the_server_would_not_check_one(w, client_for, monkeypatch):
    from app.config import settings

    w["svc"].request_mode_change(w["org"].id, w["maker"].id, w["connection"].id, ProviderMode.ESTIMATE_ONLY, "pause")
    monkeypatch.setattr(settings, "TENANT_MFA_ENABLED", False)
    assert _items(client_for(w["checker"]), "provider_mode_change")[0]["needs_mfa"] is False


def test_a_suspended_connection_is_used_again_only_after_the_inbox_says_so(w, client_for):
    conn, svc, org = w["connection"], w["svc"], w["org"].id
    svc.revoke_credentials(org, w["maker"].id, conn.id, "the key was shared by mistake")
    svc.set_credentials(org, w["maker"].id, conn.id, "a-new-sandbox-credential-5678")
    svc.request_resume(org, w["maker"].id, conn.id)
    fa = client_for(w["checker"])
    item, = _items(fa, "provider_resume")
    assert _post(fa, item, "reject").status_code == 200
    w["db"].refresh(conn)
    assert conn.status.name == "SUSPENDED" and _items(fa, "provider_resume") == []
    svc.request_resume(org, w["maker"].id, conn.id)
    assert _post(fa, _items(fa, "provider_resume")[0]).status_code == 200
    w["db"].refresh(conn)
    assert conn.status.name == "APPROVED"
    assert [d[1] for d in _decided(fa, "provider_resume")] == ["approved", "rejected"]              # newest first, one line each


# ── a test run next to manual tax ────────────────────────────────────────────────────────────────────────────────

def test_a_test_run_is_decided_in_the_inbox_and_is_in_my_actions(w, client_for):
    w["entity"].tax_regime = EntityTaxRegime.LEGACY_MANUAL
    w["db"].commit()
    svc = ShadowEnrolmentService(w["db"])
    run = svc.propose(w["org"].id, w["admin"].id, w["entity"].id, "rehearse automatic tax")
    fa = client_for(w["checker"])
    item, = _items(fa, "shadow_run")
    assert f"shadow_run:{run.id}" in {r["key"] for r in fa.get("/api/v1/my-actions").json()["items"]}
    assert _post(client_for(w["admin"]), item).status_code == 403
    assert _post(client_for(w["checker"]), item, "reject", reason=None).status_code in (400, 422)    # a rejection says why
    assert _post(client_for(w["checker"]), item, "reject").status_code == 200
    again = svc.propose(w["org"].id, w["admin"].id, w["entity"].id, "second try")
    assert _post(client_for(w["checker"]), {"type": "shadow_run", "id": again.id}).status_code == 200
    w["db"].refresh(again)
    assert again.status.name == "APPROVED" and again.approved_by == w["checker"].id
    assert [d[1] for d in _decided(client_for(w["checker"]), "shadow_run")] == ["approved", "rejected"]


# ── corrections of old records ───────────────────────────────────────────────────────────────────────────────────

def test_a_correction_runs_once_and_its_credit_notes_are_still_approved_one_by_one(db_session, t, on, client_for):  # noqa: F811
    org, ids = t["org"].id, [t["invoices"][0].id, t["invoices"][1].id]
    batch = RemediationService(db_session).propose(org, t["admin"].id, "OVERCOLLECTION_CREDIT", ids, "tax charged too much")
    fa = client_for(t["finance"])
    item, = _items(fa, "remediation_batch")
    assert {"field": "Invoices (2)", "old": None, "new": "R-0, R-1"} in item["diff"]
    assert _post(client_for(t["admin"]), item).status_code == 403
    assert db_session.query(CreditNote).count() == 0
    assert _post(client_for(t["finance"]), item).status_code == 200
    notes = db_session.query(CreditNote).filter(CreditNote.invoice_id.in_(ids)).all()
    assert len(notes) == 2 and all(n.status == CreditNoteStatus.DRAFT for n in notes)              # nothing is approved in advance
    assert _post(client_for(t["finance"]), item).status_code == 409 and db_session.query(CreditNote).count() == 2
    db_session.refresh(batch)
    assert batch.evidence_sha256
    assert [d[1] for d in _decided(client_for(t["finance"]), "remediation_batch")] == ["approved"]


def test_a_correction_that_was_switched_off_meanwhile_is_not_run(db_session, t, on, client_for, monkeypatch):  # noqa: F811
    from app.config import settings

    RemediationService(db_session).propose(t["org"].id, t["admin"].id, "DUPLICATE_ROWS", [t["invoices"][0].id], "one line twice")
    monkeypatch.setattr(settings, "TAX_REMEDIATION_DUPLICATES_ORGS", "")
    fa = client_for(t["finance"])
    item, = _items(fa, "remediation_batch")
    refused = _post(fa, item)
    assert refused.status_code == 403 and "turned off" in refused.text and _items(fa, "remediation_batch")


# ── a tax location set by hand ───────────────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def us(db_session):
    world = build_us(db_session, code="I234US")
    world["admin"] = _tenant_user(db_session, world["org"], UserRole.ORG_ADMIN, "admin@i234us.example")
    yield world
    ADDRESS_RESOLVERS.clear()


def test_a_tax_location_needs_its_evidence_and_shows_it(us, client_for):
    db, org = us["db"], us["org"].id
    customer, address = buyer(us, "5 Split Rd")
    svc = ManualResolutionService(db)
    row = svc.propose(org, us["maker"].id, customer.id, address.id, jurisdiction_codes=["US", STATE, COUNTY, D2],
                      reason="The county map puts the unit in the second district.")
    fa = client_for(us["checker"])
    first, = _items(fa, "manual_resolution")
    assert "not attached yet" in first["warning"] and "evidence_url" not in first and first["reason_min"] == 10
    assert "5 Split Rd" in first["summary"] and first["customer"]["id"] == customer.id
    assert _post(fa, first).status_code == 400 and latest_resolution(db, org, address.id).status != "RESOLVED"
    svc.attach_evidence(org, us["maker"].id, row.id, content=PDF, media_type="application/pdf", filename="county-map.pdf")
    assert _post(fa, first).json()["error"] == "APPROVAL_CHANGED"                                  # the approver sees the document first
    item, = _items(fa, "manual_resolution")
    assert "warning" not in item and {"field": "Evidence document", "old": None, "new": "county-map.pdf"} in item["diff"]
    assert fa.get(item["evidence_url"]).content == PDF
    assert _post(fa, item, reason="ok").status_code == 400                                         # at least 10 characters
    assert _post(fa, item).status_code == 200
    assert latest_resolution(db, org, address.id).status == "RESOLVED"
    assert _decided(fa, "manual_resolution")[0][:2] == ("manual_resolution", "approved")


# ── for all of them ──────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def waiting(w):
    """One of each that fits in one organization, all asked for by the person who is a Finance Approver now."""
    db, org, maker = w["db"], w["org"].id, w["checker"].id
    conn = w["svc"].propose(org, maker, seller_entity_id=w["entity"].id, provider_name="fake-provider",
                            environment=ProviderEnvironment.SANDBOX, mode=ProviderMode.ESTIMATE_ONLY)
    w["svc"].request_mode_change(org, maker, w["connection"].id, ProviderMode.ESTIMATE_ONLY, "pause")
    w["entity"].tax_regime = EntityTaxRegime.LEGACY_MANUAL
    db.commit()
    run = ShadowEnrolmentService(db).propose(org, maker, w["entity"].id, "rehearse")
    return [("provider_connection", conn.id), ("provider_mode_change", w["connection"].id), ("shadow_run", run.id)]


def test_nobody_decides_what_they_asked_for(w, waiting, client_for):
    fa = client_for(w["checker"])
    for type_, id_ in waiting:
        for verb in ("approve", "reject"):
            assert _post(fa, {"type": type_, "id": id_}, verb, code=w["totp"].now()).status_code == 403, (type_, verb)
    assert len(_items(fa, *[t for t, _ in waiting])) == 3


def test_another_organization_never_sees_or_decides_them(w, waiting, client_for, db_session):
    other = make_organization(db_session, code="I234X", name="Other Org")
    stranger = client_for(_tenant_user(db_session, other, UserRole.FINANCE_APPROVER, "fa@i234x.example"))
    assert stranger.get(A).json()["items"] == [] and stranger.get(f"{A}/history").json()["items"] == []
    for type_, id_ in waiting:
        assert _post(stranger, {"type": type_, "id": id_}).status_code == 404, type_


def test_without_a_finance_approver_nobody_else_takes_over(w, waiting, client_for):
    """These four were never open to the Org Admin fallback, and still aren't: the row says what to do."""
    w["checker"].is_active = False
    w["db"].commit()
    admin = client_for(w["admin"])
    for type_, id_ in waiting:
        assert type_ not in approval_fallback.FALLBACK_TYPES
        assert _post(admin, {"type": type_, "id": id_}).status_code == 403
    assert all(i["waits_for"]["nobody"] and "Add a Finance Approver" in i["waits_for"]["advice"] for i in _items(admin, *[t for t, _ in waiting]))


def test_the_total_counts_them_and_the_separate_count_is_gone(w, waiting, client_for):
    admin = client_for(w["admin"])
    page = admin.get(A).json()
    assert "other_tax_approvals" not in page and page["counts"]["tax"] == 3 == page["counts"]["total"]
    assert not hasattr(inbox, "other_tax_approvals")
