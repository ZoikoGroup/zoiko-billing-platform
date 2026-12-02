"""P1-9: Super Admin verification status is counts only and gated by the tax registry read capability."""
from app.modules.auth.models import PlatformRole
from tests.privacy.conftest import make_super_admin

URL = "/api/v1/super-admin/tax-verification/status"


def test_reviewer_sees_service_state_and_counts_only(client_for, db_session):
    staff = make_super_admin(db_session, "rev@ver.example", PlatformRole.TAX_REVIEWER)
    r = client_for(staff).get(URL)
    assert r.status_code == 200
    body = r.json()
    assert [s["service"] for s in body["services"]] == ["hmrc_vat", "abn_lookup", "vies"]
    assert all(set(s) == {"service", "enabled", "transport_configured", "attempts", "by_outcome"} for s in body["services"])
    assert all(s["enabled"] is False for s in body["services"])          # default OFF


def test_roles_without_registry_read_are_refused(client_for, db_session):
    staff = make_super_admin(db_session, "rs@ver.example", PlatformRole.RELEASE_SIGNATORY)
    assert client_for(staff).get(URL).status_code == 403
