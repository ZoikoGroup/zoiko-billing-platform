"""ROLE_ALIGNMENT_MODE (decisions of 15 Dec 2026): off = today, audit = today + would-refuse counts, enforce = aligned rule.
Every allowed and refused role is covered for each rule, plus the wiring of every in-scope route."""
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.database as app_database
from app.config import Settings, settings
from app.core.dependencies import get_current_user
from app.core.role_alignment import RoleAlignmentEvent, aligned_gate, org_admin_only, org_admin_or_finance
from app.database import Base
from app.modules.organizations.models import Organization
from app.modules.super_admin.role_alignment_router import would_refuse

ROLES = ["org_admin", "billing_admin", "finance_approver", "auditor"]


def _client(gate, role, org_id=1):
    app = FastAPI()

    @app.get("/probe", dependencies=[Depends(gate)])
    def probe():
        return {"ok": True}

    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role=role, organization_id=org_id, id=7)
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture()
def event_db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(app_database, "SessionLocal", factory)
    session = factory()
    yield session
    session.close()
    engine.dispose()


def _mode(monkeypatch, mode):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", mode)


def test_default_mode_is_off():
    assert Settings.model_fields["ROLE_ALIGNMENT_MODE"].default == "off"


# ── Org Admin only (Stripe connect, provider credentials, webhook replay, registrations, activations, hard delete) ──

@pytest.mark.parametrize("role,expected", [("org_admin", 200), ("billing_admin", 200), ("finance_approver", 403), ("auditor", 403)])
def test_off_mode_org_admin_rule_is_todays_behaviour(monkeypatch, event_db, role, expected):
    _mode(monkeypatch, "off")
    assert _client(org_admin_only("t.org"), role).get("/probe").status_code == expected
    assert event_db.query(RoleAlignmentEvent).count() == 0          # off records nothing


@pytest.mark.parametrize("role,expected", [("org_admin", 200), ("billing_admin", 200), ("finance_approver", 403), ("auditor", 403)])
def test_audit_mode_changes_no_answer_and_counts_only_would_refuse(monkeypatch, event_db, role, expected):
    _mode(monkeypatch, "audit")
    assert _client(org_admin_only("t.org"), role).get("/probe").status_code == expected
    rows = event_db.query(RoleAlignmentEvent).all()
    if role == "billing_admin":                                     # allowed today, would be refused
        assert [(r.action, r.role, r.would_refuse_count) for r in rows] == [("t.org", "billing_admin", 1)]
    else:                                                           # allowed and aligned, or refused already: nothing counted
        assert rows == []


@pytest.mark.parametrize("role,expected", [("org_admin", 200), ("billing_admin", 403), ("finance_approver", 403), ("auditor", 403)])
def test_enforce_mode_org_admin_rule(monkeypatch, event_db, role, expected):
    _mode(monkeypatch, "enforce")
    r = _client(org_admin_only("t.org"), role).get("/probe")
    assert r.status_code == expected
    if expected == 403:
        assert "organization admin" in r.text.lower()


# ── Org Admin + Finance Approver (accounting export, payout reconciliation) ──

@pytest.mark.parametrize("mode,role,expected", [
    # Finance Approver has had access since 15 Dec in every mode (it only adds access); Billing Admin loses it on enforce.
    ("off", "org_admin", 200), ("off", "billing_admin", 200), ("off", "finance_approver", 200), ("off", "auditor", 403),
    ("audit", "org_admin", 200), ("audit", "billing_admin", 200), ("audit", "finance_approver", 200), ("audit", "auditor", 403),
    ("enforce", "org_admin", 200), ("enforce", "billing_admin", 403), ("enforce", "finance_approver", 200), ("enforce", "auditor", 403),
])
def test_org_admin_or_finance_rule_all_roles_all_modes(monkeypatch, event_db, mode, role, expected):
    _mode(monkeypatch, mode)
    assert _client(org_admin_or_finance("t.fin"), role).get("/probe").status_code == expected


def test_audit_counts_accumulate_per_tenant_action_role(monkeypatch, event_db):
    _mode(monkeypatch, "audit")
    for _ in range(3):
        _client(org_admin_only("t.org"), "billing_admin", org_id=5).get("/probe")
    _client(org_admin_only("t.org"), "billing_admin", org_id=6).get("/probe")
    got = sorted((r.organization_id, r.action, r.role, r.would_refuse_count) for r in event_db.query(RoleAlignmentEvent).all())
    assert got == [(5, "t.org", "billing_admin", 3), (6, "t.org", "billing_admin", 1)]


def test_a_failure_to_count_never_blocks_the_request(monkeypatch):
    _mode(monkeypatch, "audit")
    monkeypatch.setattr(app_database, "SessionLocal", lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert _client(org_admin_only("t.org"), "billing_admin").get("/probe").status_code == 200


def test_unknown_mode_falls_back_to_off(monkeypatch, event_db):
    _mode(monkeypatch, "banana")
    assert _client(org_admin_only("t.org"), "billing_admin").get("/probe").status_code == 200
    assert event_db.query(RoleAlignmentEvent).count() == 0


# ── The Super Admin report ──

def test_report_lists_counts_per_tenant_and_action(monkeypatch, event_db):
    _mode(monkeypatch, "audit")
    org = Organization(organization_name="Acme", organization_code="ACME")
    event_db.add(org); event_db.commit()
    for _ in range(2):
        _client(org_admin_only("stripe_connect.manage"), "billing_admin", org_id=org.id).get("/probe")
    _client(org_admin_or_finance("accounting_export.use"), "billing_admin", org_id=org.id).get("/probe")
    out = would_refuse(days=30, db=event_db)
    assert out["mode"] == "audit"
    assert {(i["organization"], i["action"], i["role"], i["would_refuse"]) for i in out["items"]} == {
        ("Acme", "stripe_connect.manage", "billing_admin", 2), ("Acme", "accounting_export.use", "billing_admin", 1)}
    assert {t["action"]: t["would_refuse"] for t in out["totals_by_action"]} == {"stripe_connect.manage": 2, "accounting_export.use": 1}
    assert all(set(i) <= {"organization_id", "organization", "organization_code", "action", "action_label", "role", "would_refuse", "kind", "last_seen"} for i in out["items"])


# ── Wiring: every in-scope route carries the gate with the agreed action ──

EXPECTED = {
    ("POST", "/stripe/connect/onboarding-url"): "stripe_connect.manage",
    ("POST", "/stripe/connect/callback"): "stripe_connect.manage",
    ("POST", "/stripe/connect/sync"): "stripe_connect.manage",
    ("POST", "/stripe/connect/disconnect"): "stripe_connect.manage",
    ("POST", "/stripe/connect/account-link"): "stripe_connect.manage",
    ("POST", "/stripe/connect/account-link/return"): "stripe_connect.manage",
    ("POST", "/stripe/connect/account-link/status"): "stripe_connect.manage",
    ("POST", "/stripe/webhooks/{event_id}/replay"): "stripe_webhook.replay",
    ("GET", "/stripe/connect/reconciliation"): "payout_reconciliation.manage",
    ("GET", "/stripe/connect/reconciliation/mismatches"): "payout_reconciliation.manage",
    ("POST", "/stripe/connect/reconciliation/run"): "payout_reconciliation.manage",
    ("POST", "/accounting-export/download"): "accounting_export.use",
    ("POST", "/accounting-export/v2/download"): "accounting_export.use",
    ("POST", "/accounting-export/batches"): "accounting_export.use",
    ("GET", "/accounting-export/batches"): "accounting_export.use",
    ("GET", "/accounting-export/targets"): "accounting_export.use",
    ("POST", "/api/v1/tax/registrations"): "tax_registration.write",
    ("PATCH", "/api/v1/tax/registrations/{registration_id}"): "tax_registration.write",
    ("POST", "/api/v1/tax/legal-bases"): "legal_basis.propose",
    ("POST", "/api/v1/tax/legal-bases/{basis_id}/withdraw"): "legal_basis.propose",
    ("POST", "/api/v1/tax/activations"): "tax_activation.propose",
    ("POST", "/api/v1/tax/activations/{activation_id}/withdraw"): "tax_activation.propose",
    ("PUT", "/api/v1/tax/provider-connections/{connection_id}/credentials"): "provider_credentials.manage",
    ("POST", "/api/v1/tax/provider-connections/{connection_id}/credentials/revoke"): "provider_credentials.manage",
    ("DELETE", "/customers/{customer_id}/hard-delete"): "customer.hard_delete",
    ("POST", "/customers/bulk-delete"): "customer.hard_delete",
    ("POST", "/invoices/bulk-delete"): "invoice.bulk_delete_drafts",
    ("POST", "/products/bulk-delete"): "product.bulk_delete",
}

# Left as they are on purpose (decisions 2, 5, 8): refund push, customer tax evidence and product classification.
UNCHANGED = [
    ("POST", "/stripe/refunds/{refund_id}/push"),
    ("POST", "/api/v1/tax/customers/{customer_id}/tax-ids"),
    ("POST", "/api/v1/tax/product-classifications"),
    ("POST", "/api/v1/tax/customers/{customer_id}/exemption-certificates"),
]


def _gate_names(dependant):
    names = []
    for d in dependant.dependencies:
        names.append(getattr(d.call, "__name__", ""))
        names.extend(_gate_names(d))
    return names


def _routes():
    """Routes of the routers that hold the in-scope endpoints (FastAPI keeps included routers lazy, so read them
    from the modules rather than from app.routes)."""
    import importlib

    out = {}
    for mod in ("app.modules.billing.routers.stripe_connect_router", "app.modules.billing.routers.stripe_account_link_router",
                "app.modules.billing.routers.accounting_export_router", "app.modules.billing.routers.stripe_router",
                "app.modules.billing.routers.customer_router", "app.modules.billing.routers.invoice_router",
                "app.modules.billing.routers.product_router", "app.modules.tax.router"):
        router = importlib.import_module(mod).router
        for r in router.routes:
            for m in getattr(r, "methods", None) or []:
                out.setdefault((m, router.prefix + r.path), r)
    return out


def _find(routes, method, suffix):
    hits = [r for (m, p), r in routes.items() if m == method and p.endswith(suffix)]
    assert hits, f"no route {method} ...{suffix}"
    return hits


@pytest.mark.parametrize("key,action", sorted(EXPECTED.items()))
def test_in_scope_routes_carry_their_gate(key, action):
    method, suffix = key
    for route in _find(_routes(), method, suffix):
        assert f"aligned_gate_{action.replace('.', '_')}" in _gate_names(route.dependant), (key, _gate_names(route.dependant))


@pytest.mark.parametrize("method,suffix", UNCHANGED)
def test_routes_kept_open_to_billing_admin_have_no_alignment_gate(method, suffix):
    for route in _find(_routes(), method, suffix):
        assert not any(n.startswith("aligned_gate_") for n in _gate_names(route.dependant))


def test_every_action_in_the_wiring_table_has_a_report_label():
    from app.modules.super_admin.role_alignment_router import ACTION_LABELS
    assert set(EXPECTED.values()) <= set(ACTION_LABELS)


# ── Decision 8: the auditor keeps read-only access to customer tax IDs and addresses ──

def test_customer_tax_evidence_read_stays_open_to_every_tenant_role_including_auditor():
    for route in _find(_routes(), "GET", "/customers/{customer_id}/tax-evidence"):
        names = _gate_names(route.dependant)
        assert not any(n.startswith("aligned_gate_") for n in names)
        assert not {"get_current_billing_admin", "get_current_org_admin", "get_current_finance_approver",
                    "get_tax_evidence_reader", "require_tax_report_role"} & set(names)


def test_report_lists_tenants_that_have_no_finance_approver(event_db):
    from app.modules.auth.models import User, UserRole

    a = Organization(organization_name="Has FA", organization_code="HASFA")
    b = Organization(organization_name="No FA", organization_code="NOFA")
    event_db.add_all([a, b]); event_db.commit()
    event_db.add(User(email="fa@hasfa.example", hashed_password="x", role=UserRole.FINANCE_APPROVER, organization_id=a.id,
                      first_name="F", last_name="A", is_active=True, is_verified=True))
    event_db.add(User(email="ba@nofa.example", hashed_password="x", role=UserRole.BILLING_ADMIN, organization_id=b.id,
                      first_name="B", last_name="A", is_active=True, is_verified=True))
    event_db.commit()
    out = would_refuse(days=30, db=event_db)
    assert [t["organization_code"] for t in out["tenants_without_finance_approver"]] == ["NOFA"]


# ── One flag per action ──

def test_an_action_mode_overrides_the_global_mode_for_that_action_only(monkeypatch, event_db):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", "off")
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"t.a": "enforce", "t.b": "audit"})
    assert _client(org_admin_only("t.a"), "billing_admin").get("/probe").status_code == 403     # enforced
    assert _client(org_admin_only("t.b"), "billing_admin").get("/probe").status_code == 200     # audited
    assert _client(org_admin_only("t.c"), "billing_admin").get("/probe").status_code == 200     # untouched: off
    assert [(r.action) for r in event_db.query(RoleAlignmentEvent).all()] == ["t.b"]


def test_the_global_mode_is_the_default_for_actions_without_their_own(monkeypatch, event_db):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", "enforce")
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"t.a": "off"})
    assert _client(org_admin_only("t.a"), "billing_admin").get("/probe").status_code == 200
    assert _client(org_admin_only("t.other"), "billing_admin").get("/probe").status_code == 403


def test_a_typo_in_a_mode_never_switches_a_rule_on(monkeypatch, event_db):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"t.a": "enfroce"})
    assert _client(org_admin_only("t.a"), "billing_admin").get("/probe").status_code == 200


def test_the_settings_reject_an_invalid_mode_at_startup():
    with pytest.raises(Exception):
        Settings(ROLE_ALIGNMENT_MODES={"x": "enfroce"})
