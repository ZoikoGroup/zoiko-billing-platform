"""The ABN check before an Australian invoice is issued (PR #238), on a real PostgreSQL. The same tests run on SQLite in
test_au_tax_invoice.py; here db_session is one PostgreSQL transaction that is rolled back.

Runs only with TAX_PG_TEST_URL (a MIGRATED local database). Skipped with a reason when unset, an error when
TAX_PG_TESTS_REQUIRED is set."""
import os

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from tests._db_guard import require_local_database
from tests.test_au_tax_invoice import (  # noqa: F401  (run again here, on this db_session)
    test_automatic_gst_is_not_invoiced_under_an_abn_that_is_not_registered_on_the_tax_date,
    test_automatic_gst_is_not_invoiced_without_a_valid_abn,
    test_the_registered_abn_is_compared_by_its_digits,
)

PG_URL = os.environ.get("TAX_PG_TEST_URL", "").strip()
if os.environ.get("TAX_PG_TESTS_REQUIRED") and not PG_URL:
    raise RuntimeError("TAX_PG_TESTS_REQUIRED is set but TAX_PG_TEST_URL is empty")
pytestmark = pytest.mark.skipif(not PG_URL, reason="TAX_PG_TEST_URL is not set: the ABN check is not exercised on PostgreSQL")


@pytest.fixture()
def db_session():
    require_local_database(PG_URL)
    engine = sa.create_engine(PG_URL)
    assert engine.dialect.name == "postgresql"
    with engine.connect() as connection:
        outer = connection.begin()
        session = Session(bind=connection, join_transaction_mode="create_savepoint", autoflush=False)
        try:
            yield session
        finally:
            session.close()
            outer.rollback()
    engine.dispose()
