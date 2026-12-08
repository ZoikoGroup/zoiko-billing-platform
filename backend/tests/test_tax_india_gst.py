"""tests/test_tax_india_gst.py
P1-4: India GST pack (SAC, CGST+SGST / IGST, INR fixtures), GSTIN checksum, extended verification statuses.
Rates here are plumbing fixtures standing in for what the Tax Lead publishes, not legal statements."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.exceptions import BadRequestException
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.engines import EngineRequest, LineInput
from app.modules.tax.enums import SupplyCategory, TaxOutcome, TransactionClass, VerificationStatus
from app.modules.tax.india_gst import check_gstin, check_hsn_sac, gstin_check_char, state_code
from app.modules.tax.models import CustomerTaxId
from app.modules.tax.rule_packs import NATIVE_PACKS, IndiaGstDomesticServices
from tests.conftest import make_customer
from tests.test_tax_phase2_policy import w  # noqa: F401  (fixture)

VALID = "27AAPFU0939F1ZV"          # widely published sample GSTIN (Maharashtra)


# ── GSTIN ───────────────────────────────────────────────────────────────

def test_known_gstin_passes_checksum():
    c = check_gstin(VALID)
    assert c.ok and c.state_code == "27" and c.pan == "AAPFU0939F"
    assert check_gstin(" 27aapfu0939f1zv ").ok


@pytest.mark.parametrize("bad,reason", [
    ("27AAPFU0939F1ZX", "GSTIN_CHECKSUM"), ("27AAPFU0939F1Z", "GSTIN_SYNTAX"), ("", "GSTIN_SYNTAX"),
    ("AAAPFU0939F1ZV1", "GSTIN_SYNTAX"), ("27AAPFU0939F1AV", "GSTIN_SYNTAX"),
])
def test_bad_gstin_is_not_valid(bad, reason):
    c = check_gstin(bad)
    assert not c.ok and c.reason == reason and c.status == VerificationStatus.NOT_VALID


def test_unknown_state_code_rejected():
    body = "25AAPFU0939F1Z"
    assert check_gstin(body + gstin_check_char(body)).reason == "GSTIN_STATE_CODE"


def test_a_passing_local_check_never_concludes_verified():
    assert check_gstin(VALID).status == VerificationStatus.UNVERIFIED


@pytest.mark.parametrize("code,service,expected", [
    ("998314", True, None), ("8314", True, "SAC_INVALID"), ("", True, "HSN_SAC_MISSING"),
    ("8517", False, None), ("85171300", False, None), ("85", False, "HSN_INVALID"), ("998314", False, "HSN_INVALID"),
])
def test_hsn_sac_syntax(code, service, expected):
    assert check_hsn_sac(code, service) == expected


def test_state_code_forms():
    assert state_code("IN-MH") == "27" and state_code("27") == "27" and state_code("tg") == "36"
    assert state_code("ZZ") is None and state_code(None) is None


# ── pack ────────────────────────────────────────────────────────────────

RATES = {"IN-CGST": "9", "IN-SGST": "9", "IN-UTGST": "9", "IN-IGST": "18"}


def _lookup(rates):
    def lookup(jurisdiction_id, tax_code, as_of):
        return {"items": [{"id": i + 1, "component_code": c, "component_name": c, "rate_percent": r,
                           "product_scope": "GENERAL"} for i, (c, r) in enumerate(rates.items())]}
    return lookup


def _request(seller="MH", pos="MH", sac="998314", currency="INR", rates=None, country="IN", seller_country="IN"):
    activation = SimpleNamespace(id=1, jurisdiction_id=7, tax_type_id=3, jurisdiction=SimpleNamespace(code="IN"),
                                 tax_type=SimpleNamespace(code="GST"))
    line = LineInput(line_id=11, line_number=1, product_id=5, tax_code="SERVICES",
                     supply_category=SupplyCategory.SERVICES, registry_product_scope="GENERAL",
                     transaction_class=TransactionClass.B2B_SERVICES, is_tax_inclusive=False)
    facts = {"seller_entity": {"country_code": seller_country, "subdivision_code": f"IN-{seller}" if seller else None},
             "buyer": {"addresses": {"BILLING": {"country_code": country}},
                       "place_of_supply": {"role": "BILLING", "address": {
                           "country_code": country, "subdivision_code": f"IN-{pos}" if pos else None}}},
             "lines": [{"line_id": 11, "hsn_sac": sac}]}
    return EngineRequest(db=None, tax_date=date(2026, 6, 1), currency=currency, facts=facts, line=line,
                         activations=[activation], business_buyer=True, rate_lookup=_lookup(rates or RATES))


def _tax(result, base="1000.00"):
    return {c.component_code: (Decimal(base) * c.rate_percent / 100).quantize(Decimal("0.01"))
            for c in result.components}


def test_intra_state_splits_cgst_sgst_inr_fixture():
    r = IndiaGstDomesticServices().determine(_request("MH", "MH"))
    assert r.outcome == TaxOutcome.STANDARD
    assert _tax(r) == {"IN-CGST": Decimal("90.00"), "IN-SGST": Decimal("90.00")}      # total 1,180.00


def test_inter_state_is_igst_inr_fixture():
    r = IndiaGstDomesticServices().determine(_request("MH", "KA"))
    assert _tax(r) == {"IN-IGST": Decimal("180.00")}


def test_union_territory_without_legislature_uses_utgst():
    r = IndiaGstDomesticServices().determine(_request("CH", "CH"))
    assert [c.component_code for c in r.components] == ["IN-CGST", "IN-UTGST"]


def test_delhi_uses_sgst():
    r = IndiaGstDomesticServices().determine(_request("DL", "DL"))
    assert [c.component_code for c in r.components] == ["IN-CGST", "IN-SGST"]


@pytest.mark.parametrize("kwargs,code", [
    (dict(sac=None), "HSN_SAC_MISSING"), (dict(sac="12"), "SAC_INVALID"), (dict(seller=None), "STATE_UNRESOLVED"),
    (dict(pos="ZZ"), "STATE_UNRESOLVED"), (dict(currency="USD"), "OUTSIDE_PACK_COVERAGE"),
    (dict(country="US"), "INDIA_EXPORT_RULES_NOT_APPROVED"), (dict(seller_country="GB"), "OUTSIDE_PACK_COVERAGE"),
    (dict(rates={"IN-CGST": "9", "IN-SGST": "9"}, seller="MH", pos="KA"), "NO_APPROVED_RATE"),
    (dict(rates={"IN-CGST": "9", "IN-SGST": "0"}), "NO_APPROVED_RATE"),
])
def test_missing_or_unsupported_facts_are_not_determined_never_zero(kwargs, code):
    r = IndiaGstDomesticServices().determine(_request(**kwargs))
    assert r.outcome == TaxOutcome.NOT_DETERMINED and r.explanation_code == code and not r.components


def test_pack_registered_and_declares_components():
    assert IndiaGstDomesticServices in NATIVE_PACKS
    d = IndiaGstDomesticServices.declaration()
    assert d["rounding_mode"] == "HALF_UP" and "IN-UTGST" in d["coverage"]["registry_component"]


# ── verification statuses ───────────────────────────────────────────────

def _add(w, value, id_type="GSTIN", country="IN", customer=None):
    customer = customer or make_customer(w["db"], w["org"].id)
    return BuyerEvidenceService(w["db"]).add_tax_id(w["org"].id, w["proposer"].id, customer.id, value=value,
                                                    id_type=id_type, country_code=country)


def test_bad_gstin_is_recorded_not_valid_with_codes_only(w):
    row = _add(w, "27AAPFU0939F1ZX")
    assert row.verification_status == VerificationStatus.NOT_VALID
    assert row.verification_response["reason"] == "GSTIN_CHECKSUM" and "27AAPFU" not in str(row.verification_response)


def test_good_gstin_stays_unverified_and_pan_is_not_checked(w):
    customer = make_customer(w["db"], w["org"].id)
    assert _add(w, VALID, customer=customer).verification_status == VerificationStatus.UNVERIFIED
    assert _add(w, "ABCDE1234F", id_type="PAN", customer=customer).verification_status == VerificationStatus.UNVERIFIED


def test_checksum_failure_cannot_be_forced_to_verified(w):
    row = _add(w, "27AAPFU0939F1ZX")
    with pytest.raises(BadRequestException):
        BuyerEvidenceService(w["db"]).record_verification(
            w["org"].id, w["proposer"].id, row.id, status=VerificationStatus.VERIFIED, method="GSP",
            response={"status": "ACTIVE"})


@pytest.mark.parametrize("status", [VerificationStatus.NOT_VALID, VerificationStatus.UNAVAILABLE,
                                    VerificationStatus.EXPIRED, VerificationStatus.REVIEW_REQUIRED])
def test_extended_statuses_round_trip(w, status):
    row = _add(w, VALID)
    BuyerEvidenceService(w["db"]).record_verification(w["org"].id, w["proposer"].id, row.id, status=status,
                                                      method="GSP", response={"s": status.name})
    w["db"].expire_all()
    assert w["db"].get(CustomerTaxId, row.id).verification_status == status


def test_unavailable_is_distinct_from_not_valid():
    assert VerificationStatus.UNAVAILABLE != VerificationStatus.NOT_VALID
    assert VerificationStatus("unavailable") is VerificationStatus.UNAVAILABLE
