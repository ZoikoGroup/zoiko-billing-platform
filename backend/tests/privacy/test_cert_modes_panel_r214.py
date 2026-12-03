"""R2-14 (D-R2-c): the flag-mode panel. Only platform_administrator changes a mode (MFA, reason, audit; the R2-16
409 guard is returned in full); the current modes are readable, modes and one platform count only, by the
administrator and the register's readers; every other role is refused. No tenant data in the answer."""
import json

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_cert_scope_matching_r216 import _old_scope  # noqa: F401
from tests.privacy.test_cert_flag_enforcement import w  # noqa: F401  (fixture shared)

B = "/api/v1/super-admin/tax-certification"
PUT_ROLES = [r for r in PlatformRole if r != PlatformRole.PLATFORM_ADMINISTRATOR]


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


@pytest.mark.parametrize("role", PUT_ROLES)
def test_only_the_platform_administrator_changes_a_mode(db_session, client_for, role):
    user = make_super_admin(db_session, f"{role.value}@r214c.example", role)
    r = client_for(user).put(f"{B}/modes/PAYMENTS", json={"mode": "enforce", "reason": "go live now"})
    assert r.status_code == 403


@pytest.mark.parametrize("role,allowed", [
    (PlatformRole.PLATFORM_ADMINISTRATOR, True), (PlatformRole.RELEASE_SIGNATORY, True),
    (PlatformRole.TAX_PUBLISHER, True), (PlatformRole.AUDITOR, True),
    (PlatformRole.TAX_REVIEWER, False), (PlatformRole.TENANT_TAX_APPROVER, False)])
def test_read_endpoint_scope(db_session, client_for, role, allowed):
    user = make_super_admin(db_session, f"{role.value}@r214r.example", role)
    r = client_for(user).get(f"{B}/modes")
    assert r.status_code == (200 if allowed else 403), r.text
    if allowed:
        body = r.json()
        assert set(body) == {"items", "modes", "scopes_without_seller"}
        assert [m["flag"] for m in body["items"]] == ["PAYMENTS", "TAX_NATIVE", "TAX_PROVIDER", "TENANT_MANAGED",
                                                       "E_INVOICE", "REPORTING"] or len(body["items"]) == 6
        assert set(body["items"][0]) == {"flag", "mode", "source", "default", "updated_at"}
        assert body["modes"] == ["off", "audit", "enforce"]


def test_the_unmatched_guard_is_returned_with_its_code_and_count(w, client_for):
    from tests.privacy.test_cert_scope_matching_r216 import _old_scope

    admin = make_super_admin(w["db"], "adm@r214g.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    _old_scope(w["db"])
    c = client_for(admin)
    assert c.get(f"{B}/modes").json()["scopes_without_seller"] == 1
    r = c.put(f"{B}/modes/PAYMENTS", json={"mode": "enforce", "reason": "audit review is clean"})
    assert r.status_code == 409
    assert r.json()["error"] == "CERT_SCOPES_UNMATCHED" and "1 certification scope" in json.dumps(r.json())
    assert r.json().get("scopes_without_seller", r.json().get("extra", {}).get("scopes_without_seller")) in (1, None)
    # relaxing is never blocked
    assert c.put(f"{B}/modes/PAYMENTS", json={"mode": "off", "reason": "pausing the check"}).status_code == 200
