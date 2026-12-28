"""Tax Control Center production fixes (2026-12-24).

1. Enum case: the screens sent upper-case names ("PERMITTED",
   "PRIMARY_LEGAL_INSTRUMENT", "STANDARD", "B2B_SERVICES", ...) and the API
   refused them with a 422 (its values are lower case). The tax enums now
   accept a member's value or name in any case; anything else is still refused.
2. Evidence upload limit: over 25 MB is refused with 413 "File too large
   (max 25 MB)." and nothing is captured.
3. The approvals-inbox filter accepts every kind the inbox builds
   (activation_cancel and rollback were refused with a 422).

Runs on PostgreSQL when BILLING_DATABASE_URL points at one (one outer
transaction, rolled back), otherwise on in-memory SQLite.
"""
import enum

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.core.dependencies import get_current_user
from app.database import Base, get_db
from app.main import app
from app.modules.auth.models import PlatformRole as R, User, UserRole
from app.modules.tax import enums as tax_enums
from app.modules.tax.enums import RedistributionPermission, SourceTier
from app.modules.tax.registry_models import TaxAuthority, TaxComponent, TaxJurisdiction, TaxTypeDefinition
from app.modules.tax.registry_service import MAX_ARTIFACT_BYTES

B = "/api/v1/super-admin/tax-registry"


@pytest.fixture()
def db():
    url = settings.BILLING_DATABASE_URL or ""
    if url.startswith("postgresql"):
        engine = create_engine(url)
        conn = engine.connect()
        outer = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False, autoflush=False)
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
        session = Session(bind=engine, expire_on_commit=False, autoflush=False)
        try:
            yield session
        finally:
            session.close()
            engine.dispose()


@pytest.fixture(autouse=True)
def _no_code_needed(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


@pytest.fixture()
def world(db):
    gb = TaxJurisdiction(code="ZQ", name="Enum land", level="country", country_code="ZQ", timezone="UTC")
    vat = TaxTypeDefinition(code="ZQVAT", name="Enum VAT")
    db.add_all([gb, vat])
    db.flush()
    authority = TaxAuthority(code="ZQ-AUTH", name="Enum authority", jurisdiction_id=gb.id)
    db.add(authority)
    db.flush()
    component = TaxComponent(code="ZQ-VAT", name="Enum VAT", jurisdiction_id=gb.id, tax_type_id=vat.id, authority_id=authority.id)
    reviewer = User(email="rev@enumcase.example", hashed_password="x", role=UserRole.SUPER_ADMIN, organization_id=None,
                    first_name="Rev", last_name="Iewer", is_active=True, is_verified=True, platform_role=R.TAX_REVIEWER)
    publisher = User(email="pub@enumcase.example", hashed_password="x", role=UserRole.SUPER_ADMIN, organization_id=None,
                     first_name="Pub", last_name="Lisher", is_active=True, is_verified=True, platform_role=R.TAX_PUBLISHER)
    db.add_all([component, reviewer, publisher])
    db.commit()
    return {"gb": gb, "vat": vat, "authority": authority, "component": component, "reviewer": reviewer, "publisher": publisher}


@pytest.fixture()
def as_user(db):
    def _make(user):
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app, raise_server_exceptions=False)
    yield _make
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def _register(client, world, tier="primary_legal_instrument", method="official_publication", n=1):
    return client.post(f"{B}/source-revisions", json={
        "authority_id": world["authority"].id, "source_tier": tier, "acquisition_method": method,
        "permanent_url": f"https://www.gov.uk/enum-case-{n}", "title": f"Enum case source {n}", "citation": "Act s.1",
        "language": "en"})


# ── 1. every tax enum: value or name, any case; junk still refused ──────

TAX_ENUMS = [c for c in vars(tax_enums).values()
             if isinstance(c, type) and issubclass(c, enum.Enum) and c.__module__ == tax_enums.__name__ and list(c)]


@pytest.mark.parametrize("cls", TAX_ENUMS, ids=lambda c: c.__name__)
def test_every_tax_enum_accepts_any_case_and_refuses_junk(cls):
    for member in cls:
        assert cls(member.value) is member
        assert cls(member.name) is member
        assert cls(member.value.upper()) is member
        assert cls(f" {member.name.title()} ") is member
    with pytest.raises(ValueError):
        cls("definitely-not-a-member")


# ── 2. register source: tier and acquisition method ─────────────────────

@pytest.mark.parametrize("tier,method", [
    ("PRIMARY_LEGAL_INSTRUMENT", "OFFICIAL_PUBLICATION"),      # what production sent (422 before)
    ("primary_legal_instrument", "official_publication"),      # what the screen sends now
    ("Official_Guidance", "MANUAL_VERIFIED_EXTRACTION"),
])
def test_register_source_accepts_tier_and_method_in_any_case(as_user, world, tier, method):
    r = _register(as_user(world["reviewer"]), world, tier, method)
    assert r.status_code == 201, r.text
    assert r.json()["source_tier"] == SourceTier(tier).name


def test_register_source_still_refuses_an_unknown_tier(as_user, world):
    r = _register(as_user(world["reviewer"]), world, tier="blog_post")
    assert r.status_code == 422 and "source_tier" in r.text


# ── 3. capture evidence: redistribution permission and the 413 ──────────

@pytest.mark.parametrize("permission", ["PERMITTED", "permitted", " Restricted ", "denied", "UNKNOWN"])
def test_evidence_upload_accepts_permission_in_any_case(as_user, world, permission):
    client = as_user(world["reviewer"])
    source = _register(client, world).json()
    r = client.post(f"{B}/source-revisions/{source['id']}/evidence",
                    files={"file": ("enum-case.pdf", b"%PDF-1.7 enum case " + permission.encode(), "application/pdf")},
                    data={"redistribution_permission": permission})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["evidence_status"] == "CAPTURED"
    assert body["redistribution_permission"] == RedistributionPermission(permission).name


def test_evidence_upload_refuses_an_unknown_permission(as_user, world):
    client = as_user(world["reviewer"])
    source = _register(client, world).json()
    r = client.post(f"{B}/source-revisions/{source['id']}/evidence",
                    files={"file": ("x.pdf", b"%PDF", "application/pdf")}, data={"redistribution_permission": "maybe"})
    assert r.status_code == 422


def test_evidence_over_25_mb_is_a_clear_413_and_captures_nothing(as_user, world):
    client = as_user(world["reviewer"])
    source = _register(client, world).json()
    r = client.post(f"{B}/source-revisions/{source['id']}/evidence",
                    files={"file": ("big.pdf", b"0" * (MAX_ARTIFACT_BYTES + 1), "application/pdf")},
                    data={"redistribution_permission": "permitted"})
    assert r.status_code == 413
    assert "File too large (max 25 MB)." in r.text and "FILE_TOO_LARGE" in r.text
    listed = client.get(f"{B}/source-revisions").json()["items"]
    assert next(s for s in listed if s["id"] == source["id"])["evidence_status"] == "NOT_CAPTURED"


def test_a_2_3_mb_pdf_is_accepted(as_user, world):
    client = as_user(world["reviewer"])
    source = _register(client, world).json()
    r = client.post(f"{B}/source-revisions/{source['id']}/evidence",
                    files={"file": ("vat.pdf", b"%PDF" + b"1" * int(2.3 * 1024 * 1024), "application/pdf")},
                    data={"redistribution_permission": "permitted"})
    assert r.status_code == 200, r.text


# ── 4. rates: rate kind and the status filter ───────────────────────────

@pytest.mark.parametrize("kind", ["STANDARD", "standard"])
def test_stage_rate_accepts_rate_kind_in_any_case(as_user, world, kind):
    client = as_user(world["reviewer"])
    source = _register(client, world).json()
    r = client.post(f"{B}/staged-rates", json={
        "component_id": world["component"].id, "tax_code": "STANDARD", "product_scope": "GENERAL", "rate_kind": kind,
        "rate_percent": "20", "valid_from": "2030-01-01", "source_revision_id": source["id"]})
    assert r.status_code == 201, r.text
    amended = client.patch(f"{B}/staged-rates/{r.json()['id']}", json={"rate_kind": kind.replace("STANDARD", "REDUCED").replace("standard", "reduced")})
    assert amended.status_code == 200, amended.text


@pytest.mark.parametrize("status", ["PENDING_REVIEW", "pending_review"])
def test_rate_and_market_status_filters_accept_any_case(as_user, world, status):
    client = as_user(world["reviewer"])
    assert client.get(f"{B}/staged-rates", params={"status": status}).status_code == 200
    assert client.get(f"{B}/market-availability", params={"status": status}).status_code == 200


# ── 5. market availability: transaction class and mode ──────────────────

@pytest.mark.parametrize("cls,mode", [("B2B_SERVICES", "REFERENCE_ONLY"), ("b2c_goods", "reference_only")])
def test_market_availability_accepts_class_and_mode_in_any_case(as_user, world, cls, mode):
    client = as_user(world["reviewer"])
    r = client.post(f"{B}/market-availability", json={
        "jurisdiction_id": world["gb"].id, "tax_type_id": world["vat"].id, "transaction_class": cls, "mode": mode})
    assert r.status_code == 201, r.text
    amended = client.patch(f"{B}/market-availability/{r.json()['id']}", json={"mode": mode})
    assert amended.status_code == 200, amended.text


# ── 6. approvals inbox: every kind the screen offers ────────────────────

@pytest.mark.parametrize("kind", ["staged_rate", "tax_code_set", "rule_pack", "market_availability", "activation_cancel", "rollback"])
def test_inbox_filter_accepts_every_kind_the_screen_offers(as_user, world, kind):
    r = as_user(world["publisher"]).get(f"{B}/approvals-inbox", params={"kind": kind})
    assert r.status_code == 200, r.text


def test_inbox_filter_still_refuses_an_unknown_kind(as_user, world):
    assert as_user(world["publisher"]).get(f"{B}/approvals-inbox", params={"kind": "invoice"}).status_code == 422
