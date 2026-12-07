"""R3-1 (D-R2-c): the platform administrator backfills unmatched certification scopes. List = counts, masked
references and scope ids only; set = organization named, seller and registration must belong to it (no
cross-tenant link), MFA step-up, reason, audit entry, all-or-nothing, fails closed."""
import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax.legal_entity_service import LegalEntityService
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_cert_scope_matching_r216 import _old_scope, _registration  # noqa: F401
from tests.privacy.test_cert_flag_enforcement import w  # noqa: F401  (fixture shared)

B = "/api/v1/super-admin/tax-certification/backfill"
REASON = "mapped from the legacy certification file, ref CR-31"
ALL_BUT_ADMIN = [r for r in PlatformRole if r != PlatformRole.PLATFORM_ADMINISTRATOR]


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


def _admin(db, tag="a"):
    return make_super_admin(db, f"{tag}@r31.example", PlatformRole.PLATFORM_ADMINISTRATOR)


def _body(w, scope, **over):
    m = {"scope_id": scope.id, "organization_id": w["entity"].organization_id, "seller_entity_id": w["entity"].id}
    m.update(over)
    return {"mappings": [m], "reason": REASON}


@pytest.mark.parametrize("role", ALL_BUT_ADMIN)
def test_only_the_platform_administrator_lists_and_sets(db_session, client_for, role):
    user = make_super_admin(db_session, f"{role.value}@r31r.example", role)
    c = client_for(user)
    assert c.get(f"{B}/unmatched").status_code == 403
    assert c.post(f"{B}/identity", json={"mappings": [{"scope_id": 1, "organization_id": 1, "seller_entity_id": 1}],
                                         "reason": REASON}).status_code == 403


def test_list_shows_counts_and_masked_references_only(w, client_for):
    db = w["db"]
    _old_scope(db)
    _old_scope(db, registration_ref="••••TURE", seller_entity_id=w["entity"].id)
    _old_scope(db, seller_entity_id=w["entity"].id)                                    # complete: not listed
    r = client_for(_admin(db)).get(f"{B}/unmatched")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["count"], body["without_seller"], body["without_registration"]) == (2, 1, 1)
    flat = r.text.replace(" ", "")
    assert '"seller_entity_id":' not in flat and '"registration_entity_id":' not in flat and "organization" not in flat


def test_set_seller_and_registration_with_reason_and_audit(w, client_for):
    db = w["db"]
    admin = _admin(db)
    reg = _registration(w)
    s = _old_scope(db, registration_ref="••••" + reg.registration_number_last4)
    r = client_for(admin).post(f"{B}/identity", json=_body(w, s, registration_entity_id=reg.id))
    assert r.status_code == 200, r.text
    assert r.json() == {"updated": [s.id], "remaining_unmatched": 0}
    db.refresh(s)
    assert s.seller_entity_id == w["entity"].id and s.registration_entity_id == reg.id
    entries = [e for e in db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "tax_certification_scope",
                                                            PlatformAuditLog.entity_id == s.id)
               if e.metadata_.get("kind") == "identity"]
    assert len(entries) == 1 and entries[0].actor_id == admin.id and "CR-31" in entries[0].reason


def test_a_short_reason_or_missing_organization_is_refused(w, client_for):
    db = w["db"]
    c = client_for(_admin(db))
    s = _old_scope(db)
    assert c.post(f"{B}/identity", json={**_body(w, s), "reason": "short"}).status_code == 422
    no_org = _body(w, s)
    del no_org["mappings"][0]["organization_id"]
    assert c.post(f"{B}/identity", json=no_org).status_code == 422
    db.refresh(s)
    assert s.seller_entity_id is None


def test_cross_tenant_seller_or_registration_is_refused_and_nothing_changes(w, client_for):
    db = w["db"]
    c = client_for(_admin(db))
    reg = _registration(w)
    other_org = make_organization(db, code="R31X", name="Other Tenant")
    other = LegalEntityService(db).ensure_default_entity(other_org.id)
    s = _old_scope(db)
    # seller of another organization while naming our organization
    r = c.post(f"{B}/identity", json=_body(w, s, seller_entity_id=other.id))
    assert r.status_code == 400 and "does not belong to organization" in r.text
    # naming the other organization with our seller
    r = c.post(f"{B}/identity", json=_body(w, s, organization_id=other_org.id))
    assert r.status_code == 400 and "does not belong to organization" in r.text
    # registration of ours under the other organization's seller
    r = c.post(f"{B}/identity", json=_body(w, s, organization_id=other_org.id, seller_entity_id=other.id,
                                            registration_entity_id=reg.id))
    assert r.status_code == 400
    # a scope that already has a seller of organization A cannot be completed under organization B
    held = _old_scope(db, seller_entity_id=w["entity"].id, registration_ref="••••" + reg.registration_number_last4)
    r = c.post(f"{B}/identity", json=_body(w, held, organization_id=other_org.id, seller_entity_id=None,
                                            registration_entity_id=reg.id))
    assert r.status_code == 400 and "does not belong to organization" in r.text
    r = c.post(f"{B}/identity", json=_body(w, s, seller_entity_id=424242))             # unknown: fails closed
    assert r.status_code == 400
    db.refresh(s), db.refresh(held)
    assert s.seller_entity_id is None and held.registration_entity_id is None


def test_all_or_nothing_across_mappings(w, client_for):
    db = w["db"]
    c = client_for(_admin(db))
    a, b = _old_scope(db), _old_scope(db)
    org = w["entity"].organization_id
    r = c.post(f"{B}/identity", json={"mappings": [
        {"scope_id": a.id, "organization_id": org, "seller_entity_id": w["entity"].id},
        {"scope_id": b.id, "organization_id": org, "seller_entity_id": 424242}], "reason": REASON})
    assert r.status_code == 400
    db.refresh(a)
    assert a.seller_entity_id is None


def test_mfa_step_up_is_required_and_nothing_is_written_without_it(w, client_for, monkeypatch):
    db = w["db"]
    c = client_for(_admin(db))
    s = _old_scope(db)
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)
    r = c.post(f"{B}/identity", json=_body(w, s))
    assert r.status_code != 200
    db.refresh(s)
    assert s.seller_entity_id is None
    assert c.post(f"{B}/identity", json={**_body(w, s), "code": "000000"}).status_code != 200
    db.refresh(s)
    assert s.seller_entity_id is None
