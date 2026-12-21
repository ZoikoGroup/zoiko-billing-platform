"""Next batch (B2): the finalize Idempotency-Key store is a table with a UNIQUE constraint (migration e8a1c3d5f7b9,
chained on b3d5f7a9c1e2, additive, downgrade drops only it)."""
import importlib.util
import pathlib

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import IntegrityError

from app.modules.billing.models import BillingAuditAction, BillingAuditLog, Invoice, InvoiceFinalizeKey, InvoiceStatus
from tests.test_tax_phase4b_canada import build_canada, quote_for

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")
FINALIZE = "/billing/invoices/{}/finalize"
MIGRATION = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "e8a1c3d5f7b9_invoice_finalize_keys.py"


@pytest.fixture()
def ca(db_session):
    return build_canada(db_session, code="FINKS")


def _load_migration():
    spec = importlib.util.spec_from_file_location("mig_e8a1c3d5f7b9", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_key_is_recorded_once_in_the_table_not_the_audit_log(db_session, client_for, ca):
    inv, quote = quote_for(ca, "ON")
    h = {"Idempotency-Key": "ks-1"}
    client = client_for(ca["maker"])
    assert client.post(FINALIZE.format(inv.id), json={"quote_id": quote.id}, headers=h).status_code == 200
    assert client.post(FINALIZE.format(inv.id), json={"quote_id": quote.id}, headers=h).status_code == 200
    db_session.expire_all()
    rows = db_session.query(InvoiceFinalizeKey).filter(InvoiceFinalizeKey.invoice_id == inv.id).all()
    assert [(r.idempotency_key, len(r.request_hash)) for r in rows] == [("ks-1", 64)]
    assert db_session.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "InvoiceFinalizeKey").count() == 0


def test_the_database_refuses_a_second_row_for_the_same_key(db_session, ca):
    inv, _ = quote_for(ca, "ON")
    org = inv.organization_id
    db_session.add(InvoiceFinalizeKey(organization_id=org, invoice_id=inv.id, idempotency_key="dup", request_hash="a" * 64))
    db_session.commit()
    db_session.add(InvoiceFinalizeKey(organization_id=org, invoice_id=inv.id, idempotency_key="dup", request_hash="b" * 64))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_a_key_recorded_by_the_earlier_audit_log_code_is_still_honoured(db_session, client_for, ca):
    """A deploy between the two versions must not forget a key: the old record (audit log) still answers a replay."""
    inv, quote = quote_for(ca, "ON")
    client = client_for(ca["maker"])
    h = {"Idempotency-Key": "legacy-1"}
    first = client.post(FINALIZE.format(inv.id), json={"quote_id": quote.id}, headers=h)
    assert first.status_code == 200, first.text
    from app.modules.billing.routers.invoice_router import _finalize_request_hash
    db_session.query(InvoiceFinalizeKey).delete()               # as if recorded by the older code: audit log only
    db_session.add(BillingAuditLog(organization_id=inv.organization_id, entity_type="InvoiceFinalizeKey", entity_id=inv.id,
                                   action=BillingAuditAction.SEND, actor_id=None,
                                   new_values={"key": "legacy-1", "request_hash": _finalize_request_hash(inv.id, None, quote.id),
                                               "attempt": "x"}))
    db_session.commit()
    again = client.post(FINALIZE.format(inv.id), json={"quote_id": quote.id}, headers=h)
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    other = client.post(FINALIZE.format(inv.id), json={"quote_id": quote.id + 1000}, headers=h)
    assert other.status_code == 409 and other.json()["error"] in ("IDEMPOTENCY_KEY_REUSED", "QUOTE_CONFLICT")


def _parents(engine):
    md = sa.MetaData()
    for t in ("organizations", "invoices", "users"):
        sa.Table(t, md, sa.Column("id", sa.Integer, primary_key=True))
    md.create_all(engine)


def test_the_migration_adds_one_table_and_the_downgrade_drops_only_it():
    engine = sa.create_engine("sqlite:///:memory:")
    _parents(engine)
    mig = _load_migration()
    assert mig.down_revision == "b3d5f7a9c1e2" and mig.revision == "e8a1c3d5f7b9"
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            before = set(sa.inspect(conn).get_table_names())
            mig.upgrade()
            mig.upgrade()                                          # idempotent
            insp = sa.inspect(conn)
            assert set(insp.get_table_names()) - before == {"invoice_finalize_keys"}
            uniques = [u["column_names"] for u in insp.get_unique_constraints("invoice_finalize_keys")]
            assert ["organization_id", "invoice_id", "idempotency_key"] in uniques
            mig.downgrade()
            mig.downgrade()                                        # safe to repeat
            assert set(sa.inspect(conn).get_table_names()) == before
