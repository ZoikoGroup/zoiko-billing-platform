"""P2-3: VIES adapter (flag, fake transport), EU OSS B2C digital pack, B2B reverse charge. No network."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.modules.tax import verification_services as vs
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.enums import AddressRole, TaxOperatingMode, TaxOutcome, TaxQuoteStatus, TransactionClass
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.policy_service import MarketAvailabilityService
from app.modules.tax.registry_models import TaxRateVersion
from app.modules.tax.rule_packs import EuB2bReverseCharge, EuOssB2cDigitalServices
from app.modules.tax.tenant_tax_service import TenantTaxService
from app.modules.tax.verification_runner import verify_tax_id
from tests.market_gates import draft_market
from tests.conftest import approve_registration, make_customer
from tests.test_tax_phase3b_packs import GATES, NATIVE, _market, build_world, draft, govern, publish_pack, quote

FX = Path(__file__).parent / "fixtures" / "verification"
CLASSES = (TransactionClass.B2B_DIGITAL, TransactionClass.B2C_DIGITAL, TransactionClass.B2B_SERVICES)
FR_VAT = "12345678901"


def fx(name):
    return json.loads((FX / name).read_text(encoding="utf-8"))


class Transport:
    def __init__(self, status=200, body=None, exc=None):
        self.status, self.body, self.exc, self.calls = status, body, exc, []

    def __call__(self, request):
        self.calls.append(request)
        if self.exc:
            raise self.exc
        return {"status": self.status, "json": self.body}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv("VIES_VERIFY_ENABLED", raising=False)
    vs.unregister_transport(vs.VIES)
    yield
    vs.unregister_transport(vs.VIES)


def vies_on(monkeypatch, transport):
    monkeypatch.setenv("VIES_VERIFY_ENABLED", "true")
    vs.register_transport(vs.VIES, transport)
    return transport


# ── adapter ─────────────────────────────────────────────────────────────

def test_vies_off_by_default_never_calls():
    t = Transport(body=fx("vies_valid.json"))
    vs.register_transport(vs.VIES, t)
    r = vs.verify_vies("FR", FR_VAT)
    assert r.status.name == "UNAVAILABLE" and r.code == "SERVICE_DISABLED" and t.calls == []


def test_vies_flag_without_transport_is_unavailable(monkeypatch):
    monkeypatch.setenv("VIES_VERIFY_ENABLED", "true")
    assert vs.verify_vies("FR", FR_VAT).status.name == "UNAVAILABLE"


def test_vies_valid_invalid_and_unavailable(monkeypatch):
    t = vies_on(monkeypatch, Transport(body=fx("vies_valid.json")))
    assert vs.verify_vies("FR", "FR " + FR_VAT).status.name == "VERIFIED"
    assert t.calls[0]["json"] == {"countryCode": "FR", "vatNumber": FR_VAT}
    vs.register_transport(vs.VIES, Transport(body=fx("vies_invalid.json")))
    assert vs.verify_vies("FR", FR_VAT).status.name == "NOT_VALID"
    for transport in (Transport(body=fx("vies_ms_unavailable.json")), Transport(503, None),
                      Transport(429, None), Transport(exc=TimeoutError()), Transport(body={"odd": 1})):
        vs.register_transport(vs.VIES, transport)
        assert vs.verify_vies("FR", FR_VAT).status.name == "UNAVAILABLE"


def test_vies_greek_prefix_and_non_eu(monkeypatch):
    t = vies_on(monkeypatch, Transport(body=fx("vies_valid.json")))
    vs.verify_vies("GR", "EL123456789")
    assert t.calls[0]["json"]["countryCode"] == "EL" and t.calls[0]["json"]["vatNumber"] == "123456789"
    assert vs.verify_vies("GB", "123456789").code == "NOT_EU_MEMBER_STATE"
    assert vs.verify_vies("FR", "!!").code == "BAD_FORMAT"
    assert vs.service_for("vat", "FR") == vs.VIES and vs.service_for("vat", "GB") == vs.HMRC


# ── world: DE seller, FR buyers ─────────────────────────────────────────

@pytest.fixture()
def w(db_session):
    w = build_world(db_session, org_code="EU1")
    db = w["db"]
    w["de"] = LegalEntityService(db).create_entity(w["org"].id, w["maker"].id, entity_code="DE1",
                                                   legal_name="Fixture DE GmbH", country_code="DE")
    w["fr"] = _market(w, "FR", "Europe/Paris", "VAT", "FR-DGFIP", "FR-VAT", "S9", "20", date(2011, 1, 4))
    svc = MarketAvailabilityService(db)
    for cls in (TransactionClass.B2B_DIGITAL, TransactionClass.B2C_DIGITAL):
        row = draft_market(svc, actor_id=w["reviewer"].id, jurisdiction_id=w["fr"]["jurisdiction"].id,
                        tax_type_id=w["fr"]["tax_type"].id, transaction_class=cls, mode=NATIVE, gates=GATES)
        svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
        svc.submit(actor_id=w["reviewer"].id, version_id=row.id, reason="fixture")
        svc.approve(actor_id=w["publisher"].id, version_id=row.id)
        svc.publish(actor_id=w["publisher"].id, version_id=row.id)
    tenant = TenantTaxService(db)
    reg = approve_registration(tenant.create_registration(w["org"].id, w["maker"].id, seller_entity_id=w["de"].id,
                                     jurisdiction_id=w["fr"]["jurisdiction"].id, tax_type_id=w["fr"]["tax_type"].id,
                                     registration_number="EU-OSS-REG", valid_from=date(2020, 1, 1)))
    for cls in CLASSES:
        act = tenant.propose_activation(w["org"].id, w["maker"].id, seller_entity_id=w["de"].id,
                                        jurisdiction_id=w["fr"]["jurisdiction"].id, tax_type_id=w["fr"]["tax_type"].id,
                                        transaction_class=cls, mode=NATIVE, effective_from=date(2025, 1, 1),
                                        registration_id=reg.id)
        tenant.decide_activation(w["org"].id, w["checker"].id, act.id, approve=True)
    db.commit()
    publish_pack(w, EuOssB2cDigitalServices.code)
    publish_pack(w, EuB2bReverseCharge.code)
    govern(w, w["de"])
    return w


def buyer(w, code, country="FR", tax_id=None, id_country=None):
    db = w["db"]
    c = make_customer(db, w["org"].id, code=code, email=f"{code.lower()}@buyer.example")
    ev = BuyerEvidenceService(db)
    ev.record_address(w["org"].id, w["maker"].id, c.id, role=AddressRole.BILLING, country_code=country)
    row = None
    if tax_id:
        row = ev.add_tax_id(w["org"].id, w["maker"].id, c.id, value=tax_id, id_type="vat", country_code=id_country or country)
    db.commit()
    return c, row


def q(w, product, buyer_row, currency="EUR"):
    return quote(w, draft(w, [(product, 100, 1)], entity=w["de"], buyer=buyer_row, currency=currency))


# ── OSS B2C digital ─────────────────────────────────────────────────────

def test_oss_charges_the_buyers_member_state_rate(w):
    c, _ = buyer(w, "FRC")
    r = q(w, w["dig"], c)
    assert r.status == TaxQuoteStatus.QUOTED, (r.refusal_code, r.refusal_reason)
    assert r.engine_name == EuOssB2cDigitalServices.code
    assert (r.subtotal, r.tax_amount, r.total_amount) == (Decimal("100.00"), Decimal("20.00"), Decimal("120.00"))
    comp = r.lines[0].components[0]
    assert comp.component_code == "FR-VAT" and comp.rate_version_id == w["fr"]["rate"].id


def test_oss_is_not_determined_outside_coverage(w, monkeypatch):
    c, _ = buyer(w, "FRC")
    for r in (q(w, w["dig"], c, currency="USD"), q(w, w["svc"], c)):     # currency; non-digital B2C service
        assert r.status != TaxQuoteStatus.QUOTED and r.tax_amount is None
    monkeypatch.setattr("app.modules.tax.registry_service.RegistryReadService.lookup_rates",
                        lambda self, **kw: {"items": []})            # no published rate
    r = q(w, w["dig"], c)
    assert r.status != TaxQuoteStatus.QUOTED and r.tax_amount is None          # no published rate: never 0%


def test_unresolved_buyer_is_never_treated_as_consumer(w):
    c, _ = buyer(w, "FRU", tax_id=FR_VAT)                 # an UNVERIFIED VAT ID: might be a business
    r = q(w, w["dig"], c)
    assert r.status != TaxQuoteStatus.QUOTED and r.tax_amount is None


# ── B2B reverse charge ──────────────────────────────────────────────────

def vies_verify(w, row, monkeypatch, transport):
    vies_on(monkeypatch, transport)
    return verify_tax_id(w["db"], w["org"].id, w["maker"].id, row.id)


def test_reverse_charge_with_a_vies_valid_vat_id(w, monkeypatch):
    c, row = buyer(w, "FRB", tax_id=FR_VAT)
    assert vies_verify(w, row, monkeypatch, Transport(body=fx("vies_valid.json")))["status"] == "VERIFIED"
    r = q(w, w["svc"], c)
    assert r.status == TaxQuoteStatus.QUOTED, (r.refusal_code, r.refusal_reason)
    assert r.engine_name == EuB2bReverseCharge.code
    assert (r.subtotal, r.tax_amount, r.total_amount) == (Decimal("100.00"), Decimal("0.00"), Decimal("100.00"))
    line = r.lines[0]
    assert line.outcome == TaxOutcome.REVERSE_CHARGE and line.components[0].is_reverse_charge
    assert q(w, w["dig"], c).lines[0].outcome == TaxOutcome.REVERSE_CHARGE


def test_vies_unavailable_fails_closed(w, monkeypatch):
    c, row = buyer(w, "FRB2", tax_id=FR_VAT)
    out = vies_verify(w, row, monkeypatch, Transport(body=fx("vies_ms_unavailable.json")))
    assert out["status"] == "UNAVAILABLE" and out["recorded"] is False
    r = q(w, w["svc"], c)
    assert r.status != TaxQuoteStatus.QUOTED and r.tax_amount is None


def test_vies_invalid_id_is_not_evidence(w, monkeypatch):
    c, row = buyer(w, "FRB3", tax_id=FR_VAT)
    assert vies_verify(w, row, monkeypatch, Transport(body=fx("vies_invalid.json")))["status"] == "NOT_VALID"
    assert q(w, w["svc"], c).tax_amount is None


def test_verified_by_another_method_is_not_vies_evidence(w):
    from app.modules.tax.enums import VerificationStatus

    c, row = buyer(w, "FRB4", tax_id=FR_VAT)
    BuyerEvidenceService(w["db"]).record_verification(w["org"].id, w["maker"].id, row.id, status=VerificationStatus.VERIFIED,
                                                      method="manual", response={"ok": True})
    r = q(w, w["svc"], c)
    assert r.status != TaxQuoteStatus.QUOTED and r.tax_amount is None


def test_vat_id_of_another_country_is_not_evidence(w, monkeypatch):
    c, row = buyer(w, "FRB5", tax_id=FR_VAT, id_country="DE")    # an ID that is not the billing country's
    vies_verify(w, row, monkeypatch, Transport(body=fx("vies_valid.json")))
    assert q(w, w["svc"], c).tax_amount is None
