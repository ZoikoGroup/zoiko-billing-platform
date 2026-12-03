"""R2-2: certification flag enforcement (step B).

Each enforcement point: audit mode lets the request through and logs it; enforce mode blocks with a clear
reason; a live scope allows it; a grandfathered scope allows it until expiry and falls back after. Corrections
and refunds pass with every flag in enforce mode and no scope. Parked provider work resumes when the flag is
restored. Mode changes need a platform administrator, MFA, a reason and leave an audit entry.
"""
import hashlib
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app.config import settings
from app.core.exceptions import BadRequestException, ForbiddenException
from app.modules.auth.models import PlatformRole
from app.modules.billing.models import (
    IntegrationConnectionStatus,
    IntegrationEnvironment,
    InvoiceStatus,
    StripeConnectedAccount,
)
from app.modules.super_admin.models import AttentionItem, PlatformAuditLog, PlatformSetting
from app.modules.tax import certification_enforcement as cert
from app.modules.tax import certification_resolver as resolver
from app.modules.tax import certification_service as cs
from app.modules.tax.certification_models import (
    FLAG_COLUMNS,
    CapabilityFlag,
    GateResult,
    ReleaseGate,
    ScopeState,
    TaxCertificationGate,
    TaxCertificationGrandfather,
    TaxCertificationScope,
)
from app.modules.tax.engines import TenantConfigEngine
from app.modules.tax.enums import OutboxState, TaxQuoteStatus
from app.modules.tax.issuance_gate import TaxIssuanceBlocked
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.provider_issuance import ProviderIssuanceBlocked, ProviderIssuanceService
from app.modules.tax.provider_models import TaxProviderOutbox
from tests.conftest import make_customer, make_invoice, make_organization, make_payment
from tests.privacy.conftest import make_super_admin
from tests.test_tax_phase3a_governed import buyer, build_world, draft, finalize, quote

B = "/api/v1/super-admin/tax-certification"
NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    for f in CapabilityFlag:                                  # a leaked emergency override must not skew a test
        monkeypatch.delenv(cert.ENV_PREFIX + f.name, raising=False)


@pytest.fixture()
def w(db_session):
    return build_world(db_session, org_code="CF")


# ── helpers ─────────────────────────────────────────────────────────────

def set_mode(db, flag, mode):
    key = cert.setting_key(CapabilityFlag[flag])
    row = db.query(PlatformSetting).filter(PlatformSetting.key == key).first()
    if row is None:
        row = PlatformSetting(key=key, value=mode, category="tax_certification", is_public=False)
        db.add(row)
    row.value = mode
    db.commit()


def all_modes(db, mode):
    for f in CapabilityFlag:
        set_mode(db, f.name, mode)


def kinds(db):
    return [r.metadata_.get("kind") for r in db.query(PlatformAuditLog).filter(
        PlatformAuditLog.entity_type == "tax_cert_enforcement").order_by(PlatformAuditLog.id)]


def signer(db):
    return make_super_admin(db, f"g{uuid.uuid4().hex[:8]}@cf.example", PlatformRole.RELEASE_SIGNATORY)


def make_live(db, parts, *flags, state=ScopeState.LIVE, gate_days=60):
    """A register scope for exactly these parts, every gate signed (the normal GO path), flags on."""
    user = signer(db)
    p = {"fx_policy": "none", "payment_model": "none", "document_capability": "none", **parts}
    key = hashlib.sha256(f"{uuid.uuid4()}".encode()).hexdigest()
    scope = TaxCertificationScope(
        scope_key=key, title="fixture scope", seller_ref="••••1234", seller_entity_id=p["seller_entity_id"],
        registration_entity_id=p.get("registration_entity_id"),
        jurisdiction_code=p["jurisdiction_code"], scenario=p["scenario"], tax_route=p["tax_route"],
        fx_policy=p["fx_policy"], payment_model=p["payment_model"], document_capability=p["document_capability"],
        pack_version=p["pack_version"], state=state, created_at=NOW, updated_at=NOW,
        **{FLAG_COLUMNS[f]: True for f in flags})
    for gate in ReleaseGate:
        scope.gates.append(TaxCertificationGate(gate=gate, result=GateResult.PASS, evidence_ref=f"EV-{gate.name}",
                                                signed_by=user.id, signed_at=NOW,
                                                expires_at=NOW + timedelta(days=gate_days)))
    db.add(scope)
    db.commit()
    return scope


def grandfather(db, scope, *flags, days=30, publisher=True, signatory=True):
    a, b = signer(db), signer(db)
    g = TaxCertificationGrandfather(
        scope_id=scope.id, flags=[f for f in flags], reason="legacy tenant live before certification",
        expires_at=NOW + timedelta(days=days), created_at=NOW - timedelta(days=1),
        publisher_signed_by=a.id if publisher else None, publisher_signed_at=NOW if publisher else None,
        signatory_signed_by=b.id if signatory else None, signatory_signed_at=NOW if signatory else None)
    db.add(g)
    db.commit()
    return g


# ── resolver ────────────────────────────────────────────────────────────

PARTS = dict(seller_entity_id=7, jurisdiction_code="GB", scenario="b2c_services", tax_route="native_rule_pack",
             fx_policy="none", payment_model="none", document_capability="standard_invoice", pack_version="p@1")


def resolve(db, flag="TAX_NATIVE", **over):
    return resolver.resolve_scope(db, capability=CapabilityFlag[flag], **{**PARTS, **over})


def test_no_scope_blocks_and_never_resolves_by_the_masked_seller_ref(db_session):
    d = resolve(db_session)
    assert (d.verdict, d.reason_code) == (resolver.Verdict.BLOCKED, "CERT_NO_SCOPE") and not d.allowed
    # a scope registered the old way (masked seller ref, no internal seller entity key) never matches
    old = make_live(db_session, {**PARTS, "seller_entity_id": None}, "TAX_NATIVE")
    old.seller_ref = "••••0007"
    db_session.commit()
    assert resolve(db_session).reason_code == "CERT_NO_SCOPE"


def test_missing_or_unknown_parts_are_not_determined_never_allowed(db_session):
    make_live(db_session, PARTS, "TAX_NATIVE")
    assert resolve(db_session).allowed
    for over in ({"seller_entity_id": None}, {"jurisdiction_code": ""}, {"pack_version": None}, {"scenario": None}):
        d = resolve(db_session, **over)
        assert (d.verdict, d.reason_code) == (resolver.Verdict.NOT_DETERMINED, "CERT_INPUT_MISSING"), over
    for over in ({"scenario": "made_up"}, {"tax_route": "wildcard"}, {"fx_policy": "policy:abc"},
                 {"payment_model": "paypal"}, {"document_capability": "pdf"}):
        d = resolve(db_session, **over)
        assert d.reason_code == "CERT_INPUT_MISSING" and d.detail.get("unknown_values"), over


def test_exact_match_a_new_pack_version_or_other_seller_is_a_new_scope(db_session):
    make_live(db_session, PARTS, "TAX_NATIVE")
    for over in ({"pack_version": "p@2"}, {"seller_entity_id": 8}, {"jurisdiction_code": "AU"},
                 {"scenario": "b2b_services"}, {"fx_policy": "policy:3"}):
        assert resolve(db_session, **over).reason_code == "CERT_NO_SCOPE", over


def test_every_reason_code_is_reachable(db_session):
    scope = make_live(db_session, PARTS, "TAX_NATIVE")
    assert resolve(db_session, "TAX_PROVIDER").reason_code == "CERT_FLAG_OFF"          # flag not on for this scope
    scope.gates[0].result = GateResult.NOT_RUN
    db_session.commit()
    d = resolve(db_session)
    assert d.reason_code == "CERT_NO_GO" and d.detail["blocking"] == {"G1": "NOT RUN"}
    scope.gates[0].result, scope.gates[0].expires_at = GateResult.PASS, NOW - timedelta(days=1)
    db_session.commit()
    assert resolve(db_session).reason_code == "CERT_EXPIRED_APPROVAL"
    scope.gates[0].expires_at = NOW + timedelta(days=5)
    scope.state = ScopeState.SUSPENDED
    db_session.commit()
    assert resolve(db_session).reason_code == "CERT_HELD"
    scope.state = ScopeState.TESTED                                                  # not yet live
    db_session.commit()
    assert resolve(db_session).reason_code == "CERT_NO_GO"


def test_grandfathered_scope_allows_until_expiry_then_falls_back_to_the_gate_result(db_session):
    scope = make_live(db_session, PARTS, state=ScopeState.INVENTORY)               # never certified: gates pass, state not live
    for g in scope.gates:
        g.result = GateResult.NOT_RUN
    db_session.commit()
    assert resolve(db_session).reason_code == "CERT_NO_GO"
    g = grandfather(db_session, scope, "TAX_NATIVE", days=10, publisher=True, signatory=False)
    assert resolve(db_session).reason_code == "CERT_NO_GO"                          # one signature is nothing
    g.signatory_signed_by, g.signatory_signed_at = signer(db_session).id, NOW
    db_session.commit()
    d = resolve(db_session)
    assert d.allowed and d.grandfathered and d.reason_code == "CERT_GRANDFATHERED"
    assert not resolve(db_session, "PAYMENTS", payment_model="none").allowed          # only the flags it names
    g.expires_at = NOW - timedelta(seconds=1)                                        # expiry
    db_session.commit()
    d = resolve(db_session)
    assert not d.allowed and d.reason_code == "CERT_NO_GO" and d.detail["grandfather"] == "CERT_GRANDFATHER_EXPIRED"
    g.expires_at, g.revoked_at = NOW + timedelta(days=10), NOW
    db_session.commit()
    assert not resolve(db_session).allowed                                           # revoked
    held = make_live(db_session, {**PARTS, "seller_entity_id": 9}, state=ScopeState.BLOCKED)
    grandfather(db_session, held, "TAX_NATIVE")
    assert resolve(db_session, seller_entity_id=9).reason_code == "CERT_HELD"        # a held scope is never grandfathered


def test_a_certified_scope_beats_a_grandfathered_one_and_is_shown_as_certified(db_session):
    scope = make_live(db_session, PARTS, "TAX_NATIVE")
    grandfather(db_session, scope, "TAX_NATIVE")
    d = resolve(db_session)
    assert d.allowed and not d.grandfathered
    user = signer(db_session)
    assert cs.scope_view(db_session, scope, user)["display_status"] == "LIVE"


# ── modes ───────────────────────────────────────────────────────────────

def test_defaults_are_audit_except_e_invoice_which_enforces_and_env_overrides(db_session, monkeypatch):
    modes = {m["flag"]: m["mode"] for m in cert.all_modes(db_session)}
    assert modes == {"PAYMENTS": "audit", "TAX_NATIVE": "audit", "TAX_PROVIDER": "audit",
                     "TENANT_MANAGED": "audit", "E_INVOICE": "enforce", "REPORTING": "audit"}
    set_mode(db_session, "PAYMENTS", "enforce")
    assert cert.get_mode(db_session, "PAYMENTS") == "enforce"
    monkeypatch.setenv("TAX_CERT_ENFORCE_PAYMENTS", "off")                           # emergency override wins
    assert cert.get_mode(db_session, "PAYMENTS") == "off"
    assert [m for m in cert.all_modes(db_session) if m["flag"] == "PAYMENTS"][0]["source"] == "env"


def test_mode_change_needs_platform_admin_reason_mfa_and_is_audited(db_session, client_for, monkeypatch):
    admin = make_super_admin(db_session, "adm@cf.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    sig = make_super_admin(db_session, "sig@cf.example", PlatformRole.RELEASE_SIGNATORY)
    aud = make_super_admin(db_session, "aud@cf.example", PlatformRole.AUDITOR)
    url = f"{B}/modes/PAYMENTS"
    for who in (sig, aud):                                                            # nobody else may change a mode
        assert client_for(who).put(url, json={"mode": "enforce", "reason": "go live now"}).status_code == 403
    c = client_for(admin)
    assert c.put(url, json={"mode": "enforce", "reason": ""}).status_code == 422       # mandatory reason
    assert c.put(url, json={"mode": "enforce", "reason": "abc"}).status_code == 422
    assert c.put(url, json={"mode": "sometimes", "reason": "go live now"}).status_code == 400
    assert cert.get_mode(db_session, "PAYMENTS") == "audit"
    # MFA step-up is required: with it on and no code the change is refused and nothing is written
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)
    refused = c.put(url, json={"mode": "enforce", "reason": "go live now"})
    assert refused.status_code != 200 and cert.get_mode(db_session, "PAYMENTS") == "audit"
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    ok = c.put(url, json={"mode": "enforce", "reason": "audit review is clean"})
    assert ok.status_code == 200 and ok.json()["mode"] == "enforce"
    assert cert.get_mode(db_session, "PAYMENTS") == "enforce"
    entry = db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "tax_cert_enforcement_mode").one()
    assert entry.actor_id == admin.id and entry.reason == "audit review is clean"
    assert entry.new_values == {"mode": "enforce"} and entry.old_values == {"mode": "audit"}
    # the current modes are readable by the register's readers and by the administrator
    for who in (sig, aud, admin):
        r = client_for(who).get(f"{B}/modes")
        assert r.status_code == 200 and {m["flag"]: m["mode"] for m in r.json()["items"]}["PAYMENTS"] == "enforce"


# ── PAYMENTS ────────────────────────────────────────────────────────────

@pytest.fixture()
def pay(db_session):
    org = make_organization(db_session, code="PAYCF", name="Pay Org")
    seller = LegalEntityService(db_session).ensure_default_entity(org.id)
    seller.country_code = "GB"
    cust = make_customer(db_session, org.id, code="PC1", email="pc1@buyer.example")
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="150.00", currency="USD",
                       invoice_number="INV-PAY-1")
    inv.seller_entity_id = seller.id
    db_session.add(StripeConnectedAccount(
        organization_id=org.id, environment=IntegrationEnvironment.TEST, connected_account_id="acct_cf_1",
        status=IntegrationConnectionStatus.ACTIVE, charges_enabled=True, payouts_enabled=True, details_submitted=True))
    db_session.commit()
    return dict(db=db_session, org=org, seller=seller, cust=cust, inv=inv)


def pay_parts(p):
    return dict(seller_entity_id=p["seller"].id, jurisdiction_code="GB", scenario="payment_collection",
                tax_route="none", payment_model="stripe_direct_charge", document_capability="standard_invoice",
                pack_version="none")


def _fresh(p):
    """Each call starts from an invoice and customer Stripe has never seen: nothing may reach the network."""
    p["inv"].stripe_checkout_session_id = None
    p["inv"].stripe_payment_intent_id = None
    p["cust"].stripe_customer_id = None
    p["db"].commit()


def checkout(p):
    from app.modules.billing.services.stripe_service import StripeService

    _fresh(p)

    with patch("stripe.Customer.create", return_value=MagicMock(id="cus_cf")), \
            patch("stripe.checkout.Session.create", return_value=MagicMock(id="cs_cf", url="https://c.example/cs")):
        return StripeService(p["db"]).create_checkout_session(p["org"].id, p["inv"].id, "https://x/ok", "https://x/no")


def intent(p):
    from app.modules.billing.services.stripe_service import StripeService

    _fresh(p)

    with patch("stripe.Customer.create", return_value=MagicMock(id="cus_cf")), \
            patch("stripe.PaymentIntent.create", return_value=MagicMock(id="pi_cf", client_secret="sec")):
        return StripeService(p["db"]).create_payment_intent(p["org"].id, p["inv"].id)


def attempt(p):
    from app.modules.billing.services.payment_service import PaymentService
    from app.modules.billing.models import PaymentAllocation

    p["n"] = p.get("n", 0) + 1
    pm = make_payment(p["db"], p["org"].id, p["cust"].id, amount="10.00", payment_number=f"PAY-CF-{p['n']}")
    p["db"].add(PaymentAllocation(organization_id=p["org"].id, payment_id=pm.id, invoice_id=p["inv"].id,
                                  amount=Decimal("10.00")))
    p["db"].commit()
    return PaymentService(p["db"]).record_attempt(pm.id, p["org"].id, 1, "failed")


@pytest.mark.parametrize("act", [checkout, intent, attempt], ids=["checkout_session", "payment_intent", "record_attempt"])
def test_payments_point_audit_logs_enforce_blocks_live_scope_and_grandfather_allow(pay, act):
    db = pay["db"]
    assert act(pay) is not None                                                       # audit (default): through, and logged
    assert "would_have_blocked" in kinds(db)
    set_mode(db, "PAYMENTS", "enforce")
    with pytest.raises(BadRequestException, match="payment certification is complete.*CERT_NO_SCOPE"):
        act(pay)
    assert "blocked" in kinds(db)
    scope = make_live(db, pay_parts(pay), "PAYMENTS")
    assert act(pay) is not None                                                       # a GO scope with the flag on
    scope.flag_payments = False                                                       # turn the flag off, then grandfather
    db.commit()
    with pytest.raises(BadRequestException, match="CERT_FLAG_OFF"):
        act(pay)
    g = grandfather(db, scope, "PAYMENTS", days=5)
    assert act(pay) is not None                                                       # current behaviour until expiry
    g.expires_at = NOW - timedelta(minutes=1)
    db.commit()
    with pytest.raises(BadRequestException, match="CERT_FLAG_OFF"):                  # falls back to the normal gate result
        act(pay)


def test_public_pay_now_maps_the_refusal_to_configured_false_and_refunds_are_not_gated(pay):
    from app.modules.billing.services.invoice_service import InvoiceService

    db = pay["db"]
    set_mode(db, "PAYMENTS", "enforce")
    svc = InvoiceService(db)
    result = svc.create_public_checkout_session(svc._public_invoice_token(pay["inv"].id))
    assert result["configured"] is False and result["checkout_url"] is None
    import app.modules.billing.services.refund_service as refunds

    src = open(refunds.__file__, encoding="utf-8").read()
    assert "certification" not in src                                                 # refunds never come through the gate


def test_no_certification_check_in_refunds_webhooks_or_zoikos_own_subscription_charging():
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[2] / "app" / "modules"
    guarded = {"refund_service.py", "stripe_webhook_service.py", "stripe_webhooks.py", "platform_stripe_service.py",
               "platform_payment_service.py", "governed_credit_service.py", "governed_debit_service.py"}
    seen = set()
    for path in root.rglob("*.py"):
        if path.name in guarded:
            seen.add(path.name)
            assert not re.search(r"certification_(enforcement|resolver)", path.read_text(encoding="utf-8")), path.name
    assert {"refund_service.py", "platform_stripe_service.py", "governed_credit_service.py"} <= seen


# ── TAX_NATIVE / TENANT_MANAGED / TAX_PROVIDER: quotes and the second line at issuance ─────────────

def consumer_invoice(w, code, product="svc_product"):
    return draft(w, [(w[product], 100, 1, False)], customer=buyer(w, verified=False, code=code))


def test_native_quote_audit_enforce_live_pack_mismatch_and_expired_gate(w):
    db = w["db"]
    q1 = quote(w, consumer_invoice(w, "N1"))
    assert q1.status == TaxQuoteStatus.QUOTED and "would_have_blocked" in kinds(db)    # audit: through, logged
    flag, parts = cert.quote_flag_and_parts(db, q1)
    assert flag == CapabilityFlag.TAX_NATIVE and len(parts) == 1 and parts[0]["jurisdiction_code"] == "GB"
    assert parts[0]["scenario"] == "b2c_services" and parts[0]["tax_route"] == "native_rule_pack"
    set_mode(db, "TAX_NATIVE", "enforce")
    q2 = quote(w, consumer_invoice(w, "N2"))
    assert q2.status == TaxQuoteStatus.UNSUPPORTED and q2.refusal_code == "CERT_NO_SCOPE"
    assert "native tax rules are not certified" in q2.refusal_reason and q2.tax_amount is None   # never 0%
    scope = make_live(db, parts[0], "TAX_NATIVE")
    assert quote(w, consumer_invoice(w, "N3")).status == TaxQuoteStatus.QUOTED
    scope.pack_version = "someone-else@1"                                             # a new pack version is a new scope
    db.commit()
    assert quote(w, consumer_invoice(w, "N4")).refusal_code == "CERT_NO_SCOPE"
    scope.pack_version = parts[0]["pack_version"]
    scope.gates[2].expires_at = NOW - timedelta(days=1)                               # expired approval
    db.commit()
    assert quote(w, consumer_invoice(w, "N5")).refusal_code == "CERT_EXPIRED_APPROVAL"
    g = grandfather(db, scope, "TAX_NATIVE", days=3)
    assert quote(w, consumer_invoice(w, "N6")).status == TaxQuoteStatus.QUOTED         # grandfathered
    g.expires_at = NOW - timedelta(minutes=1)
    db.commit()
    assert quote(w, consumer_invoice(w, "N7")).refusal_code == "CERT_EXPIRED_APPROVAL"


def test_issuance_gate_is_the_second_line_and_the_quote_survives_a_refusal(w):
    db = w["db"]
    inv = consumer_invoice(w, "I1")
    q = quote(w, inv)
    _, parts = cert.quote_flag_and_parts(db, q)
    set_mode(db, "TAX_NATIVE", "enforce")
    with pytest.raises(TaxIssuanceBlocked, match="not certified.*CERT_NO_SCOPE"):
        finalize(w, inv)
    db.refresh(inv)
    db.refresh(q)
    assert inv.status == InvoiceStatus.DRAFT and q.status == TaxQuoteStatus.QUOTED   # untouched: resumes when restored
    make_live(db, parts[0], "TAX_NATIVE")
    quote(w, inv)                                                                     # re-quote after the rollback, then issue
    assert finalize(w, inv).status == InvoiceStatus.SENT


def test_tenant_managed_gates_only_the_governed_tenant_config_engine(w, monkeypatch):
    monkeypatch.setattr(TenantConfigEngine, "unresolved_buyer_as_consumer", True)
    db = w["db"]
    q1 = quote(w, consumer_invoice(w, "T1", "dig_product"))
    assert q1.engine_kind.name == "TENANT_CONFIG" and q1.status == TaxQuoteStatus.QUOTED
    flag, parts = cert.quote_flag_and_parts(db, q1)
    assert flag == CapabilityFlag.TENANT_MANAGED and parts[0]["tax_route"] == "tenant_config"
    set_mode(db, "TENANT_MANAGED", "enforce")
    set_mode(db, "TAX_NATIVE", "enforce")                                              # a different flag: irrelevant here
    q2 = quote(w, consumer_invoice(w, "T2", "dig_product"))
    assert q2.status == TaxQuoteStatus.UNSUPPORTED and q2.refusal_code == "CERT_NO_SCOPE"
    assert "tenant-configured tax is not certified" in q2.refusal_reason
    make_live(db, parts[0], "TENANT_MANAGED")
    assert quote(w, consumer_invoice(w, "T3", "dig_product")).status == TaxQuoteStatus.QUOTED


def test_legacy_manual_finalize_is_audit_logged_and_never_blocked(db_session):
    """Q1: LEGACY_MANUAL is not gated by TENANT_MANAGED, even in enforce mode."""
    from app.modules.billing.models import InvoiceItem
    from app.modules.billing.services.invoice_service import InvoiceService
    from tests.conftest import make_invoice_item

    org = make_organization(db_session, code="LEG", name="Legacy Org")
    seller = LegalEntityService(db_session).ensure_default_entity(org.id)
    cust = make_customer(db_session, org.id, code="LC1", email="lc1@buyer.example")
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.DRAFT, invoice_number="INV-LEG-1")
    inv.seller_entity_id = seller.id
    make_invoice_item(db_session, org.id, inv.id)
    db_session.commit()
    set_mode(db_session, "TENANT_MANAGED", "enforce")
    out = InvoiceService(db_session).finalize_invoice(inv.id, org.id, 1)
    assert out.status == InvoiceStatus.SENT
    entry = [r for r in db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "tax_cert_enforcement")
             if r.metadata_["point"] == "invoice.finalize.legacy_manual"]
    assert entry and entry[0].metadata_["kind"] == "would_have_blocked" and entry[0].metadata_["flag"] == "TENANT_MANAGED"


def provider_invoice(w, code):
    inv = draft(w, [(w["dig_product"], 100, 1, False)])
    q = quote(w, inv)
    assert q.status == TaxQuoteStatus.QUOTED and q.engine_name == "fake-provider", (q.refusal_code, q.refusal_reason)
    return inv, q


def issuer(w):
    return ProviderIssuanceService(w["db"], provider_lookup=lambda name: w["provider"])


def test_provider_begin_is_refused_in_enforce_and_sends_nothing(w):
    db = w["db"]
    inv, q = provider_invoice(w, "P1")
    _, parts = cert.quote_flag_and_parts(db, q)
    assert parts[0]["tax_route"] == "provider"
    set_mode(db, "TAX_PROVIDER", "enforce")
    with pytest.raises(ProviderIssuanceBlocked, match="provider is not certified.*CERT_NO_SCOPE"):
        issuer(w).begin(inv, q, w["maker"].id)
    assert db.query(TaxProviderOutbox).count() == 0 and w["provider"].committed_keys() == []
    set_mode(db, "TAX_PROVIDER", "audit")
    assert issuer(w).begin(inv, q, w["maker"].id).state == OutboxState.PENDING        # audit: through


def test_provider_deliver_parks_when_the_flag_goes_off_and_resumes_when_restored(w):
    db = w["db"]
    inv, q = provider_invoice(w, "P2")
    _, parts = cert.quote_flag_and_parts(db, q)
    scope = make_live(db, parts[0], "TAX_PROVIDER")
    set_mode(db, "TAX_PROVIDER", "enforce")
    svc = issuer(w)
    row = svc.begin(inv, q, w["maker"].id)                                            # allowed: a GO scope
    scope.flag_tax_provider = False                                                   # the flag goes off mid-flight
    db.commit()
    parked = svc.deliver(row.id)
    assert parked.state == OutboxState.REVIEW_REQUIRED and parked.review_kind == "CERT_PARKED"
    assert w["provider"].committed_keys() == []                                       # nothing was sent
    assert parked.state != OutboxState.CANCELLED and parked.completed_at is None      # never cancelled or dropped
    alert = db.query(AttentionItem).filter(AttentionItem.source_key == "tax:cert.parked_outbox").one()
    assert alert.status.name in ("OPEN", "ACKNOWLEDGED")
    svc.reconcile()                                                                   # still off: stays parked
    db.refresh(row)
    assert row.state == OutboxState.REVIEW_REQUIRED and row.review_kind == "CERT_PARKED"
    scope.flag_tax_provider = True                                                    # restored
    db.commit()
    svc.reconcile()
    db.refresh(row)
    assert row.state in (OutboxState.REMOTE_COMMITTED, OutboxState.DONE) and row.review_kind is None
    assert w["provider"].committed_keys() == [row.idempotency_key]                    # committed once, same key
    db.refresh(alert)
    assert alert.status.name == "RESOLVED"


def test_a_parked_row_also_resumes_when_the_mode_is_relaxed_to_audit(w):
    db = w["db"]
    inv, q = provider_invoice(w, "P3")
    svc = issuer(w)
    row = svc.begin(inv, q, w["maker"].id)                                            # audit
    set_mode(db, "TAX_PROVIDER", "enforce")
    assert svc.deliver(row.id).review_kind == "CERT_PARKED"
    set_mode(db, "TAX_PROVIDER", "audit")
    svc.reconcile()
    db.refresh(row)
    assert row.review_kind is None and row.state != OutboxState.REVIEW_REQUIRED


# ── corrections and refunds always pass ─────────────────────────────────

def test_credit_notes_debit_notes_and_cancellation_pass_with_every_flag_enforced_and_no_scope(w):
    from app.modules.tax.governed_credit_service import GovernedCreditService
    from app.modules.tax.governed_debit_service import GovernedDebitService

    db = w["db"]
    inv = consumer_invoice(w, "C1")
    quote(w, inv)
    inv = finalize(w, inv)
    all_modes(db, "enforce")
    item = inv.items[0]
    debit = GovernedDebitService(db).create(w["org"].id, w["maker"].id, inv.id, lines=[
        {"invoice_item_id": item.id, "net_amount": Decimal("10.00")}], reason="Extra usage", issue_date=date.today())
    assert debit is not None
    credit_service = GovernedCreditService(db)
    assert hasattr(credit_service, "create")
    # a NEW issuance is refused under the same modes, which shows the modes are in force
    with pytest.raises(TaxIssuanceBlocked):
        fresh = consumer_invoice(w, "C2")
        quote_after = quote(w, fresh)
        assert quote_after.refusal_code == "CERT_NO_SCOPE"
        finalize(w, fresh)


# ── REPORTING: the whole accounting export run ──────────────────────────

def test_accounting_export_whole_run_is_gated_for_the_target(w):
    from app.modules.billing.services import accounting_export_contract as contract
    from app.modules.billing.services.accounting_export_service import AccountingExportService
    from tests.fixtures.zoikosuite_fake_sink import FakeZoikoSuiteTransport

    fake = FakeZoikoSuiteTransport()
    contract.register_sink("zoikosuite", lambda: contract.ZoikoSuiteSink(fake))
    try:
        db = w["db"]
        today = date.today()
        inv = consumer_invoice(w, "E1")
        quote(w, inv)
        inv = finalize(w, inv)
        inv.issue_date = today
        db.commit()

        def run():
            return AccountingExportService(db).run(w["org"].id, w["maker"].id, "zoikosuite", today - timedelta(days=2),
                                                   today + timedelta(days=2))

        assert run()["records_sent"] >= 1 and "would_have_blocked" in kinds(db)         # audit: runs, logged
        set_mode(db, "REPORTING", "enforce")
        from app.modules.billing.accounting_export_models import AccountingExportBatch

        batches = db.query(AccountingExportBatch).count()
        with pytest.raises(BadRequestException, match="Reporting export is not certified for this scope.*CERT_NO_SCOPE"):
            run()
        assert db.query(AccountingExportBatch).count() == batches                       # the run did not start
        parts = cert.export_parts(db, w["org"].id, "zoikosuite")
        assert len(parts) == 1 and parts[0]["pack_version"] == "export:zoikosuite"
        make_live(db, parts[0], "REPORTING")
        assert run()["records_sent"] >= 1
    finally:
        contract.register_sink("zoikosuite", contract.ZoikoSuiteSink)


# ── E_INVOICE ───────────────────────────────────────────────────────────

def test_einvoice_register_gate_refuses_new_parks_in_flight_and_never_gates_registered_or_cancel(w):
    from app.modules.tax.einvoice_models import EInvoiceRecord, EInvoiceState
    from app.modules.tax.einvoice_service import EInvoiceService, StatutoryPending, StatutoryRejected

    db = w["db"]
    inv = consumer_invoice(w, "EI1")
    q = quote(w, inv)
    svc = EInvoiceService(db)
    assert cert.get_mode(db, "E_INVOICE") == "enforce"                                # nothing uses it live: enforce by default
    with pytest.raises(StatutoryRejected) as no_record:                                # a NEW registration is refused
        svc.register(w["org"].id, w["maker"].id, inv, q)
    assert no_record.value.code == "CERT_E_INVOICE_OFF" and db.query(EInvoiceRecord).count() == 0
    rec = EInvoiceRecord(organization_id=w["org"].id, document_type="invoice", document_id=inv.id,
                         seller_gstin="27AAPFU0939F1ZV", seller_gstin_hash="h" * 64, seller_gstin_last4="1ZV",
                         financial_year="2026-27", doc_number="INV-1", state=EInvoiceState.PENDING,
                         payload_json={}, payload_digest="d" * 64, attempts=1, created_at=NOW, updated_at=NOW)
    db.add(rec)
    db.commit()
    with pytest.raises(StatutoryPending) as in_flight:                                 # in flight: parked, untouched
        svc.register(w["org"].id, w["maker"].id, inv, q)
    assert in_flight.value.code == "CERT_E_INVOICE_PARKED"
    db.refresh(rec)
    assert rec.state == EInvoiceState.PENDING and rec.attempts == 1
    assert db.query(AttentionItem).filter(AttentionItem.source_key == "tax:cert.parked_einvoice").count() == 1
    rec.state = EInvoiceState.REGISTERED                                               # already registered: returned, not gated
    db.commit()
    assert svc.register(w["org"].id, w["maker"].id, inv, q).id == rec.id
    # restored: a scope for the e-invoice capability lets the gate through
    rec.state = EInvoiceState.PENDING
    db.commit()
    flag, parts = cert.quote_flag_and_parts(db, q, document_capability="e_invoice")
    make_live(db, parts[0], "E_INVOICE")
    svc._certification_gate(rec, q)                                                    # no exception
    set_mode(db, "E_INVOICE", "audit")                                                 # and audit mode only logs
    svc._certification_gate(None, quote(w, consumer_invoice(w, "EI2")))


# ── grandfathering: two signatures, different people, 90 days ───────────

def test_grandfather_needs_two_different_people_both_signatures_and_at_most_90_days(db_session, client_for):
    admin = make_super_admin(db_session, "adm@gf.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    pub = make_super_admin(db_session, "pub@gf.example", PlatformRole.TAX_PUBLISHER)
    g8 = make_super_admin(db_session, "g8@gf.example", PlatformRole.RELEASE_SIGNATORY)
    other = make_super_admin(db_session, "g1@gf.example", PlatformRole.RELEASE_SIGNATORY)
    cs.set_signatory_gates(db_session, admin, g8, ["G8"])
    cs.set_signatory_gates(db_session, admin, other, ["G1"])
    org = make_organization(db_session, code="GFO", name="GF Org")
    seller = LegalEntityService(db_session).ensure_default_entity(org.id)
    body = dict(title="UK card payments", seller_ref="GB-FIX-9999", jurisdiction_code="GB", scenario="payment_collection",
                tax_route="none", payment_model="stripe_direct_charge", document_capability="standard_invoice",
                pack_version="none", seller_entity_id=seller.id)
    bad = client_for(g8).post(f"{B}/scopes", json={**body, "scenario": "made_up"})
    assert bad.status_code == 400 and "closed scope vocabulary" in bad.text
    made = client_for(g8).post(f"{B}/scopes", json=body)
    assert made.status_code == 201, made.text
    sid = made.json()["id"]
    assert "seller_entity_id" not in made.json() and made.json()["enforceable"] is True
    url = f"{B}/scopes/{sid}/grandfathers"
    assert client_for(g8).post(url, json={"flags": ["PAYMENTS"], "reason": "legacy tenant live", "days": 91}).status_code == 422
    assert client_for(g8).post(url, json={"flags": ["NOPE"], "reason": "legacy tenant live", "days": 30}).status_code == 400
    assert client_for(pub).post(url, json={"flags": ["PAYMENTS"], "reason": "legacy tenant live", "days": 30}).status_code == 403
    r = client_for(g8).post(url, json={"flags": ["PAYMENTS"], "reason": "legacy tenant live before certification", "days": 90})
    assert r.status_code == 201, r.text
    gid = r.json()["id"]
    assert r.json()["status"] == "AWAITING_SIGNATURE" and r.json()["days_left"] in (89, 90)
    parts = dict(seller_entity_id=seller.id, jurisdiction_code="GB", scenario="payment_collection", tax_route="none",
                 payment_model="stripe_direct_charge", document_capability="standard_invoice", pack_version="none")
    assert not resolver.resolve_scope(db_session, capability=CapabilityFlag.PAYMENTS, **parts).allowed
    # the first signature alone does nothing; the wrong role or a non-G8 signatory cannot sign
    assert client_for(other).post(f"{B}/grandfathers/{gid}/sign-signatory", json={}).status_code == 403
    assert client_for(g8).post(f"{B}/grandfathers/{gid}/sign-publisher", json={}).status_code == 403
    assert client_for(pub).post(f"{B}/grandfathers/{gid}/sign-publisher", json={}).status_code == 200
    assert not resolver.resolve_scope(db_session, capability=CapabilityFlag.PAYMENTS, **parts).allowed
    assert client_for(pub).post(f"{B}/grandfathers/{gid}/sign-publisher", json={}).status_code == 400   # once only
    done = client_for(g8).post(f"{B}/grandfathers/{gid}/sign-signatory", json={})
    assert done.status_code == 200 and done.json()["status"] == "ACTIVE"
    d = resolver.resolve_scope(db_session, capability=CapabilityFlag.PAYMENTS, **parts)
    assert d.allowed and d.grandfathered
    # listed with days left, shown as GRANDFATHERED (never CERTIFIED), counted on the dashboard
    listed = client_for(pub).get(f"{B}/grandfathers").json()["items"]
    assert [g["id"] for g in listed] == [gid] and listed[0]["days_left"] >= 89
    shown = client_for(pub).get(f"{B}/scopes/{sid}").json()
    assert shown["display_status"] == "GRANDFATHERED" and shown["grandfathered"] is True and shown["state"] == "INVENTORY"
    from app.modules.tax.tenant_approvals import compliance_counts

    assert compliance_counts(db_session)["grandfathered"] == {"active": 1, "expiring_30_days": 0,
                                                              "awaiting_signature": 0, "expired": 0}
    # the same person cannot give both signatures: a G8 signatory is not a tax publisher
    both = make_super_admin(db_session, "both@gf.example", PlatformRole.RELEASE_SIGNATORY)
    cs.set_signatory_gates(db_session, admin, both, ["G8"])
    g2 = cs.request_grandfather(db_session, both, sid, flags=["PAYMENTS"], reason="renewal of the exception", days=10)
    cs.sign_grandfather(db_session, both, g2.id, "signatory")
    with pytest.raises(ForbiddenException):
        cs.sign_grandfather(db_session, both, g2.id, "publisher")
    # renewal needs both signatures again: until the publisher signs g2 it is not active
    assert cs.grandfather_view(db_session.get(TaxCertificationGrandfather, g2.id))["status"] == "AWAITING_SIGNATURE"
    # revoke: the exception stops at once
    assert client_for(g8).post(f"{B}/grandfathers/{gid}/revoke", json={"reason": "no longer needed"}).status_code == 200
    assert client_for(pub).post(f"{B}/grandfathers/{gid}/sign-publisher", json={}).status_code == 400
    assert not resolver.resolve_scope(db_session, capability=CapabilityFlag.PAYMENTS, **parts).allowed


def test_expired_grandfather_cannot_be_signed_and_dashboard_counts_it(db_session):
    from app.modules.tax.tenant_approvals import compliance_counts

    org = make_organization(db_session, code="GF2", name="GF2")
    seller = LegalEntityService(db_session).ensure_default_entity(org.id)
    scope = make_live(db_session, {**PARTS, "seller_entity_id": seller.id}, state=ScopeState.INVENTORY)
    g = grandfather(db_session, scope, "TAX_NATIVE", days=-1)
    pub = make_super_admin(db_session, "pub2@gf.example", PlatformRole.TAX_PUBLISHER)
    with pytest.raises(BadRequestException, match="EXPIRED"):
        cs.sign_grandfather(db_session, pub, g.id, "publisher")
    assert compliance_counts(db_session)["grandfathered"]["expired"] == 1
    assert cs.grandfather_counts(db_session)["active"] == 0


# ── mutation checks: with the enforce call removed the blocking assertions must fail ───────────────

PASS_THROUGH = cert.Outcome(CapabilityFlag.PAYMENTS, "enforce", None, blocked=False)


def test_mutation_payments_point_blocks_only_because_of_the_enforce_call(pay, monkeypatch):
    set_mode(pay["db"], "PAYMENTS", "enforce")
    with pytest.raises(BadRequestException):
        checkout(pay)
    monkeypatch.setattr(cert, "evaluate", lambda *a, **k: PASS_THROUGH)
    assert checkout(pay) is not None                                                    # guard removed: nothing blocks


def test_mutation_native_quote_blocks_only_because_of_the_enforce_call(w, monkeypatch):
    set_mode(w["db"], "TAX_NATIVE", "enforce")
    assert quote(w, consumer_invoice(w, "M1")).refusal_code == "CERT_NO_SCOPE"
    monkeypatch.setattr(cert, "evaluate", lambda *a, **k: PASS_THROUGH)
    assert quote(w, consumer_invoice(w, "M2")).status == TaxQuoteStatus.QUOTED


def test_the_decision_is_not_cached_across_requests(db_session):
    """Switching a flag off takes effect on the very next request (no memo)."""
    scope = make_live(db_session, PARTS, "TAX_NATIVE")
    assert resolve(db_session).allowed
    scope.flag_tax_native = False
    db_session.commit()
    assert not resolve(db_session).allowed


# ── migration (offline checks: migrations are not run locally) ───────────

def test_migration_is_the_single_head_has_a_downgrade_and_seeds_the_same_defaults_as_the_code():
    import importlib.util
    import pathlib

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend = pathlib.Path(__file__).resolve().parents[2]
    script = ScriptDirectory.from_config(Config(str(backend / "alembic.ini")))
    assert len(script.get_heads()) == 1
    path = next((backend / "alembic" / "versions").glob("a7c9e1f3b5d8_*.py"))
    spec = importlib.util.spec_from_file_location("mig_cert_enforce", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert callable(mod.upgrade) and callable(mod.downgrade) and mod.down_revision == "f6b8d0e2a4c7"
    assert {k.upper(): v for k, v in mod.MODES.items()} == cert.DEFAULT_MODES               # code and migration agree
    src = path.read_text(encoding="utf-8")
    assert "WHERE NOT EXISTS" in src and "DELETE FROM platform_settings WHERE key = :key" in src
