"""Before a UK VAT invoice is issued (spec v2.0 §7, T09 and T20): the seller must be a real company with its legal name, and with
UK_BUYER_ADDRESS_ALL every customer needs an address. A refused invoice stays a draft: nothing is committed. All data is made up."""
from types import SimpleNamespace

import pytest

from app.config import Settings, settings
from app.modules.billing.document_snapshot_models import DocumentIssuerSnapshot
from app.modules.billing.models import InvoiceStatus
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.uk_vat_document import UkInvoiceRefused
from app.modules.commercial.enums import BillingClassification as C
from app.modules.tax import company_name
from app.modules.tax.auto_quote import ensure_current_quote
from app.modules.tax.enums import TaxQuoteStatus
from app.modules.tax.quote_models import TaxQuote
from tests.test_tax_phase3b_packs import UkVatDomesticServices, build_world, draft, govern, issue, publish_pack

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")


@pytest.fixture()
def uk(db_session, monkeypatch, _organizations_may_use_test_numbers):
    w = build_world(db_session, org_code="T09")
    w["uk"].legal_name, w["uk"].display_name = "Brightwater UK Ltd", "Brightwater"
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    # conftest.py counts every organization as a test one; from here on the real rule decides
    monkeypatch.setattr("app.core.company_numbers.is_test_organization", _organizations_may_use_test_numbers)
    return w


def bill(w, buyer=None, **more):
    """A draft whose VAT is worked out already, as on the screen."""
    inv = draft(w, [(w["svc"], "19.79", 1)], buyer=buyer, **more)
    ensure_current_quote(w["db"], w["org"].id, w["maker"].id, inv.id)
    return inv


def refused(w, code, says, buyer=None, how="finalize"):
    db, inv = w["db"], bill(w, buyer)
    number = inv.invoice_number
    with pytest.raises(UkInvoiceRefused) as e:
        issue(w, inv) if how == "finalize" else InvoiceService(db).send_invoice_via_email(inv.id, w["org"].id, w["maker"].id)
    db.rollback()
    db.refresh(inv)
    assert (e.value.status_code, e.value.error_code) == (400, code) and says in e.value.message
    assert (inv.status, inv.tax_quote_id, inv.sent_at, inv.invoice_number) == (InvoiceStatus.DRAFT, None, None, number)
    assert db.query(DocumentIssuerSnapshot).count() == 0
    assert db.query(TaxQuote).filter(TaxQuote.status == TaxQuoteStatus.COMMITTED).count() == 0                 # no VAT is posted


def name(w, legal, display, form=None):
    w["uk"].legal_name, w["uk"].display_name, w["uk"].legal_form = legal, display, form
    w["db"].commit()


@pytest.mark.parametrize("how", ["finalize", "email"])
@pytest.mark.parametrize("legal, display", [("Brightwater Test Ltd", "Brightwater"), ("Brightwater UK Ltd", "Sandbox"),
                                            ("Demo Mobile Ltd", "Demo Mobile"), ("Brightwater UK Ltd", "dummy_company")])
def test_a_test_company_can_not_issue_in_a_real_organization(uk, legal, display, how):
    name(uk, legal, display)
    refused(uk, "UK_SELLER_TEST_COMPANY", "is a test company", how=how)


@pytest.mark.parametrize("kind", [C.SANDBOX, C.DEMO, C.QA_AUTOMATION])
def test_a_test_organization_may_use_its_test_company(uk, kind):
    name(uk, "Brightwater Test Ltd", "Brightwater Test")
    uk["org"].billing_classification = kind
    uk["db"].commit()
    assert issue(uk, bill(uk)).status == InvoiceStatus.SENT


def test_the_legal_name_is_missing(uk):
    name(uk, "NA", "Brightwater")
    refused(uk, "UK_SELLER_LEGAL_NAME_MISSING", "Add the legal name of the company")


@pytest.mark.parametrize("how", ["finalize", "email"])
@pytest.mark.parametrize("form, says", [
    (None, "Is this company a sole trader or partnership? Set its legal form, or enter its registered company name."),
    ("company", "looks like a brand"), ("llp", "looks like a brand")])
def test_only_a_brand_is_not_a_legal_name(uk, form, says, how):
    name(uk, "Brightwater", "brightwater", form)
    refused(uk, "UK_SELLER_LEGAL_NAME_BRAND_ONLY", says, how=how)


@pytest.mark.parametrize("how", ["finalize", "email"])
@pytest.mark.parametrize("plain, form", [("John Smith", "sole_trader"), ("Smith & Jones", "partnership"), ("Brightwater Trust", "other"),
                                         ("Brightwater Ltd", "company"), ("Brightwater LLP", "llp")])
def test_a_plain_name_is_fine_for_a_sole_trader_or_partnership(uk, monkeypatch, plain, form, how):
    monkeypatch.setattr("app.services.email_service.send_approval_email", lambda *a, **k: True)
    name(uk, plain, plain, form)
    uk["gb_consumer"].email = "buyer@example.com"
    inv = bill(uk)
    if how == "finalize":
        issue(uk, inv)
    else:
        InvoiceService(uk["db"]).send_invoice_via_email(inv.id, uk["org"].id, uk["maker"].id)
    uk["db"].refresh(inv)
    assert inv.status == InvoiceStatus.SENT


@pytest.mark.parametrize("form", ["sole_trader", "partnership", "other"])
def test_the_other_checks_still_hold_for_a_sole_trader_or_partnership(uk, form):
    name(uk, "John Smith Test", "John Smith Test", form)
    refused(uk, "UK_SELLER_TEST_COMPANY", "is a test company")
    name(uk, "John Smith", "John Smith", form)
    uk["uk"].primary_tax_id = "GB987654321"
    uk["db"].commit()
    refused(uk, "UK_SELLER_VAT_NUMBER_WRONG", "not the one in its VAT registration")


def test_the_legal_form_is_saved_changed_and_emptied(uk):
    from pydantic import ValidationError

    from app.modules.tax.legal_entity_service import LegalEntityService
    from app.modules.tax.schemas import SellerLegalEntityResponse, SellerLegalEntityUpdate

    svc, org, who = LegalEntityService(uk["db"]), uk["org"].id, uk["maker"].id
    assert SellerLegalEntityResponse.model_validate(uk["uk"]).legal_form is None              # nothing is filled in by itself
    for value in ("sole_trader", None):
        body = SellerLegalEntityUpdate(legal_form=value).model_dump(exclude_unset=True)
        assert SellerLegalEntityResponse.model_validate(svc.update_entity(uk["uk"].id, org, who, **body)).legal_form == value
    new = svc.create_entity(org, who, entity_code="JS1", legal_name="John Smith", country_code="GB", legal_form="sole_trader")
    assert new.legal_form == "sole_trader"
    with pytest.raises(ValidationError):
        SellerLegalEntityUpdate(legal_form="club")


@pytest.mark.parametrize("legal, display", [
    ("Brightwater Ltd", "Brightwater Ltd"), ("BRIGHTWATER LIMITED", "Brightwater Limited"), ("Brightwater P.L.C.", "Brightwater P.L.C."),
    ("Brightwater LLP", "Brightwater LLP"), ("Jane Sample", "Brightwater Mobile"), ("Jane Sample", None)])
def test_registered_names_and_a_sole_trader_with_a_trading_name_can_issue(uk, legal, display):
    name(uk, legal, display)
    assert issue(uk, bill(uk)).status == InvoiceStatus.SENT


@pytest.mark.parametrize("text, yes", [("Acme Ltd.", True), ("Acme (UK) Limited", True), ("Acme Cyf", True), ("Unlimited Mobile", False),
                                       ("Limited Edition", False), ("Acme", False), ("", False), (None, False)])
def test_the_suffix_must_be_the_last_word(text, yes):
    assert company_name.has_registered_suffix(text) is yes
    assert company_name.brand_only(SimpleNamespace(legal_name=text, display_name=text)) is (bool(text) and not yes)


# ── the address of every customer ────────────────────────────────────────────────────────────────────────────────

def private_person(w, address=None):
    buyer = w["gb_consumer"]
    buyer.customer_type, buyer.billing_address = "individual", address
    w["db"].commit()
    return buyer


def test_the_address_of_every_customer_is_off_by_default(uk):
    assert Settings.model_fields["UK_BUYER_ADDRESS_ALL"].default == "off"
    assert issue(uk, bill(uk, private_person(uk))).status == InvoiceStatus.SENT


def test_with_the_setting_on_a_private_customer_needs_an_address_too(uk, monkeypatch):
    monkeypatch.setattr(settings, "UK_BUYER_ADDRESS_ALL", "on")
    buyer = private_person(uk)
    refused(uk, "UK_BUYER_ADDRESS_MISSING", "customer's address", buyer=buyer)
    private_person(uk, "2 Sample Road, Leeds")
    assert issue(uk, bill(uk, buyer)).status == InvoiceStatus.SENT


def test_the_other_refusals_have_their_own_code_too(uk):
    buyer = uk["gb_business"]
    buyer.billing_address = None
    uk["db"].commit()
    refused(uk, "UK_BUYER_ADDRESS_MISSING", "customer's address", buyer=buyer)
    uk["uk"].primary_tax_id = "GB987654321"
    uk["db"].commit()
    refused(uk, "UK_SELLER_VAT_NUMBER_WRONG", "not the one in its VAT registration")


def test_an_australian_company_is_not_checked_by_these_rules(uk):
    from app.modules.billing.services import uk_vat_document as ukdoc

    uk["au"].legal_name = uk["au"].display_name = "Test Brand"
    inv = draft(uk, [(uk["svc"], "100", 1)], entity=uk["au"], buyer=uk["au_buyer"], currency="AUD")
    assert ukdoc.unfit_seller(uk["db"], uk["org"].id, inv) is None
