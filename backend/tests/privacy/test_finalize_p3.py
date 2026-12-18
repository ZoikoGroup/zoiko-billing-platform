"""Part 3 (next release): finalize with quote_id and Idempotency-Key, the operation id in the 200, an optional
expected_revision on the invoice edit routes, and two concurrent finalizes issuing one document."""
import logging

import pytest

from app.core import revision_metrics
from app.modules.billing.models import BillingAuditLog, Invoice, InvoiceItem, InvoiceStatus, InvoiceStatusHistory
from app.modules.tax.operation_models import OperationState, TaxOperation
from tests.test_tax_phase4b_canada import build_canada, quote_for

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")

FINALIZE = "/billing/invoices/{}/finalize"
COMMIT = "/api/v1/tax/invoices/{}/commit"


@pytest.fixture()
def ca(db_session):
    revision_metrics.reset()
    return build_canada(db_session, code="FINP3")


def _rev(db, inv):
    return db.query(Invoice.revision).filter(Invoice.id == inv.id).scalar()


def _issued_documents(db, inv, reload=True):
    if reload:
        db.expire_all()
    return (db.get(Invoice, inv.id).status == InvoiceStatus.SENT,
            db.query(InvoiceStatusHistory).filter(InvoiceStatusHistory.invoice_id == inv.id,
                                                  InvoiceStatusHistory.to_status == InvoiceStatus.SENT).count(),
            db.query(TaxOperation).filter(TaxOperation.document_id == inv.id,
                                          TaxOperation.state == OperationState.ISSUED).count())


# -- operation id in the 200 --------------------------------------------------

def test_the_200_carries_the_operation_id(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    r = client_for(ca["maker"]).post(FINALIZE.format(inv.id))
    assert r.status_code == 200, r.text
    op = db_session.query(TaxOperation).filter(TaxOperation.document_id == inv.id).one()
    assert r.json()["operation_id"] == op.operation_id and op.state == OperationState.ISSUED


def test_the_tax_commit_route_answers_the_same_200(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    r = client_for(ca["maker"]).post(COMMIT.format(inv.id))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent" and r.json()["operation_id"]


# -- quote_id -----------------------------------------------------------------

def test_the_right_quote_id_finalizes_and_another_one_is_a_409(db_session, client_for, ca):
    inv, quote = quote_for(ca, "ON")
    ca["db"].commit()
    client = client_for(ca["maker"])
    r = client.post(FINALIZE.format(inv.id), json={"quote_id": quote.id + 1000})
    assert r.status_code == 409 and r.json()["error"] == "QUOTE_CONFLICT"
    assert _issued_documents(db_session, inv, reload=False) == (False, 0, 0)
    ok = client.post(FINALIZE.format(inv.id), json={"quote_id": quote.id})
    assert ok.status_code == 200, ok.text
    assert _issued_documents(db_session, inv) == (True, 1, 1)


# -- Idempotency-Key ----------------------------------------------------------

def test_same_key_same_request_answers_the_first_result_and_issues_once(db_session, client_for, ca):
    inv, quote = quote_for(ca, "ON")
    client = client_for(ca["maker"])
    h = {"Idempotency-Key": "fin-key-1"}
    first = client.post(FINALIZE.format(inv.id), json={"quote_id": quote.id}, headers=h)
    again = client.post(FINALIZE.format(inv.id), json={"quote_id": quote.id}, headers=h)
    assert first.status_code == 200 and again.status_code == 200, (first.text, again.text)
    assert again.json()["id"] == first.json()["id"] and again.json()["invoice_number"] == first.json()["invoice_number"]
    assert again.json()["operation_id"] == first.json()["operation_id"]
    assert _issued_documents(db_session, inv) == (True, 1, 1)


def test_same_key_with_a_different_request_is_a_409(db_session, client_for, ca):
    inv, quote = quote_for(ca, "ON")
    client = client_for(ca["maker"])
    h = {"Idempotency-Key": "fin-key-2"}
    assert client.post(FINALIZE.format(inv.id), json={"quote_id": quote.id}, headers=h).status_code == 200
    other = client.post(FINALIZE.format(inv.id), json={"expected_revision": 1}, headers=h)
    assert other.status_code == 409 and other.json()["error"] == "IDEMPOTENCY_KEY_REUSED"
    assert _issued_documents(db_session, inv) == (True, 1, 1)


def test_a_second_finalize_without_a_key_issues_nothing_more(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    client = client_for(ca["maker"])
    assert client.post(FINALIZE.format(inv.id)).status_code == 200
    assert client.post(FINALIZE.format(inv.id)).status_code == 400          # unchanged: cannot move SENT to SENT
    assert _issued_documents(db_session, inv) == (True, 1, 1)


def test_a_refused_finalize_does_not_burn_the_key(db_session, client_for, ca):
    inv, quote = quote_for(ca, "ON")
    client = client_for(ca["maker"])
    h = {"Idempotency-Key": "fin-key-3"}
    db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).delete()      # no lines: refused
    db_session.commit()
    assert client.post(FINALIZE.format(inv.id), headers=h).status_code == 400
    db_session.expire_all()
    assert db_session.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "InvoiceFinalizeKey").count() == 0


def test_another_tenant_cannot_use_the_key_or_the_invoice(db_session, client_for, ca):
    from app.modules.auth.models import UserRole
    from tests.conftest import make_organization
    from tests.test_tax_phase3a_governed import _user

    inv, _ = quote_for(ca, "ON")
    other = make_organization(db_session, code="FINOT", name="Other")
    theirs = client_for(_user(db_session, "m@finot.example", UserRole.BILLING_ADMIN, other.id))
    assert theirs.post(FINALIZE.format(inv.id), headers={"Idempotency-Key": "k"}).status_code == 404
    assert _issued_documents(db_session, inv) == (False, 0, 0)


# -- expected_revision on the edit routes ------------------------------------

def test_edit_routes_take_an_optional_expected_revision(db_session, client_for, ca, caplog):
    inv, _ = quote_for(ca, "ON")
    client = client_for(ca["maker"])
    seen = _rev(db_session, inv)
    with caplog.at_level(logging.WARNING, logger="zoiko_billing.invoice.edit_revision"):
        assert client.put(f"/billing/invoices/{inv.id}", json={"notes": "a"}).status_code == 200      # no revision: works
    assert any("invoice edit without expected_revision" in r.getMessage() for r in caplog.records)
    assert revision_metrics.edit_snapshot()["without_revision"] == 1
    # the first edit moved the revision, so the one we saw is stale for every edit route
    for call in (lambda: client.put(f"/billing/invoices/{inv.id}?expected_revision={seen}", json={"notes": "b"}),
                 lambda: client.put(f"/billing/invoices/{inv.id}/items?expected_revision={seen}", json={"items": []}),
                 lambda: client.post(f"/billing/invoices/{inv.id}/items?expected_revision={seen}",
                                     json={"line_number": 9, "description": "x", "quantity": 1, "unit_price": 1})):
        r = call()
        assert r.status_code == 409 and r.json()["error"] == "REVISION_CONFLICT", r.text
    current = _rev(db_session, inv)
    ok = client.put(f"/billing/invoices/{inv.id}?expected_revision={current}", json={"notes": "c"})
    assert ok.status_code == 200, ok.text
    assert revision_metrics.edit_snapshot()["with_revision"] >= 4
    db_session.expire_all()
    assert db_session.get(Invoice, inv.id).notes == "c"


# -- two concurrent finalizes -> one document ---------------------------------

def _file_db(tmp_path):
    from decimal import Decimal

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    from tests.test_stripe_plane2_gap1 import _customer, _invoice, _org

    engine = create_engine(f"sqlite:///{tmp_path / 'race.sqlite3'}", connect_args={"check_same_thread": False, "timeout": 20})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    seed = Session()
    _org(seed, 1)
    _customer(seed, 1, 1)
    inv = _invoice(seed, 1, 1, 1, total=100.0, status=InvoiceStatus.DRAFT)
    seed.add(InvoiceItem(organization_id=1, invoice_id=inv.id, line_number=1, description="Service", quantity=Decimal("1"),
                         unit_price=Decimal("100"), total=Decimal("100")))
    seed.commit()
    from app.modules.super_admin.kill_switch_service import TENANT_INVOICE_FINALIZATION, BillingKillSwitchService

    BillingKillSwitchService(seed).require_enabled(TENANT_INVOICE_FINALIZATION)       # seeds its rows once
    seed.commit()
    seed.close()
    return engine, Session


def _race(Session, keys):
    import threading
    from types import SimpleNamespace

    from fastapi.responses import JSONResponse

    from app.core.exceptions import ZoikoException
    from app.modules.billing.routers.invoice_router import commit_invoice

    user = SimpleNamespace(id=1, organization_id=1)
    gate = threading.Barrier(len(keys), timeout=20)
    out = [None] * len(keys)

    def run(i):
        db = Session()
        try:
            gate.wait()
            res = commit_invoice(db, 1, user, None, via="billing", idempotency_key=keys[i])
            out[i] = ("ok", res.status.value if hasattr(res, "status") else res.status_code)
        except ZoikoException as exc:
            out[i] = ("refused", exc.status_code, exc.error_code, exc.message)
        except Exception as exc:                                                  # noqa: BLE001
            out[i] = ("error", repr(exc))
        finally:
            db.close()

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(keys))]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    return out


def _count_issued(Session):
    db = Session()
    try:
        return (db.query(Invoice).filter(Invoice.status == InvoiceStatus.SENT).count(),
                db.query(InvoiceStatusHistory).filter(InvoiceStatusHistory.to_status == InvoiceStatus.SENT).count(),
                db.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "InvoiceFinalizeKey").count())
    finally:
        db.close()


def test_two_concurrent_finalizes_with_the_same_key_issue_one_document_and_both_answer_it(tmp_path):
    engine, Session = _file_db(tmp_path)
    out = _race(Session, ["race-key", "race-key"])
    assert [o[0] for o in out] == ["ok", "ok"], out
    assert _count_issued(Session) == (1, 1, 1)
    engine.dispose()


def test_two_concurrent_finalizes_without_a_key_issue_one_document(tmp_path):
    engine, Session = _file_db(tmp_path)
    out = _race(Session, [None, None])
    assert sorted(o[0] for o in out) == ["ok", "refused"], out
    assert _count_issued(Session)[:2] == (1, 1)
    engine.dispose()


def test_two_concurrent_finalizes_with_different_keys_issue_one_document(tmp_path):
    engine, Session = _file_db(tmp_path)
    out = _race(Session, ["key-a", "key-b"])
    assert sorted(o[0] for o in out) == ["ok", "refused"], out
    assert _count_issued(Session)[:2] == (1, 1)
    engine.dispose()
