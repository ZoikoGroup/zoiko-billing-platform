"""R3 follow-up 2: the server PDF routes print the full seller and buyer tax numbers (never masked) and stay
organization scoped. The credit note route is new; the invoice route already existed."""
import io
from datetime import date
from decimal import Decimal

from pypdf import PdfReader

from app.modules.auth.models import UserRole
from app.modules.billing.models import CreditNote, CreditNoteStatus, CreditNoteType, InvoiceStatus
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax.legal_entity_service import LegalEntityService
from tests.conftest import make_customer, make_invoice, make_invoice_item, make_organization
from tests.test_tax_phase3a_governed import _user

TAX = "/api/v1/tax"
SELLER_ID = "GB987654321"
BUYER_ID = "DE811234567"
GST = "29ABCDE1234F1Z5"


def _text(content: bytes) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(content)).pages)


def _world(db, code):
    org = make_organization(db, code=code, name=f"{code} Ltd")
    db.commit()
    cfg = BillingConfigurationService(db)
    cfg.get_configuration(org.id)
    cfg.update_configuration(org.id, 1, gst_number=GST)
    customer = make_customer(db, org.id, code=f"{code}C", currency="USD")
    customer.tax_id = BUYER_ID
    inv = make_invoice(db, org.id, customer.id, status=InvoiceStatus.SENT, currency="USD", invoice_number=f"{code}-1")
    entity = LegalEntityService(db).ensure_default_entity(org.id)
    entity.primary_tax_id = SELLER_ID
    inv.seller_entity_id = entity.id
    make_invoice_item(db, org.id, inv.id)
    note = CreditNote(organization_id=org.id, customer_id=customer.id, invoice_id=inv.id,
                      credit_note_number=f"CN-{code}", credit_note_type=CreditNoteType.ADJUSTMENT,
                      reason="Goodwill", status=CreditNoteStatus.ISSUED, subtotal=Decimal("10.00"),
                      discount_amount=Decimal("0.00"), tax_amount=Decimal("0.00"), total_amount=Decimal("10.00"),
                      remaining_amount=Decimal("10.00"), currency="USD", issue_date=date.today())
    db.add(note)
    db.commit()
    admin = _user(db, f"admin@{code.lower()}.example", UserRole.ORG_ADMIN, org.id)
    return {"org": org, "invoice": inv, "note": note, "admin": admin}


def test_credit_note_pdf_route_prints_full_numbers(db_session, client_for):
    w = _world(db_session, "R3F2K")
    res = client_for(w["admin"]).get(f"{TAX}/credit-notes/{w['note'].id}/pdf")
    assert res.status_code == 200 and res.headers["content-type"] == "application/pdf"
    text = _text(res.content)
    assert SELLER_ID in text and BUYER_ID in text and GST in text and "••••" not in text


def test_invoice_pdf_route_prints_full_numbers(db_session, client_for):
    w = _world(db_session, "R3F2L")
    res = client_for(w["admin"]).get(f"{TAX}/invoices/{w['invoice'].id}/pdf")
    assert res.status_code == 200
    text = _text(res.content)
    assert SELLER_ID in text and BUYER_ID in text and "••••" not in text


def test_credit_note_pdf_is_organization_scoped_and_role_gated(db_session, client_for):
    w = _world(db_session, "R3F2M")
    other = make_organization(db_session, code="R3F2N", name="Other tenant")
    intruder = _user(db_session, "intruder@r3f2n.example", UserRole.ORG_ADMIN, other.id)
    assert client_for(intruder).get(f"{TAX}/credit-notes/{w['note'].id}/pdf").status_code == 404
    auditor = _user(db_session, "auditor@r3f2m.example", UserRole.AUDITOR, w["org"].id)
    assert client_for(auditor).get(f"{TAX}/credit-notes/{w['note'].id}/pdf").status_code == 403
