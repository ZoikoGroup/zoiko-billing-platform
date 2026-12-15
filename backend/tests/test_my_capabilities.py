"""The capability list a screen uses to hide what a role cannot do (15 Dec 2026, UX decision 4 and role decision 7)."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.main  # noqa: F401  (loads every router so the gate rules are registered)
from app.config import settings
from app.core.dependencies import get_current_user
from app.core.my_capabilities import router


def caps(role, org=7):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role=role, organization_id=org, id=1)
    body = TestClient(app).get("/api/v1/me/capabilities").json()
    assert body["role"] == role and body["organization_id"] == org
    return body["capabilities"]


@pytest.mark.parametrize("role,issue,audit,stripe,export", [
    ("org_admin", True, True, True, True), ("billing_admin", True, True, True, True),
    ("finance_approver", False, False, False, True), ("auditor", False, False, False, False),
])
def test_today(role, issue, audit, stripe, export):
    c = caps(role)
    assert (c["invoice.issue"], c["audit_log.read"], c["stripe_connect.manage"], c["accounting_export.use"]) == (issue, audit, stripe, export)


def test_enforce_takes_billing_admin_off_stripe_and_export(monkeypatch):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"stripe_connect.manage": "enforce", "accounting_export.use": "enforce"})
    c = caps("billing_admin")
    assert c["stripe_connect.manage"] is False and c["accounting_export.use"] is False and c["invoice.issue"] is True
    assert caps("org_admin")["stripe_connect.manage"] is True and caps("finance_approver")["accounting_export.use"] is True


def test_finance_approver_decides_and_auditor_reads_nothing_to_change():
    assert caps("finance_approver")["finance_approval.decide"] is True and caps("billing_admin")["finance_approval.decide"] is False
    assert not any(caps("auditor").values())


def test_every_flagged_action_is_listed():
    from app.core.role_alignment import GATE_RULES

    assert set(GATE_RULES) <= set(caps("org_admin"))
    assert {"stripe_connect.manage", "customer.hard_delete", "tax_registration.write", "legal_basis.propose"} <= set(GATE_RULES)
