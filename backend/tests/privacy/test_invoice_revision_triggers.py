"""R2-17: invoices.revision moves for every content change, however it is written.

The ORM hook of R2-4 could not see Query.update(), update() statements, raw SQL or bulk deletes. The counter is now
owned by database triggers (PostgreSQL: alembic f7a9c1e3b5d0; SQLite: created with the tables from the model
metadata), so these tests exercise the same rule through every write path."""
from decimal import Decimal

import pytest
from sqlalchemy import insert, text, update

from app.modules.auth.models import UserRole
from app.modules.billing.models import Invoice, InvoiceItem, InvoiceStatus
from app.modules.billing.repositories.invoice import InvoiceItemRepository
from tests.conftest import make_customer, make_invoice, make_invoice_item, make_organization
from tests.test_tax_phase4b_canada import _user

F = "/billing/invoices/{}/finalize"


@pytest.fixture()
def world(db_session):
    org = make_organization(db_session, code="R217", name="Rev org")
    customer = make_customer(db_session, org.id)
    inv = make_invoice(db_session, org.id, customer.id, status=InvoiceStatus.DRAFT)
    make_invoice_item(db_session, org.id, inv.id)
    other = make_invoice(db_session, org.id, customer.id, status=InvoiceStatus.DRAFT, invoice_number="INV-R217-2")
    make_invoice_item(db_session, org.id, other.id)
    db_session.commit()
    return {"db": db_session, "org": org, "inv": inv, "other": other}


def rev(db, inv):
    db.expire_all()
    return db.query(Invoice.revision).filter(Invoice.id == inv.id).scalar()


# -- invoices ---------------------------------------------------------------------

def test_bulk_query_update_of_a_content_column_bumps(world):
    db, inv, other = world["db"], world["inv"], world["other"]
    a, b = rev(db, inv), rev(db, other)
    db.query(Invoice).filter(Invoice.id == inv.id).update({"tax_amount": Decimal("9.00")}, synchronize_session=False)
    db.commit()
    assert rev(db, inv) == a + 1
    assert rev(db, other) == b                              # a different invoice is untouched


def test_update_statement_and_raw_sql_bump(world):
    db, inv = world["db"], world["inv"]
    a = rev(db, inv)
    db.execute(update(Invoice).where(Invoice.id == inv.id).values(tax_amount=Decimal("3.00")))
    db.commit()
    assert rev(db, inv) == a + 1
    db.execute(text("UPDATE invoices SET discount_amount = 4 WHERE id = :i"), {"i": inv.id})
    db.commit()
    assert rev(db, inv) == a + 2


def test_a_bulk_update_over_several_invoices_bumps_each_once(world):
    db, inv, other = world["db"], world["inv"], world["other"]
    a, b = rev(db, inv), rev(db, other)
    db.query(Invoice).filter(Invoice.id.in_([inv.id, other.id])).update({"tax_amount": Decimal("5.00")},
                                                                         synchronize_session=False)
    db.commit()
    assert rev(db, inv) == a + 1 and rev(db, other) == b + 1


def test_bookkeeping_only_bulk_updates_do_not_bump(world):
    db, inv = world["db"], world["inv"]
    a = rev(db, inv)
    db.query(Invoice).filter(Invoice.id == inv.id).update(
        {"reminded_at": inv.created_at, "sent_at": inv.created_at, "updated_at": inv.created_at, "updated_by": None,
         "stripe_invoice_id": "in_x", "public_link_version": 2}, synchronize_session=False)
    db.commit()
    db.execute(text("UPDATE invoices SET tax_quote_id = NULL, stripe_payment_intent_id = 'pi_x' WHERE id = :i"),
               {"i": inv.id})
    db.commit()
    assert rev(db, inv) == a


def test_an_update_that_changes_nothing_does_not_bump(world):
    db, inv = world["db"], world["inv"]
    a = rev(db, inv)
    db.execute(text("UPDATE invoices SET tax_amount = tax_amount WHERE id = :i"), {"i": inv.id})
    db.commit()
    assert rev(db, inv) == a


# -- invoice lines ----------------------------------------------------------------

def test_bulk_update_of_a_line_bumps_its_invoice_only(world):
    db, inv, other = world["db"], world["inv"], world["other"]
    a, b = rev(db, inv), rev(db, other)
    db.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).update({"description": "Bulk edit"},
                                                                          synchronize_session=False)
    db.commit()
    assert rev(db, inv) == a + 1 and rev(db, other) == b
    db.execute(text("UPDATE invoice_items SET quantity = 7 WHERE invoice_id = :i"), {"i": inv.id})
    db.commit()
    assert rev(db, inv) == a + 2


def test_a_line_update_that_changes_nothing_does_not_bump(world):
    db, inv = world["db"], world["inv"]
    a = rev(db, inv)
    db.execute(text("UPDATE invoice_items SET description = description WHERE invoice_id = :i"), {"i": inv.id})
    db.commit()
    assert rev(db, inv) == a


def test_bulk_insert_and_bulk_delete_of_lines_bump(world):
    db, inv = world["db"], world["inv"]
    a = rev(db, inv)
    first = db.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).first()
    db.execute(insert(InvoiceItem).values(
        organization_id=inv.organization_id, invoice_id=inv.id, line_number=99, description="Core insert",
        quantity=1, unit_price=Decimal("1.0000"), total=Decimal("1.000")))
    db.commit()
    assert rev(db, inv) > a
    b = rev(db, inv)
    db.query(InvoiceItem).filter(InvoiceItem.id == first.id).delete(synchronize_session=False)
    db.commit()
    assert rev(db, inv) > b


def test_the_repository_bulk_delete_path_bumps(world):
    """InvoiceItemRepository.delete_by_invoice is a Query.delete(): the path the old ORM hook could not see."""
    db, inv = world["db"], world["inv"]
    a = rev(db, inv)
    InvoiceItemRepository(db).delete_by_invoice(inv.organization_id, inv.id)
    assert rev(db, inv) > a


def test_a_line_moved_to_another_invoice_bumps_both(world):
    db, inv, other = world["db"], world["inv"], world["other"]
    a, b = rev(db, inv), rev(db, other)
    db.execute(text("UPDATE invoice_items SET invoice_id = :o, line_number = 50 WHERE invoice_id = :i"), {"o": other.id, "i": inv.id})
    db.commit()
    assert rev(db, inv) > a and rev(db, other) > b


# -- the ORM path is unchanged ----------------------------------------------------

def test_the_orm_path_still_bumps_once_per_change_and_the_object_sees_it(world):
    db, inv = world["db"], world["inv"]
    a = rev(db, inv)
    inv = db.get(Invoice, inv.id)
    inv.tax_amount = Decimal("2.50")
    db.commit()
    assert inv.revision == a + 1                            # the ORM re-reads the trigger's value
    item = db.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).first()
    item.description = "Orm edit"
    db.commit()
    assert rev(db, inv) == a + 2
    inv = db.get(Invoice, inv.id)
    inv.reminded_at = inv.created_at
    db.commit()
    assert rev(db, inv) == a + 2


# -- the required test: a bulk update makes a stale finalize a 409 -----------------

def test_a_bulk_update_makes_finalize_with_the_old_revision_a_409(world, client_for):
    db, org, inv = world["db"], world["org"], world["inv"]
    admin = _user(db, "admin@r217.example", UserRole.BILLING_ADMIN, org.id)
    seen = rev(db, inv)
    db.query(Invoice).filter(Invoice.id == inv.id).update({"tax_amount": Decimal("1.00")}, synchronize_session=False)
    db.commit()
    r = client_for(admin).post(F.format(inv.id), json={"expected_revision": seen})
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["error"] == "REVISION_CONFLICT" and body["current_revision"] == seen + 1
    db.expire_all()
    assert db.get(Invoice, inv.id).status == InvoiceStatus.DRAFT
    # a bulk update of a LINE does the same
    seen = rev(db, inv)
    db.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).update({"description": "x"},
                                                                          synchronize_session=False)
    db.commit()
    assert client_for(admin).post(F.format(inv.id), json={"expected_revision": seen}).status_code == 409
    ok = client_for(admin).post(F.format(inv.id), json={"expected_revision": rev(db, inv)})
    assert ok.status_code == 200, ok.text
