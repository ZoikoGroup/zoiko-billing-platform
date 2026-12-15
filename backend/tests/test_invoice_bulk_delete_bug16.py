"""BUG-16: deleting several selected invoices. Drafts go together; anything
issued or cancelled stays, and one protected invoice protects the batch."""
import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.billing.models import Invoice, InvoiceStatus
from app.modules.billing.services.invoice_service import InvoiceService
from tests.conftest import make_customer, make_invoice, make_organization


def _invoices(db, org, statuses):
    customer = make_customer(db, org.id, code=f"C{org.id}", email=f"c{org.id}@example.com")
    out = []
    for n, status in enumerate(statuses):
        inv = make_invoice(db, org.id, customer.id, invoice_number=f"INV-{org.id}-{n}")
        inv.status = status
        out.append(inv)
    db.commit()
    return [inv.id for inv in out]


def _left(db, ids):
    return db.query(Invoice).filter(Invoice.id.in_(ids)).count()


def test_several_drafts_are_deleted_together(db_session):
    org = make_organization(db_session)
    ids = _invoices(db_session, org, [InvoiceStatus.DRAFT] * 3)
    assert InvoiceService(db_session).bulk_delete_invoices(org.id, ids, updated_by=None) == 3
    assert _left(db_session, ids) == 0


@pytest.mark.parametrize("status", [InvoiceStatus.SENT, InvoiceStatus.PAID, InvoiceStatus.CANCELLED])
def test_a_non_draft_in_the_batch_deletes_nothing(db_session, status):
    org = make_organization(db_session)
    ids = _invoices(db_session, org, [InvoiceStatus.DRAFT, status])
    with pytest.raises(BadRequestException, match="Only draft invoices"):
        InvoiceService(db_session).bulk_delete_invoices(org.id, ids, updated_by=None)
    assert _left(db_session, ids) == 2


def test_another_organizations_drafts_are_untouched(db_session):
    mine = make_organization(db_session, code="MINE")
    other = make_organization(db_session, code="OTHER")
    ids = _invoices(db_session, other, [InvoiceStatus.DRAFT])
    assert InvoiceService(db_session).bulk_delete_invoices(mine.id, ids, updated_by=None) == 0
    assert _left(db_session, ids) == 1


def test_a_linked_record_gives_a_clear_conflict_not_a_500(db_session, monkeypatch):
    org = make_organization(db_session)
    ids = _invoices(db_session, org, [InvoiceStatus.DRAFT])

    def restricted():
        raise IntegrityError("DELETE", {}, Exception("violates foreign key constraint"))

    monkeypatch.setattr(db_session, "commit", restricted)
    with pytest.raises(ConflictException, match="Nothing was deleted"):
        InvoiceService(db_session).bulk_delete_invoices(org.id, ids, updated_by=None)
    assert _left(db_session, ids) == 1
