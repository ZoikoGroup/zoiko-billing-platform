"""BUG-43: an import preview must still be there when Confirm reaches another server process.

Each "process" below is a separate database session: nothing in memory is shared."""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.orm import sessionmaker

from app.modules.billing.models import BillingCustomer, ImportSession
from app.modules.billing.services import import_session_store as store
from app.modules.billing.services.customer_import_service import CustomerImportService
from tests.test_customer_import_preview import CSV_BYTES, org  # noqa: F401

ROWS = {"rows": [{"row_index": 2, "status": "valid", "raw_data": {"a": "x"},
                  "mapped_data": {"rate": Decimal("18.50"), "from": date(2026, 4, 1), "at": datetime(2026, 4, 1, 9)}}]}


def _other_worker(db):
    return sessionmaker(bind=db.get_bind())()


def test_confirm_works_from_another_process(db_session, org):
    preview = CustomerImportService(db_session).preview_import(CSV_BYTES, "c.csv", {}, org.id)
    db_session.commit()
    other = _other_worker(db_session)
    try:
        result = CustomerImportService(other).confirm_import(preview["session_id"], org.id, 1)
    finally:
        other.close()
    assert result["imported"] == 1, result
    assert db_session.query(BillingCustomer).filter_by(organization_id=org.id).count() == 1
    assert db_session.query(ImportSession).count() == 0     # finished: not kept


def test_values_come_back_with_their_types(db_session, org):
    sid, _ = store.save_import_session(db_session, "tax_rate", org.id, ROWS)
    row = store.load_import_session(db_session, "tax_rate", org.id, sid)["rows"][0]
    assert row["mapped_data"] == ROWS["rows"][0]["mapped_data"]
    assert "raw_data" not in row


def test_only_the_same_organization_and_import_type_can_use_it(db_session, org):
    sid, _ = store.save_import_session(db_session, "customer", org.id, ROWS)
    assert store.load_import_session(db_session, "customer", org.id + 1, sid) is None
    assert store.load_import_session(db_session, "product", org.id, sid) is None
    assert store.load_import_session(db_session, "customer", org.id, sid) is not None


def test_timeout_is_renewed_by_use_and_then_ends(db_session, org):
    sid, _ = store.save_import_session(db_session, "customer", org.id, ROWS)
    row = db_session.get(ImportSession, sid)
    row.expires_at = datetime.utcnow() + timedelta(minutes=1)
    db_session.commit()
    assert store.load_import_session(db_session, "customer", org.id, sid)
    assert db_session.get(ImportSession, sid).expires_at > datetime.utcnow() + timedelta(minutes=50)

    db_session.get(ImportSession, sid).expires_at = datetime.utcnow() - timedelta(seconds=1)
    db_session.commit()
    assert store.load_import_session(db_session, "customer", org.id, sid) is None
    with pytest.raises(ValueError, match="expired"):
        CustomerImportService(db_session).confirm_import(sid, org.id, 1)
    store.save_import_session(db_session, "product", org.id, ROWS)    # clears expired ones
    assert db_session.query(ImportSession).filter_by(id=sid).count() == 0
