"""P1-3: persisted FINALIZING / STATUTORY_PENDING / HELD operations and GET /operations/{id}."""
from datetime import datetime, timezone

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import InvoiceStatus
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.tax.issuance_gate import GovernedIssuanceGate
from app.modules.tax.operation_models import OperationState, TaxOperation
from app.modules.tax.operation_service import OperationService, view_operation
from tests.test_tax_phase3a_governed import draft
from tests.test_tax_phase4b_canada import build_canada, quote_for

B = "/api/v1/tax/operations"


@pytest.fixture()
def ca(db_session):
    return build_canada(db_session, code="OPSCA")


def finalize(w, inv):
    svc = InvoiceService(w["db"])
    svc.governed_gate = GovernedIssuanceGate(w["db"])
    return svc.finalize_invoice(inv.id, w["org"].id, w["maker"].id)


def ops(w):
    return w["db"].query(TaxOperation).filter(TaxOperation.organization_id == w["org"].id).all()


def test_a_successful_finalize_leaves_an_issued_operation(ca):
    inv, _ = quote_for(ca, "ON")
    assert finalize(ca, inv).status == InvoiceStatus.SENT
    (op,) = ops(ca)
    assert op.state == OperationState.ISSUED and op.completed_at is not None and op.document_id == inv.id
    assert op.tax_quote_id is not None and op.correlation_id and op.organization_id == ca["org"].id


def test_finalize_without_a_quote_is_held_with_a_safe_error_and_can_be_retried(ca):
    inv = draft(ca, [(ca["svc"], 100, 1, False)], customer=ca["buyer_ON"], currency="CAD")
    with pytest.raises(BadRequestException):
        finalize(ca, inv)
    (op,) = ops(ca)
    assert op.state == OperationState.HELD and "hasn't been worked out since the invoice was saved" in op.safe_error and op.next_action      # item 270
    first = op.operation_id
    from app.modules.tax.determination_service import TaxDeterminationService
    TaxDeterminationService(ca["db"]).create_quote(ca["org"].id, ca["maker"].id, "invoice", inv.id)
    assert finalize(ca, inv).status == InvoiceStatus.SENT
    (op,) = ops(ca)
    assert op.operation_id == first and op.state == OperationState.ISSUED          # the same operation resumed


def test_a_missing_fx_policy_holds_the_quote_and_the_finalize_operation(ca):
    inv = draft(ca, [(ca["svc"], 100, 1, False)], customer=ca["buyer_ON"], currency="USD")
    from app.modules.tax.determination_service import TaxDeterminationService
    q = TaxDeterminationService(ca["db"]).create_quote(ca["org"].id, ca["maker"].id, "invoice", inv.id)
    assert q.refusal_code == "FX_POLICY_MISSING"
    with pytest.raises(BadRequestException):
        finalize(ca, inv)
    (op,) = ops(ca)
    assert op.state == OperationState.HELD and "FX" in op.safe_error or "statutory" in op.safe_error.lower()
    assert ca["db"].get(type(inv), inv.id).status == InvoiceStatus.DRAFT


def test_transitions_including_statutory_pending(db_session, ca):
    svc = OperationService(db_session)
    op = svc.begin(ca["org"].id, "invoice", 999, ca["maker"].id)
    assert op.state == OperationState.FINALIZING
    assert svc.begin(ca["org"].id, "invoice", 999, ca["maker"].id).id == op.id          # one open operation per document
    svc.statutory_pending(op)
    assert op.state == OperationState.STATUTORY_PENDING and "authority" in op.next_action
    svc.hold(op, "IRP_REJECTED", "The authority rejected the registration.")
    assert op.state == OperationState.HELD and op.hold_code == "IRP_REJECTED"
    svc.issued(op)
    assert op.state == OperationState.ISSUED
    with pytest.raises(BadRequestException):
        svc.hold(op, "X", "terminal states cannot move")
    db_session.commit()


def test_get_operation_is_scoped_and_returns_no_provider_data(client_for, ca, db_session):
    inv, _ = quote_for(ca, "ON")
    finalize(ca, inv)
    (op,) = ops(ca)
    r = client_for(ca["maker"]).get(f"{B}/{op.operation_id}")
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "ISSUED" and body["correlation_id"] and body["operation_id"] == op.operation_id
    assert set(body) == set(view_operation(op)) and "payload" not in r.text and "credential" not in r.text.lower()
    by_doc = client_for(ca["maker"]).get(B, params={"document_id": inv.id})
    assert by_doc.status_code == 200 and by_doc.json()["operation_id"] == op.operation_id


def test_another_organization_gets_404_and_platform_staff_are_refused(client_for, ca, db_session):
    inv, _ = quote_for(ca, "ON")
    finalize(ca, inv)
    (op,) = ops(ca)
    from app.modules.auth.models import UserRole
    from tests.conftest import make_organization
    from tests.test_tax_phase3a_governed import _user
    org2 = make_organization(db_session, code="OPSOT", name="Other")
    other = _user(db_session, "m@opsot.example", UserRole.BILLING_ADMIN, org2.id)
    assert client_for(other).get(f"{B}/{op.operation_id}").status_code == 404
    assert client_for(other).get(B, params={"document_id": inv.id}).status_code == 404
    from app.modules.auth.models import PlatformRole
    from tests.privacy.conftest import make_super_admin
    staff = make_super_admin(db_session, "pa@ops.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    assert client_for(staff).get(f"{B}/{op.operation_id}").status_code == 403


def test_an_unknown_id_is_404(client_for, ca):
    assert client_for(ca["maker"]).get(f"{B}/00000000-0000-0000-0000-000000000000").status_code == 404


def test_provider_review_marks_the_operation_held(db_session, ca):
    """A provider row moved to REVIEW_REQUIRED holds the finalize operation."""
    from app.modules.tax.provider_issuance import OutboxReviewKind, ProviderIssuanceService
    from app.modules.tax.provider_models import TaxProviderOutbox
    inv, _ = quote_for(ca, "ON")
    OperationService(db_session).begin(ca["org"].id, "invoice", inv.id, ca["maker"].id)
    row = TaxProviderOutbox(organization_id=ca["org"].id, invoice_id=inv.id)
    ProviderIssuanceService(db_session)._review(row, OutboxReviewKind.UNRESOLVED_COMMIT, "unknown outcome")
    db_session.commit()
    op = OperationService(db_session).active_for(ca["org"].id, "invoice", inv.id)
    assert op.state == OperationState.HELD and op.hold_code == "PROVIDER_REVIEW_REQUIRED"
