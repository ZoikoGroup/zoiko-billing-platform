"""Invoicing -> Draft Behaviour: "Save as draft" leaves a draft; "Issue
immediately" issues on save; existing organizations keep drafts."""

from decimal import Decimal

from app.modules.billing.models import InvoiceStatus
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_invoice, make_organization, make_tax_rate


def _saved_invoice(db, org, cust, number):
    inv = make_invoice(db, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="0", currency="INR", invoice_number=number)
    InvoiceService(db).add_item(inv.id, org.id, description="Hosting", quantity=Decimal("1"), unit_price=Decimal("1000"))
    return inv


def _setup(db, code):
    org = make_organization(db, code=code)
    svc = BillingConfigurationService(db)
    config = svc.get_configuration(org.id)
    config.auto_send_invoices = False
    make_tax_rate(db, org.id, "G18", rate="18", is_default=True, currency_code="INR", name="GST 18%")
    db.commit()
    return org, svc, make_customer(db, org.id, currency="INR")


def test_save_as_draft_keeps_a_draft_and_issue_immediately_issues_on_save(db_session):
    org, svc, cust = _setup(db_session, "DRAFT1")
    invoices = InvoiceService(db_session)

    kept = invoices.complete_save(_saved_invoice(db_session, org, cust, "D-1").id, org.id, 1)
    assert kept.status == InvoiceStatus.DRAFT                              # default: Save as Draft

    svc.update_configuration(org.id, 1, draft_behaviour="auto_finalize")
    issued = invoices.complete_save(_saved_invoice(db_session, org, cust, "D-2").id, org.id, 1)
    assert issued.status != InvoiceStatus.DRAFT                            # issued on save
    assert issued.total_amount == Decimal("1180.00") and issued.invoice_number == "D-2"

    empty = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="0", currency="INR", invoice_number="D-3")
    assert invoices.complete_save(empty.id, org.id, 1).status == InvoiceStatus.DRAFT   # nothing to bill: stays a draft


def test_existing_org_keeps_drafts_even_if_the_column_says_auto_finalize(db_session):
    org, svc, cust = _setup(db_session, "DRAFT2")
    config = svc.get_configuration(org.id)
    config.document_prefs_applied = False                                  # a pre-existing org, never opted in
    config.draft_behaviour = "auto_finalize"
    db_session.commit()
    kept = InvoiceService(db_session).complete_save(_saved_invoice(db_session, org, cust, "D-4").id, org.id, 1)
    assert kept.status == InvoiceStatus.DRAFT
