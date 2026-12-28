"""R2-14 (D-R2-b): the tenant_tax_approver may VIEW the evidence reference and supporting document of a
PENDING legal basis / activation / e-invoice obligation: view-only, only while PROPOSED, one audit entry per view
(who, what, when; no content), organization from the record, other roles refused, nothing after the decision.
The inbox view itself still carries no evidence reference (D-R2-3c stays for the list)."""
from datetime import date

import pytest

from app.config import settings
from app.modules.auth.models import PlatformRole, UserRole
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from app.modules.tax.buyer_evidence_service import store_evidence_file
from app.modules.tax.einvoice_service import EInvoiceService
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_tax_phase3a_reports_access import _tenant_user
from tests.test_tax_phase3a_governed import build_world

T = "/api/v1/tax"
SA = "/api/v1/super-admin"
PDF = b"%PDF-1.4 secret supporting document body"


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


@pytest.fixture()
def w(db_session):
    w = build_world(db_session, org_code="R14B")
    w["tta"] = make_super_admin(db_session, "tta@r14b.example", PlatformRole.TENANT_TAX_APPROVER)
    w["admin"] = _tenant_user(db_session, w["org"], UserRole.ORG_ADMIN, "admin@r14b.example")
    return w


def _basis(w, with_file=True):
    row = TenantTaxService(w["db"]).propose_legal_basis(
        w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, jurisdiction_id=w["gb"].id,
        tax_type_id=w["vat"].id, legal_basis="Non-established taxable person", evidence_ref="DMS-REF-42",
        valid_from=date(2025, 1, 1))
    if with_file:
        stored = store_evidence_file(w["db"], w["org"].id, w["maker"].id, content=PDF, media_type="application/pdf",
                                     filename="proof.pdf")
        row.evidence_file_id = stored.id
        w["db"].commit()
    return row


def _obligation(w):
    return EInvoiceService(w["db"]).propose_obligation(
        w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, effective_from=date(2026, 4, 1),
        document_types=["invoice"], turnover_evidence_ref="TURNOVER-REF-7")


def _views(db):
    return db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type.like("%evidence_view")).all()


def test_the_approver_sees_the_reference_and_document_of_a_pending_legal_basis(db_session, client_for, w):
    basis = _basis(w)
    c = client_for(w["tta"])
    ref = c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}/evidence")
    assert ref.status_code == 200, ref.text
    assert ref.json()["sources"] == [{"source": "legal_basis", "evidence_ref": "DMS-REF-42", "document_attached": True}]
    doc = c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}/evidence/document")
    assert doc.status_code == 200 and doc.content == PDF
    assert doc.headers["cache-control"] == "no-store"


def test_each_view_writes_an_audit_entry_without_content(db_session, client_for, w):
    basis = _basis(w)
    c = client_for(w["tta"])
    c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}/evidence")
    c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}/evidence")
    c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}/evidence/document")
    rows = _views(db_session)
    assert len(rows) == 3
    assert {r.actor_id for r in rows} == {w["tta"].id} and {r.organization_id for r in rows} == {w["org"].id}
    assert all(r.action == PlatformAuditAction.TENANT_TAX_DECISION and r.created_at for r in rows)
    blob = " ".join(str([r.old_values, r.new_values, r.metadata_json if hasattr(r, "metadata_json") else "",
                         r.reason, r.entity_type]) for r in rows)
    assert "DMS-REF-42" not in blob and "secret supporting" not in blob


def test_no_access_after_the_decision(db_session, client_for, w):
    basis = _basis(w)
    c = client_for(w["tta"])
    assert c.post(f"{T}/legal-bases/{basis.id}/approve", json={"reason": "checked and agreed"}).status_code == 200
    n = len(_views(db_session))
    assert c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}/evidence").status_code == 404
    assert c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}/evidence/document").status_code == 404
    assert len(_views(db_session)) == n          # a refused view is not a view


@pytest.mark.parametrize("who", ["finance_approver", "org_admin", "billing_admin", "platform_administrator",
                                 "tax_publisher", "tax_reviewer", "auditor", "release_signatory"])
def test_every_other_role_is_refused(db_session, client_for, w, who):
    basis = _basis(w)
    if who == "finance_approver":
        user = w["checker"]
    elif who in ("org_admin", "billing_admin"):
        user = w["admin"] if who == "org_admin" else w["maker"]
    else:
        user = make_super_admin(db_session, f"{who}@r14b.example", PlatformRole(who))
    c = client_for(user)
    assert c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}/evidence").status_code == 403
    assert c.get(f"{SA}/tenant-tax-approvals/legal_basis/{basis.id}/evidence/document").status_code == 403
    assert _views(db_session) == []


def test_an_activation_shows_the_evidence_behind_it_and_nothing_after_the_decision(db_session, client_for, w):
    from app.modules.tax.enums import TaxOperatingMode, TransactionClass
    from app.modules.tax.models import EntityTaxRegistration

    reg = db_session.query(EntityTaxRegistration).filter_by(organization_id=w["org"].id).first()
    reg.evidence_ref = "REG-PROOF-3"
    stored = store_evidence_file(db_session, w["org"].id, w["maker"].id, content=PDF, media_type="application/pdf")
    reg.evidence_file_id = stored.id
    db_session.commit()
    act = TenantTaxService(db_session).propose_activation(
        w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, jurisdiction_id=w["gb"].id,
        tax_type_id=w["vat"].id, transaction_class=TransactionClass.B2B_SERVICES,
        mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED, effective_from=date(2027, 1, 1), registration_id=reg.id)
    c = client_for(w["tta"])
    body = c.get(f"{SA}/tenant-tax-approvals/activation/{act.id}/evidence").json()
    assert body["sources"] == [{"source": "registration", "evidence_ref": "REG-PROOF-3", "document_attached": True}]
    assert c.get(f"{SA}/tenant-tax-approvals/activation/{act.id}/evidence/document").content == PDF
    assert c.post(f"{T}/activations/{act.id}/reject", json={"reason": "not ready for this yet"}).status_code == 200
    assert c.get(f"{SA}/tenant-tax-approvals/activation/{act.id}/evidence").status_code == 404


def test_an_obligation_with_evidence_reference_is_viewable_while_pending_only(db_session, client_for, w):
    ob = _obligation(w)
    c = client_for(w["tta"])
    body = c.get(f"{SA}/tenant-tax-approvals/einvoice_obligation/{ob.id}/evidence").json()
    assert body["sources"] == [{"source": "turnover_evidence", "evidence_ref": "TURNOVER-REF-7",
                                "document_attached": False}]
    assert c.get(f"{SA}/tenant-tax-approvals/einvoice_obligation/{ob.id}/evidence/document").status_code == 404
    assert c.post(f"{T}/einvoice-obligations/{ob.id}/approve", json={"reason": "checked and agreed"}).status_code == 200
    assert c.get(f"{SA}/tenant-tax-approvals/einvoice_obligation/{ob.id}/evidence").status_code == 404


def test_kinds_without_evidence_and_unknown_ids_are_404(db_session, client_for, w):
    c = client_for(w["tta"])
    assert c.get(f"{SA}/tenant-tax-approvals/regime_change/1/evidence").status_code == 404
    assert c.get(f"{SA}/tenant-tax-approvals/legal_basis/999999/evidence").status_code == 404
    assert c.get(f"{SA}/tenant-tax-approvals/nonsense/1/evidence").status_code == 404


def test_the_inbox_still_shows_no_evidence_reference(db_session, client_for, w):
    _basis(w)
    _obligation(w)
    raw = client_for(w["tta"]).get(f"{SA}/tenant-tax-approvals").text
    assert "DMS-REF-42" not in raw and "TURNOVER-REF-7" not in raw and "evidence_ref" not in raw
    assert "PDF-1.4" not in raw
