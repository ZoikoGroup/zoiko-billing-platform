"""P0 (role decisions, 15 Dec 2026): permanent deletion must never remove ISSUED invoices or a customer that
has billing documents. The database's RESTRICT foreign key is the only thing that stopped this on PostgreSQL;
SQLite (dev, tests) does not enforce it, so the application must refuse by itself."""
import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import BillingCustomer, Invoice, InvoiceStatus
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.invoice_service import InvoiceService
from tests.conftest import make_customer, make_invoice, make_organization


def _count(db, model, **kw):
    return db.query(model).filter_by(**kw).count()


@pytest.mark.parametrize("status", [InvoiceStatus.SENT, InvoiceStatus.PAID, InvoiceStatus.OVERDUE, InvoiceStatus.CANCELLED])
def test_bulk_delete_never_removes_an_issued_invoice(db_session, status):
    org = make_organization(db_session, code="DELINV")
    cust = make_customer(db_session, org.id)
    inv = make_invoice(db_session, org.id, cust.id, status=status)
    db_session.commit()
    with pytest.raises(BadRequestException):
        InvoiceService(db_session).bulk_delete_invoices(org.id, [inv.id], updated_by=1)
    assert _count(db_session, Invoice, id=inv.id) == 1


def test_bulk_delete_removes_a_draft_invoice(db_session):
    org = make_organization(db_session, code="DELDRF")
    cust = make_customer(db_session, org.id)
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.DRAFT)
    db_session.commit()
    assert InvoiceService(db_session).bulk_delete_invoices(org.id, [inv.id], updated_by=1) == 1


@pytest.mark.parametrize("status", [InvoiceStatus.SENT, InvoiceStatus.PAID, InvoiceStatus.DRAFT])
def test_hard_delete_refuses_a_customer_with_documents(db_session, status):
    org = make_organization(db_session, code="DELCUS")
    cust = make_customer(db_session, org.id)
    make_invoice(db_session, org.id, cust.id, status=status)
    db_session.commit()
    with pytest.raises(BadRequestException) as e:
        CustomerService(db_session).hard_delete_customer(cust.id, org.id)
    assert "archive" in str(e.value).lower() or "deactivate" in str(e.value).lower()
    assert _count(db_session, BillingCustomer, id=cust.id) == 1
    assert _count(db_session, Invoice, customer_id=cust.id) == 1


def test_bulk_hard_delete_refuses_if_any_selected_customer_has_documents(db_session):
    org = make_organization(db_session, code="DELBLK")
    with_doc = make_customer(db_session, org.id, code="C-DOC")
    clean = make_customer(db_session, org.id, code="C-CLEAN", email="clean@example.com")
    make_invoice(db_session, org.id, with_doc.id, status=InvoiceStatus.SENT)
    db_session.commit()
    with pytest.raises(BadRequestException):
        CustomerService(db_session).bulk_delete_customers(org.id, [with_doc.id, clean.id])
    # all or nothing: the clean customer was not deleted either
    assert _count(db_session, BillingCustomer, organization_id=org.id) == 2


def test_hard_delete_still_works_for_a_customer_with_no_documents(db_session):
    org = make_organization(db_session, code="DELOK")
    cust = make_customer(db_session, org.id)
    db_session.commit()
    cust_id = cust.id
    CustomerService(db_session).hard_delete_customer(cust_id, org.id)
    db_session.expire_all()
    assert _count(db_session, BillingCustomer, id=cust_id) == 0
