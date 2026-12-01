"""Invoicing Settings that were saved but never applied, now wired:
auto-apply credits, auto-send invoices, late payment fee and per-org
payment reminder lead days."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from app.modules.billing.models import CreditNote, CreditNoteStatus, CreditNoteType, InvoiceItem, InvoiceStatus
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_invoice, make_organization

TODAY = date.today()


def _draft(db, org_id, cust_id, number, total="1000.00"):
    inv = make_invoice(db, org_id, cust_id, status=InvoiceStatus.DRAFT, total_amount=total, invoice_number=number)
    db.add(InvoiceItem(organization_id=org_id, invoice_id=inv.id, line_number=1, description="Service",
                       quantity="1", unit_price=total, total=total))
    db.flush()
    return inv


def _config(db, org_id, **values):
    config = BillingConfigurationService(db).get_configuration(org_id)
    for k, v in values.items():
        setattr(config, k, v)
    db.commit()
    return config


def test_auto_apply_credits_on_issue(db_session):
    org = make_organization(db_session, code="AAC")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, enable_auto_apply_credits=True, auto_send_invoices=False)
    db_session.add(CreditNote(organization_id=org.id, customer_id=cust.id, credit_note_number="CN-1",
                              credit_note_type=list(CreditNoteType)[0], status=CreditNoteStatus.ISSUED,
                              total_amount="300.00", remaining_amount="300.00", issue_date=TODAY, currency="USD"))
    inv = _draft(db_session, org.id, cust.id, "INV-AAC")
    db_session.commit()

    issued = InvoiceService(db_session).finalize_invoice(inv.id, org.id, None)
    assert Decimal(str(issued.balance_due)) == Decimal("700.00")
    cn = db_session.query(CreditNote).filter_by(credit_note_number="CN-1").one()
    assert Decimal(str(cn.remaining_amount)) == 0


def test_auto_apply_off_leaves_balance(db_session):
    org = make_organization(db_session, code="AAC0")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, enable_auto_apply_credits=False, auto_send_invoices=False)
    db_session.add(CreditNote(organization_id=org.id, customer_id=cust.id, credit_note_number="CN-0",
                              credit_note_type=list(CreditNoteType)[0], status=CreditNoteStatus.ISSUED,
                              total_amount="300.00", remaining_amount="300.00", issue_date=TODAY, currency="USD"))
    inv = _draft(db_session, org.id, cust.id, "INV-AAC0")
    db_session.commit()
    issued = InvoiceService(db_session).finalize_invoice(inv.id, org.id, None)
    assert Decimal(str(issued.balance_due)) == Decimal("1000.00")


def test_auto_send_invoices_emails_on_finalize(db_session):
    org = make_organization(db_session, code="AUTOSND")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, auto_send_invoices=True, enable_auto_apply_credits=False)
    inv = _draft(db_session, org.id, cust.id, "INV-SND")
    db_session.commit()
    with patch.object(InvoiceService, "send_invoice_via_email") as send:
        InvoiceService(db_session).finalize_invoice(inv.id, org.id, None)
    send.assert_called_once()
    assert send.call_args.args[:2] == (inv.id, org.id)


def test_late_fee_issued_once_when_overdue(db_session):
    org = make_organization(db_session, code="LATEFEE")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, late_payment_fee_flat=Decimal("50"), late_payment_fee_percentage=Decimal("2"),
            auto_send_invoices=False, enable_auto_apply_credits=False)
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, total_amount="1000.00",
                       invoice_number="INV-LATE")
    inv.due_date = TODAY - timedelta(days=3)
    db_session.commit()

    svc = InvoiceService(db_session)
    fee = svc.apply_late_fee(inv.id, org.id, None)
    assert fee.invoice_number == "INV-LATE-LATE"
    assert Decimal(str(fee.total_amount)) == Decimal("70.00")  # 50 + 2% of 1,000
    assert fee.status == InvoiceStatus.SENT
    assert svc.apply_late_fee(inv.id, org.id, None) is None  # never twice


def test_no_late_fee_when_unset(db_session):
    org = make_organization(db_session, code="NOFEE")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, late_payment_fee_flat=Decimal("0"), late_payment_fee_percentage=Decimal("0"))
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, invoice_number="INV-NOFEE")
    db_session.commit()
    assert InvoiceService(db_session).apply_late_fee(inv.id, org.id, None) is None


def test_reminder_uses_each_orgs_lead_days(db_session):
    from app.modules.billing.tasks.invoice_reminder import _due_for_reminder

    a = make_organization(db_session, code="REMA")
    b = make_organization(db_session, code="REMB")
    _config(db_session, a.id, payment_reminder_days_before=3)
    _config(db_session, b.id, payment_reminder_days_before=0)  # reminders off
    for org, number in ((a, "RA"), (b, "RB")):
        cust = make_customer(db_session, org.id, code=f"C{number}")
        inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.SENT, invoice_number=number)
        inv.due_date = TODAY + timedelta(days=3)
    db_session.commit()
    assert [i.invoice_number for i in _due_for_reminder(db_session, TODAY)] == ["RA"]


def test_late_fee_uses_dunning_level_fee_and_is_issued_once_ever(db_session):
    from app.modules.billing.models import DunningActionType, DunningLevel, Invoice

    org = make_organization(db_session, code="DUNFEE")
    cust = make_customer(db_session, org.id)
    # Invoicing Settings fee is ignored once a dunning level carries a fee.
    _config(db_session, org.id, late_payment_fee_flat=Decimal("999"), auto_send_invoices=False,
            enable_auto_apply_credits=False)
    db_session.add(DunningLevel(organization_id=org.id, level_number=1, name="Reminder", min_days_overdue=1,
                                action_type=list(DunningActionType)[0], fee_amount=Decimal("0"), fee_percentage=0))
    db_session.add(DunningLevel(organization_id=org.id, level_number=2, name="Final notice", min_days_overdue=7,
                                action_type=list(DunningActionType)[0], fee_amount=Decimal("25"),
                                fee_percentage=Decimal("1")))
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.OVERDUE, total_amount="1000.00",
                       invoice_number="INV-DF")
    inv.due_date = TODAY - timedelta(days=3)
    db_session.commit()
    svc = InvoiceService(db_session)

    assert svc.apply_late_fee(inv.id, org.id, None) is None  # level 2 (7 days) not reached yet

    inv.due_date = TODAY - timedelta(days=10)
    db_session.commit()
    assert svc.apply_pending_late_fees(org.id) == 1  # the overdue job's sweep
    fee = db_session.query(Invoice).filter_by(organization_id=org.id, invoice_number="INV-DF-LATE").one()
    assert Decimal(str(fee.total_amount)) == Decimal("35.00")  # 25 + 1% of 1,000
    assert "dunning level 2" in fee.notes

    # Never a second fee: not on a re-run, not after the fee invoice is
    # cancelled, and a fee invoice never gets a fee of its own.
    assert svc.apply_pending_late_fees(org.id) == 0
    fee.status = InvoiceStatus.CANCELLED
    fee.is_active = False
    db_session.commit()
    assert svc.apply_late_fee(inv.id, org.id, None) is None
    fee.status = InvoiceStatus.OVERDUE
    fee.is_active = True
    db_session.commit()
    assert svc.apply_late_fee(fee.id, org.id, None) is None
    assert db_session.query(Invoice).filter(Invoice.organization_id == org.id,
                                            Invoice.invoice_number.like("%-LATE%")).count() == 1


def test_new_org_defaults_auto_apply_and_auto_send_off(db_session):
    org = make_organization(db_session, code="DEFOFF")
    cust = make_customer(db_session, org.id)
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    assert config.enable_auto_apply_credits is False and config.auto_send_invoices is False
    db_session.add(CreditNote(organization_id=org.id, customer_id=cust.id, credit_note_number="CN-D",
                              credit_note_type=list(CreditNoteType)[0], status=CreditNoteStatus.ISSUED,
                              total_amount="300.00", remaining_amount="300.00", issue_date=TODAY, currency="USD"))
    inv = _draft(db_session, org.id, cust.id, "INV-DEF")
    db_session.commit()
    with patch.object(InvoiceService, "send_invoice_via_email") as send:
        issued = InvoiceService(db_session).finalize_invoice(inv.id, org.id, None)
    send.assert_not_called()  # auto-send is the org's auto_send_invoices setting, off by default
    assert Decimal(str(issued.balance_due)) == Decimal("1000.00")  # no credit applied
