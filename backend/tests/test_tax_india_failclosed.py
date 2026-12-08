"""Part B (8 Dec evening): India export, SEZ and OIDAR fail closed until the Tax Lead approves rules. Nothing here
encodes a tax treatment: every case must be NOT_DETERMINED with its own reason code and no components."""
from datetime import date

import pytest

from app.core.exceptions import BadRequestException
from app.modules.tax import india_evidence as ie
from app.modules.tax.enums import TaxOutcome, TransactionClass
from app.modules.tax.exception_service import HIGH_SEVERITY, _owner
from app.modules.tax.rule_packs import IndiaGstDomesticServices
from tests.conftest import make_customer, make_organization
from tests.test_tax_india_gst import _request

PACK = IndiaGstDomesticServices()


def _refused(req, code):
    r = PACK.determine(req)
    assert r.outcome == TaxOutcome.NOT_DETERMINED and r.explanation_code == code and not r.components, (r.outcome, r.explanation_code)


def _with(req, **kw):
    if "evidence" in kw:
        req.facts["buyer"]["india_supply_evidence"] = kw["evidence"]
    if "klass" in kw:
        from dataclasses import replace
        req.line = replace(req.line, transaction_class=kw["klass"])
    return req


def test_domestic_supply_is_unchanged():
    assert PACK.determine(_request("MH", "KA")).outcome == TaxOutcome.STANDARD


def test_export_of_services_by_an_indian_seller_is_refused_not_zero_rated():
    _refused(_request(country="US"), "INDIA_EXPORT_RULES_NOT_APPROVED")          # buyer billing abroad
    req = _request("MH", None)                                                   # Indian billing, service delivered abroad
    req.facts["buyer"]["place_of_supply"]["address"]["country_code"] = "AE"
    _refused(req, "INDIA_EXPORT_RULES_NOT_APPROVED")


def test_supply_to_a_recorded_sez_unit_is_refused_not_taxed_as_domestic():
    ok = _request("MH", "KA")
    assert PACK.determine(ok).outcome == TaxOutcome.STANDARD                      # without the record it is domestic: see the OPEN note
    _refused(_with(_request("MH", "KA"), evidence=[{"id": 1, "kind": "SEZ_AUTHORISATION"}]), "INDIA_SEZ_RULES_NOT_APPROVED")
    _refused(_with(_request("MH", "MH"), evidence=[{"id": 1, "kind": "SEZ_AUTHORISATION"}]), "INDIA_SEZ_RULES_NOT_APPROVED")


def test_foreign_seller_to_an_indian_consumer_is_refused_as_oidar():
    _refused(_with(_request(seller_country="GB"), klass=TransactionClass.B2C_DIGITAL), "INDIA_OIDAR_RULES_NOT_APPROVED")
    _refused(_with(_request(seller_country="US"), klass=TransactionClass.B2C_SERVICES), "INDIA_OIDAR_RULES_NOT_APPROVED")
    _refused(_with(_request(seller_country="GB"), evidence=[{"id": 2, "kind": "OIDAR_BUYER_STATUS", "buyer_status": "UNREGISTERED"}]),
             "INDIA_OIDAR_RULES_NOT_APPROVED")


def test_foreign_seller_to_an_indian_business_stays_outside_coverage():
    _refused(_request(seller_country="GB"), "OUTSIDE_PACK_COVERAGE")              # unchanged: not OIDAR (B2B)


def test_evidence_present_never_turns_a_refusal_into_a_result():
    for kw in (dict(country="US"),):
        req = _request(**kw)
        req.facts["buyer"]["india_supply_evidence"] = [{"id": 1, "kind": "OIDAR_BUYER_STATUS", "buyer_status": "REGISTERED"}]
        assert PACK.determine(req).outcome == TaxOutcome.NOT_DETERMINED


@pytest.mark.parametrize("code", ["INDIA_EXPORT_RULES_NOT_APPROVED", "INDIA_SEZ_RULES_NOT_APPROVED", "INDIA_OIDAR_RULES_NOT_APPROVED"])
def test_each_refusal_shows_on_the_exceptions_page_with_owner_and_severity(code):
    o = _owner(code)
    assert o["owner"] == "zoiko_tax_team" and o["severity"] == "HIGH" and code in HIGH_SEVERITY
    assert "Tax Lead" in o["next_action"] and o["evidence_code"] == code


# ── evidence slots: data and validation only ────────────────────────────

OK = {
    ie.LUT_BOND: dict(seller_entity_id=1, reference="LUT-FIXTURE", valid_from=date(2026, 4, 1), valid_to=date(2027, 3, 31)),
    ie.FOREIGN_RECEIPT: dict(invoice_id=1, reference="RCPT-FIXTURE", currency="usd", amount="100.00"),
    ie.SEZ_AUTH: dict(customer_id=1, reference="SEZ-FIXTURE"),
    ie.OIDAR_STATUS: dict(customer_id=1, buyer_status="UNREGISTERED"),
    ie.SEZ_FLAG: dict(customer_id=1, buyer_status="YES"),
}


@pytest.mark.parametrize("kind", ie.KINDS)
def test_each_kind_validates_when_complete(kind):
    assert ie.validate(kind, **OK[kind])


@pytest.mark.parametrize("kind,patch", [
    (ie.LUT_BOND, dict(valid_to=date(2026, 1, 1))), (ie.LUT_BOND, dict(reference="")), (ie.LUT_BOND, dict(seller_entity_id=None)),
    (ie.FOREIGN_RECEIPT, dict(currency="INR")), (ie.FOREIGN_RECEIPT, dict(amount="-1")), (ie.FOREIGN_RECEIPT, dict(amount="x")),
    (ie.SEZ_AUTH, dict(reference=None)), (ie.SEZ_AUTH, dict(invoice_id=5)),
    (ie.OIDAR_STATUS, dict(buyer_status="MAYBE")), (ie.SEZ_FLAG, dict(buyer_status="MAYBE")), (ie.OIDAR_STATUS, dict(customer_id=None)),
])
def test_incomplete_or_misplaced_evidence_is_refused(kind, patch):
    with pytest.raises(BadRequestException):
        ie.validate(kind, **{**OK[kind], **patch})


def test_unknown_kind_is_refused():
    with pytest.raises(BadRequestException):
        ie.validate("PAN_TURNOVER", customer_id=1)


def test_buyer_facts_show_only_sez_and_oidar_records_and_never_the_reference(db_session):
    org = make_organization(db_session, code="IND", name="India Org")
    cust = make_customer(db_session, org.id)
    other = make_organization(db_session, code="INE", name="Other Org")
    assert ie.buyer_facts(db_session, org.id, cust.id) == []
    ie.record(db_session, org.id, None, ie.SEZ_AUTH, customer_id=cust.id, reference="SEZ-SECRET-1")
    ie.record(db_session, org.id, None, ie.OIDAR_STATUS, customer_id=cust.id, buyer_status="UNREGISTERED")
    db_session.commit()
    facts = ie.buyer_facts(db_session, org.id, cust.id)
    assert [f["kind"] for f in facts] == [ie.SEZ_AUTH, ie.OIDAR_STATUS] and "SEZ-SECRET-1" not in repr(facts)
    assert ie.buyer_facts(db_session, other.id, cust.id) == []                          # tenant-scoped
