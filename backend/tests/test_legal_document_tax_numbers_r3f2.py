"""R3 follow-up 2: legal documents carry the seller's and the business buyer's FULL tax numbers.

Masking belongs to admin screens and lists. These tests render the server PDFs (pdf_service) with every identifier
encrypted at rest and assert the full values are printed, and that nothing masked appears on the document."""
import io
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import sqlalchemy as sa
from pypdf import PdfReader

from app.modules.billing.models import InvoiceStatus
from app.modules.billing.services.pdf_service import (
    generate_credit_note_pdf, generate_debit_note_pdf, generate_invoice_pdf,
)
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.organizations.models import Organization
from app.modules.tax import identifier_crypto as ic
from app.modules.tax.enums import EvidenceSource
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.models import CustomerTaxId
from tests.conftest import make_customer, make_invoice, make_invoice_item, make_organization

SELLER_ID = "GB987654321"
ORG_TAX_NO = "ORG-TAXNO-5566778"
GST = "29ABCDE1234F1Z5"
VAT_CFG = "GB123456789"
BUYER_ID = "DE811234567"
REGISTRY_ID = "FR40303265045"


def _text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


def _world(db, code, *, seller_entity=True, org_tax_no=None, buyer_tax_id=None):
    org = make_organization(db, code=code, name=f"{code} Ltd")
    if org_tax_no:
        db.get(Organization, org.id).tax_no = org_tax_no
    db.commit()
    cfg = BillingConfigurationService(db)
    cfg.get_configuration(org.id)
    cfg.update_configuration(org.id, 1, gst_number=GST, vat_number=VAT_CFG)
    customer = make_customer(db, org.id, code=f"{code}C", currency="USD")
    if buyer_tax_id:
        customer.tax_id = buyer_tax_id
    inv = make_invoice(db, org.id, customer.id, status=InvoiceStatus.SENT, total_amount="100.00", currency="USD",
                       invoice_number=f"{code}-1")
    if seller_entity:
        entity = LegalEntityService(db).ensure_default_entity(org.id)
        entity.primary_tax_id = SELLER_ID
        inv.seller_entity_id = entity.id
    item = make_invoice_item(db, org.id, inv.id, unit_price="100.00", total="100.00")
    db.commit()
    return {"org": org, "customer": customer, "invoice": inv, "item": item, "config": cfg.get_configuration(org.id)}


def _invoice_text(db, w):
    return _text(generate_invoice_pdf(w["invoice"], w["customer"], [w["item"]], w["config"], db))


def test_identifiers_are_ciphertext_at_rest_in_these_fixtures(db_session):
    w = _world(db_session, "R3F2A", org_tax_no=ORG_TAX_NO)
    raw = db_session.execute(sa.text("SELECT primary_tax_id FROM seller_legal_entities WHERE organization_id = :o"),
                             {"o": w["org"].id}).scalar()
    assert raw.startswith("enc:v1:") and SELLER_ID not in raw
    assert db_session.execute(sa.text("SELECT tax_no FROM organizations WHERE id = :o"),
                              {"o": w["org"].id}).scalar().startswith("enc:v1:")


def test_invoice_pdf_prints_the_full_seller_and_billing_configuration_numbers(db_session):
    w = _world(db_session, "R3F2B")
    text = _invoice_text(db_session, w)
    assert SELLER_ID in text and GST in text and VAT_CFG in text
    assert "••••" not in text and ic.mask_from_last4(ic.last4(SELLER_ID)) not in text


def test_invoice_pdf_prints_the_organization_tax_no_when_there_is_no_seller_entity(db_session):
    w = _world(db_session, "R3F2C", seller_entity=False, org_tax_no=ORG_TAX_NO)
    text = _invoice_text(db_session, w)
    assert ORG_TAX_NO in text and "••••" not in text


def test_invoice_pdf_prints_the_full_buyer_tax_id_on_a_b2b_invoice(db_session):
    w = _world(db_session, "R3F2D", buyer_tax_id=BUYER_ID)
    text = _invoice_text(db_session, w)
    assert BUYER_ID in text and "••••" not in text


def test_invoice_pdf_prints_the_governed_registry_tax_id_of_the_buyer(db_session):
    w = _world(db_session, "R3F2E")
    db_session.add(CustomerTaxId(organization_id=w["org"].id, customer_id=w["customer"].id, value_raw=REGISTRY_ID,
                                 value_normalized=REGISTRY_ID, id_type="vat", country_code="FR",
                                 source=EvidenceSource.TENANT_ENTERED, created_at=date.today()))
    db_session.commit()
    text = _invoice_text(db_session, w)
    assert REGISTRY_ID in text and "••••" not in text


def test_a_consumer_invoice_carries_no_buyer_tax_line(db_session):
    w = _world(db_session, "R3F2F")
    text = _invoice_text(db_session, w)
    assert BUYER_ID not in text and REGISTRY_ID not in text


def test_another_tenants_tax_id_never_reaches_the_document(db_session):
    w = _world(db_session, "R3F2G")
    other = _world(db_session, "R3F2H", buyer_tax_id="OTHERTENANT123")
    other_entity_id = other["invoice"].seller_entity_id
    w["invoice"].seller_entity_id = other_entity_id          # a seller entity of ANOTHER organization
    db_session.commit()
    text = _invoice_text(db_session, w)
    assert "OTHERTENANT123" not in text
    assert text.count(SELLER_ID) == 0


def _credit_note(w):
    return SimpleNamespace(
        id=1, organization_id=w["org"].id, invoice_id=w["invoice"].id, currency="USD", credit_note_type="adjustment",
        status="issued", issue_date=date.today(), reason="Goodwill", subtotal=Decimal("10.00"),
        tax_amount=Decimal("0.00"), discount_amount=Decimal("0.00"), total_amount=Decimal("10.00"),
        credit_note_number="CN-R3F2-1")


def test_credit_note_pdf_prints_the_full_seller_and_buyer_numbers(db_session):
    w = _world(db_session, "R3F2I", buyer_tax_id=BUYER_ID)
    text = _text(generate_credit_note_pdf(_credit_note(w), w["customer"], w["config"], db=db_session))
    assert SELLER_ID in text and BUYER_ID in text and GST in text and "••••" not in text


def test_debit_note_pdf_prints_the_full_seller_and_buyer_numbers(db_session):
    w = _world(db_session, "R3F2J", buyer_tax_id=BUYER_ID)
    note = SimpleNamespace(
        id=999999, organization_id=w["org"].id, invoice_id=w["invoice"].id, currency="USD", status="issued",
        issue_date=date.today(), reason="Extra", subtotal=Decimal("10.00"), tax_amount=Decimal("0.00"),
        total_amount=Decimal("10.00"), debit_note_number="DN-R3F2-1")
    text = _text(generate_debit_note_pdf(note, w["customer"], w["config"], db=db_session,
                                         invoice_number="R3F2J-1"))
    assert SELLER_ID in text and BUYER_ID in text and GST in text and "••••" not in text
