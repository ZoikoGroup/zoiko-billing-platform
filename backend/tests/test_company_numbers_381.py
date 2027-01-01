"""Item 381: tax and company numbers are checked when they are saved. The rules run the same list as the page
(frontend/src/utils/companyNumbers.cases.json); the rest checks every place that saves one."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core import company_numbers as numbers
from app.core.exceptions import BadRequestException
from app.modules.commercial.enums import BillingClassification
from tests.conftest import make_organization

pytestmark = pytest.mark.real_organization_numbers
CASES = json.loads((Path(__file__).resolve().parents[2] / "frontend/src/utils/companyNumbers.cases.json").read_text("utf8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['country']}-{c['value']}-{c.get('test', False)}")
def test_the_rules_give_the_same_answer_as_the_page(case):
    if case["kind"] == "company":
        clean, problem = numbers.company_number(case["value"], case["country"])
    else:
        clean, problem = numbers.tax_number(case["value"], case["country"], state=case.get("state"), test_organization=case.get("test", False))
    assert clean == case["clean"]
    assert (case["problem"] in problem) if case["problem"] else problem == ""


@pytest.fixture()
def org(db_session):
    row = make_organization(db_session, code="N381", name="Numbers Org")
    row.country = "United Kingdom"
    db_session.flush()
    return row


@pytest.mark.parametrize("kind", ["DEMO", "SANDBOX", "QA_AUTOMATION"])
def test_a_test_number_is_only_for_a_test_organization(db_session, org, kind):
    with pytest.raises(BadRequestException, match="This is a test number"):
        numbers.checked(db_session, org.id, "GB 123 4567 89", "GB")
    org.billing_classification = BillingClassification[kind]
    db_session.flush()
    assert numbers.checked(db_session, org.id, "GB 123 4567 89", "GB") == "GB123456789"
    with pytest.raises(BadRequestException, match="check digits"):
        numbers.checked(db_session, org.id, "GB123456788", "GB")


@pytest.mark.parametrize("kind", ["INTERNAL", "PILOT_NON_BILLABLE"])
def test_our_own_and_pilot_companies_are_real_ones(db_session, org, kind):
    """The same rule as the test banner on invoices: only Sandbox, Demo and QA Automation are test organizations."""
    org.billing_classification = BillingClassification[kind]
    db_session.flush()
    with pytest.raises(BadRequestException):
        numbers.checked(db_session, org.id, "GB123456789", "GB")
    assert numbers.checked(db_session, org.id, "GB123456789", "GB", old="GB123456789") == "GB123456789"


def test_the_number_already_saved_is_never_questioned(db_session, org):
    assert numbers.checked(db_session, org.id, "gb 111 1111 11", "GB", old="GB111111111") == "GB111111111"
    assert numbers.checked(db_session, org.id, "", "GB") == ""
    with pytest.raises(BadRequestException):
        numbers.checked(db_session, org.id, "GB111111112", "GB", old="GB111111111")


def test_settings_refuse_a_wrong_number_and_save_a_right_one(db_session, org):
    from app.modules.billing.services.settings_service import BillingConfigurationService

    service = BillingConfigurationService(db_session)
    for field, value, words in (("vat_number", "GB98078068", "This one has 8"), ("tax_number", "GB980780685", "check digits"),
                                ("vat_number", "GB123456789", "test number"), ("business_registration_number", "123", "8 characters")):
        with pytest.raises(BadRequestException) as refused:
            service.update_configuration(org.id, 1, country="United Kingdom", **{field: value})
        assert words in refused.value.message
    saved = service.update_configuration(org.id, 1, country="United Kingdom", vat_number="GB 980 7806 84", business_registration_number="16564980")
    assert saved.vat_number == "GB980780684" and saved.business_registration_number == "16564980"


def test_a_customer_number_is_checked_by_its_country(db_session, org):
    from app.modules.billing.services.customer_service import CustomerService

    check = CustomerService(db_session)._check_tax_numbers
    for data in ({"billing_country": "United Kingdom", "vat_number": "GB98078068"}, {"billing_country": "Germany", "vat_number": "GB12"},
                 {"billing_country": "Australia", "tax_id": "51824753557"}, {"billing_country": "India", "gst_number": "27AAPFU0939F1ZX"},
                 {"billing_country": "Australia", "gst_number": "80000000001"}):
        with pytest.raises(BadRequestException):
            check(org.id, dict(data))
    for data in ({"billing_country": "Germany", "vat_number": "DE123456789"}, {"billing_country": "New Zealand", "gst_number": "123-456-789"},
                 {"billing_country": "Australia", "tax_id": "123456780", "tax_id_type": "ACN"}):
        check(org.id, dict(data))
    good = {"billing_country": "Australia", "tax_id": "51 824 753 556"}
    check(org.id, good)
    assert good["tax_id"] == "51824753556"


def test_a_company_record_and_a_sign_up_are_checked(db_session, org):
    from app.modules.auth.schemas import RegisterRequest
    from app.modules.tax.legal_entity_service import LegalEntityService

    check = LegalEntityService(db_session)._check_numbers
    with pytest.raises(BadRequestException, match="State here is Karnataka"):
        check(org.id, {"country_code": "IN", "subdivision_code": "IN-KA", "primary_tax_id": "27AAPFU0939F1ZV"})
    with pytest.raises(BadRequestException, match="8 characters"):
        check(org.id, {"country_code": "GB", "registration_number": "1234"})

    form = dict(organization="Acme Ltd", name="Ada Admin", email="ada@acme.example", password="StrongPass123!", country="United Kingdom",
                intended_plan="essentials")
    for wrong, words in (({"tax_no": "GB123456789"}, "This is a test number"), ({"tax_no": "GB12"}, "This one has 2"),
                         ({"registration_number": "12"}, "8 characters")):
        with pytest.raises(ValidationError, match=words):
            RegisterRequest(**form, **wrong)
    assert RegisterRequest(**form, tax_no="GB 980 7806 84").tax_no == "GB980780684"


def test_an_import_names_the_row_with_a_wrong_number(db_session, org):
    from app.modules.billing.services.customer_import_service import CustomerImportService

    rows = ("Company Name *,Email,Billing Country,VAT Number\n"
            "Harbour Books,a@example.com,United Kingdom,GB980780684\nMill Cafe,b@example.com,United Kingdom,GB98078068\n")
    service = CustomerImportService(db_session)
    out = service.preview_import(rows.encode(), "list.csv", {}, org.id)
    problems = [" ".join(map(str, r.get("errors") or [])) for r in out["rows"]]
    assert "This one has 8." in problems[1] and "VAT" not in problems[0]
