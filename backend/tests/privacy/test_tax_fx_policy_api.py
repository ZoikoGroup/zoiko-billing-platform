"""P1-1: statutory FX policy API: Super Admin only, tax_reviewer drafts, a different tax_publisher approves."""
import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole
from tests.privacy.conftest import make_super_admin

B = "/api/v1/super-admin/tax-fx"
HASH = "b" * 64

POLICY = dict(country_code="CA", from_currency="USD", to_currency="CAD", source_kind="authority_feed",
              source_code="BOC-DAILY", source_name="Fixture feed", legal_basis="Fixture method v1",
              date_rule="tax_point_date", rate_base="USD", rate_quote="CAD", valid_from="2026-01-01")


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


@pytest.fixture()
def people(db_session):
    return {"rev": make_super_admin(db_session, "rev@fxapi.example", PlatformRole.TAX_REVIEWER),
            "pub": make_super_admin(db_session, "pub@fxapi.example", PlatformRole.TAX_PUBLISHER),
            "pub2": make_super_admin(db_session, "pub2@fxapi.example", PlatformRole.TAX_PUBLISHER),
            "aud": make_super_admin(db_session, "aud@fxapi.example", PlatformRole.AUDITOR),
            "adm": make_super_admin(db_session, "adm@fxapi.example", PlatformRole.PLATFORM_ADMINISTRATOR)}


def test_reviewer_drafts_publisher_approves_a_different_person_only(client_for, people):
    r = client_for(people["rev"]).post(f"{B}/policies", json=POLICY)
    assert r.status_code == 201 and r.json()["status"] == "DRAFT"
    pid = r.json()["id"]
    assert client_for(people["rev"]).post(f"{B}/policies/{pid}/approve", json={}).status_code == 403   # no approve capability
    ok = client_for(people["pub"]).post(f"{B}/policies/{pid}/approve", json={})
    assert ok.status_code == 200 and ok.json()["status"] == "APPROVED"
    listing = client_for(people["pub"]).get(f"{B}/policies").json()
    assert [p["id"] for p in listing["items"]] == [pid] and listing["reporting_currencies"]["CA"] == "CAD"


def test_the_publisher_who_drafted_cannot_approve_it(client_for, people, db_session):
    from app.modules.tax import fx_service as fx
    from app.modules.tax.fx_models import FxDateRule, FxSourceKind
    row = fx.create_policy(db_session, people["pub"], **{**POLICY, "source_kind": FxSourceKind.AUTHORITY_FEED,
                                                         "date_rule": FxDateRule.TAX_POINT_DATE,
                                                         "valid_from": __import__("datetime").date(2026, 1, 1)})
    assert client_for(people["pub"]).post(f"{B}/policies/{row.id}/approve", json={}).status_code == 403
    assert client_for(people["pub2"]).post(f"{B}/policies/{row.id}/approve", json={}).status_code == 200


def test_rates_need_the_write_role_and_the_proof_hash(client_for, people):
    pid = client_for(people["rev"]).post(f"{B}/policies", json=POLICY).json()["id"]
    body = dict(source_code="BOC-DAILY", base_currency="USD", quote_currency="CAD", rate_date="2026-06-03",
                rate="1.2500000000", source_document_hash=HASH)
    assert client_for(people["pub"]).post(f"{B}/rates", json=body).status_code == 403
    assert client_for(people["rev"]).post(f"{B}/rates", json={**body, "source_document_hash": "x"}).status_code == 422
    assert client_for(people["rev"]).post(f"{B}/rates", json=body).status_code == 201
    assert client_for(people["rev"]).post(f"{B}/rates", json=body).status_code == 400          # one per day
    rates = client_for(people["aud"]).get(f"{B}/rates")
    assert rates.status_code == 403                                                              # auditor: no tax_registry.read
    items = client_for(people["pub"]).get(f"{B}/rates").json()["items"]
    assert items[0]["rate"] == "1.2500000000" and pid


def test_unknown_fields_and_roles_are_refused(client_for, people):
    assert client_for(people["rev"]).post(f"{B}/policies", json={**POLICY, "default_commercial": True}).status_code == 422
    for who in ("aud", "adm"):
        assert client_for(people[who]).get(f"{B}/policies").status_code == 403
        assert client_for(people[who]).post(f"{B}/policies", json=POLICY).status_code == 403


def test_tenant_users_cannot_reach_the_fx_routes(client_for, db_session):
    from app.modules.auth.models import UserRole
    from tests.conftest import make_organization
    from tests.test_tax_phase3a_governed import _user
    org = make_organization(db_session, code="FXT", name="Tenant")
    tenant = _user(db_session, "t@fxt.example", UserRole.ORG_ADMIN, org.id)
    c = client_for(tenant)
    assert c.get(f"{B}/policies").status_code == 403 and c.get(f"{B}/status").status_code == 403


def test_status_reports_staleness(client_for, people):
    c = client_for(people["rev"])
    pid = c.post(f"{B}/policies", json=POLICY).json()["id"]
    client_for(people["pub"]).post(f"{B}/policies/{pid}/approve", json={})
    row = client_for(people["pub"]).get(f"{B}/status").json()["items"][0]
    assert row["policy_id"] == pid and row["stale"] is True and row["newest_rate_date"] is None
