"""Tax Control Center UX gaps (24 Dec 2026), backend side. Runs on PostgreSQL when BILLING_DATABASE_URL points at one.

- Staged rates carry read-only context (country, jurisdiction, component, plain tax-code name, cited source, last change
  as "Name (email)") and filter by country and tax code.
- A supersedes id that does not exist for the rate key is a clear 400, never a server error; the Supersedes picker lists
  the key's published versions.
- People on staff screens are "Name (email)" (or the email when there is no name).
- Zoiko staff set their own display name (audited); tenant users cannot.
- The bell lists catalog-publish, circuit-breaker and entitlement-override requests only to people who can decide them.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.core.people import person_label
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.commercial.enums import ApprovalStatus
from app.modules.super_admin.models import ApprovalRequest, PlatformAuditLog
from app.modules.super_admin.notification_feed import PlatformNotificationFeed
from app.modules.tax.enums import RateKind, StagingOrigin
from app.modules.tax.registry_service import TaxRegistryPipeline
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin
from tests.test_tax_phase1_registry import people, registry  # noqa: F401 (fixtures)

BASE = "/api/v1/super-admin/tax-registry"


@pytest.fixture()
def db_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.config import settings
    from app.database import Base

    url = settings.BILLING_DATABASE_URL or ""
    if url.startswith("postgresql"):
        engine = create_engine(url)
        conn = engine.connect()
        outer = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint", autoflush=False)
        try:
            yield session
        finally:
            session.close()
            outer.rollback()
            conn.close()
            engine.dispose()
    else:
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=engine)
        session = Session(bind=engine, autoflush=False)
        try:
            yield session
        finally:
            session.close()
            engine.dispose()


def _stage(db, registry, people, rate=None, actor="maker", **kw):  # noqa: F811
    row = TaxRegistryPipeline(db).stage(
        actor_id=people[actor].id if actor else None, origin=StagingOrigin.MANUAL if actor else StagingOrigin.SEED,
        component_id=registry["component"].id, tax_code=kw.pop("tax_code", "STANDARD"), rate_kind=RateKind.STANDARD,
        rate_percent=rate, source_revision_id=registry["source"].id, **kw)
    db.flush()
    return row


# ── person_label ──────────────────────────────────────────────────────────

def test_person_label_name_and_email_or_email_alone():
    assert person_label(User(email="ada@x.example", first_name="Ada", last_name="Lovelace")) == "Ada Lovelace (ada@x.example)"
    assert person_label(User(email="solo@x.example", first_name="", last_name="")) == "solo@x.example"
    assert person_label(None) is None and person_label(None, "a removed account") == "a removed account"


# ── staged-rate context and filters ──────────────────────────────────────

def test_staged_rates_carry_country_component_source_and_last_change(db_session, client_for, registry, people):  # noqa: F811
    row = _stage(db_session, registry, people, rate=Decimal("20"))
    db_session.commit()
    body = client_for(people["checker"]).get(f"{BASE}/staged-rates").json()
    item = next(i for i in body["items"] if i["id"] == row.id)
    assert item["country_code"] == "GB" and item["country_name"] == "United Kingdom"
    assert item["jurisdiction_code"] == "GB" and item["component_code"] == "GB-VAT" and item["component_name"] == "UK VAT"
    assert item["tax_type"] == "VAT" and item["tax_code_name"] == "Standard rate (VAT)"
    assert item["source"]["id"] == registry["source"].id and item["source"]["title"]
    assert item["source"]["evidence_status"] == "CAPTURED" and item["source"]["redistribution_permission"] == "PERMITTED"
    maker = people["maker"]
    assert item["last_change"]["by"] == f"Mara Maker ({maker.email})" and item["last_change"]["action"] == "TAX_RATE_STAGED"
    # The single-row views carry the same context.
    one = client_for(people["checker"]).get(f"{BASE}/staged-rates/{row.id}").json()
    assert one["country_code"] == "GB" and one["last_change"]["by"] == f"Mara Maker ({maker.email})"


def test_a_seed_row_nobody_touched_has_no_person(db_session, client_for, registry, people):  # noqa: F811
    row = _stage(db_session, registry, people, rate=None, actor=None)
    db_session.commit()
    item = client_for(people["maker"]).get(f"{BASE}/staged-rates/{row.id}").json()
    assert item["rate_percent"] is None and item["origin"] == "SEED"
    assert item["last_change"] is None or item["last_change"]["by"] is None


def test_staged_rates_filter_by_country_and_tax_code(db_session, client_for, registry, people):  # noqa: F811
    std = _stage(db_session, registry, people, rate=Decimal("20"))
    red = _stage(db_session, registry, people, rate=Decimal("5"), tax_code="REDUCED")
    db_session.commit()
    client = client_for(people["maker"])
    gb = {i["id"] for i in client.get(f"{BASE}/staged-rates", params={"country": "gb"}).json()["items"]}
    assert {std.id, red.id} <= gb
    assert client.get(f"{BASE}/staged-rates", params={"country": "CA"}).json()["items"] == []
    reduced = {i["id"] for i in client.get(f"{BASE}/staged-rates", params={"country": "GB", "tax_code": "reduced"}).json()["items"]}
    assert reduced == {red.id}
    assert client.get(f"{BASE}/staged-rates", params={"country": "GBR"}).status_code == 422


# ── supersedes: a clear 4xx, and the picker ──────────────────────────────

def test_unknown_supersedes_version_is_a_clear_400_on_stage_and_amend(db_session, client_for, registry, people):  # noqa: F811
    client = client_for(people["maker"])
    res = client.post(f"{BASE}/staged-rates", json={
        "component_id": registry["component"].id, "tax_code": "STANDARD", "rate_kind": "standard", "rate_percent": "20",
        "supersedes_rate_version_id": 999999})
    assert res.status_code == 400 and "Version 999999 does not exist for this key." in res.json()["message"]
    row = _stage(db_session, registry, people, rate=Decimal("20"))
    db_session.commit()
    res = client.patch(f"{BASE}/staged-rates/{row.id}", json={"supersedes_rate_version_id": 1})
    assert res.status_code == 400 and res.json()["message"] == "Version 1 does not exist for this key."


def test_versions_for_key_is_empty_for_a_first_rate(db_session, client_for, registry, people):  # noqa: F811
    res = client_for(people["maker"]).get(f"{BASE}/rate-versions/for-key",
                                          params={"component_id": registry["component"].id, "tax_code": "standard"})
    assert res.status_code == 200 and res.json() == {"items": []}


# ── people ───────────────────────────────────────────────────────────────

def test_approvers_and_readiness_name_people_with_their_email(db_session, platform_admin):
    from app.modules.super_admin import owner_bootstrap as ob

    twin = make_super_admin(db_session, "twin@privacy.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    twin.first_name, twin.last_name = "Platform", "Admin"
    platform_admin.first_name, platform_admin.last_name = "Platform", "Admin"
    db_session.commit()
    others = ob.readiness(db_session, platform_admin)["other_active_platform_admins"]
    me_twin = next(o for o in others if o["email"] == "twin@privacy.example")
    assert me_twin["label"] == "Platform Admin (twin@privacy.example)"


# ── staff display name ───────────────────────────────────────────────────

def test_staff_sets_own_display_name_and_it_is_audited(db_session, client_for, platform_admin):
    res = client_for(platform_admin).patch("/api/auth/me/display-name", json={"first_name": "  Priya ", "last_name": "Admin"})
    assert res.status_code == 200, res.text
    assert res.json()["first_name"] == "Priya" and res.json()["last_name"] == "Admin"
    log = (db_session.query(PlatformAuditLog)
           .filter(PlatformAuditLog.entity_type == "User", PlatformAuditLog.entity_id == platform_admin.id)
           .order_by(PlatformAuditLog.id.desc()).first())
    assert log is not None and log.actor_id == platform_admin.id
    assert log.old_values == {"first_name": "S", "last_name": "A"} and log.new_values == {"first_name": "Priya", "last_name": "Admin"}
    assert (log.metadata_ or {}).get("event") == "display_name_changed"


def test_display_name_refuses_tenants_blank_names_and_markup(db_session, client_for, platform_admin):
    org = make_organization(db_session, code="DNAME")
    tenant = User(email="t@dname.example", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id,
                  first_name="Tess", last_name="Tenant", is_active=True)
    db_session.add(tenant)
    db_session.commit()
    assert client_for(tenant).patch("/api/auth/me/display-name", json={"first_name": "New"}).status_code == 403
    staff = client_for(platform_admin)
    assert staff.patch("/api/auth/me/display-name", json={"first_name": "   "}).status_code in (400, 422)
    assert staff.patch("/api/auth/me/display-name", json={"first_name": "<b>x</b>"}).status_code == 422


# ── bell: generic maker-checker requests ─────────────────────────────────

def _request(db, kind, by, **kw):
    r = ApprovalRequest(request_type=kind, requested_by_user_id=by.id, status=ApprovalStatus.PENDING, reason="Synthetic reason", **kw)
    db.add(r)
    db.flush()
    return r


def _sources(db, user):
    return {(i["source"], i["id"]) for i in PlatformNotificationFeed(db, user).list()["items"]}


def test_bell_lists_catalog_breaker_and_override_requests_to_people_who_can_decide(db_session):
    maker = make_super_admin(db_session, "maker@bell.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    admin = make_super_admin(db_session, "support@bell.example", PlatformRole.SUPPORT_OPERATOR)  # any staff Super Admin
    security = make_super_admin(db_session, "sec@bell.example", PlatformRole.SECURITY_OPERATOR)
    catalog = _request(db_session, "catalog_version_publish", maker)
    override = _request(db_session, "entitlement_override", maker)
    breaker = _request(db_session, "circuit_breaker_change", maker, scope={"breaker_scope": "tenant_invoice_finalization"},
                       proposed_state={"enabled": True})
    done = _request(db_session, "entitlement_override", maker)
    done.status = ApprovalStatus.APPROVED
    db_session.commit()

    # Not the requester's own; the breaker only with circuit_breaker.manage; decided requests never.
    assert _sources(db_session, maker) & {("catalog_publish", catalog.id), ("entitle_override", override.id),
                                          ("breaker_change", breaker.id)} == set()
    seen = _sources(db_session, admin)
    assert ("catalog_publish", catalog.id) in seen and ("entitle_override", override.id) in seen
    assert ("breaker_change", breaker.id) not in seen and ("entitle_override", done.id) not in seen
    assert ("breaker_change", breaker.id) in _sources(db_session, security)
    item = next(i for i in PlatformNotificationFeed(db_session, security).list()["items"] if i["source"] == "breaker_change")
    assert item["category"] == "approval" and item["link"] == "/super-admin/kill-switch"
    assert item["actor_label"] == "S A (maker@bell.example)"
    # Counted as unread approvals and can be marked read.
    feed = PlatformNotificationFeed(db_session, admin)
    assert feed.unread_counts()["approval_unread"] >= 2
    feed.mark_read("catalog_publish", catalog.id)
    db_session.commit()
    assert next(i for i in feed.list()["items"] if i["source"] == "catalog_publish")["read"] is True


# ── staff emails stay on staff screens (24 Dec 2026) ────────────────────

STAFF_ONLY = (                     # every route that now returns a Zoiko staff email or "Name (email)"
    f"{BASE}/people", f"{BASE}/staged-rates", f"{BASE}/source-revisions", f"{BASE}/approvals-inbox",
    f"{BASE}/approvals-history",
    "/api/v1/tax/source-revisions/1",
    "/api/super-admin/notifications", "/api/super-admin/audit-logs", "/api/super-admin/platform-role-changes",
    "/api/super-admin/staff-invites", "/api/super-admin/approvals/readiness",
)


def _tenant_admin(db):
    org = make_organization(db, code="ORG-PRIV", name="Tenant Privacy Ltd")
    user = User(email="owner@tenant-privacy.example", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id,
                first_name="Tia", last_name="Tenant", is_active=True, is_verified=True)
    db.add(user)
    db.commit()
    return user


def test_tenant_users_are_refused_on_every_route_that_shows_staff_emails(db_session, client_for, registry, people):  # noqa: F811
    tenant = _tenant_admin(db_session)
    client = client_for(tenant)
    for path in STAFF_ONLY:
        res = client.get(path)
        assert res.status_code in (401, 403), (path, res.status_code)
        assert "@tax.example" not in res.text and "@privacy.example" not in res.text, path


def test_tenant_facing_tax_reference_never_names_a_staff_member(db_session, client_for, registry, people):  # noqa: F811
    from tests.test_tax_phase1_registry import _publish

    from app.modules.tax.enums import RedistributionPermission
    from tests.test_tax_phase1_registry import EVIDENCE, _source

    # A source reviewed by a named staff member: whoever attaches the evidence is recorded as its reviewer.
    source = _source(registry["pipeline"], registry["authority"].id, url="https://www.gov.uk/guidance/vat-notice-700")
    registry["pipeline"].attach_evidence(actor_id=people["checker"].id, revision_id=source.id, content=EVIDENCE + b"-700",
                                         media_type="application/pdf", filename="notice700.pdf",
                                         redistribution_permission=RedistributionPermission.PERMITTED)
    _publish(registry, people, source=source)
    db_session.commit()
    tenant = _tenant_admin(db_session)
    client = client_for(tenant)
    jurisdiction_id = registry["component"].jurisdiction_id
    for path, params in (("/api/v1/tax/rates", {"jurisdiction_id": jurisdiction_id, "as_of": "2026-01-01"}),
                         ("/api/v1/tax/jurisdictions", {}), ("/api/v1/tax/coverage", {}), ("/api/v1/tax/tax-types", {})):
        res = client.get(path, params=params)
        assert res.status_code == 200, (path, res.text)
        staff = [u for u in people.values() if getattr(u, "email", None)]
        for u in staff:
            assert u.email not in res.text, (path, u.email)
            assert person_label(u) not in res.text, path
    rates = client.get("/api/v1/tax/rates", params={"jurisdiction_id": jurisdiction_id, "as_of": "2026-01-01"}).json()
    from app.modules.tax.registry_service import PUBLIC_REVIEWER

    sources = [r["source"] for r in rates["items"] if r.get("source")]
    assert sources and {s["reviewed_by"] for s in sources} == {PUBLIC_REVIEWER}    # the team, never a person
