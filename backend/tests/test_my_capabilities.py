"""The capability list a screen uses to hide what a role cannot do (15 Dec 2026, UX decision 4 and role decision 7)."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.main  # noqa: F401  (loads every router so the gate rules are registered)
from app.config import settings
from app.core.dependencies import get_current_user
from app.core.my_capabilities import router
from app.database import get_db


@pytest.fixture(autouse=True)
def _no_db_lookup(monkeypatch, request):
    if "db_session" not in request.fixturenames:
        monkeypatch.setattr("app.core.my_capabilities._uses_legacy_tax", lambda db, org: True)


def caps(role, org=7):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role=role, organization_id=org, id=1)
    app.dependency_overrides[get_db] = lambda: None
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
    # the auditor can only read (16 Dec: invoices and customers are read-only for every tenant role)
    assert {k for k, v in caps("auditor").items() if v} == {"invoice.read", "customer.read"}


def test_every_flagged_action_is_listed():
    from app.core.role_alignment import GATE_RULES

    assert set(GATE_RULES) <= set(caps("org_admin"))
    assert {"stripe_connect.manage", "customer.hard_delete", "tax_registration.write", "legal_basis.propose"} <= set(GATE_RULES)


def test_legacy_tax_pages_only_while_an_entity_is_on_the_legacy_regime(db_session):
    from app.core.my_capabilities import _uses_legacy_tax
    from app.modules.tax.enums import EntityTaxRegime
    from app.modules.tax.legal_entity_service import LegalEntityService
    from tests.conftest import make_organization

    org = make_organization(db_session, code="LGC", name="Legacy Org")
    assert _uses_legacy_tax(db_session, org.id) is True                  # no entity yet: still legacy
    entity = LegalEntityService(db_session).ensure_default_entity(org.id)
    assert _uses_legacy_tax(db_session, org.id) is True                  # new entities start on the legacy regime
    entity.tax_regime = EntityTaxRegime.GOVERNED
    db_session.flush()
    assert _uses_legacy_tax(db_session, org.id) is False
    assert _uses_legacy_tax(db_session, None) is False
