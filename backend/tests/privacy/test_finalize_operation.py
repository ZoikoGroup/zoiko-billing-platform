"""R2-4: POST /billing/invoices/{id}/finalize and the operation contract (Doc 02 section 04).

- expected_revision opts in: a stale revision is a 409 (REVISION_CONFLICT) and nothing is done;
- when issuing continues asynchronously (authority registration or a provider in flight) the answer is 202
  with an operation, followed through GET /api/v1/tax/operations/{id}, tenant scoped;
- a caller that sends no expected_revision gets exactly the behaviour it had before."""
from decimal import Decimal

import pytest

from app.modules.billing.models import Invoice, InvoiceItem, InvoiceStatus
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.tax.operation_models import OperationState, TaxOperation
from tests.conftest import make_customer, make_invoice, make_invoice_item, make_organization
from tests.test_tax_india_einvoice import _cert_flags_off, _ready, fake, india, w  # noqa: F401  (fixtures)
from tests.test_tax_phase3a_governed import invoice_service
from tests.test_tax_phase4b_canada import build_canada, quote_for

F = "/billing/invoices/{}/finalize"
OPS = "/api/v1/tax/operations"


@pytest.fixture()
def ca(db_session):
    return build_canada(db_session, code="R24CA")


def _rev(db, inv):
    """The stored revision, read as a column so the invoice object is not reloaded (a reload would change how
    the in-session decimals compare against the quote hash, which is not what these tests are about)."""
    return db.query(Invoice.revision).filter(Invoice.id == inv.id).scalar()


# -- revision --------------------------------------------------------------------

def test_the_invoice_carries_a_revision_that_moves_when_content_changes_not_when_it_is_quoted(db_session, ca):
    inv, _ = quote_for(ca, "ON")                       # creating the quote touches tax_quote_id only
    start = _rev(db_session, inv)
    assert start >= 1
    inv.tax_amount = Decimal("1.00")                   # a bookkeeping edit that is content: bumps
    db_session.commit()
    after_total = _rev(db_session, inv)
    assert after_total == start + 1
    item = db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).first()
    item.description = "Changed line"
    db_session.commit()
    assert _rev(db_session, inv) == after_total + 1
    inv.reminded_at = inv.created_at                   # bookkeeping, not content: no bump
    db_session.commit()
    assert _rev(db_session, inv) == after_total + 1


def test_a_stale_revision_is_a_409_and_nothing_is_done(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    seen = _rev(db_session, inv)
    item = db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).first()
    item.description = "Edited by someone else"
    db_session.commit()
    r = client_for(ca["maker"]).post(F.format(inv.id), json={"expected_revision": seen})
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["error"] == "REVISION_CONFLICT" and body["current_revision"] == seen + 1 and body["retryable"] is False
    db_session.expire_all()
    assert db_session.get(Invoice, inv.id).status == InvoiceStatus.DRAFT
    assert db_session.query(TaxOperation).count() == 0          # no operation started


def test_the_current_revision_finalizes_and_the_operation_is_issued(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    r = client_for(ca["maker"]).post(F.format(inv.id), json={"expected_revision": _rev(db_session, inv)})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent" or r.json()["status"].lower() == "sent"
    (op,) = db_session.query(TaxOperation).all()
    assert op.state == OperationState.ISSUED


def test_a_legacy_caller_without_expected_revision_is_unchanged(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    r = client_for(ca["maker"]).post(F.format(inv.id))          # no body at all, as the UI sends today
    assert r.status_code == 200, r.text
    assert r.json()["id"] == inv.id and "operation" not in r.json()


def test_a_legacy_manual_invoice_accepts_expected_revision_too(db_session, client_for):
    org = make_organization(db_session, code="R24L", name="Legacy org")
    from tests.test_tax_phase4b_canada import _user
    from app.modules.auth.models import UserRole
    admin = _user(db_session, "admin@r24l.example", UserRole.BILLING_ADMIN, org.id)
    customer = make_customer(db_session, org.id)
    inv = make_invoice(db_session, org.id, customer.id, status=InvoiceStatus.DRAFT)
    make_invoice_item(db_session, org.id, inv.id)
    db_session.commit()
    stale = client_for(admin).post(F.format(inv.id), json={"expected_revision": _rev(db_session, inv) + 5})
    assert stale.status_code == 409
    ok = client_for(admin).post(F.format(inv.id), json={"expected_revision": _rev(db_session, inv)})
    assert ok.status_code == 200, ok.text


def test_expected_revision_must_be_a_positive_integer(db_session, client_for, ca):
    inv, _ = quote_for(ca, "ON")
    assert client_for(ca["maker"]).post(F.format(inv.id), json={"expected_revision": 0}).status_code == 422
    assert client_for(ca["maker"]).post(F.format(inv.id), json={"expected_revision": "x"}).status_code == 422


# -- 202 and the operation ----------------------------------------------------------

@pytest.fixture()
def pending(india, monkeypatch):                        # noqa: F811  (no IRP gateway registered: STATUTORY_PENDING)
    monkeypatch.setattr(InvoiceService, "_governed_gate", lambda self: invoice_service(india).governed_gate)
    return india


def test_pending_authority_registration_answers_202_with_an_operation_to_follow(db_session, client_for, pending):
    inv = _ready(pending)
    c = client_for(pending["maker"])
    r = c.post(F.format(inv.id), json={"expected_revision": _rev(db_session, inv)})
    assert r.status_code == 202, r.text
    body = r.json()
    op = body["operation"]
    assert body["invoice_id"] == inv.id and body["invoice_status"].lower() == "draft"
    assert op["state"] == "STATUTORY_PENDING" and op["retryable"] is False and op["correlation_id"]
    assert r.headers["location"] == f"{OPS}/{op['operation_id']}"
    looked_up = c.get(f"{OPS}/{op['operation_id']}")
    assert looked_up.status_code == 200
    seen = looked_up.json()
    assert seen["state"] == "STATUTORY_PENDING" and seen["next_action"] and seen["document_id"] == inv.id
    assert "payload" not in str(seen).lower()


def test_the_operation_lookup_is_tenant_scoped(db_session, client_for, pending):
    inv = _ready(pending)
    op_id = client_for(pending["maker"]).post(
        F.format(inv.id), json={"expected_revision": _rev(db_session, inv)}).json()["operation"]["operation_id"]
    from app.modules.auth.models import UserRole
    from tests.test_tax_phase4b_canada import _user

    other_org = make_organization(db_session, code="R24OT", name="Other org")
    other = _user(db_session, "admin@r24ot.example", UserRole.BILLING_ADMIN, other_org.id)
    assert client_for(other).get(f"{OPS}/{op_id}").status_code == 404
    assert client_for(pending["maker"]).get(f"{OPS}/{op_id}").status_code == 200
    # the other tenant's finalize of its own invoice cannot reach it either
    assert client_for(other).post(F.format(_ready(pending).id), json={"expected_revision": 1}).status_code in (403, 404)


def test_the_same_pending_finalize_without_expected_revision_behaves_as_before(db_session, client_for, pending):
    inv = _ready(pending)
    r = client_for(pending["maker"]).post(F.format(inv.id))           # legacy: the pending outcome is still an error
    assert r.status_code == 400, r.text
    assert "operation" not in r.json()
    (op,) = db_session.query(TaxOperation).all()
    assert op.state == OperationState.STATUTORY_PENDING                # the operation is recorded either way


def test_a_hold_is_still_an_error_with_the_operation_recorded(db_session, client_for, ca):
    from tests.test_tax_phase3a_governed import draft

    inv = draft(ca, [(ca["svc"], 100, 1, False)], customer=ca["buyer_ON"], currency="CAD")   # no quote: held
    r = client_for(ca["maker"]).post(F.format(inv.id), json={"expected_revision": _rev(db_session, inv)})
    assert r.status_code == 400
    (op,) = db_session.query(TaxOperation).all()
    assert op.state == OperationState.HELD
    detail = client_for(ca["maker"]).get(f"{OPS}/{op.operation_id}").json()
    assert detail["state"] == "HELD" and detail["retryable"] is True and detail["safe_error"]
