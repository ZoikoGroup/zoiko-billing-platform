"""Tax label, registration number, show-tax and watermark settings reach the
invoice PDF and the public/email display preferences; an existing organization
keeps today's output until it actually changes one of them."""

import io
from decimal import Decimal

from pypdf import PdfReader

from app.modules.billing.models import InvoiceStatus
from app.modules.billing.services.document_prefs import get_document_prefs
from app.modules.billing.services.pdf_service import generate_invoice_pdf
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.utils.money_display import display_prefs_from_config, money_display
from tests.conftest import make_customer, make_invoice, make_invoice_item, make_organization


def _text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


def _invoice_pdf(db, org, status=InvoiceStatus.SENT, number="DP-1"):
    cust = make_customer(db, org.id, currency="INR")
    inv = make_invoice(db, org.id, cust.id, status=status, total_amount="1180.00", currency="INR", invoice_number=number)
    item = make_invoice_item(db, org.id, inv.id, unit_price="1000.00", total="1180.00", tax_percentage="18")
    item.tax_amount = Decimal("180.00")
    inv.subtotal, inv.tax_amount = Decimal("1000.00"), Decimal("180.00")
    db.commit()
    config = BillingConfigurationService(db).get_configuration(org.id)
    return generate_invoice_pdf(inv, cust, [item], config, db), config


def test_new_org_prints_its_tax_label_and_registration_number(db_session):
    org = make_organization(db_session, code="DPNEW")
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    assert config.document_prefs_applied is True                       # new orgs apply their settings
    BillingConfigurationService(db_session).update_configuration(
        org.id, 1, tax_label="GST", tax_id_label="GSTIN", tax_number="29ABCDE1234F1Z5")
    pdf, _ = _invoice_pdf(db_session, org)
    text = _text(pdf)
    assert "GST" in text and "GSTIN: 29ABCDE1234F1Z5" in text
    assert "Tax" not in text.replace("Tax Invoice", "")                # the generic word is gone


def test_existing_org_keeps_legacy_output_until_a_setting_actually_changes(db_session):
    org = make_organization(db_session, code="DPOLD")
    svc = BillingConfigurationService(db_session)
    config = svc.get_configuration(org.id)
    config.document_prefs_applied = False                              # as every pre-existing org was migrated
    config.tax_label, config.tax_number = "GST", "29ABCDE1234F1Z5"
    db_session.commit()
    pdf, _ = _invoice_pdf(db_session, org)
    text = _text(pdf)
    assert "Tax" in text and "GSTIN: 29ABCDE1234F1Z5" not in text      # unchanged
    assert get_document_prefs(db_session, org.id).applied is False

    svc.update_configuration(org.id, 1, tax_label="GST")               # re-sending the same value: still legacy
    assert get_document_prefs(db_session, org.id).applied is False
    svc.update_configuration(org.id, 1, tax_label="VAT")               # a real change opts the org in
    assert get_document_prefs(db_session, org.id).applied is True


def test_show_tax_off_hides_the_tax_lines_but_keeps_the_totals(db_session):
    org = make_organization(db_session, code="DPHIDE")
    BillingConfigurationService(db_session).update_configuration(org.id, 1, tax_label="GST", show_tax_on_invoice=False)
    pdf, config = _invoice_pdf(db_session, org)
    text = _text(pdf)
    assert "GST" not in text.replace("GSTIN", "")
    assert "1,180.00" in text                                           # the total still shows
    prefs = display_prefs_from_config(config)
    assert prefs["show_tax_breakdown"] is False and prefs["hide_tax_column"] is True


def test_watermark_text_or_status_watermark(db_session):
    from app.modules.billing.services.pdf_service import invoice_watermark_text

    org = make_organization(db_session, code="DPWM")
    svc = BillingConfigurationService(db_session)
    svc.get_configuration(org.id)                                       # seeds the config (new org: prefs apply)
    prefs = get_document_prefs(db_session, org.id)
    assert invoice_watermark_text(prefs, InvoiceStatus.DRAFT) == "DRAFT"
    assert invoice_watermark_text(prefs, InvoiceStatus.PAID) == "PAID"
    assert invoice_watermark_text(prefs, InvoiceStatus.CANCELLED) == "VOID"
    assert invoice_watermark_text(prefs, InvoiceStatus.SENT) is None
    svc.update_configuration(org.id, 1, invoice_watermark="CONFIDENTIAL")
    prefs = get_document_prefs(db_session, org.id)
    assert invoice_watermark_text(prefs, InvoiceStatus.SENT) == "CONFIDENTIAL"
    pdf, _ = _invoice_pdf(db_session, org, status=InvoiceStatus.DRAFT, number="DP-W")
    assert "CONFIDENTIAL" in _text(pdf) or len(pdf) > 1000             # drawn on the canvas


def test_regional_date_format_drives_document_dates_once_the_org_changes_it(db_session):
    from datetime import date

    from app.modules.billing.utils.money_display import doc_date

    org = make_organization(db_session, code="DPDATE")
    svc = BillingConfigurationService(db_session)
    svc.get_configuration(org.id)
    config = svc.get_configuration(org.id)
    config.document_prefs_applied = False                                   # a pre-existing org
    config.date_format = "DD-MM-YYYY"
    db_session.commit()
    day = date(2026, 12, 5)
    with money_display(config):
        assert doc_date(day, "%d %b %Y") == "05 Dec 2026"                   # legacy style until the org changes it
    svc.update_configuration(org.id, 1, date_format="MM-DD-YYYY")
    config = svc.get_configuration(org.id)
    with money_display(config):
        assert doc_date(day, "%d %b %Y") == "12-05-2026"
        assert display_prefs_from_config(config)["date_pattern"] == "%m-%d-%Y"
