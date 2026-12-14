"""Task 13 (spec 04 s7.1): the market capability registry. Every country is catalogued unless the certification
register says otherwise; nothing here can raise a state; tenants see states only."""
import json

import pytest

from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.tax import certification_enforcement as cert
from app.modules.tax import market_capabilities as mc
from app.modules.tax.certification_models import ScopeState
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_cert_flag_enforcement import _no_step_up, consumer_invoice, make_live, w  # noqa: F401
from tests.test_tax_phase3a_governed import quote

PLATFORM = "/api/v1/super-admin/tax-certification/market-capabilities"
TENANT = "/api/v1/tax/market-capabilities"


def _gb_row(db):
    return mc.build(db, "GB")[0]


def _states(row):
    return {cap: v["state"] for cap, v in row["capabilities"].items()}


def _live_gb(w, *flags, state=ScopeState.LIVE):
    db = w["db"]
    _, parts = cert.quote_flag_and_parts(db, quote(w, consumer_invoice(w, "MC" + state.name[:3] + "".join(flags)[:3])))
    return make_live(db, parts[0], *flags, state=state)


def test_every_country_is_catalogued_for_every_capability_by_default(db_session):
    rows = mc.build(db_session)
    codes = {r["country"] for r in rows}
    assert len(codes) >= 240 and {"GB", "IN", "US", "AU", "CA", "DE", "FR", "SG"} <= codes
    for r in rows:
        assert set(r["capabilities"]) == set(mc.CAPABILITIES)
        assert all(v["state"] == mc.CATALOGUED and not v["suspended"] for v in r["capabilities"].values()), r["country"]
    assert not any(v["state"] in (mc.LIVE_APPROVED, mc.PILOT_APPROVED, mc.SANDBOX)
                   for r in rows for v in r["capabilities"].values())          # no live claim anywhere


def test_a_live_scope_raises_only_the_capability_its_flag_governs_and_only_in_its_country(w):
    db = w["db"]
    _live_gb(w, "TAX_NATIVE")
    gb = _states(_gb_row(db))
    assert gb["automated_tax"] == mc.LIVE_APPROVED
    assert all(gb[c] == mc.CATALOGUED for c in mc.CAPABILITIES if c != "automated_tax")
    assert _states(mc.build(db, "FR")[0])["automated_tax"] == mc.CATALOGUED


def test_register_states_map_to_registry_states_and_blocked_or_inventory_never_raise(w):
    db = w["db"]
    expected = {ScopeState.INVENTORY: mc.CATALOGUED, ScopeState.BLOCKED: mc.CATALOGUED, ScopeState.BUILD_READY: mc.SANDBOX,
                ScopeState.TESTED: mc.SANDBOX, ScopeState.CERTIFIED: mc.PILOT_APPROVED,
                ScopeState.PILOT_LIVE: mc.PILOT_APPROVED, ScopeState.LIVE: mc.LIVE_APPROVED}
    scope = _live_gb(w, "PAYMENTS")
    for state, want in expected.items():
        scope.state = state
        db.commit()
        assert _states(_gb_row(db))["payments"] == want, state


def test_a_suspended_scope_is_reported_and_never_hidden_by_a_live_one(w):
    db = w["db"]
    live = _live_gb(w, "REPORTING")
    sus = _live_gb(w, "REPORTING", state=ScopeState.SUSPENDED)
    view = _gb_row(db)["capabilities"]["return_export"]
    assert view["state"] == mc.LIVE_APPROVED and view["suspended"] is True
    assert view["by_state"] == {mc.LIVE_APPROVED: 1, mc.SUSPENDED: 1}
    live.state = ScopeState.INVENTORY
    db.commit()
    only_sus = _gb_row(db)["capabilities"]["return_export"]
    assert only_sus["suspended"] is True and only_sus["state"] == mc.CATALOGUED
    assert sus.id != live.id


def test_signup_and_own_fee_billing_are_never_raised_by_the_register(w):
    db = w["db"]
    _live_gb(w, "PAYMENTS", "TAX_NATIVE", "REPORTING", "E_INVOICE", "TENANT_MANAGED")
    c = _gb_row(db)["capabilities"]
    assert c["signup"]["state"] == c["own_fee_billing"]["state"] == mc.CATALOGUED
    assert c["signup"]["basis"] == "not governed by the register"


def test_a_subjurisdiction_scope_counts_for_its_country(w):
    db = w["db"]
    scope = _live_gb(w, "TAX_PROVIDER")
    scope.jurisdiction_code = "US-CA"
    db.commit()
    us = mc.build(db, "US")[0]
    assert us["subjurisdictions"] == ["CA"] and _states(us)["automated_tax"] == mc.LIVE_APPROVED
    assert _states(_gb_row(db))["automated_tax"] == mc.CATALOGUED


@pytest.mark.parametrize("role,code", [(PlatformRole.RELEASE_SIGNATORY, 200), (PlatformRole.TAX_PUBLISHER, 200),
                                       (PlatformRole.AUDITOR, 200), (PlatformRole.SUPPORT_OPERATOR, 403),
                                       (PlatformRole.RELIABILITY_OPERATOR, 403)])
def test_platform_endpoint_roles(db_session, client_for, role, code):
    c = client_for(make_super_admin(db_session, f"{role.name}@mc.example", role))
    r = c.get(PLATFORM)
    assert r.status_code == code
    if code == 200:
        assert len(r.json()["items"]) >= 240 and r.json()["states"] == list(mc.STATES)
        assert c.get(PLATFORM, params={"country": "gb"}).json()["items"][0]["country"] == "GB"
        assert c.post(PLATFORM, json={}).status_code in (404, 405)       # read-only


def test_a_tenant_sees_one_countrys_states_only_with_no_scope_detail(w, db_session, client_for):
    scope = _live_gb(w, "TAX_NATIVE")
    org = make_organization(db_session, code="MCT", name="Tenant")
    user = User(email="admin@mct.example", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id,
                first_name="T", last_name="U", is_active=True, is_verified=True)
    db_session.add(user)
    db_session.commit()
    c = client_for(user)
    r = c.get(f"{TENANT}/gb")
    assert r.status_code == 200
    body = r.json()
    assert body["country"] == "GB" and body["capabilities"]["automated_tax"] == {"state": "live_approved", "suspended": False}
    text = json.dumps(body)
    assert scope.scope_key not in text and "by_state" not in text and "seller" not in text and "basis" not in text
    assert c.get(f"{TENANT}/XX1").status_code == 400
    assert c.get(f"{TENANT}/ZZ").json()["capabilities"]["automated_tax"]["state"] == "catalogued"   # unknown: catalogued
    staff = client_for(make_super_admin(db_session, "staff@mc.example", PlatformRole.TAX_PUBLISHER))
    assert staff.get(f"{TENANT}/GB").status_code == 403                   # platform staff use the platform endpoint
