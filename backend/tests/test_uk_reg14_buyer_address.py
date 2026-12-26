"""VAT Regulations 1995 reg 14(1)(e) (26 Dec 2026): a VAT invoice states "the name and address of the person to whom
the goods or services are supplied" (UK-12c). A UK VAT invoice (GB seller with a VAT number) to a VAT-registered
business buyer is not issued without the buyer's address; nothing changes when it is refused. Other invoices are
unaffected. Synthetic data only."""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import BillingConfiguration, InvoiceItem, InvoiceStatus
from app.modules.billing.services import uk_vat_document as ukdoc
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_invoice, make_organization

MESSAGE = "Add the customer's address — required on a UK VAT invoice"


def _org(db, code, **config):
    org = make_organization(db, code=code)
    BillingConfigurationService(db).get_configuration(org.id)
    cfg = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == org.id).one()
    for k, v in {"company_name": "Albion Cloud", "country": "United Kingdom", "address_line1": "1 Config Road",
                 "city": "Leeds", "postal_code": "LS1 1AA", "base_currency": "GBP", "vat_number": "GB123456789",
                 **config}.items():
        setattr(cfg, k, v)
    db.commit()
    return org


def _buyer(db, org, code, **fields):
    cust = make_customer(db, org.id, code=code, currency="GBP")
    for k, v in {"vat_number": "GB987654321", "billing_address": None, **fields}.items():
        setattr(cust, k, v)
    db.commit()
    return cust


def _draft(db, org, cust, number):
    inv = make_invoice(db, org.id, cust.id, status=InvoiceStatus.DRAFT, invoice_number=number, currency="GBP")
    db.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description="Software subscription",
                       quantity=1, unit_price=Decimal("100"), total=Decimal("100")))
    db.commit()
    return inv


def test_a_uk_vat_invoice_to_a_vat_registered_buyer_without_an_address_is_not_issued(db_session):
    org = _org(db_session, "R14A")
    cust = _buyer(db_session, org, "R14A-C")
    inv = _draft(db_session, org, cust, "R14-1")
    with pytest.raises(BadRequestException) as err:
        InvoiceService(db_session).finalize_invoice(inv.id, org.id, 1)
    assert err.value.message == MESSAGE
    db_session.rollback()
    db_session.refresh(inv)
    assert inv.status == InvoiceStatus.DRAFT                                  # nothing changed

    cust.billing_address = "10 Fleet Street, London EC4Y 1AA"
    db_session.commit()
    assert InvoiceService(db_session).finalize_invoice(inv.id, org.id, 1).status == InvoiceStatus.SENT


def test_emailing_a_draft_is_refused_the_same_way(db_session):
    org = _org(db_session, "R14E")
    cust = _buyer(db_session, org, "R14E-C", email="buyer@example.test")
    inv = _draft(db_session, org, cust, "R14-E")
    with pytest.raises(BadRequestException) as err:
        InvoiceService(db_session).send_invoice_via_email(inv.id, org.id, 1)
    assert err.value.message == MESSAGE
    db_session.rollback()
    db_session.refresh(inv)
    assert inv.status == InvoiceStatus.DRAFT


def test_a_vat_type_tax_id_counts_as_vat_registered(db_session):
    org = _org(db_session, "R14T")
    cust = _buyer(db_session, org, "R14T-C", vat_number=None, tax_id="GB987654321", tax_id_type="VAT")
    inv = _draft(db_session, org, cust, "R14-T")
    with pytest.raises(BadRequestException, match="required on a UK VAT invoice"):
        InvoiceService(db_session).finalize_invoice(inv.id, org.id, 1)


@pytest.mark.parametrize("case", ["consumer", "non_uk_seller", "gb_seller_without_vat_number"])
def test_other_invoices_are_unaffected(db_session, case):
    config = {"non_uk_seller": {"country": "India", "vat_number": None, "gst_number": "29ABCDE1234F1Z5",
                                "base_currency": "INR"},
              "gb_seller_without_vat_number": {"vat_number": None}}.get(case, {})
    org = _org(db_session, f"R14O{case[:3].upper()}", **config)
    cust = _buyer(db_session, org, f"R14O-{case}", **({"vat_number": None} if case == "consumer" else {}))
    inv = _draft(db_session, org, cust, f"R14-{case}")
    assert InvoiceService(db_session).finalize_invoice(inv.id, org.id, 1).status == InvoiceStatus.SENT


def test_a_missing_name_is_named_first():
    gb = SimpleNamespace(country="United Kingdom", vat_number="GB123456789", company_name="Albion Cloud")
    inv = SimpleNamespace(seller_entity_id=None, organization_id=None)
    nameless = SimpleNamespace(id=None, display_name=" ", company_name="", vat_number="GB987654321", billing_address=None)
    assert ukdoc.missing_buyer_particular(None, None, inv, nameless, gb) == ukdoc.MISSING_BUYER_NAME
    named = SimpleNamespace(id=None, display_name="Buyer Ltd", company_name="Buyer Ltd", vat_number="GB987654321",
                            billing_address="1 High Street")
    assert ukdoc.missing_buyer_particular(None, None, inv, named, gb) is None
