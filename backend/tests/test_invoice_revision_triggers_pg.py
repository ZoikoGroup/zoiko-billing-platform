"""tests/test_invoice_revision_triggers_pg.py
R2-17 on a real PostgreSQL: invoices.revision is owned by the triggers of migration f7a9c1e3b5d0, so it moves for
every content change however it was written, including bulk SQL that bypasses the ORM.

Runs only with TAX_PG_TEST_URL (a MIGRATED PostgreSQL database; the SQLite twin of the triggers is tested in
test_invoice_revision.py). Skipped with a reason when unset, an error when TAX_PG_TESTS_REQUIRED is set, never SQLite.
Each test runs in one outer transaction that is rolled back, so nothing is left behind."""
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

PG_URL = os.environ.get("TAX_PG_TEST_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not PG_URL, reason="TAX_PG_TEST_URL is not set: PostgreSQL invoice revision triggers not exercised",
)

if os.environ.get("TAX_PG_TESTS_REQUIRED") and not PG_URL:
    raise RuntimeError("TAX_PG_TESTS_REQUIRED is set but TAX_PG_TEST_URL is empty")
if PG_URL and not PG_URL.startswith(("postgresql://", "postgresql+")):
    raise RuntimeError(f"TAX_PG_TEST_URL must be a PostgreSQL URL, got {PG_URL.split(':', 1)[0]!r}")

from app.core.exceptions import ConflictException  # noqa: E402
from app.modules.billing.models import InvoiceStatus  # noqa: E402
from app.modules.billing.services.invoice_service import InvoiceService  # noqa: E402
from tests.conftest import make_customer, make_invoice, make_invoice_item, make_organization  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    eng = create_engine(PG_URL)
    assert eng.dialect.name == "postgresql"
    yield eng
    eng.dispose()


@pytest.fixture()
def pg(engine):
    connection = engine.connect()
    outer = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture()
def world(pg):
    org = make_organization(pg, code="REVPG", name="Revision PG Org")
    customer = make_customer(pg, org.id, code="REVPGC")
    invoice = make_invoice(pg, org.id, customer.id, status=InvoiceStatus.DRAFT, invoice_number="REVPG-1")
    pg.flush()
    return {"org": org, "invoice": invoice}


def _revision(pg, invoice_id):
    return pg.execute(text("SELECT revision FROM invoices WHERE id = :i"), {"i": invoice_id}).scalar()


def test_the_triggers_exist(pg):
    names = {r[0] for r in pg.execute(text(
        "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal AND tgname LIKE 'trg_invoice%revision%'"))}
    assert {"trg_invoices_revision", "trg_invoice_items_revision_ins", "trg_invoice_items_revision_upd",
            "trg_invoice_items_revision_del"} <= names


def test_a_bulk_sql_update_of_a_content_column_bumps_the_revision_once(pg, world):
    inv = world["invoice"]
    before = _revision(pg, inv.id)
    pg.execute(text("UPDATE invoices SET total_amount = total_amount + 1 WHERE id = :i"), {"i": inv.id})
    assert _revision(pg, inv.id) == before + 1


def test_a_bulk_update_of_many_invoices_bumps_each_once(pg, world):
    org = world["org"]
    customer = make_customer(pg, org.id, code="REVPGC2")
    other = make_invoice(pg, org.id, customer.id, status=InvoiceStatus.DRAFT, invoice_number="REVPG-2")
    ids = [world["invoice"].id, other.id]
    before = {i: _revision(pg, i) for i in ids}
    pg.execute(text("UPDATE invoices SET total_amount = total_amount + 1 WHERE organization_id = :o"),
               {"o": org.id})
    assert {i: _revision(pg, i) for i in ids} == {i: before[i] + 1 for i in ids}


def test_an_ignored_column_does_not_bump(pg, world):
    inv = world["invoice"]
    before = _revision(pg, inv.id)
    pg.execute(text("UPDATE invoices SET reminded_at = now(), updated_at = now() WHERE id = :i"), {"i": inv.id})
    assert _revision(pg, inv.id) == before


def test_an_update_that_sets_revision_itself_is_not_double_bumped(pg, world):
    inv = world["invoice"]
    before = _revision(pg, inv.id)
    pg.execute(text("UPDATE invoices SET total_amount = total_amount + 1, revision = :r WHERE id = :i"),
               {"i": inv.id, "r": before + 5})
    assert _revision(pg, inv.id) == before + 5


def test_item_insert_update_and_delete_each_bump_the_invoice_revision(pg, world):
    inv = world["invoice"]
    r0 = _revision(pg, inv.id)
    item = make_invoice_item(pg, world["org"].id, inv.id, line_number=1)
    r1 = _revision(pg, inv.id)
    assert r1 == r0 + 1                                                    # insert
    pg.execute(text("UPDATE invoice_items SET quantity = quantity + 1 WHERE id = :i"), {"i": item.id})
    r2 = _revision(pg, inv.id)
    assert r2 == r1 + 1                                                    # content update
    pg.execute(text("UPDATE invoice_items SET quantity = quantity WHERE id = :i"), {"i": item.id})
    assert _revision(pg, inv.id) == r2                                     # no value changed: no bump
    pg.execute(text("DELETE FROM invoice_items WHERE id = :i"), {"i": item.id})
    assert _revision(pg, inv.id) == r2 + 1                                 # delete


def test_finalize_with_the_old_expected_revision_after_a_bulk_update_is_a_409(pg, world):
    inv = world["invoice"]
    seen = _revision(pg, inv.id)                                           # what the caller loaded
    pg.execute(text("UPDATE invoices SET total_amount = total_amount + 1 WHERE id = :i"), {"i": inv.id})
    with pytest.raises(ConflictException) as err:
        InvoiceService(pg).finalize_invoice(inv.id, world["org"].id, 1, expected_revision=seen)
    assert err.value.status_code == 409 and err.value.error_code == "REVISION_CONFLICT"
    assert err.value.extra["current_revision"] == seen + 1
