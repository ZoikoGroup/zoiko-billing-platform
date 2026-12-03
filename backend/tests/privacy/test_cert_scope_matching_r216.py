"""R2-16: certification matching. seller_entity_id is required on a new scope; the request's registration (internal
EntityTaxRegistration id) is part of the match at every enforcement point; old scopes are fixed by an explicit,
audited, MFA-protected backfill; no flag moves to enforce while a scope lacks its seller."""
import uuid
from datetime import date

import pytest

from app.config import settings
from app.core.exceptions import BadRequestException
from app.modules.auth.models import PlatformRole
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import certification_enforcement as cert
from app.modules.tax import certification_resolver as resolver
from app.modules.tax import certification_service as cs
from app.modules.tax.certification_models import CapabilityFlag, TaxCertificationScope
from app.modules.tax.enums import EngineKind, TaxQuoteStatus
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.models import EntityTaxRegistration
from app.modules.tax.provider_issuance import ProviderIssuanceBlocked
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_cert_flag_enforcement import (  # noqa: F401  (fixtures and helpers are shared)
    B,
    _no_step_up,
    consumer_invoice,
    issuer,
    make_live,
    pay,
    pay_parts,
    provider_invoice,
    set_mode,
    w,
)
from tests.test_tax_phase3a_governed import quote


def _body(seller_id, **over):
    return dict(title="UK card payments", seller_ref="GB-FIX-9999", jurisdiction_code="GB",
                scenario="payment_collection", tax_route="none", payment_model="stripe_direct_charge",
                document_capability="standard_invoice", pack_version="none", seller_entity_id=seller_id, **over)


def _people(db):
    uid = uuid.uuid4().hex[:6]
    return (make_super_admin(db, f"g8{uid}@r216.example", PlatformRole.RELEASE_SIGNATORY),
            make_super_admin(db, f"ad{uid}@r216.example", PlatformRole.PLATFORM_ADMINISTRATOR),
            make_super_admin(db, f"au{uid}@r216.example", PlatformRole.AUDITOR),
            make_super_admin(db, f"pu{uid}@r216.example", PlatformRole.TAX_PUBLISHER))


def _registration(w):
    return w["db"].query(EntityTaxRegistration).filter(EntityTaxRegistration.seller_entity_id == w["entity"].id).one()


# ── (1) seller required on create ───────────────────────────────────────

def test_a_scope_needs_an_existing_seller_legal_entity(db_session, client_for):
    g8, *_ = _people(db_session)
    org = make_organization(db_session, code="R216A", name="R216 Org")
    seller = LegalEntityService(db_session).ensure_default_entity(org.id)
    body = _body(seller.id)
    missing = {k: v for k, v in body.items() if k != "seller_entity_id"}
    r = client_for(g8).post(f"{B}/scopes", json=missing)
    assert r.status_code == 422 and "seller_entity_id" in r.text
    r = client_for(g8).post(f"{B}/scopes", json=_body(999999))
    assert r.status_code == 400 and "seller legal entity does not exist" in r.text
    assert db_session.query(TaxCertificationScope).count() == 0
    r = client_for(g8).post(f"{B}/scopes", json=body)
    assert r.status_code == 201, r.text
    with pytest.raises(BadRequestException, match="seller_entity_id is required"):    # the service refuses too
        cs.create_scope(db_session, g8, **missing)


def test_a_registration_must_belong_to_the_seller_and_is_not_allowed_on_payment_or_export_scopes(w, client_for):
    db = w["db"]
    g8, *_ = _people(db)
    reg = _registration(w)
    other_org = make_organization(db, code="R216B", name="Other Org")
    other = LegalEntityService(db).ensure_default_entity(other_org.id)
    native = dict(title="UK native", seller_ref="GB-FIX-1111", jurisdiction_code="GB", scenario="b2c_services",
                  tax_route="native_rule_pack", payment_model="none", document_capability="standard_invoice",
                  pack_version="p@1")
    r = client_for(g8).post(f"{B}/scopes", json={**native, "seller_entity_id": other.id,
                                                  "registration_entity_id": reg.id})
    assert r.status_code == 400 and "registration does not exist for this seller" in r.text
    r = client_for(g8).post(f"{B}/scopes", json=_body(w["entity"].id, registration_entity_id=reg.id))
    assert r.status_code == 400 and "carries no registration" in r.text
    ok = client_for(g8).post(f"{B}/scopes", json={**native, "seller_entity_id": w["entity"].id,
                                                   "registration_entity_id": reg.id})
    assert ok.status_code == 201, ok.text
    assert ok.json()["registration_ref"].endswith(reg.registration_number_last4)
    assert "registration_entity_id" not in ok.json() and "seller_entity_id" not in ok.json()
    again = client_for(g8).post(f"{B}/scopes", json={**native, "seller_ref": "GB-FIX-2222",
                                                      "seller_entity_id": w["entity"].id,
                                                      "registration_entity_id": reg.id})
    assert again.status_code == 400 and "already exists" in again.text               # one scope per identity


# ── (2) the registration is part of the match, per enforcement point ─────

def test_resolver_rule_exact_equality_none_matches_none_only(db_session):
    parts = dict(seller_entity_id=7, jurisdiction_code="GB", scenario="b2c_services", tax_route="native_rule_pack",
                 pack_version="p@1", document_capability="standard_invoice")
    bound = make_live(db_session, {**parts, "payment_model": "none", "registration_entity_id": 11}, "TAX_NATIVE")

    def go(**over):
        return resolver.resolve_scope(db_session, capability=CapabilityFlag.TAX_NATIVE, **{**parts, **over})

    assert go(registration_entity_id=11).allowed
    assert go(registration_entity_id=12).reason_code == "CERT_NO_SCOPE"               # another registration
    assert go().reason_code == "CERT_NO_SCOPE"                                         # none: a bound scope is no wildcard
    bound.registration_entity_id = None
    db_session.commit()
    assert go().allowed
    assert go(registration_entity_id=11).reason_code == "CERT_NO_SCOPE"                # a scope with none is no wildcard either


def test_native_determination_matches_the_activations_registration(w):
    db = w["db"]
    reg = _registration(w)
    q = quote(w, consumer_invoice(w, "R1"))
    _, parts = cert.quote_flag_and_parts(db, q)
    assert parts[0]["registration_entity_id"] == reg.id                                # the internal id, not the masked value
    set_mode(db, "TAX_NATIVE", "enforce")
    scope = make_live(db, {**parts[0], "registration_entity_id": None}, "TAX_NATIVE")
    assert quote(w, consumer_invoice(w, "R2")).refusal_code == "CERT_NO_SCOPE"         # no registration on the scope: refused
    scope.registration_entity_id = reg.id + 100
    db.commit()
    assert quote(w, consumer_invoice(w, "R3")).refusal_code == "CERT_NO_SCOPE"         # someone else's registration: refused
    scope.registration_entity_id = reg.id
    db.commit()
    assert quote(w, consumer_invoice(w, "R4")).status == TaxQuoteStatus.QUOTED


def test_a_legal_basis_request_carries_no_registration(db_session):
    parts = cert.tax_parts(db_session, seller_entity_id=5, kind=EngineKind.NATIVE_RULE_PACK, pack_version="p@1",
                           entries=[(None, resolver.TransactionClass.B2C_SERVICES, None)], currency="GBP",
                           tax_date=date(2026, 1, 1))
    assert parts[0]["registration_entity_id"] is None                                  # three-tuples stay supported
    bound = [(None, resolver.TransactionClass.B2C_SERVICES, None, 9), (None, resolver.TransactionClass.B2C_SERVICES, None, 10)]
    two = cert.tax_parts(db_session, seller_entity_id=5, kind=EngineKind.NATIVE_RULE_PACK, pack_version="p@1",
                         entries=bound, currency="GBP", tax_date=date(2026, 1, 1))
    assert sorted(p["registration_entity_id"] for p in two) == [9, 10]                # each registration is checked


def test_provider_begin_needs_the_registration_bound_scope(w):
    db = w["db"]
    reg = _registration(w)
    inv, q = provider_invoice(w, "RP1")
    _, parts = cert.quote_flag_and_parts(db, q)
    assert parts[0]["registration_entity_id"] == reg.id
    set_mode(db, "TAX_PROVIDER", "enforce")
    s = make_live(db, {**parts[0], "registration_entity_id": None}, "TAX_PROVIDER")
    with pytest.raises(ProviderIssuanceBlocked, match="CERT_NO_SCOPE"):
        issuer(w).begin(inv, q, w["maker"].id)
    s.registration_entity_id = reg.id
    db.commit()
    assert issuer(w).begin(inv, q, w["maker"].id) is not None


def test_e_invoice_check_matches_the_registration(w):
    db = w["db"]
    reg = _registration(w)
    q = quote(w, consumer_invoice(w, "RE1"))
    flag, parts = cert.quote_flag_and_parts(db, q, document_capability="e_invoice")
    s = make_live(db, {**parts[0], "registration_entity_id": None}, "E_INVOICE")
    out = cert.check_quote(db, q, "tax.einvoice.register", document_capability="e_invoice",
                           flag=CapabilityFlag.E_INVOICE)
    assert out.blocked and out.code == "CERT_NO_SCOPE"                                 # E_INVOICE enforces by default
    s.registration_entity_id = reg.id
    db.commit()
    assert not cert.check_quote(db, q, "tax.einvoice.register", document_capability="e_invoice",
                                flag=CapabilityFlag.E_INVOICE).blocked


def test_payment_and_export_requests_carry_no_registration(pay):
    db = pay["db"]
    parts = cert.payment_parts(db, pay["inv"])
    assert parts[0].get("registration_entity_id") is None
    set_mode(db, "PAYMENTS", "enforce")
    bound = make_live(db, {**pay_parts(pay), "registration_entity_id": 3}, "PAYMENTS")
    assert cert.evaluate(db, "PAYMENTS", "t", parts).blocked                           # a registration-bound scope never serves payments
    bound.registration_entity_id = None
    db.commit()
    assert not cert.evaluate(db, "PAYMENTS", "t", parts).blocked
    set_mode(db, "REPORTING", "enforce")                                               # accounting export (whole run)
    ex = cert.export_parts(db, pay["org"].id, "zoikosuite")
    assert ex[0].get("registration_entity_id") is None
    scope = make_live(db, {**ex[0], "registration_entity_id": 3}, "REPORTING")
    assert cert.evaluate(db, "REPORTING", "t", ex).blocked
    scope.registration_entity_id = None
    db.commit()
    assert not cert.evaluate(db, "REPORTING", "t", ex).blocked


def test_audit_mode_logs_the_unmatched_registration_and_lets_the_request_through(w):
    db = w["db"]
    q = quote(w, consumer_invoice(w, "RA1"))
    _, parts = cert.quote_flag_and_parts(db, q)
    make_live(db, {**parts[0], "registration_entity_id": None}, "TAX_NATIVE")
    q2 = quote(w, consumer_invoice(w, "RA2"))                                          # audit (default): through
    assert q2.status == TaxQuoteStatus.QUOTED
    rows = [r for r in db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "tax_cert_enforcement")
            if r.metadata_.get("kind") == "would_have_blocked"]
    assert rows and rows[-1].metadata_["reason_code"] == "CERT_NO_SCOPE"


# ── (3) backfill of old scopes ──────────────────────────────────────────

URL = f"{B}/unmatched-scopes"


def _old_scope(db, registration_ref=None, **over):
    s = make_live(db, dict(seller_entity_id=None, jurisdiction_code="GB", scenario="b2c_services",
                           tax_route="native_rule_pack", pack_version=f"old@{uuid.uuid4().hex[:4]}",
                           document_capability="standard_invoice"), "TAX_NATIVE")
    s.registration_ref = registration_ref
    for k, v in over.items():
        setattr(s, k, v)
    db.commit()
    return s


def test_unmatched_list_shows_scopes_without_seller_or_registration_key_and_no_internal_ids(w, client_for):
    db = w["db"]
    g8, _, aud, pub = _people(db)
    a = _old_scope(db)
    b = _old_scope(db, registration_ref="••••TURE", seller_entity_id=w["entity"].id)
    _old_scope(db, seller_entity_id=w["entity"].id)                                    # complete: not listed
    for who in (g8, aud, pub):
        r = client_for(who).get(URL)
        assert r.status_code == 200 and r.json()["count"] == 2
    listed = client_for(g8).get(URL)
    items = {i["id"]: i for i in listed.json()["items"]}
    assert items[a.id]["missing"] == ["seller_entity_id"] and items[b.id]["missing"] == ["registration_entity_id"]
    assert '"seller_entity_id":' not in listed.text.replace(" ", "")                   # names only, never ids


def test_backfill_sets_seller_and_registration_with_reason_mfa_and_audit(w, client_for, monkeypatch):
    db = w["db"]
    g8, admin, aud, pub = _people(db)
    reg = _registration(w)
    s = _old_scope(db, registration_ref="••••" + reg.registration_number_last4)
    body = {"mappings": [{"scope_id": s.id, "seller_entity_id": w["entity"].id, "registration_entity_id": reg.id}],
            "reason": "mapped from the legacy certification file, ref CR-17"}
    for who in (aud, pub, admin):                                                      # nobody without the capability
        assert client_for(who).post(f"{URL}/identity", json=body).status_code == 403
    assert client_for(g8).post(f"{URL}/identity", json={**body, "reason": "short"}).status_code == 422
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)               # MFA required: nothing written without it
    refused = client_for(g8).post(f"{URL}/identity", json=body)
    assert refused.status_code != 200
    db.refresh(s)
    assert s.seller_entity_id is None and s.registration_entity_id is None
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    ok = client_for(g8).post(f"{URL}/identity", json=body)
    assert ok.status_code == 200, ok.text
    assert ok.json() == {"updated": [s.id], "remaining_unmatched": 0}
    db.refresh(s)
    assert s.seller_entity_id == w["entity"].id and s.registration_entity_id == reg.id
    entry = [r for r in db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "tax_certification_scope",
                                                          PlatformAuditLog.entity_id == s.id)
             if r.metadata_.get("kind") == "identity"]
    assert len(entry) == 1 and entry[0].actor_id == g8.id and "CR-17" in entry[0].reason
    scope_parts = dict(seller_entity_id=w["entity"].id, registration_entity_id=reg.id, jurisdiction_code="GB",
                       scenario="b2c_services", tax_route="native_rule_pack", pack_version=s.pack_version,
                       document_capability="standard_invoice")
    assert resolver.resolve_scope(db, capability=CapabilityFlag.TAX_NATIVE, **scope_parts).allowed   # it now matches


def test_backfill_never_guesses_or_overwrites_and_is_all_or_nothing(w, client_for):
    db = w["db"]
    g8, *_ = _people(db)
    reg = _registration(w)
    other_org = make_organization(db, code="R216C", name="Third Org")
    other = LegalEntityService(db).ensure_default_entity(other_org.id)
    a, b = _old_scope(db), _old_scope(db, registration_ref="••••ZZZZ")
    reason = "mapped from the legacy certification file"

    def post(maps):
        return client_for(g8).post(f"{URL}/identity", json={"mappings": maps, "reason": reason})

    assert post([{"scope_id": a.id}]).status_code == 400                               # no mapping given: never guessed
    assert post([{"scope_id": a.id, "seller_entity_id": 424242}]).status_code == 400   # unknown seller
    r = post([{"scope_id": a.id, "seller_entity_id": other.id, "registration_entity_id": reg.id}])
    assert r.status_code == 400 and "registration does not exist for this seller" in r.text
    r = post([{"scope_id": b.id, "seller_entity_id": w["entity"].id, "registration_entity_id": reg.id}])
    assert r.status_code == 400 and "masked registration reference" in r.text         # typo check against the last four
    r = post([{"scope_id": a.id, "seller_entity_id": w["entity"].id}, {"scope_id": b.id, "seller_entity_id": 424242}])
    assert r.status_code == 400
    db.refresh(a)
    assert a.seller_entity_id is None                                                  # all or nothing
    assert post([{"scope_id": a.id, "seller_entity_id": w["entity"].id}]).status_code == 200
    r = post([{"scope_id": a.id, "seller_entity_id": other.id}])
    assert r.status_code == 400 and "already has a seller" in r.text                   # never overwritten here
    assert post([{"scope_id": a.id, "seller_entity_id": w["entity"].id}, {"scope_id": a.id}]).status_code == 400


# ── (4) guard: no flag leaves audit while a scope lacks its seller ──────

def test_mode_cannot_move_to_enforce_while_a_scope_lacks_a_seller(w, client_for):
    db = w["db"]
    g8, admin, *_ = _people(db)
    old = _old_scope(db)
    url = f"{B}/modes/PAYMENTS"
    body = {"mode": "enforce", "reason": "audit review is clean"}
    r = client_for(admin).put(url, json=body)
    assert r.status_code == 409 and "1 certification scope" in r.text and "CERT_SCOPES_UNMATCHED" in r.text
    assert cert.get_mode(db, "PAYMENTS") == "audit"
    assert client_for(admin).put(url, json={**body, "mode": "off"}).status_code == 200    # relaxing is never blocked
    assert client_for(admin).put(url, json={**body, "mode": "audit"}).status_code == 200
    assert client_for(admin).put(f"{B}/modes/REPORTING", json=body).status_code == 409   # every flag, not only one
    old.seller_entity_id = w["entity"].id
    db.commit()
    assert client_for(admin).put(url, json=body).status_code == 200
    assert cert.get_mode(db, "PAYMENTS") == "enforce"


def test_migration_is_chained_from_the_previous_head_with_a_working_downgrade():
    import importlib.util
    import pathlib

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend = pathlib.Path(__file__).resolve().parents[2]
    script = ScriptDirectory.from_config(Config(str(backend / "alembic.ini")))
    assert len(script.get_heads()) == 1
    path = next((backend / "alembic" / "versions").glob("*_cert_scope_registration.py"))
    spec = importlib.util.spec_from_file_location("mig_cert_reg", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert callable(mod.upgrade) and callable(mod.downgrade) and mod.down_revision == "c9e1a3b5d7f0"
    src = path.read_text(encoding="utf-8")
    assert 'ondelete="SET NULL"' in src and "create_index" in src and "drop_column" in src
    col = TaxCertificationScope.__table__.c.registration_entity_id
    assert col.nullable and col.index and next(iter(col.foreign_keys)).ondelete == "SET NULL"
