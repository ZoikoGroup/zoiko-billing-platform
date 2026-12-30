"""tests/test_tax_india_d1_d3.py
India D3 (4-digit SAC by turnover band, 78/2020-CT, source IN-11) and D1 (exports in e-invoice scope, IN-05a/IN-05c), both behind
rollout flags that default OFF. See docs/tax-implementation/INDIA_D1_D3_PLAN.md. Flag OFF: nothing changes."""
import dataclasses
import importlib.util
import logging
import pathlib
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.core import rollout
from app.core.exceptions import BadRequestException
from app.modules.tax import india_gst
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.classification_service import ClassificationService
from app.modules.tax.einvoice_service import EInvoiceService, StatutoryRejected
from app.modules.tax.engines import RulePackEngine
from app.modules.tax.enums import AddressConfidence, AddressRole, EvidenceSource, TaxOutcome
from app.modules.tax.india_gst import check_hsn_sac, sac_policy
from app.modules.tax.models import CustomerTaxAddress
from app.modules.tax.policy_models import TaxCode
from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition
from app.modules.tax.rule_packs import IndiaGstDomesticServices
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.test_tax_india_einvoice import BUYER, SELLER, _comps, _quote  # noqa: F401
from tests.test_tax_india_gst import _request
from tests.test_tax_phase3a_governed import buyer, draft
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)

SAC, EXPORTS, NOTICE = "india_sac_digits_by_turnover", "india_einvoice_exports", "india_2027_einvoice_notice"


def set_flag(db, org_id, key, mode):
    row = db.query(rollout.RolloutSetting).filter_by(flag_key=key, organization_id=org_id).first()
    if row is None:
        db.add(rollout.RolloutSetting(flag_key=key, organization_id=org_id, mode=mode, updated_at=datetime.now(timezone.utc)))
    else:
        row.mode = mode
    db.commit()
    rollout.invalidate()


@pytest.fixture(autouse=True)
def _fresh_cache():
    rollout.invalidate()
    yield
    rollout.invalidate()


# ── the flags: registered, default OFF, no environment switch ─────────────────────────────────────────────────────

def test_the_three_flags_default_off_and_the_shared_default_cannot_turn_them_on(w, monkeypatch):    # noqa: F811
    monkeypatch.setattr("app.config.settings.ROLE_ALIGNMENT_MODE", "enforce", raising=False)
    for key in (SAC, EXPORTS, NOTICE):
        assert rollout.definition(key)["default"] == "off"
        assert rollout.effective(w["db"], key, w["org"].id)[0] == "off"


# ── D3: check_hsn_sac ─────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("code,expected", [("998314", None), ("9983", "SAC_INVALID"), ("", "HSN_SAC_MISSING"), ("99831", "SAC_INVALID")])
def test_without_a_policy_the_rule_is_exactly_as_before(code, expected):
    assert check_hsn_sac(code, True) == expected


def test_enforce_policy_accepts_four_digits_and_a_missing_sac_only_for_b2c():
    with sac_policy({"mode": "enforce", "entity_id": 1, "organization_id": 1, "b2c": False}):
        assert check_hsn_sac("9983", True) is None
        assert check_hsn_sac("998314", True) is None
        assert check_hsn_sac("", True) == "HSN_SAC_MISSING"               # B2B: a SAC is still required
        assert check_hsn_sac("1234", True) == "SAC_INVALID"               # must still start with 99
        assert check_hsn_sac("99831", True) == "SAC_INVALID"
    with sac_policy({"mode": "enforce", "entity_id": 1, "organization_id": 1, "b2c": True}):
        assert check_hsn_sac("", True) is None
    assert check_hsn_sac("9983", True) == "SAC_INVALID"                   # the policy does not leak out of its block


def test_audit_policy_logs_what_would_be_accepted_and_changes_nothing(caplog):
    with caplog.at_level(logging.INFO, logger="app.modules.tax.india_gst"):
        with sac_policy({"mode": "audit", "entity_id": 7, "organization_id": 3, "b2c": True}):
            assert check_hsn_sac("9983", True) == "SAC_INVALID"
            assert check_hsn_sac("", True) == "HSN_SAC_MISSING"
    assert caplog.text.count("would now accept") == 2 and "nothing changed" in caplog.text


# ── D3: the calculation through the engine, per band, flag mode and buyer type ───────────────────────────────────────

def _engine_result(w, sac, *, b2c=False):                                  # noqa: F811
    req = _request(sac=sac)
    req.db = w["db"]
    req.facts["seller_entity"]["id"] = w["entity"].id
    if b2c:
        req.line = dataclasses.replace(req.line, transaction_class="b2c_services")
    return RulePackEngine(IndiaGstDomesticServices()).determine(req)


def _india_entity(w, band):                                                 # noqa: F811
    w["entity"].country_code = "IN"
    w["entity"].aggregate_turnover_band = band
    w["db"].commit()


@pytest.mark.parametrize("mode,band,sac,b2c,ok", [
    ("off",     "upto_5cr",  "9983",   False, False),
    ("off",     "above_5cr", "9983",   False, False),
    ("off",     "unknown",   "9983",   False, False),
    ("off",     "upto_5cr",  None,     True,  False),
    ("off",     "above_5cr", None,     True,  False),
    ("off",     "unknown",   None,     True,  False),
    ("off",     "upto_5cr",  "998314", False, True),
    ("off",     "above_5cr", "998314", False, True),
    ("off",     "unknown",   "998314", False, True),
    ("audit",   "upto_5cr",  "9983",   False, False),
    ("enforce", "upto_5cr",  "9983",   False, True),
    ("enforce", "upto_5cr",  "998314", False, True),
    ("enforce", "upto_5cr",  None,     False, False),      # B2B (registered) buyer: SAC still required
    ("enforce", "upto_5cr",  None,     True,  True),       # unregistered buyer: SAC may be missing
    ("enforce", "above_5cr", "9983",   False, False),
    ("enforce", "above_5cr", None,     True,  False),
    ("enforce", "above_5cr", "998314", False, True),
    ("enforce", "unknown",   "9983",   False, False),
    ("enforce", "unknown",   None,     True,  False),
    ("enforce", "unknown",   "998314", False, True),       # today's rule still works
])
def test_engine_by_flag_mode_band_and_buyer(w, mode, band, sac, b2c, ok):                 # noqa: F811
    _india_entity(w, band)
    if mode != "off":
        set_flag(w["db"], w["org"].id, SAC, mode)
    result = _engine_result(w, sac, b2c=b2c)
    assert (result.outcome == TaxOutcome.STANDARD) is ok
    if not ok:
        assert result.explanation_code in ("SAC_INVALID", "HSN_SAC_MISSING")


def test_a_failed_flag_read_never_changes_a_result(w, monkeypatch):                       # noqa: F811
    _india_entity(w, "upto_5cr")
    set_flag(w["db"], w["org"].id, SAC, "enforce")
    monkeypatch.setattr(rollout, "effective", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert _engine_result(w, "9983").outcome != TaxOutcome.STANDARD


# ── D3: the product classification screen ────────────────────────────────────────────────────────────────────────

def _propose(w, code):                                                                    # noqa: F811
    db = w["db"]
    item_product = w["svc_product"]
    tc = db.query(TaxCode).filter(TaxCode.id == ClassificationService(db).current(w["org"].id, item_product.id).tax_code_id).one()
    return ClassificationService(db).propose(w["org"].id, w["maker"].id, product_id=item_product.id, tax_code_id=tc.id, hsn_sac_code=code)


def test_classification_four_digit_sac_only_when_the_tenant_flag_is_enforce(w):           # noqa: F811
    with pytest.raises(BadRequestException) as exc:
        _propose(w, "9983")
    # the exact text, the same as on the product screen (indiaGst.js, pinned in IndiaD1D3.test.jsx)
    assert "(SAC_INVALID)" in str(exc.value)
    assert ("A service SAC has 6 digits and starts with 99. 4 digits are accepted only for a company up to Rs 5 crore "
            "(Notification 78/2020-CT), and only when Zoiko has turned this on for your organization.") in str(exc.value)
    set_flag(w["db"], w["org"].id, SAC, "audit")
    with pytest.raises(BadRequestException):
        _propose(w, "9983")
    set_flag(w["db"], w["org"].id, SAC, "enforce")
    rollout.invalidate()
    assert _propose(w, "9983").hsn_sac_code == "9983"


def test_a_digital_service_takes_a_sac_and_goods_do_not(w):                                # noqa: F811
    """The rule pack reads a SAC on digital services, so the product screen has to accept one (30 Dec 2026)."""
    from tests.test_tax_phase3b_packs import active_code_set

    db = w["db"]
    by_category = {c.supply_category.name: c.id for c in active_code_set(db).codes}
    propose = lambda category, code: ClassificationService(db).propose(                      # noqa: E731
        w["org"].id, w["maker"].id, product_id=w["svc_product"].id, tax_code_id=by_category[category], hsn_sac_code=code)
    assert propose("DIGITAL", "998314").hsn_sac_code == "998314"
    with pytest.raises(BadRequestException, match="SAC_INVALID"):
        propose("DIGITAL", "85171300")
    if "GOODS" in by_category:
        with pytest.raises(BadRequestException, match="HSN_INVALID"):
            propose("GOODS", "998314")


# ── D3: e-invoice payloads always keep 6 digits ──────────────────────────────────────────────────────────────────

def _einvoice_world(w, sac, monkeypatch=None):                                            # noqa: F811
    db = w["db"]
    inj = TaxJurisdiction(code="IN", name="India", level="country", country_code="IN", timezone="Asia/Kolkata")
    gst = TaxTypeDefinition(code="GST", name="GST")
    db.add_all([inj, gst])
    db.flush()
    TenantTaxService(db).create_registration(w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, jurisdiction_id=inj.id,
                                             tax_type_id=gst.id, registration_number=SELLER, valid_from=date(2020, 1, 1))
    cust = buyer(w, verified=False, code="D13")
    BuyerEvidenceService(db).add_tax_id(w["org"].id, w["maker"].id, cust.id, value=BUYER, id_type="GSTIN", country_code="IN")
    inv = draft(w, [(w["svc_product"], 1000, 1, False)], customer=cust, number="DN/2026-27/00002")
    item = inv.items[0]
    # the classification row is written directly: this test is about the e-invoice builder, not the product screen
    cls = ClassificationService(db).current(w["org"].id, item.product_id)
    cls.hsn_sac_code = sac
    db.commit()
    return inv, item


def _q(item):
    return _quote(item.product_id, item.id, _comps(("IN-CGST", "9", "90.00"), ("IN-SGST", "9", "90.00")))


@pytest.mark.parametrize("band", ["upto_5cr", "above_5cr", "unknown"])
@pytest.mark.parametrize("flag_mode,code", [("off", "SAC_INVALID"), ("audit", "SAC_SIX_DIGITS_REQUIRED_FOR_EINVOICE"),
                                            ("enforce", "SAC_SIX_DIGITS_REQUIRED_FOR_EINVOICE")])
def test_an_einvoice_is_refused_with_a_four_digit_sac_in_every_mode_and_band(w, flag_mode, code, band):    # noqa: F811
    inv, item = _einvoice_world(w, "9983")
    _india_entity(w, band)
    if flag_mode != "off":
        set_flag(w["db"], w["org"].id, SAC, flag_mode)
    with pytest.raises(StatutoryRejected) as exc:
        EInvoiceService(w["db"]).build_payload(w["org"].id, inv, _q(item))
    assert exc.value.code == code
    if flag_mode != "off":
        # Zoiko's own choice, never presented as a legal requirement (DEC-2026-12-29-IN-PARTB, question 3)
        assert "Zoiko sends 6-digit SAC codes on e-invoices" in str(exc.value)
        assert "78/2020" not in str(exc.value) and "crore" not in str(exc.value)


@pytest.mark.parametrize("band", ["upto_5cr", "above_5cr", "unknown"])
def test_an_einvoice_without_a_sac_is_refused_even_in_enforce(w, band):                     # noqa: F811
    inv, item = _einvoice_world(w, None)
    _india_entity(w, band)
    set_flag(w["db"], w["org"].id, SAC, "enforce")
    with pytest.raises(StatutoryRejected) as exc:
        EInvoiceService(w["db"]).build_payload(w["org"].id, inv, _q(item))
    assert exc.value.code == "HSN_SAC_MISSING"


@pytest.mark.parametrize("band", ["upto_5cr", "above_5cr", "unknown"])
def test_a_six_digit_sac_still_builds_in_enforce(w, band):                                # noqa: F811
    inv, item = _einvoice_world(w, "998314")
    _india_entity(w, band)
    set_flag(w["db"], w["org"].id, SAC, "enforce")
    assert EInvoiceService(w["db"]).build_payload(w["org"].id, inv, _q(item))["Items"][0]["HsnCd"] == "998314"


# ── D1: exports ──────────────────────────────────────────────────────────────────────────────────────────────────

def _obligation(w):                                                                       # noqa: F811
    svc = EInvoiceService(w["db"])
    ob = svc.propose_obligation(w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, effective_from=date(2020, 1, 1),
                                document_types=["invoice"], turnover_evidence_ref="EV-TURNOVER")
    svc.decide_obligation(w["org"].id, w["checker"].id, ob.id, approve=True)
    return svc


def _export_world(w, billing="US", supply=None):                                          # noqa: F811
    cust = buyer(w, verified=False, code="EXP")
    db = w["db"]
    db.query(CustomerTaxAddress).filter(CustomerTaxAddress.customer_id == cust.id).delete()      # the fixture customer's own addresses
    for role, cc in ((AddressRole.BILLING, billing), (AddressRole.SERVICE_LOCATION, supply)):
        if cc:
            db.add(CustomerTaxAddress(organization_id=w["org"].id, customer_id=cust.id, role=role, country_code=cc,
                                      confidence=AddressConfidence.ENTERED, source=EvidenceSource.TENANT_ENTERED,
                                      created_at=datetime.now(timezone.utc)))
    db.commit()
    return draft(w, [(w["svc_product"], 1000, 1, False)], customer=cust, number="DN/2026-27/00003")


def test_flag_off_exports_are_never_einvoiced_as_today(w):                                # noqa: F811
    svc = _obligation(w)
    inv = _export_world(w)
    assert svc.needs_irn(w["org"].id, inv) is False


def test_flag_on_an_export_needs_an_irn_and_is_refused_with_a_named_code(w):              # noqa: F811
    svc = _obligation(w)
    inv = _export_world(w)
    set_flag(w["db"], w["org"].id, EXPORTS, "on")
    assert svc.needs_irn(w["org"].id, inv) is True
    # seller registration is needed before the payload is even attempted
    db = w["db"]
    inj = TaxJurisdiction(code="IN", name="India", level="country", country_code="IN", timezone="Asia/Kolkata")
    gst = TaxTypeDefinition(code="GST", name="GST")
    db.add_all([inj, gst]); db.flush()
    TenantTaxService(db).create_registration(w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, jurisdiction_id=inj.id,
                                             tax_type_id=gst.id, registration_number=SELLER, valid_from=date(2020, 1, 1))
    with pytest.raises(StatutoryRejected) as exc:
        svc.build_payload(w["org"].id, inv, _q(inv.items[0]))
    assert exc.value.code == "EXPORT_FIELD_NEEDS_SOURCE"                                   # never guessed


@pytest.mark.parametrize("billing,supply,expected", [
    ("US", None, True), ("US", "GB", True),
    ("IN", None, False),                  # an Indian billing address is not an export
    ("US", "IN", False),                  # the service is used in India: not an export
    (None, None, False),                  # unknown is never an export
])
def test_export_detection_needs_known_non_indian_addresses(w, billing, supply, expected):  # noqa: F811
    svc = _obligation(w)
    inv = _export_world(w, billing=billing, supply=supply)
    set_flag(w["db"], w["org"].id, EXPORTS, "on")
    assert svc.needs_irn(w["org"].id, inv) is expected


def test_flag_on_without_an_approved_obligation_exports_are_not_einvoiced(w):              # noqa: F811
    inv = _export_world(w)
    set_flag(w["db"], w["org"].id, EXPORTS, "on")
    assert EInvoiceService(w["db"]).needs_irn(w["org"].id, inv) is False


def test_b2b_behaviour_is_unchanged_with_the_export_flag_on(w):                            # noqa: F811
    svc = _obligation(w)
    cust = buyer(w, verified=False, code="B2B")
    BuyerEvidenceService(w["db"]).add_tax_id(w["org"].id, w["maker"].id, cust.id, value=BUYER, id_type="GSTIN", country_code="IN")
    inv = draft(w, [(w["svc_product"], 1000, 1, False)], customer=cust, number="DN/2026-27/00004")
    assert svc.needs_irn(w["org"].id, inv) is True
    set_flag(w["db"], w["org"].id, EXPORTS, "on")
    assert svc.needs_irn(w["org"].id, inv) is True


# ── migration a1c5e7b9d3f2 ───────────────────────────────────────────────────────────────────────────────────────

MIG = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions" / "a1c5e7b9d3f2_entity_turnover_band.py"


def _mig():
    spec = importlib.util.spec_from_file_location("mig_a1c5", MIG)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run(conn, fn):
    with Operations.context(MigrationContext.configure(conn)):
        fn()


def test_migration_adds_the_column_with_unknown_and_downgrades_cleanly():
    m = _mig()
    assert m.down_revision == "e7b3d9f1a4c8"
    e = sa.create_engine("sqlite:///:memory:")
    with e.begin() as c:
        c.execute(sa.text("CREATE TABLE seller_legal_entities (id INTEGER PRIMARY KEY, legal_name VARCHAR(50))"))
        c.execute(sa.text("INSERT INTO seller_legal_entities (legal_name) VALUES ('Existing')"))
        _run(c, m.upgrade)
        assert c.execute(sa.text("SELECT aggregate_turnover_band FROM seller_legal_entities")).scalar() == "unknown"
        _run(c, m.upgrade)                                                              # idempotent
        _run(c, m.downgrade)
        assert "aggregate_turnover_band" not in {col["name"] for col in sa.inspect(c).get_columns("seller_legal_entities")}
        assert c.execute(sa.text("SELECT legal_name FROM seller_legal_entities")).scalar() == "Existing"
        _run(c, m.downgrade)                                                            # idempotent


# ── D2 notice endpoint, entity band field ────────────────────────────────────────────────────────────────────────

def test_the_2027_notice_is_off_by_default_and_read_only_when_on(w):                       # noqa: F811
    from app.modules.tax.router import india_notices

    before = w["db"].query(rollout.RolloutSetting).count()
    assert india_notices(db=w["db"], organization_id=w["org"].id, _user=None) == {"einvoice_2027": None}
    set_flag(w["db"], w["org"].id, NOTICE, "on")
    out = india_notices(db=w["db"], organization_id=w["org"].id, _user=None)["einvoice_2027"]
    assert out["effective_from"] == "2027-01-01" and out["source"] == "04/2026-CT"
    assert out["text"] == ("From 1 January 2027, e-invoicing also covers reverse-charge purchases from unregistered suppliers and "
                           "imports of services. Zoiko Billing does not create these documents yet.")
    assert w["db"].query(rollout.RolloutSetting).count() == before + 1                      # only the flag row the test added


def test_the_entity_band_defaults_to_unknown_is_writable_and_validated(w):                 # noqa: F811
    from pydantic import ValidationError

    from app.modules.tax.legal_entity_service import LegalEntityService
    from app.modules.tax.schemas import SellerLegalEntityResponse, SellerLegalEntityUpdate

    assert w["entity"].aggregate_turnover_band == "unknown"
    assert SellerLegalEntityResponse.model_validate(w["entity"], from_attributes=True).aggregate_turnover_band == "unknown"
    with pytest.raises(ValidationError):
        SellerLegalEntityUpdate(aggregate_turnover_band="over_9000")
    assert SellerLegalEntityUpdate(aggregate_turnover_band="upto_5cr").aggregate_turnover_band == "upto_5cr"
    assert "aggregate_turnover_band" in __import__("app.modules.tax.legal_entity_service", fromlist=["x"]).ENTITY_WRITABLE_FIELDS

@pytest.mark.parametrize("band", ["upto_5cr", "above_5cr", "unknown"])
def test_the_company_screen_gets_the_same_data_with_the_sac_flag_off_and_on(w, band):      # noqa: F811
    """The turnover hint must read the same with the flag off and on. Its text is pinned in IndiaD1D3.test.jsx; here the API the
    screen reads must not change with the flag."""
    from app.modules.tax.router import list_legal_entities
    from app.modules.tax.pagination import PageParams
    from app.modules.tax.schemas import SellerLegalEntityListResponse

    _india_entity(w, band)

    def screen_data(mode):
        if mode != "off":
            set_flag(w["db"], w["org"].id, SAC, mode)
        assert rollout.effective(w["db"], SAC, w["org"].id)[0] == mode
        out = list_legal_entities(include_inactive=False, page=PageParams(cursor=None, limit=50), db=w["db"], organization_id=w["org"].id)
        return SellerLegalEntityListResponse.model_validate(out, from_attributes=True).model_dump(mode="json")

    off = screen_data("off")
    assert [e["aggregate_turnover_band"] for e in off["items"] if e["id"] == w["entity"].id] == [band]
    assert screen_data("audit") == off
    assert screen_data("enforce") == off
