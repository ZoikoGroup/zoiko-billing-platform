"""Decision 6 (9 Dec, pending CTO / Tax Lead confirmation): a GOVERNED organization cannot issue an invoice that has no
seller entity through the legacy path. The refusal has a stable code (SELLER_ENTITY_MISSING), holds the finalize
operation and shows in the tax Exceptions list. Legacy-regime organizations are unchanged."""
import pytest

from app.core.exceptions import ZoikoException
from app.modules.billing.models import Invoice, InvoiceStatus
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.tax.exception_service import TaxExceptionService
from app.modules.tax.issuance_gate import GovernedIssuanceGate
from app.modules.tax.operation_models import OperationState, TaxOperation
from tests.conftest import make_customer, make_invoice, make_invoice_item, make_organization
from tests.test_tax_phase3a_governed import build_world, draft


def _svc(db):
    svc = InvoiceService(db)
    svc.governed_gate = GovernedIssuanceGate(db)
    return svc


def test_a_governed_org_refuses_a_seller_less_invoice_and_holds_it(db_session):
    w = build_world(db_session, org_code="SRQG")
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    inv.seller_entity_id = None
    db_session.commit()
    with pytest.raises(ZoikoException) as err:
        _svc(db_session).finalize_invoice(inv.id, w["org"].id, w["maker"].id)
    assert err.value.status_code == 400 and err.value.error_code == "SELLER_ENTITY_MISSING"
    db_session.expire_all()
    assert db_session.get(Invoice, inv.id).status == InvoiceStatus.DRAFT
    (op,) = db_session.query(TaxOperation).filter(TaxOperation.organization_id == w["org"].id).all()
    assert op.state == OperationState.HELD and op.hold_code == "SELLER_ENTITY_MISSING"


def test_the_refusal_appears_in_the_exceptions_list_with_an_owner(db_session):
    w = build_world(db_session, org_code="SRQE")
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    inv.seller_entity_id = None
    db_session.commit()
    items = TaxExceptionService(db_session).list_exceptions(w["org"].id)["items"]
    (row,) = [i for i in items if i["invoice_id"] == inv.id]
    assert row["code"] == "SELLER_ENTITY_MISSING" and row["owner"] == "org_admin" and row["next_action"]


def test_the_email_send_path_refuses_it_too(db_session):
    w = build_world(db_session, org_code="SRQM")
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    inv.seller_entity_id = None
    db_session.commit()
    with pytest.raises(ZoikoException) as err:
        _svc(db_session).send_invoice_via_email(inv.id, w["org"].id, w["maker"].id)
    assert err.value.error_code == "SELLER_ENTITY_MISSING"


def test_a_legacy_org_with_no_seller_entity_still_issues(db_session):
    org = make_organization(db_session, code="SRQL", name="Legacy")
    customer = make_customer(db_session, org.id)
    inv = make_invoice(db_session, org.id, customer.id, status=InvoiceStatus.DRAFT, currency="USD",
                       invoice_number="LEG-1")
    make_invoice_item(db_session, org.id, inv.id)
    db_session.commit()
    assert inv.seller_entity_id is None
    from tests.test_tax_phase3a_governed import _user
    from app.modules.auth.models import UserRole
    user = _user(db_session, "m@srql.example", UserRole.BILLING_ADMIN, org.id)
    out = InvoiceService(db_session).finalize_invoice(inv.id, org.id, user.id)
    assert out.status == InvoiceStatus.SENT


def test_the_exceptions_list_of_a_legacy_org_is_unchanged(db_session):
    org = make_organization(db_session, code="SRQX", name="Legacy two")
    customer = make_customer(db_session, org.id)
    make_invoice(db_session, org.id, customer.id, status=InvoiceStatus.DRAFT, invoice_number="LEG-2")
    db_session.commit()
    assert TaxExceptionService(db_session).list_exceptions(org.id)["items"] == []
