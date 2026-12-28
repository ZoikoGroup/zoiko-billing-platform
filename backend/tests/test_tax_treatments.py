"""P2-4: UK reduced/zero-rated/exempt and AU GST-free/input-taxed treatments (pack version 2), registry-driven,
never defaulting to 0%."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.modules.tax.engines import RULE_PACKS, rule_pack_class
from app.modules.tax.enums import (
    EngineKind, RateKind, StagingOrigin, SupplyCategory, TaxOutcome, TaxQuoteStatus,
)
from app.modules.billing.models import InvoiceStatus
from app.modules.super_admin.models import ApprovalRequest
from app.modules.tax.policy_service import RulePackService, TaxCodeSetService
from app.modules.tax.registry_models import TaxChangeApproval, TaxRateStaging, TaxRateVersion
from app.modules.tax.rule_packs import AuGstDomesticServicesV2, UkVatDomesticServicesV2
from tests.pack_signatures import sign_all_fixtures
from tests.test_tax_phase3b_packs import GOLDEN, build_world, draft, govern, product, quote

NOW = datetime.now(timezone.utc)


def rate_row(db, component, source, tax_code, scope, rate, kind, valid_from=date(2011, 1, 4)):
    staged = TaxRateStaging(origin=StagingOrigin.MANUAL, component_id=component.id, tax_code=tax_code,
                            product_scope=scope, rate_kind=kind, observed_at=NOW, created_at=NOW)
    request = ApprovalRequest(request_type="tax_rate_publish", requested_at=datetime.utcnow())
    db.add_all([staged, request])
    db.flush()
    change = TaxChangeApproval(approval_request_id=request.id, staged_rate_id=staged.id, change_kind="NEW",
                               detector=StagingOrigin.MANUAL, submitted_at=NOW)
    db.add(change)
    db.flush()
    v = TaxRateVersion(component_id=component.id, jurisdiction_id=component.jurisdiction_id, tax_code=tax_code,
                       product_scope=scope, rate_kind=kind, rate_percent=Decimal(rate), valid_from=valid_from,
                       observed_at=NOW, approved_at=NOW, published_at=NOW - timedelta(days=1), activated_at=NOW,
                       is_cumulative=False, source_revision_id=source.id, evidence_status="CAPTURED", owner="fixture",
                       staged_rate_id=staged.id, change_approval_id=change.id)
    db.add(v)
    db.flush()
    return v


def publish_v2(w, code):
    svc = RulePackService(w["db"])
    row = svc.register(actor_id=w["reviewer"].id, code=code, version="2")
    svc.amend(actor_id=w["reviewer"].id, version_id=row.id, changes={"golden_test_report": GOLDEN})
    svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
    assert row.validation_errors is None, row.validation_errors
    svc.submit(actor_id=w["reviewer"].id, version_id=row.id, reason="treatments")
    sign_all_fixtures(w["db"], row, w["publisher"])
    svc.approve(actor_id=w["publisher"].id, version_id=row.id)
    svc.publish(actor_id=w["publisher"].id, version_id=row.id)
    w["db"].commit()
    return row


@pytest.fixture()
def w(db_session):
    w = build_world(db_session, org_code="P24")
    db = w["db"]
    codes = TaxCodeSetService(db)
    cs = codes.draft(actor_id=w["reviewer"].id)
    for code, scope in (("SVC", "GENERAL"), ("RED", "REDUCED"), ("ZRS", "ZERO_RATED"), ("EXM", "EXEMPT"),
                        ("GFR", "GST_FREE"), ("ITX", "INPUT_TAXED")):
        codes.upsert_code(actor_id=w["reviewer"].id, version_id=cs.id, code=code, name=code,
                          supply_category=SupplyCategory.SERVICES, registry_product_scope=scope)
    codes.validate(actor_id=w["reviewer"].id, version_id=cs.id)
    codes.submit(actor_id=w["reviewer"].id, version_id=cs.id, reason="p2-4")
    codes.approve(actor_id=w["publisher"].id, version_id=cs.id)
    codes.publish(actor_id=w["publisher"].id, version_id=cs.id)
    db.commit()
    for key, code in (("red", "RED"), ("zrs", "ZRS"), ("exm", "EXM"), ("gfr", "GFR"), ("itx", "ITX"), ("svc", "SVC")):
        w[key] = product(w, code + "N", code)
    gb, au = w["gb"], w["aus"]
    rate_row(db, gb["component"], gb["source"], "REDUCED", "REDUCED", "5", RateKind.REDUCED)
    rate_row(db, gb["component"], gb["source"], "ZERO_RATED", "ZERO_RATED", "0", RateKind.ZERO_RATED)
    rate_row(db, gb["component"], gb["source"], "EXEMPT", "EXEMPT", "0", RateKind.ZERO_RATED)
    rate_row(db, au["component"], au["source"], "GST_FREE", "GST_FREE", "0", RateKind.ZERO_RATED, date(2000, 7, 1))
    rate_row(db, au["component"], au["source"], "INPUT_TAXED", "INPUT_TAXED", "0", RateKind.ZERO_RATED, date(2000, 7, 1))
    db.commit()
    publish_v2(w, UkVatDomesticServicesV2.code)
    publish_v2(w, AuGstDomesticServicesV2.code)
    govern(w, w["uk"])
    govern(w, w["au"])
    return w


def uk(w, product_, price=100):
    return quote(w, draft(w, [(product_, price, 1)]))


def au(w, product_, price=100):
    return quote(w, draft(w, [(product_, price, 1)], entity=w["au"], buyer=w["au_buyer"], currency="AUD"))


def test_version_two_is_registered_by_version_and_not_the_catalogue_default():
    assert RULE_PACKS[UkVatDomesticServicesV2.code].version == "1"
    assert rule_pack_class(UkVatDomesticServicesV2.code, "2") is UkVatDomesticServicesV2
    assert rule_pack_class(AuGstDomesticServicesV2.code, "2") is AuGstDomesticServicesV2


def test_uk_standard_reduced_zero_and_exempt(w):
    std = uk(w, w["svc"])
    assert std.status == TaxQuoteStatus.QUOTED, (std.refusal_code, std.refusal_reason)
    assert std.engine_version == "2" and std.tax_amount == Decimal("20.00")
    red = uk(w, w["red"])
    assert red.status == TaxQuoteStatus.QUOTED and red.tax_amount == Decimal("5.00")
    assert red.lines[0].outcome == TaxOutcome.REDUCED and red.lines[0].components[0].rate_percent == Decimal("5")
    zero = uk(w, w["zrs"])
    assert zero.status == TaxQuoteStatus.QUOTED and zero.tax_amount == Decimal("0.00")
    assert zero.lines[0].outcome == TaxOutcome.ZERO_RATED and zero.lines[0].components[0].rate_version_id
    ex = uk(w, w["exm"])
    assert ex.status == TaxQuoteStatus.QUOTED and ex.lines[0].outcome == TaxOutcome.EXEMPT
    assert ex.lines[0].components[0].reporting_code == "EXEMPT"


def test_au_taxable_gst_free_and_input_taxed(w):
    std = au(w, w["svc"])
    assert std.status == TaxQuoteStatus.QUOTED and std.tax_amount == Decimal("10.00")
    free = au(w, w["gfr"])
    assert free.status == TaxQuoteStatus.QUOTED and free.tax_amount == Decimal("0.00")
    assert free.lines[0].outcome == TaxOutcome.ZERO_RATED and free.lines[0].components[0].reporting_code == "GST_FREE"
    itx = au(w, w["itx"])
    assert itx.status == TaxQuoteStatus.QUOTED and itx.lines[0].outcome == TaxOutcome.EXEMPT
    assert itx.lines[0].components[0].reporting_code == "INPUT_TAXED"


def patch_rows(monkeypatch, fn):
    """Published rows are immutable: change what the lookup returns instead."""
    from app.modules.tax.registry_service import RegistryReadService

    original = RegistryReadService.lookup_rates

    def lookup(self, **kw):
        out = original(self, **kw)
        out["items"] = fn(out["items"])
        return out

    monkeypatch.setattr(RegistryReadService, "lookup_rates", lookup)


def test_missing_registry_row_is_not_determined_never_zero(w, monkeypatch):
    patch_rows(monkeypatch, lambda items: [i for i in items if i["product_scope"] == "GENERAL"])
    for q in (uk(w, w["exm"]), uk(w, w["red"]), uk(w, w["zrs"]), au(w, w["gfr"]), au(w, w["itx"])):
        assert q.status != TaxQuoteStatus.QUOTED and q.tax_amount is None
    assert uk(w, w["svc"]).tax_amount == Decimal("20.00")    # the standard row is unaffected


def test_a_row_that_does_not_fit_the_treatment_is_refused(w, monkeypatch):
    def tweak(items):
        out = []
        for i in items:
            i = dict(i)
            if i["product_scope"] == "EXEMPT":
                i["rate_percent"] = "5"                      # an exempt row stating 5% is inconsistent
            if i["product_scope"] == "REDUCED":
                i["rate_percent"] = "0"                      # a reduced row stating 0%
            out.append(i)
        return out

    patch_rows(monkeypatch, tweak)
    for q in (uk(w, w["exm"]), uk(w, w["red"])):
        assert q.status != TaxQuoteStatus.QUOTED and q.tax_amount is None


def test_outside_coverage_is_unchanged(w):
    assert quote(w, draft(w, [(w["red"], 100, 1)], currency="EUR")).status != TaxQuoteStatus.QUOTED
    assert quote(w, draft(w, [(w["dig"] if "dig" in w else w["svc"], 100, 1)], buyer=w["au_buyer"])).status != TaxQuoteStatus.QUOTED


def test_version_one_behaviour_is_unchanged():
    from app.modules.tax.rule_packs import UkVatDomesticServices

    assert UkVatDomesticServices.version == "1" and UkVatDomesticServices.coverage()["registry_product_scopes"] == ["GENERAL"]
    assert set(UkVatDomesticServicesV2.coverage()["treatments"]) == {"GENERAL", "REDUCED", "ZERO_RATED", "EXEMPT"}
