"""
Tax domain HTTP API (ZB-TAX-ARCH-001 §09), mounted at /api/v1/tax.

Phase 0 exposes seller legal entities; Phase 2 adds registrations, legal
bases, activations, product classifications, buyer tax evidence, review items
and the read-only tax context. Every route resolves the tenant via
get_organization_id, which refuses super-admin tokens outright: platform
super administrators have no standing access to tenant tax data (§12.1,
§13 T13). Support access goes through the existing JIT grant flow instead.
"""
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, Response, UploadFile, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel as _PydBase, ConfigDict as _PydConfig, Field
from sqlalchemy.orm import Session

from app.core.capabilities import get_current_tenant_tax_approver
from app.core.role_alignment import org_admin_only
from app.core.dependencies import (
    get_current_billing_admin,
    get_current_finance_approver,
    get_current_approver_or_fallback,
    get_current_org_admin,
    get_current_user,
    get_organization_id,
    require_active_subscription,
    require_new_revenue_generation_allowed,
)
from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.database import get_db
from app.modules.tax.buyer_evidence_service import (
    BuyerEvidenceService,
    view_address,
    view_certificate,
    view_tax_id,
)
from app.modules.tax.classification_service import ClassificationService, view_classification
from app.modules.tax.context_builder import DOCUMENT_TYPES, build_tax_context
from app.modules.tax.determination_service import TaxDeterminationService, view_quote
from app.modules.tax.enums import ReviewItemStatus
from app.modules.tax.governed_credit_service import GovernedCreditService, view_credit_lines
from app.modules.tax.pagination import PageParams, decode_cursor, paginate
from app.modules.tax.quote_models import TaxQuote
from app.modules.tax.report_service import TaxFindingsReportService
from app.modules.tax.models import EntityTaxActivation, EntityTaxLegalBasis, ProductTaxClassification
from app.modules.tax.policy_schemas import (
    ActivationCreate,
    CertificateCreate,
    ClassificationCreate,
    DecisionRequest,
    DebitNoteVoid,
    EInvoiceCancel,
    EInvoiceObligationCreate,
    GovernedCreditCreate,
    GovernedDebitCreate,
    ImpactPreviewRequest,
    QuoteCreate,
    LegalBasisCreate,
    ProviderConnectionCreate,
    ProviderCredentialsSet,
    ProviderModeChangeDecision,
    RemediationBatchRequest,
    ShadowEnrolRequest,
    ProviderModeChangeRequest,
    ReasonRequest,
    RegimeChangeRequest,
    RegistrationCreate,
    RegistrationUpdate,
    ManualResolutionCreate,
    TaxAddressCreate,
    TaxIdCreate,
    TaxIdVerification,
)
from app.modules.tax.policy_service import active_code_set, view_tax_code
from app.modules.tax.review_service import TaxReviewService, view_review_item
from app.modules.tax.tenant_tax_service import (
    TenantTaxService,
    view_activation,
    view_legal_basis,
    view_registration,
)
from app.modules.billing.utils.pdf_response import pdf_response as _pdf_response
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.schemas import (
    AddressCopyRequest, CheckedAddressRequest, CheckedNameRequest,
    SellerLegalEntityCreate,
    SellerLegalEntityListResponse,
    SellerLegalEntityResponse,
    SellerLegalEntityUpdate,
)

from app.modules.tax import finance_approvals as _finance_approvals_models  # noqa: E402,F401  (registers the table for create_all)

router = APIRouter(
    prefix="/api/v1/tax",
    tags=["🧾 Tax Domain"],
    dependencies=[Depends(require_active_subscription("billing"))],
)


@router.get("/operations/{operation_id}", summary="State of a fiscal finalize operation (own organization only)")
def get_operation(operation_id: str, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    """Scoped state, safe error, next action and correlation id. Never a provider payload or credential;
    an id from another organization is 404."""
    from app.modules.tax.operation_service import OperationService, view_operation

    return view_operation(OperationService(db).get(organization_id, operation_id))


@router.get("/operations", summary="The latest finalize operation of a document (own organization only)")
def latest_operation(document_id: int = Query(..., ge=1), document_type: str = Query("invoice", max_length=20),
                     db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.core.exceptions import NotFoundException
    from app.modules.tax.operation_service import OperationService, view_operation

    row = OperationService(db).latest_for(organization_id, document_type, document_id)
    if row is None:
        _not_applicable_or_404(db, organization_id, document_type, document_id, "Operation")
        return {"applicable": False}
    return view_operation(row)


def _not_applicable_or_404(db, organization_id: int, document_type: str, document_id: int, label: str) -> None:
    """A document of this organization with no such record is simply "not applicable" (the caller returns 200
    {applicable: false}); a document that is not this organization's, or does not exist, stays a 404 so nothing
    reveals another tenant's documents."""
    from app.core.exceptions import NotFoundException
    from app.modules.billing.debit_note_models import DebitNote
    from app.modules.billing.models import CreditNote, Invoice

    model = {"invoice": Invoice, "credit_note": CreditNote, "debit_note": DebitNote}.get(document_type)
    owned = model is not None and db.query(model.id).filter(
        model.id == document_id, model.organization_id == organization_id).first() is not None
    if not owned:
        raise NotFoundException(label)


@router.get("/market-capabilities/{country}", summary="What the platform supports in a country (states only)")
def tenant_market_capabilities(country: str, db: Session = Depends(get_db),
                               organization_id: int = Depends(get_organization_id)):
    """A tenant sees only the state of each capability in one country: never scope details, sellers or other tenants."""
    from app.modules.tax import market_capabilities as mc

    if len(country) != 2 or not country.isalpha():
        raise BadRequestException("Use a two-letter country code.")
    return mc.public_view(mc.build(db, country)[0])


@router.get("/legal-entities", response_model=SellerLegalEntityListResponse, summary="List seller legal entities")
def list_legal_entities(
    include_inactive: bool = Query(False),
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
):
    svc = LegalEntityService(db)
    # Lazily guarantee the bootstrap default exists for pre-Phase-0 orgs on
    # SQLite dev databases that never ran the Alembic backfill.
    if svc.get_default_entity(organization_id) is None:
        svc.ensure_default_entity(organization_id)
        db.commit()
    items, next_cursor = paginate(svc.list_entities(organization_id, include_inactive=include_inactive), page)
    return {"items": items, "next_cursor": next_cursor}


@router.get("/legal-entities/{entity_id}", response_model=SellerLegalEntityResponse, summary="Get a seller legal entity")
def get_legal_entity(
    entity_id: int,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
):
    return LegalEntityService(db).get_entity(entity_id, organization_id)


@router.post(
    "/legal-entities", response_model=SellerLegalEntityResponse, status_code=status.HTTP_201_CREATED,
    summary="Register a seller legal entity", dependencies=[Depends(get_current_org_admin)],
)
def create_legal_entity(
    data: SellerLegalEntityCreate,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    return LegalEntityService(db).create_entity(organization_id, current_user.id, **data.model_dump(exclude_unset=True))


@router.patch(
    "/legal-entities/{entity_id}", response_model=SellerLegalEntityResponse,
    summary="Update a seller legal entity", dependencies=[Depends(get_current_org_admin)],
)
def update_legal_entity(
    entity_id: int,
    data: SellerLegalEntityUpdate,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    payload = data.model_dump(exclude_unset=True)
    expected_version = payload.pop("expected_version", None)
    return LegalEntityService(db).update_entity(
        entity_id, organization_id, current_user.id, expected_version=expected_version, **payload,
    )


class NumberingUpdate(_PydBase):
    model_config = _PydConfig(extra="forbid")
    invoice_series_code: Optional[str] = Field(None, max_length=8)
    credit_note_series_code: Optional[str] = Field(None, max_length=8)
    numbering_period: Optional[str] = Field(None, max_length=24)


@router.post("/legal-entities/{entity_id}/use-checked-name", response_model=SellerLegalEntityResponse,
             summary="Use the legal name as HMRC or ABN Lookup shows it (item 327); audited, issued invoices never change",
             dependencies=[Depends(get_current_org_admin)])
def use_checked_name(entity_id: int, data: CheckedNameRequest, db: Session = Depends(get_db),
                     organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax import number_check

    return number_check.use_checked_name(db, organization_id, current_user.id, entity_id, name=data.name)


@router.post("/legal-entities/{entity_id}/use-checked-address", response_model=SellerLegalEntityResponse,
             summary="Use the address as HMRC shows it (item 342): the normal edit, with a reason and an audit row; an issued invoice keeps the address it was issued with",
             dependencies=[Depends(get_current_org_admin)])
def use_checked_address(entity_id: int, data: CheckedAddressRequest, db: Session = Depends(get_db),
                        organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax import number_check

    return number_check.use_checked_address(db, organization_id, current_user.id, entity_id, **data.model_dump())


@router.get("/address-copies", summary="Where the organization's address differs from its default company's (item 346). Read only")
def list_address_copies(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax import address_copies

    return address_copies.view(db, organization_id)


@router.post("/address-copies", dependencies=[Depends(get_current_org_admin)],
             summary="Copy the company's address to My Organization or Billing Settings (item 346): one place, with an audit row")
def copy_address(data: AddressCopyRequest, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                 current_user=Depends(get_current_user)):
    from app.modules.tax import address_copies

    return address_copies.copy(db, organization_id, current_user.id, **data.model_dump())


@router.get("/ready-to-invoice", summary="Can each company send its first invoice? What is missing and where to fix it (item 340). Read only")
def ready_to_invoice_list(entity_id: Optional[int] = None, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax import ready_to_invoice

    return ready_to_invoice.build(db, organization_id, entity_id)


@router.get("/legal-entities/{entity_id}/numbering", summary="A seller's numbering rules (per seller, series and period)",
            dependencies=[Depends(get_current_org_admin)])
def get_entity_numbering(entity_id: int, db: Session = Depends(get_db),
                         organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.legal_entity_service import view_numbering

    return view_numbering(db, LegalEntityService(db).get_entity(entity_id, organization_id))


@router.put("/legal-entities/{entity_id}/numbering",
            summary="Set a seller's invoice and credit note series and period rule (governed sellers)",
            dependencies=[Depends(get_current_org_admin)])
def set_entity_numbering(entity_id: int, data: NumberingUpdate, db: Session = Depends(get_db),
                         organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.tax.legal_entity_service import set_numbering, view_numbering

    entity = set_numbering(db, BillingAuditService(db), entity_id, organization_id, current_user.id,
                           **data.model_dump(exclude_unset=True))
    return view_numbering(db, entity)


@router.post(
    "/legal-entities/{entity_id}/set-default", response_model=SellerLegalEntityResponse,
    summary="Make this the default issuing entity", dependencies=[Depends(get_current_org_admin)],
)
def set_default_legal_entity(
    entity_id: int,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    return LegalEntityService(db).set_default(entity_id, organization_id, current_user.id)


@router.delete(
    "/legal-entities/{entity_id}", response_model=SellerLegalEntityResponse,
    summary="Deactivate a seller legal entity", dependencies=[Depends(get_current_org_admin)],
)
def deactivate_legal_entity(
    entity_id: int,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    return LegalEntityService(db).deactivate(entity_id, organization_id, current_user.id)


# ═════════════════════════════════════════════════════════════════════════
# Phase 2 — obligations, activation, classification, buyer evidence, context
# All tenant-scoped through get_organization_id (refuses super-admin tokens;
# support staff reach tenant data only through an approved JIT grant).
# Maker-checker: org_admin/billing_admin propose; activations and regime
# changes and legal bases are decided by Zoiko's tenant_tax_approver (Super Admin, P0-9/R2-3, org
# taken from the proposal record); other approvals by a different finance_approver.
# ═════════════════════════════════════════════════════════════════════════

# ── Regime (GOVERNED stays refused until Phase 3) ───────────────────────

@router.get("/legal-entities/{entity_id}/regime-eligibility", summary="Would this entity qualify for GOVERNED?")
def regime_eligibility(
    entity_id: int,
    as_of: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
):
    return TenantTaxService(db).regime_eligibility(organization_id, entity_id, as_of)


@router.post("/legal-entities/{entity_id}/regime", status_code=status.HTTP_201_CREATED,
             summary="Propose a tax regime change (Zoiko's tax approver decides)",
             dependencies=[Depends(get_current_org_admin)])
def request_regime(
    entity_id: int,
    data: RegimeChangeRequest,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    from app.modules.tax.tenant_tax_service import view_regime_change

    return view_regime_change(TenantTaxService(db).request_regime(
        organization_id, current_user.id, entity_id, data.tax_regime, data.reason))


@router.get("/regime-changes", summary="Regime change proposals and decisions")
def list_regime_changes(seller_entity_id: Optional[int] = Query(None), page: PageParams = Depends(),
                        db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.tenant_tax_service import view_regime_change

    rows, next_cursor = paginate(TenantTaxService(db).list_regime_changes(organization_id, seller_entity_id), page)
    return {"items": [view_regime_change(r) for r in rows], "next_cursor": next_cursor}


def _decide_as_tenant_tax_approver(db, approver, kind: str, proposal_id: int, approve: bool, data):
    """Shared by the four activation / regime-change decision routes (P0-9)."""
    from app.modules.tax import tenant_approvals
    from app.modules.tax.registry_router import require_tax_step_up
    from app.modules.tax.registry_schemas import StepUpRequest

    def step_up():
        require_tax_step_up(db, approver, StepUpRequest(code=data.code, recovery_code=data.recovery_code))

    return tenant_approvals.decide(db, approver, kind, proposal_id, approve=approve, reason=data.reason,
                                   before_change=step_up)


def _decide_regime(approve: bool):
    def handler(change_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                approver=Depends(get_current_tenant_tax_approver)):
        # P0-9: decided by Zoiko's tenant tax approver (Super Admin); the
        # organization comes from the proposal record, not from the login.
        return _decide_as_tenant_tax_approver(db, approver, "regime_change", change_id, approve, data)
    return handler


router.add_api_route("/regime-changes/{change_id}/approve", _decide_regime(True), methods=["POST"],
                     summary="Approve a regime change (Zoiko tenant tax approver, MFA)")
router.add_api_route("/regime-changes/{change_id}/reject", _decide_regime(False), methods=["POST"],
                     summary="Reject a regime change (Zoiko tenant tax approver, MFA)")


# ── Pseudonymous customer reference key (Phase 4c) ──────────────────────

@router.get("/pseudonym-key", summary="Pseudonym key status (fingerprints only, never the key)")
def pseudonym_key_status(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.pseudonym import PseudonymKeyService

    return PseudonymKeyService(db).status(organization_id)


@router.get("/pseudonym-key/acknowledgements", summary="Pseudonym key acknowledgements")
def list_pseudonym_key_acknowledgements(page: PageParams = Depends(), db: Session = Depends(get_db),
                                        organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.pseudonym import PseudonymKeyService, view_key_record

    rows, next_cursor = paginate(PseudonymKeyService(db).list(organization_id), page)
    return {"items": [view_key_record(r) for r in rows], "next_cursor": next_cursor}


@router.post("/pseudonym-key/acknowledgements", status_code=status.HTTP_201_CREATED,
             summary="Propose acknowledging the current pseudonym key (after remapping)",
             dependencies=[Depends(get_current_billing_admin)])
def propose_pseudonym_key_acknowledgement(data: ReasonRequest, db: Session = Depends(get_db),
                                          organization_id: int = Depends(get_organization_id),
                                          current_user=Depends(get_current_user)):
    from app.modules.tax.pseudonym import PseudonymKeyService, view_key_record

    return view_key_record(PseudonymKeyService(db).propose(organization_id, current_user.id, data.reason))


@router.post("/pseudonym-key/remap-export", dependencies=[Depends(get_current_billing_admin)],
             summary="Old -> new customer references for the provider, during a key rotation (CSV)")
def pseudonym_key_remap_export(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                               current_user=Depends(get_current_user)):
    import csv
    import io

    from fastapi.responses import Response

    from app.modules.tax.pseudonym import PseudonymKeyService

    rows = PseudonymKeyService(db).remap_export(organization_id, current_user.id)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["old_customer_ref", "new_customer_ref"])
    writer.writerows(rows)
    return Response(content=out.getvalue(), media_type="text/csv",
                    headers={"Cache-Control": "no-store",
                             "Content-Disposition": 'attachment; filename="pseudonym-remap.csv"'})


def _decide_pseudonym_key(approve: bool):
    def handler(record_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
        from app.modules.tax.pseudonym import PseudonymKeyService, view_key_record

        return view_key_record(PseudonymKeyService(db).decide(organization_id, current_user.id, record_id,
                                                              approve=approve, reason=data.reason))
    return handler


router.add_api_route("/pseudonym-key/acknowledgements/{record_id}/approve", _decide_pseudonym_key(True),
                     methods=["POST"], dependencies=[Depends(get_current_finance_approver)],
                     summary="Approve a pseudonym key acknowledgement (different user)")
router.add_api_route("/pseudonym-key/acknowledgements/{record_id}/reject", _decide_pseudonym_key(False),
                     methods=["POST"], dependencies=[Depends(get_current_finance_approver)],
                     summary="Reject a pseudonym key acknowledgement")


@router.post("/regime-changes/{change_id}/withdraw", summary="Withdraw a proposed regime change",
             dependencies=[Depends(get_current_org_admin)])
def withdraw_regime_change(change_id: int, db: Session = Depends(get_db),
                           organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax.models import TaxRegimeChange
    from app.modules.tax.tenant_tax_service import view_regime_change

    return view_regime_change(TenantTaxService(db).withdraw(TaxRegimeChange, "Regime change", organization_id,
                                                           current_user.id, change_id))


# ── Registrations ───────────────────────────────────────────────────────

@router.get("/registrations", summary="List tax registrations")
def list_registrations(
    seller_entity_id: Optional[int] = Query(None),
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
):
    rows, next_cursor = paginate(TenantTaxService(db).list_registrations(organization_id, seller_entity_id), page)
    return {"items": [view_registration(r) for r in rows], "next_cursor": next_cursor}


@router.get("/registrations/geo-review", summary="Registrations whose country or state could not be derived (for a person to review)")
def registrations_needing_geo_review(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.models import EntityTaxRegistration as Reg

    rows = db.query(Reg).filter(Reg.organization_id == organization_id, Reg.geo_review == "needs_review").order_by(Reg.id).all()
    return {"items": [view_registration(r) for r in rows]}


@router.post("/registrations", status_code=status.HTTP_201_CREATED, summary="Record a tax registration",
             dependencies=[Depends(org_admin_only("tax_registration.write"))])
def create_registration(
    data: RegistrationCreate,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    return view_registration(TenantTaxService(db).create_registration(organization_id, current_user.id, **data.model_dump()))


def get_current_number_checker(current_user=Depends(get_current_user)):
    if str(getattr(current_user.role, "value", current_user.role)).lower() not in ("org_admin", "finance_approver"):
        raise ForbiddenException("An Org Admin or a Finance Approver records this check.")
    return current_user


@router.post("/registrations/{registration_id}/number-check", summary="Record a check made by hand at HMRC or ABN Lookup, with its "
             "screenshot (item 245). No outside call; waits for the Finance Approver where there is one")
def record_number_check(
    registration_id: int,
    checked_on: date = Form(...), result: str = Form(..., max_length=20), name: Optional[str] = Form(None, max_length=255),
    address: Optional[str] = Form(None, max_length=500), file: UploadFile = File(...),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_number_checker),
):
    from app.config import settings
    from app.modules.tax import number_check

    content = file.file.read(settings.TAX_EVIDENCE_MAX_BYTES + 1)
    return view_registration(number_check.record(db, organization_id, current_user, registration_id, checked_on=checked_on, result=result, name=name,
                                                 address=address, content=content, media_type=file.content_type or "", filename=file.filename))


@router.get("/registrations/{registration_id}/number-check/expected", summary="What the app already knows, to fill in the form that records a "
            "check, and the number to paste at the authority's page (item 341). Own organization, and only who may record a check")
def expected_number_check(registration_id: int, response: Response, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                          _user=Depends(get_current_number_checker)):
    from app.modules.tax import number_check

    response.headers["Cache-Control"] = "no-store"
    return number_check.expected(db, organization_id, registration_id)


@router.post("/registrations/{registration_id}/date-confirmed", summary="I compared the start date with the certificate (item 340). An audit "
             "entry; the registration does not change", dependencies=[Depends(org_admin_only("tax_registration.write"))])
def confirm_registration_date(registration_id: int, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                              current_user=Depends(get_current_user)):
    from app.modules.tax import registration_date

    return view_registration(registration_date.confirm(db, organization_id, current_user.id, registration_id))


@router.get("/registrations/{registration_id}/number-check/file", summary="The screenshot or PDF of the newest check by hand",
            dependencies=[Depends(lambda current_user=Depends(get_current_user): get_tax_evidence_reader(current_user))])
def download_number_check(registration_id: int, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from fastapi.responses import Response

    from app.modules.tax import number_check

    stored = number_check.evidence(db, organization_id, registration_id)
    return Response(content=stored.content, media_type=stored.media_type, headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Content-Disposition": f'attachment; filename="number-check-{registration_id}"'})


@router.patch("/registrations/{registration_id}", summary="Record validity end, status or verification",
              dependencies=[Depends(org_admin_only("tax_registration.write"))])
def update_registration(
    registration_id: int,
    data: RegistrationUpdate,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    return view_registration(TenantTaxService(db).update_registration(
        organization_id, current_user.id, registration_id, **data.model_dump(exclude_unset=True)))


def _execute_held_debit(db):
    def run(req):
        from app.modules.tax.governed_debit_service import GovernedDebitService

        p = req.payload
        issue = date.fromisoformat(p["issue_date"]) if p.get("issue_date") else None
        note = GovernedDebitService(db).create(req.organization_id, req.proposed_by, p["invoice_id"], lines=p["lines"],
                                               reason=p["reason"], issue_date=issue)
        return f"debit_note:{note.id}"
    return run


@router.get("/finance-approvals", summary="Held actions waiting for the Finance Approver",
            dependencies=[Depends(lambda current_user=Depends(get_current_user): get_tax_evidence_reader(current_user))])
def list_finance_approvals(state: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                           db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.finance_approvals import FinanceApprovalService, view_request

    return {"items": [view_request(r) for r in FinanceApprovalService(db).list(organization_id, state, kind)]}


def _decide_finance_approval(approve: bool):
    def handler(request_id: int, data: DecisionRequest, confirm_self_approval: bool = Query(False), db: Session = Depends(get_db),
                organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_approver_or_fallback)):
        from app.modules.tax.finance_approvals import FinanceApprovalService, view_request

        executors = {"debit_note": _execute_held_debit(db), "tax_adjustment": _execute_held_debit(db),
                     "export_setup": _execute_held_export_setup(db)}
        return view_request(FinanceApprovalService(db).decide(
            organization_id, current_user.id, request_id, approve=approve, reason=data.reason, executors=executors,
            confirm_self=confirm_self_approval))
    return handler


def _execute_held_export_setup(db):
    def run(req):
        from app.modules.zoikosuite.setup_approval import apply_held_setup

        return apply_held_setup(db, req)
    return run


router.add_api_route("/finance-approvals/{request_id}/approve", _decide_finance_approval(True), methods=["POST"],
                     summary="Finance Approver approves a held action (runs it as the requester)")
router.add_api_route("/finance-approvals/{request_id}/reject", _decide_finance_approval(False), methods=["POST"],
                     summary="Finance Approver rejects a held action")


@router.post("/registrations/{registration_id}/check/approve", summary="Finance Approver approves a held registration or change",
             dependencies=[Depends(get_current_approver_or_fallback)])
def approve_registration_check(registration_id: int, data: DecisionRequest, confirm_self_approval: bool = Query(False), db: Session = Depends(get_db),
                               organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_registration(TenantTaxService(db).decide_registration_check(
        organization_id, current_user.id, registration_id, approve=True, reason=data.reason,
        confirm_self=confirm_self_approval))


@router.post("/registrations/{registration_id}/check/reject", summary="Finance Approver rejects a held registration or change",
             dependencies=[Depends(get_current_approver_or_fallback)])
def reject_registration_check(registration_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                              organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_registration(TenantTaxService(db).decide_registration_check(
        organization_id, current_user.id, registration_id, approve=False, reason=data.reason))


@router.post("/activations/{activation_id}/check/approve", summary="Finance Approver approves an activation request (step 1 of 2)",
             dependencies=[Depends(get_current_finance_approver)])
def approve_activation_check(activation_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                             organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_activation(TenantTaxService(db).decide_activation_check(
        organization_id, current_user.id, activation_id, approve=True, reason=data.reason))


@router.post("/activations/{activation_id}/check/reject", summary="Finance Approver rejects an activation request",
             dependencies=[Depends(get_current_finance_approver)])
def reject_activation_check(activation_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                            organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_activation(TenantTaxService(db).decide_activation_check(
        organization_id, current_user.id, activation_id, approve=False, reason=data.reason))


# ── Legal bases (collecting without a registration) ─────────────────────

# ── Phase 5c: who may read tenant tax documents and evidence bundles ──

#: Tenant roles that may download tax evidence documents and evidence
#: bundles: the roles that upload (org_admin, billing_admin) and decide
#: (finance_approver). Other tenant roles (auditor) get 403; platform
#: tokens are refused by get_organization_id (T13).
TAX_EVIDENCE_READER_ROLES = ("org_admin", "billing_admin", "finance_approver")


def get_tax_evidence_reader(current_user=Depends(get_current_user)):
    role = getattr(current_user.role, "value", current_user.role)
    if str(role).lower() not in TAX_EVIDENCE_READER_ROLES:
        raise ForbiddenException("Tax evidence is available to org admins, billing admins and finance approvers.")
    return current_user


# ── Phase 5b: evidence documents for registrations and legal bases ──

def _evidence_routes(kind: str, path: str, view):
    async def upload(record_id: int, file: UploadFile = File(...), sha256: Optional[str] = Form(None, max_length=64),
                     db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                     current_user=Depends(get_current_user)):
        from app.config import settings
        from app.modules.tax.tenant_tax_service import attach_obligation_evidence

        content = await file.read(settings.TAX_EVIDENCE_MAX_BYTES + 1)
        return view(attach_obligation_evidence(db, organization_id, current_user.id, kind, record_id, content=content,
                                               media_type=file.content_type or "", filename=file.filename,
                                               expected_sha256=sha256))

    def download(record_id: int, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
        from fastapi.responses import Response

        from app.modules.tax.tenant_tax_service import obligation_evidence

        stored = obligation_evidence(db, organization_id, kind, record_id)
        return Response(content=stored.content, media_type=stored.media_type,
                        headers={"X-Content-SHA256": stored.sha256, "Cache-Control": "no-store",
                                 "Content-Disposition": f'attachment; filename="{kind}-{record_id}"'})

    router.add_api_route(f"/{path}/{{record_id}}/evidence", upload, methods=["POST"],
                         dependencies=[Depends(get_current_billing_admin)],
                         summary=f"Attach the {kind.replace('_', ' ')} evidence document once (PDF, PNG or JPEG)")
    router.add_api_route(f"/{path}/{{record_id}}/evidence", download, methods=["GET"],
                         dependencies=[Depends(get_tax_evidence_reader)],
                         summary=f"Download the {kind.replace('_', ' ')} evidence document")


@router.post("/registrations/{registration_id}/certificate/replace", dependencies=[Depends(get_current_billing_admin)],
             summary="Replace the certificate with a reason (item 325). The old file is kept; the audit log names both")
async def replace_certificate(registration_id: int, request: Request, file: UploadFile = File(...), reason: str = Form(..., max_length=500),
                              sha256: Optional[str] = Form(None, max_length=64), db: Session = Depends(get_db),
                              organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.config import settings
    from app.core import smart_reason
    from app.modules.tax import registration_certificate

    smart_reason.in_a_form(request.headers.get(smart_reason.HEADER), reason)
    content = await file.read(settings.TAX_EVIDENCE_MAX_BYTES + 1)
    return view_registration(registration_certificate.replace(
        db, organization_id, current_user.id, registration_id, content=content, media_type=file.content_type or "", filename=file.filename,
        reason=reason, expected_sha256=sha256))


@router.get("/registrations/{registration_id}/certificates/{version}", dependencies=[Depends(get_tax_evidence_reader)],
            summary="Download one version of the certificate, the replaced ones too")
def download_certificate(registration_id: int, version: int, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from fastapi.responses import Response

    from app.modules.tax import registration_certificate

    stored = registration_certificate.version_file(db, organization_id, registration_id, version)
    return Response(content=stored.content, media_type=stored.media_type, headers={
        "X-Content-SHA256": stored.sha256, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'attachment; filename="certificate-{registration_id}-v{version}"'})


@router.get("/legal-bases", summary="List legal bases for collecting without registration")
def list_legal_bases(page: PageParams = Depends(), db: Session = Depends(get_db),
                     organization_id: int = Depends(get_organization_id)):
    rows, next_cursor = paginate(TenantTaxService(db).list_legal_bases(organization_id), page)
    return {"items": [view_legal_basis(r) for r in rows], "next_cursor": next_cursor}


@router.post("/legal-bases", status_code=status.HTTP_201_CREATED, summary="Propose a legal basis",
             dependencies=[Depends(org_admin_only("legal_basis.propose"))])
def propose_legal_basis(
    data: LegalBasisCreate,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    return view_legal_basis(TenantTaxService(db).propose_legal_basis(organization_id, current_user.id, **data.model_dump()))


def _decide_legal_basis(approve: bool):
    def handler(basis_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                approver=Depends(get_current_tenant_tax_approver)):
        # R2-3: decided by Zoiko's tenant tax approver (Super Admin, MFA); the
        # organization comes from the legal-basis record, not from the login.
        return _decide_as_tenant_tax_approver(db, approver, "legal_basis", basis_id, approve, data)
    return handler


router.add_api_route("/legal-bases/{basis_id}/approve", _decide_legal_basis(True), methods=["POST"],
                     summary="Approve a legal basis (Zoiko tenant tax approver, MFA)")
router.add_api_route("/legal-bases/{basis_id}/reject", _decide_legal_basis(False), methods=["POST"],
                     summary="Reject a legal basis (Zoiko tenant tax approver, MFA)")


@router.post("/legal-bases/{basis_id}/withdraw", summary="Withdraw a proposed legal basis",
             dependencies=[Depends(org_admin_only("legal_basis.propose"))])
def withdraw_legal_basis(basis_id: int, db: Session = Depends(get_db),
                         organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_legal_basis(TenantTaxService(db).withdraw(
        EntityTaxLegalBasis, "Legal basis", organization_id, current_user.id, basis_id))


# ── Activations ─────────────────────────────────────────────────────────

@router.get("/activations", summary="List tax activations")
def list_activations(
    seller_entity_id: Optional[int] = Query(None),
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
):
    rows, next_cursor = paginate(TenantTaxService(db).list_activations(organization_id, seller_entity_id), page)
    from app.modules.tax.approval_fallback import routing_note

    return {"items": [{**view_activation(a), "routing_note": routing_note(db, a)} for a in rows], "next_cursor": next_cursor}


@router.post("/activations", status_code=status.HTTP_201_CREATED, summary="Propose a tax activation",
             dependencies=[Depends(org_admin_only("tax_activation.propose"))])
def propose_activation(
    data: ActivationCreate,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    return view_activation(TenantTaxService(db).propose_activation(organization_id, current_user.id, **data.model_dump()))


@router.post("/activations/{activation_id}/approve",
             summary="Approve a tax activation (Zoiko tenant tax approver, MFA)")
def approve_activation(activation_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                       approver=Depends(get_current_tenant_tax_approver)):
    return _decide_as_tenant_tax_approver(db, approver, "activation", activation_id, True, data)


@router.post("/activations/{activation_id}/reject",
             summary="Reject a tax activation (Zoiko tenant tax approver, MFA)")
def reject_activation(activation_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                      approver=Depends(get_current_tenant_tax_approver)):
    return _decide_as_tenant_tax_approver(db, approver, "activation", activation_id, False, data)


@router.post("/activations/{activation_id}/withdraw", summary="Withdraw a proposed activation",
             dependencies=[Depends(org_admin_only("tax_activation.propose"))])
def withdraw_activation(activation_id: int, db: Session = Depends(get_db),
                        organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_activation(TenantTaxService(db).withdraw(
        EntityTaxActivation, "Tax activation", organization_id, current_user.id, activation_id))


@router.get("/activations/{activation_id}/effective", summary="Effective state of an activation on a date")
def activation_effective_state(
    activation_id: int,
    on_date: Optional[date] = Query(None, alias="date"),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
):
    svc = TenantTaxService(db)
    row = svc._get(EntityTaxActivation, activation_id, organization_id, "Tax activation")
    if on_date is None:
        raise BadRequestException("Pass ?date= (the activation's legal date to evaluate); it is never assumed.")
    return svc.effective_state(row, on_date)


# ── Tax codes and product classification ─────────────────────────────────

@router.get("/tax-codes", summary="Published platform tax codes")
def list_tax_codes(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    code_set = active_code_set(db)
    if code_set is None:
        return {"code_set": None, "items": []}
    return {"code_set": {"id": code_set.id, "code": code_set.code, "version": code_set.version},
            "items": [view_tax_code(c) for c in code_set.codes]}


@router.get("/product-classifications", summary="Product tax classifications and history")
def list_classifications(
    product_id: Optional[int] = Query(None),
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
):
    from app.modules.billing.models import Product

    rows, next_cursor = paginate(ClassificationService(db).list_classifications(organization_id, product_id), page)
    names = {p.id: p.name for p in db.query(Product).filter(
        Product.organization_id == organization_id, Product.id.in_([c.product_id for c in rows] or [-1]))}
    return {"items": [{**view_classification(c), "product_name": names.get(c.product_id)} for c in rows],
            "next_cursor": next_cursor}


@router.post("/product-classifications", status_code=status.HTTP_201_CREATED, summary="Propose a classification",
             dependencies=[Depends(get_current_billing_admin)])
def propose_classification(data: ClassificationCreate, db: Session = Depends(get_db),
                           organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_classification(ClassificationService(db).propose(organization_id, current_user.id, **data.model_dump()))


@router.post("/product-classifications/impact-preview", summary="Draft invoices and open quotes a change affects")
def classification_impact_preview(data: ImpactPreviewRequest, db: Session = Depends(get_db),
                                  organization_id: int = Depends(get_organization_id)):
    return ClassificationService(db).impact_preview(organization_id, data.product_ids)


@router.post("/product-classifications/{classification_id}/approve", summary="Approve a classification (different user)",
             dependencies=[Depends(get_current_finance_approver)])
def approve_classification(classification_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                           organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_classification(ClassificationService(db).decide(
        organization_id, current_user.id, classification_id, approve=True, reason=data.reason))


@router.post("/product-classifications/{classification_id}/reject", summary="Reject a classification",
             dependencies=[Depends(get_current_finance_approver)])
def reject_classification(classification_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                          organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_classification(ClassificationService(db).decide(
        organization_id, current_user.id, classification_id, approve=False, reason=data.reason))


@router.post("/product-classifications/{classification_id}/withdraw", summary="Withdraw a proposed classification",
             dependencies=[Depends(get_current_billing_admin)])
def withdraw_classification(classification_id: int, db: Session = Depends(get_db),
                            organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_classification(TenantTaxService(db).withdraw(
        ProductTaxClassification, "Product tax classification", organization_id, current_user.id, classification_id))


def _register_obligation_evidence_routes():
    from app.modules.tax.tenant_tax_service import view_legal_basis, view_registration

    _evidence_routes("registration", "registrations", view_registration)
    _evidence_routes("legal_basis", "legal-bases", view_legal_basis)


_register_obligation_evidence_routes()


@router.get("/evidence-bundles/{kind}/{record_id}",
            summary="Audit-evidence bundle for a registration, legal basis, activation, classification or regime change")
def tenant_evidence_bundle(kind: str, record_id: int, format: str = Query("json", pattern="^(json|html)$"),
                           db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                           current_user=Depends(get_tax_evidence_reader)):
    """Phase 5c (gate 06): the record, its evidence hashes, approvals and
    every state change, sealed with its own SHA-256 and audited."""
    from fastapi.responses import HTMLResponse

    from app.modules.tax.evidence_bundle import render_html, tenant_bundle

    bundle = tenant_bundle(db, organization_id, current_user, kind, record_id)
    if format == "html":
        return HTMLResponse(render_html(bundle), headers={"Cache-Control": "no-store", "X-Bundle-SHA256": bundle["bundle_sha256"]})
    return bundle


# ── Phase 7 PR 1: shadow compare (entity stays LEGACY_MANUAL) ──

@router.get("/shadow/enrolments", summary="Shadow enrolments (any tenant tax role)")
def list_shadow_enrolments(seller_entity_id: Optional[int] = Query(None), page: PageParams = Depends(),
                           db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.shadow_service import ShadowEnrolmentService, exit_signal, view_enrolment

    rows, next_cursor = paginate(ShadowEnrolmentService(db).list(organization_id, seller_entity_id), page)
    return {"items": [{**view_enrolment(r), "exit_signal": exit_signal(db, r) if r.approved_at else None}
                      for r in rows], "next_cursor": next_cursor}


@router.post("/shadow/enrolments", status_code=status.HTTP_201_CREATED,
             summary="Propose shadowing an entity (org admin; a different finance approver approves)",
             dependencies=[Depends(get_current_org_admin)])
def propose_shadow(data: ShadowEnrolRequest, db: Session = Depends(get_db),
                   organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax.shadow_service import ShadowEnrolmentService, view_enrolment

    return view_enrolment(ShadowEnrolmentService(db).propose(organization_id, current_user.id, data.seller_entity_id,
                                                             data.reason))


def _shadow_action(action: str):
    def handler(enrolment_id: int, data: Optional[DecisionRequest] = None, db: Session = Depends(get_db),
                organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
        from app.modules.tax.shadow_service import ShadowEnrolmentService, view_enrolment

        svc, reason = ShadowEnrolmentService(db), (data.reason if data else None)
        if action in ("approve", "reject"):
            row = svc.decide(organization_id, current_user.id, enrolment_id, approve=action == "approve", reason=reason)
        elif action == "withdraw":
            row = svc.withdraw(organization_id, current_user.id, enrolment_id)
        else:
            row = svc.end(organization_id, current_user.id, enrolment_id, reason)
        return view_enrolment(row)
    return handler


for _action, _dep, _summary in (
    ("approve", get_current_finance_approver, "Approve shadowing (a different user)"),
    ("reject", get_current_finance_approver, "Reject shadowing"),
    ("withdraw", get_current_org_admin, "Withdraw a shadow proposal"),
    ("end", get_current_org_admin, "End shadowing"),
):
    router.add_api_route(f"/shadow/enrolments/{{enrolment_id}}/{_action}", _shadow_action(_action), methods=["POST"],
                         dependencies=[Depends(_dep)], summary=_summary)


@router.get("/shadow/summary", summary="Shadow summary: match rate, differences by cause, would-be blocks, exit signal")
def shadow_summary(seller_entity_id: Optional[int] = Query(None), db: Session = Depends(get_db),
                   organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.shadow_service import exit_threshold, summary

    return {**summary(db, organization_id, seller_entity_id), "exit_threshold": exit_threshold(db)}


SHADOW_CSV_COLUMNS = ("invoice_number", "issue_date", "currency", "outcome", "cause", "legacy_tax", "shadow_tax",
                      "tax_difference", "pack_code", "pack_version", "reason")


@router.get("/shadow/comparisons", summary="Shadow comparisons (drill-down; format=csv to export)")
def list_shadow_comparisons(seller_entity_id: Optional[int] = Query(None),
                            outcome: Optional[str] = Query(None, max_length=30),
                            cause: Optional[str] = Query(None, max_length=60),
                            format: str = Query("json", pattern="^(json|csv)$"),
                            page: PageParams = Depends(), db: Session = Depends(get_db),
                            organization_id: int = Depends(get_organization_id),
                            current_user=Depends(get_current_user)):
    from app.modules.tax.shadow_models import TaxShadowComparison
    from app.modules.tax.shadow_service import view_comparison

    q = db.query(TaxShadowComparison).filter(TaxShadowComparison.organization_id == organization_id)
    if seller_entity_id:
        q = q.filter(TaxShadowComparison.seller_entity_id == seller_entity_id)
    if outcome:
        q = q.filter(TaxShadowComparison.outcome == outcome.upper())
    if cause:
        q = q.filter(TaxShadowComparison.cause == cause.upper())
    rows = q.order_by(TaxShadowComparison.id.desc()).all()
    if format == "csv":
        report = {"invoices": [view_comparison(r) for r in rows]}
        REPORT_CSV_COLUMNS["shadow-comparisons"] = SHADOW_CSV_COLUMNS
        return _report_response(db, organization_id, current_user, "shadow-comparisons", report, "csv")
    rows, next_cursor = paginate(rows, page)
    return {"items": [view_comparison(r) for r in rows], "next_cursor": next_cursor}


@router.get("/shadow/comparisons/{comparison_id}", summary="One shadow comparison, per line and component")
def get_shadow_comparison(comparison_id: int, db: Session = Depends(get_db),
                          organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.shadow_models import TaxShadowComparison
    from app.modules.tax.shadow_service import view_comparison

    row = db.query(TaxShadowComparison).filter(TaxShadowComparison.id == comparison_id,
                                               TaxShadowComparison.organization_id == organization_id).first()
    if row is None:
        raise NotFoundException("Shadow comparison", comparison_id)
    return view_comparison(row, detail=True)


@router.get("/mfa/users", summary="Who in this organization is enrolled in MFA (org admins)",
            dependencies=[Depends(get_current_org_admin)])
def tenant_mfa_users(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.auth.mfa_service import tenant_mfa_overview

    return {"items": tenant_mfa_overview(db, organization_id)}


@router.post("/mfa/users/{user_id}/reset-request", summary="Ask to reset a user's MFA (a second org admin approves)",
             dependencies=[Depends(get_current_org_admin)])
def tenant_mfa_reset_request(user_id: int, data: ReasonRequest, db: Session = Depends(get_db),
                             _org: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.auth.mfa_service import request_tenant_mfa_reset

    return request_tenant_mfa_reset(db, current_user, user_id, data.reason)


@router.post("/mfa/users/{user_id}/reset-approve", summary="Approve a user's MFA reset (a different org admin)",
             dependencies=[Depends(get_current_org_admin)])
def tenant_mfa_reset_approve(user_id: int, request: Request, db: Session = Depends(get_db),
                             _org: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.auth.mfa_service import approve_tenant_mfa_reset, request_ip

    return approve_tenant_mfa_reset(db, current_user, user_id, ip=request_ip(request))


@router.post("/mfa/users/{user_id}/reset-cancel", summary="Cancel a pending MFA reset",
             dependencies=[Depends(get_current_org_admin)])
def tenant_mfa_reset_cancel(user_id: int, db: Session = Depends(get_db), _org: int = Depends(get_organization_id),
                            current_user=Depends(get_current_user)):
    from app.modules.auth.mfa_service import cancel_tenant_mfa_reset

    return cancel_tenant_mfa_reset(db, current_user, user_id)


@router.get("/people", summary="Names of this organization's users (for tax screens)")
def tenant_people(page: PageParams = Depends(), db: Session = Depends(get_db),
                  organization_id: int = Depends(get_organization_id)):
    """Phase 5b: the caller's own organization only; id, name and role. No
    email, no platform users, no other tenants."""
    from app.modules.auth.models import User

    rows = db.query(User).filter(User.organization_id == organization_id).order_by(User.id).all()
    rows, next_cursor = paginate(rows, page)
    return {"items": [{"id": u.id, "name": f"{u.first_name or ''} {u.last_name or ''}".strip() or f"User {u.id}",
                       "role": getattr(u.role, "name", str(u.role)), "active": bool(u.is_active)} for u in rows],
            "next_cursor": next_cursor}


# ── Customer tax evidence ───────────────────────────────────────────────

@router.get("/customers/{customer_id}/tax-evidence", summary="Buyer tax evidence")
def customer_tax_evidence(customer_id: int, include_history: bool = Query(False), db: Session = Depends(get_db),
                          organization_id: int = Depends(get_organization_id)):
    return BuyerEvidenceService(db).evidence(organization_id, customer_id, include_history)


@router.post("/customers/{customer_id}/tax-addresses", status_code=status.HTTP_201_CREATED,
             summary="Record a structured tax address", dependencies=[Depends(get_current_billing_admin)])
def record_tax_address(customer_id: int, data: TaxAddressCreate, db: Session = Depends(get_db),
                       organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_address(BuyerEvidenceService(db).record_address(
        organization_id, current_user.id, customer_id, **data.model_dump()))


@router.post("/customers/{customer_id}/tax-addresses/{address_id}/resolve", status_code=status.HTTP_201_CREATED,
             summary="Resolve a US tax address to its tax districts (Phase 4c)",
             dependencies=[Depends(get_current_billing_admin)])
def resolve_tax_address(customer_id: int, address_id: int, db: Session = Depends(get_db),
                        organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax.address_resolver import resolve_address, view_resolution

    return view_resolution(resolve_address(db, organization_id, current_user.id, address_id, customer_id=customer_id))


# ── Manual address resolution (Phase 4d): two people and evidence ──

@router.get("/manual-resolutions", summary="Manual address resolutions (proposals and decisions)")
def list_manual_resolutions(address_id: Optional[int] = Query(None), page: PageParams = Depends(),
                            db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.address_resolver import ManualResolutionService, view_manual_resolution

    rows, next_cursor = paginate(ManualResolutionService(db).list(organization_id, address_id), page)
    return {"items": [view_manual_resolution(r) for r in rows], "next_cursor": next_cursor}


@router.post("/customers/{customer_id}/tax-addresses/{address_id}/manual-resolutions",
             status_code=status.HTTP_201_CREATED, dependencies=[Depends(get_current_billing_admin)],
             summary="Propose the districts for an address the resolver couldn't place")
def propose_manual_resolution(customer_id: int, address_id: int, data: ManualResolutionCreate,
                              db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                              current_user=Depends(get_current_user)):
    from app.modules.tax.address_resolver import ManualResolutionService, view_manual_resolution

    return view_manual_resolution(ManualResolutionService(db).propose(
        organization_id, current_user.id, customer_id, address_id, jurisdiction_codes=data.jurisdiction_codes,
        reason=data.reason))


@router.post("/manual-resolutions/{request_id}/evidence", dependencies=[Depends(get_current_billing_admin)],
             summary="Attach the evidence document once (PDF, PNG or JPEG)")
async def attach_manual_resolution_evidence(request_id: int, file: UploadFile = File(...),
                                            sha256: Optional[str] = Form(None, max_length=64),
                                            db: Session = Depends(get_db),
                                            organization_id: int = Depends(get_organization_id),
                                            current_user=Depends(get_current_user)):
    from app.config import settings
    from app.modules.tax.address_resolver import ManualResolutionService, view_manual_resolution

    content = await file.read(settings.TAX_EVIDENCE_MAX_BYTES + 1)
    return view_manual_resolution(ManualResolutionService(db).attach_evidence(
        organization_id, current_user.id, request_id, content=content, media_type=file.content_type or "",
        filename=file.filename, expected_sha256=sha256))


@router.get("/manual-resolutions/{request_id}/evidence", summary="Download a manual resolution's evidence",
            dependencies=[Depends(get_tax_evidence_reader)])
def download_manual_resolution_evidence(request_id: int, db: Session = Depends(get_db),
                                        organization_id: int = Depends(get_organization_id)):
    from fastapi.responses import Response

    from app.modules.tax.address_resolver import ManualResolutionService

    stored = ManualResolutionService(db).evidence(organization_id, request_id)
    return Response(content=stored.content, media_type=stored.media_type,
                    headers={"X-Content-SHA256": stored.sha256, "Cache-Control": "no-store",
                             "Content-Disposition": f'attachment; filename="manual-resolution-{request_id}"'})


def _decide_manual_resolution(approve: bool):
    def handler(request_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
        from app.modules.tax.address_resolver import ManualResolutionService, view_manual_resolution

        return view_manual_resolution(ManualResolutionService(db).decide(
            organization_id, current_user.id, request_id, approve=approve, reason=data.reason))
    return handler


router.add_api_route("/manual-resolutions/{request_id}/approve", _decide_manual_resolution(True), methods=["POST"],
                     dependencies=[Depends(get_current_finance_approver)],
                     summary="Approve a manual resolution (different user)")
router.add_api_route("/manual-resolutions/{request_id}/reject", _decide_manual_resolution(False), methods=["POST"],
                     dependencies=[Depends(get_current_finance_approver)], summary="Reject a manual resolution")


@router.post("/manual-resolutions/{request_id}/withdraw", dependencies=[Depends(get_current_billing_admin)],
             summary="Withdraw a proposed manual resolution")
def withdraw_manual_resolution(request_id: int, db: Session = Depends(get_db),
                               organization_id: int = Depends(get_organization_id),
                               current_user=Depends(get_current_user)):
    from app.modules.tax.address_resolver import ManualResolutionService, view_manual_resolution

    return view_manual_resolution(ManualResolutionService(db).withdraw(organization_id, current_user.id, request_id))


@router.post("/customers/{customer_id}/tax-ids", status_code=status.HTTP_201_CREATED,
             summary="Record a buyer tax ID (stored exactly as given)", dependencies=[Depends(get_current_billing_admin)])
def add_customer_tax_id(customer_id: int, data: TaxIdCreate, db: Session = Depends(get_db),
                        organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_tax_id(BuyerEvidenceService(db).add_tax_id(organization_id, current_user.id, customer_id, **data.model_dump()))


@router.post("/tax-ids/{tax_id_id}/verification", summary="Record a tax ID verification result",
             dependencies=[Depends(get_current_billing_admin)])
def record_tax_id_verification(tax_id_id: int, data: TaxIdVerification, db: Session = Depends(get_db),
                               organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_tax_id(BuyerEvidenceService(db).record_verification(
        organization_id, current_user.id, tax_id_id, **data.model_dump()))


@router.post("/tax-ids/{tax_id_id}/verify", summary="Look the tax ID up with the authority (HMRC VAT / ABN Lookup; flags default OFF)",
             dependencies=[Depends(get_current_billing_admin)])
def verify_tax_id_with_authority(tax_id_id: int, db: Session = Depends(get_db),
                                 organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax.verification_runner import verify_tax_id

    return verify_tax_id(db, organization_id, current_user.id, tax_id_id)


@router.post("/tax-ids/{tax_id_id}/retire", summary="Retire a buyer tax ID",
             dependencies=[Depends(get_current_billing_admin)])
def retire_tax_id(tax_id_id: int, db: Session = Depends(get_db),
                  organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_tax_id(BuyerEvidenceService(db).retire_tax_id(organization_id, current_user.id, tax_id_id))


@router.post("/customers/{customer_id}/exemption-certificates", status_code=status.HTTP_201_CREATED,
             summary="Record an exemption certificate", dependencies=[Depends(get_current_billing_admin)])
def add_exemption_certificate(customer_id: int, data: CertificateCreate, db: Session = Depends(get_db),
                              organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_certificate(BuyerEvidenceService(db).add_certificate(
        organization_id, current_user.id, customer_id, **data.model_dump()))


@router.post("/exemption-certificates/{certificate_id}/revoke", summary="Revoke an exemption certificate",
             dependencies=[Depends(get_current_billing_admin)])
def revoke_exemption_certificate(certificate_id: int, db: Session = Depends(get_db),
                                 organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_certificate(BuyerEvidenceService(db).revoke_certificate(organization_id, current_user.id, certificate_id))


# ── Review items (T14) and tax context ──────────────────────────────────

@router.get("/review-items", summary="Tax evidence review queue")
def list_review_items(include_resolved: bool = Query(False),
                      kind: Optional[str] = Query(None, max_length=300,
                                                  description="Phase 8 PR 6: comma-separated kinds to filter by"),
                      page: PageParams = Depends(),
                      db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    items = TaxReviewService(db).list_items(organization_id, None if include_resolved else ReviewItemStatus.OPEN)
    if kind:
        wanted = {k.strip().upper() for k in kind.split(",") if k.strip()}
        items = [i for i in items if getattr(i.kind, "name", i.kind) in wanted]
    rows, next_cursor = paginate(items, page)
    return {"items": [view_review_item(i) for i in rows], "next_cursor": next_cursor}


@router.post("/review-items/{item_id}/resolve", summary="Resolve a review item",
             dependencies=[Depends(get_current_billing_admin)])
def resolve_review_item(item_id: int, db: Session = Depends(get_db),
                        organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    return view_review_item(TaxReviewService(db).resolve(organization_id, current_user.id, item_id))


@router.get("/context/{document_type}/{document_id}", summary="Assemble the tax context for a draft (read-only)")
def get_tax_context(document_type: str, document_id: int, db: Session = Depends(get_db),
                    organization_id: int = Depends(get_organization_id)):
    if document_type not in DOCUMENT_TYPES:
        raise BadRequestException(f"document_type must be one of {', '.join(DOCUMENT_TYPES)}.")
    return build_tax_context(db, organization_id, document_type, document_id)


# ═════════════════════════════════════════════════════════════════════════
# Phase 3a — governed quotes, governed credit notes, findings reports
# ═════════════════════════════════════════════════════════════════════════

def require_tax_report_role(current_user=Depends(get_current_user)):
    """Findings reports: the tenant's own admins and finance approvers."""
    role = getattr(current_user.role, "value", current_user.role)
    if role not in ("org_admin", "finance_approver"):
        raise ForbiddenException("Tax findings reports are available to organization admins and finance approvers.")
    return current_user


# ── Phase 7 PR 4: targeted remediation (preview by default; two people) ──

@router.get("/remediation/overcollection/preview",
            summary="Corrective credit notes that would refund legacy over-collected tax (changes nothing)")
def remediation_overcollection_preview(db: Session = Depends(get_db),
                                       organization_id: int = Depends(get_organization_id),
                                       _user=Depends(require_tax_report_role)):
    from app.modules.tax.remediation_service import overcollection_preview

    return overcollection_preview(db, organization_id)


@router.get("/remediation/duplicates/preview",
            summary="Duplicate legacy tax rows that would be removed, and the effect on totals (changes nothing)")
def remediation_duplicates_preview(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                                   _user=Depends(require_tax_report_role)):
    from app.modules.tax.remediation_service import duplicates_preview

    return duplicates_preview(db, organization_id)


@router.get("/remediation/batches", summary="Remediation batches")
def list_remediation_batches(page: PageParams = Depends(), db: Session = Depends(get_db),
                             organization_id: int = Depends(get_organization_id),
                             _user=Depends(require_tax_report_role)):
    from app.modules.tax.remediation_service import RemediationService, view_batch

    rows, next_cursor = paginate(RemediationService(db).list(organization_id), page)
    return {"items": [view_batch(r) for r in rows], "next_cursor": next_cursor}


@router.post("/remediation/batches", status_code=status.HTTP_201_CREATED,
             summary="Propose a capped remediation batch (org admin; a different finance approver executes it)",
             dependencies=[Depends(get_current_org_admin)])
def propose_remediation_batch(data: RemediationBatchRequest, db: Session = Depends(get_db),
                              organization_id: int = Depends(get_organization_id),
                              current_user=Depends(get_current_user)):
    from app.modules.tax.remediation_service import RemediationService, view_batch

    return view_batch(RemediationService(db).propose(organization_id, current_user.id, data.kind, data.invoice_ids,
                                                     data.reason))


def _remediation_action(action: str):
    def handler(batch_id: int, data: Optional[DecisionRequest] = None, db: Session = Depends(get_db),
                organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
        from app.modules.tax.remediation_service import RemediationService, view_batch

        svc, reason = RemediationService(db), (data.reason if data else None)
        if action in ("approve", "reject"):
            row = svc.decide(organization_id, current_user.id, batch_id, approve=action == "approve", reason=reason)
        elif action == "withdraw":
            row = svc.withdraw(organization_id, current_user.id, batch_id)
        else:
            row = svc.reverse(organization_id, current_user.id, batch_id, reason or "")
        return view_batch(row)
    return handler


for _action, _dep, _summary in (
    ("approve", get_current_finance_approver, "Approve and execute a remediation batch (a different user)"),
    ("reject", get_current_finance_approver, "Reject a remediation batch"),
    ("withdraw", get_current_org_admin, "Withdraw a proposed remediation batch"),
    ("reverse", get_current_org_admin, "Reverse a duplicate-row batch from its archive"),
):
    router.add_api_route(f"/remediation/batches/{{batch_id}}/{_action}", _remediation_action(_action),
                         methods=["POST"], dependencies=[Depends(_dep)], summary=_summary)


# ── Phase 8 PR 4: retroactive analysis (tenant-private report) ──────────

def _retro_counts(rows) -> dict:
    by_status, per_currency = {}, {}
    for r in rows:
        by_status[r.status] = by_status.get(r.status, 0) + 1
        if r.status == "COMPARED":
            cur = per_currency.setdefault(r.currency or "?", {"net": Decimal("0"), "over": Decimal("0"),
                                                              "under": Decimal("0")})
            cur["net"] += r.difference or 0
            cur["over" if (r.difference or 0) > 0 else "under"] += abs(r.difference or 0)
    return {"by_status": by_status, "per_currency": per_currency}


@router.get("/retro-analyses", summary="Retroactive analyses of this organization's issued invoices")
def tenant_retro_analyses(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                          current_user=Depends(require_tax_report_role)):
    from app.modules.tax.retro_models import TaxRetroAnalysis, TaxRetroResult
    from app.modules.tax.retro_service import remediation_allowed

    rows = db.query(TaxRetroResult).filter(TaxRetroResult.organization_id == organization_id).all()
    grouped = {}
    for r in rows:
        grouped.setdefault(r.analysis_id, []).append(r)
    items = []
    for analysis_id in sorted(grouped, reverse=True):
        a = db.get(TaxRetroAnalysis, analysis_id)
        items.append({"id": a.id, "trigger_kind": a.trigger_kind, "basis_label": a.basis_label,
                      "range_from": a.range_from, "range_to": a.range_to, "status": a.status,
                      "finished_at": a.finished_at, "documents": len(grouped[analysis_id]),
                      **_retro_counts(grouped[analysis_id])})
    return {"items": items, "remediation_enabled": remediation_allowed(organization_id),
            "under_collection": "Report only: no debit notes or extra charges."}


@router.get("/retro-analyses/{analysis_id}/documents", summary="Per-document comparison (this organization)")
def tenant_retro_documents(analysis_id: int, format: str = Query("json", pattern="^(json|csv)$"),
                           page: PageParams = Depends(), db: Session = Depends(get_db),
                           organization_id: int = Depends(get_organization_id),
                           current_user=Depends(require_tax_report_role)):
    from app.modules.tax.retro_models import TaxRetroResult
    from app.modules.tax.retro_service import superseded_map, view_tenant_document

    rows = db.query(TaxRetroResult).filter(TaxRetroResult.organization_id == organization_id,
                                           TaxRetroResult.analysis_id == analysis_id).order_by(TaxRetroResult.id).all()
    if not rows:
        raise NotFoundException("Retroactive analysis", analysis_id)
    latest = superseded_map(db, organization_id, [r.quote_id for r in rows])

    def view(r):
        newer = latest.get(r.quote_id)
        return view_tenant_document(r, newer if newer and newer != r.analysis_id and newer > r.analysis_id else None)

    if format == "csv":
        report = {"invoices": [{**view(r), "superseded_by": view(r)["superseded_by"]} for r in rows]}
        return _report_response(db, organization_id, current_user, "retro-analysis", report, "csv")
    items, next_cursor = paginate(rows, page)
    return {"items": [view(r) for r in items], "next_cursor": next_cursor}


@router.post("/quotes", status_code=status.HTTP_201_CREATED, summary="Request a governed tax quote for a draft",
             dependencies=[Depends(get_current_billing_admin)])
def create_tax_quote(
    data: QuoteCreate,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key", max_length=255),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    quote = TaxDeterminationService(db).create_quote(
        organization_id, current_user.id, data.document_type, data.document_id, idempotency_key=idempotency_key)
    return view_quote(quote)


class ProductIds(_PydBase):
    product_ids: list[int] = Field(..., min_length=1, max_length=200)


class ProductCode(_PydBase):
    product_id: int
    tax_code_id: int


class ProductCodes(_PydBase):
    items: list[ProductCode] = Field(..., min_length=1, max_length=200)


class EstimateLine(_PydBase):
    product_id: Optional[int] = None
    quantity: Decimal = Field(..., ge=0, max_digits=15)
    unit_price: Decimal = Field(..., ge=0, max_digits=20)
    original_amount: Optional[Decimal] = Field(None, ge=0, max_digits=20)
    exchange_rate: Optional[Decimal] = Field(None, gt=0, max_digits=24)
    discount_percentage: Decimal = Field(Decimal("0"), ge=0, le=100)
    is_tax_inclusive: bool = False
    resolved_price_type: Optional[str] = Field(None, max_length=30)


class EstimateRequest(_PydBase):
    customer_id: int
    seller_entity_id: Optional[int] = None
    currency: str = Field(..., min_length=3, max_length=3)
    tax_date: date
    discount_percentage: Decimal = Field(Decimal("0"), ge=0, le=100)
    shipping_amount: Decimal = Field(Decimal("0"), max_digits=18)
    round_off: Decimal = Field(Decimal("0"), max_digits=18)
    items: list[EstimateLine] = Field(..., min_length=1, max_length=500)


@router.get("/invoices/help", summary="Before the lines are typed: the invoice series and a warning when the customer's country has no "
            "active market (item 249)", dependencies=[Depends(get_current_billing_admin)])
def invoice_help_before_lines(customer_id: int, seller_entity_id: Optional[int] = None, db: Session = Depends(get_db),
                              organization_id: int = Depends(get_organization_id)):
    from app.modules.tax import invoice_help

    return invoice_help.before_lines(db, organization_id, customer_id, seller_entity_id)


@router.get("/first-invoice", summary="The first invoice of each company that moved to automatic tax, step by step (item 251)",
            dependencies=[Depends(get_current_billing_admin)])
def first_invoice_steps(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax import invoice_help

    return {"items": invoice_help.first_invoice(db, organization_id)}


@router.post("/first-invoice/{invoice_id}/pdf-checked", summary="I looked at the PDF of this invoice (item 251)",
             dependencies=[Depends(get_current_billing_admin)])
def first_invoice_pdf_checked(invoice_id: int, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                              current_user=Depends(get_current_user)):
    from app.modules.tax import invoice_help

    return invoice_help.confirm_pdf(db, organization_id, current_user, invoice_id)


@router.get("/issuing-company", summary="Which company new invoices use, and customers still billed by the default one (item 255)")
def issuing_company_explained(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax import invoice_help

    return invoice_help.issuing(db, organization_id)


@router.get("/known-towns", summary="Towns this organization already saved (item 265)")
def tax_known_towns(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    """Item 265: the towns this organization already saved, by country and postcode. Its own records only."""
    from app.modules.tax import country_setup

    return country_setup.all_known_towns(db, organization_id)


class CustomerIds(_PydBase):
    customer_ids: list[int] = Field(..., min_length=1, max_length=200)


@router.post("/customers/use-old-country", summary="Use the country of the old address for customers imported without one (item 274). "
             "The person confirmed the list", dependencies=[Depends(get_current_billing_admin)])
def customers_use_old_country(data: CustomerIds, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                              current_user=Depends(get_current_user)):
    from app.modules.tax import import_columns

    return import_columns.use_old_country(db, organization_id, current_user.id, data.customer_ids)


@router.post("/products/suggest-tax-codes", summary="Suggested tax codes for the selected products (nothing is stored, item 247)",
             dependencies=[Depends(get_current_billing_admin)])
def suggest_product_tax_codes(data: ProductIds, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax import product_tax_codes

    return product_tax_codes.suggest(db, organization_id, data.product_ids)


@router.post("/products/tax-codes", summary="Send the accepted tax codes to the Finance Approver as one request (item 247)",
             dependencies=[Depends(get_current_billing_admin)])
def propose_product_tax_codes(data: ProductCodes, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                              current_user=Depends(get_current_user)):
    from app.modules.tax import product_tax_codes

    return product_tax_codes.propose(db, organization_id, current_user.id, [i.model_dump() for i in data.items])


@router.post("/invoices/estimate", summary="The governed tax an unsaved invoice would get (nothing is stored)",
             dependencies=[Depends(get_current_billing_admin)])
def estimate_unsaved_invoice_tax(
    data: EstimateRequest,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
):
    """For the invoice wizard (items 85 and 86). An estimate only: the invoice is worked out again when it is saved. Same
    permission as POST /quotes. A manual-tax seller answers "not_governed"."""
    from app.modules.tax.estimate import estimate_invoice_tax

    try:
        return estimate_invoice_tax(db, organization_id, **data.model_dump())
    finally:
        db.rollback()


@router.post("/invoices/{invoice_id}/ensure-quote", summary="Work out governed tax for a draft if it is not current",
             dependencies=[Depends(get_current_billing_admin)])
def ensure_invoice_tax_quote(
    invoice_id: int,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    """UK Part D, D2: called once after an invoice is saved. Same permission as POST /quotes. Nothing happens for a
    manual-tax seller or an issued invoice; a current result is returned as is; provider tax is never requested
    automatically (action "provider": use Re-quote)."""
    from app.modules.tax.auto_quote import ensure_current_quote

    result = ensure_current_quote(db, organization_id, current_user.id, invoice_id)
    quote = result["quote"]
    from app.modules.tax.enums import COMMITTABLE_QUOTE_STATUSES
    from app.modules.tax.issuance_gate import plain_next_steps

    held = quote is not None and quote.status not in COMMITTABLE_QUOTE_STATUSES
    return {"action": result["action"], "quote": view_quote(quote) if quote is not None else None,
            "freshness": result["freshness"], "next_steps": (plain_next_steps(quote) or None) if held else None}


class TaxPointPayment(_PydBase):
    payment_id: int
    line_id: Optional[int] = None
    amount: Decimal = Field(..., ge=0, max_digits=15, decimal_places=2)          # 0 = not for this invoice


class TaxPointCheck(_PydBase):
    payments: list[TaxPointPayment] = Field(default_factory=list, max_length=200)


class TaxPointConfirm(TaxPointCheck):
    basis: str = Field(..., min_length=64, max_length=64)


@router.post("/invoices/{invoice_id}/tax-point/check", summary="The suggested UK tax point with these payments (nothing is stored)",
             dependencies=[Depends(get_current_billing_admin)])
def check_uk_tax_point(invoice_id: int, data: TaxPointCheck, db: Session = Depends(get_db),
                       organization_id: int = Depends(get_organization_id)):
    from app.modules.billing.models import Invoice
    from app.modules.tax.uk_tax_point_confirm import for_screen

    invoice = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id).first()
    if invoice is None:
        raise NotFoundException("Invoice", invoice_id)
    return {"tax_point": for_screen(db, invoice, None, [p.model_dump() for p in data.payments])}


@router.post("/invoices/{invoice_id}/tax-point/confirm", summary="A person confirms the suggested UK tax point",
             dependencies=[Depends(get_current_billing_admin)])
def confirm_uk_tax_point(invoice_id: int, data: TaxPointConfirm, db: Session = Depends(get_db),
                         organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax import uk_tax_point_confirm

    return {"tax_point": uk_tax_point_confirm.confirm(db, organization_id, current_user.id, invoice_id, basis=data.basis,
                                                      payments=[p.model_dump() for p in data.payments])}


@router.post("/quotations/{quotation_id}/ensure-quote",
             summary="Work out governed VAT for a draft quotation if it is not current",
             dependencies=[Depends(get_current_billing_admin)])
def ensure_quotation_tax_quote(
    quotation_id: int,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
):
    """D-UKD-15: as /invoices/{id}/ensure-quote, for a quotation. Nothing happens for a manual-tax seller; a sent
    quotation is never worked out again (its latest result is returned for display)."""
    from app.modules.billing.models import Quotation
    from app.modules.tax.auto_quote import ensure_quotation_quote, tax_word
    from app.modules.tax.enums import COMMITTABLE_QUOTE_STATUSES
    from app.modules.tax.issuance_gate import plain_next_steps

    result = ensure_quotation_quote(db, organization_id, current_user.id, quotation_id)
    quote = result["quote"]
    held = quote is None or quote.status not in COMMITTABLE_QUOTE_STATUSES
    return {"action": result["action"], "quote": view_quote(quote) if quote is not None else None,
            "freshness": result["freshness"],
            "held": held and result["action"] != "not_governed",
            "tax_word": tax_word(db, db.query(Quotation.seller_entity_id).filter(
                Quotation.id == quotation_id, Quotation.organization_id == organization_id).scalar()),
            "next_steps": (plain_next_steps(quote).replace("this invoice", "this quotation") or None)
            if (held and quote is not None) else None}


@router.get("/quotes", summary="Governed tax quotes for a document")
def list_tax_quotes(
    document_type: str = Query(..., pattern="^(invoice|quote)$"),
    document_id: int = Query(...),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
):
    rows = db.query(TaxQuote).filter(TaxQuote.organization_id == organization_id,
                                     TaxQuote.document_type == document_type,
                                     TaxQuote.document_id == document_id).order_by(TaxQuote.id.desc()).all()
    return {"items": [view_quote(q) for q in rows]}


@router.get("/quotes/{quote_id}", summary="A governed tax quote, with components and explanation")
def get_tax_quote(quote_id: int, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    quote = db.query(TaxQuote).filter(TaxQuote.id == quote_id, TaxQuote.organization_id == organization_id).first()
    if quote is None:
        raise NotFoundException("Tax quote", quote_id)
    return view_quote(quote)


@router.get("/invoices/{invoice_id}/tax-summary",
            summary="Governed tax for the invoice editor: totals, components, sources, freshness, blocking reasons")
def invoice_tax_summary(invoice_id: int, db: Session = Depends(get_db),
                        organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.exception_service import TaxExceptionService

    return TaxExceptionService(db).invoice_tax_summary(organization_id, invoice_id)


@router.get("/exceptions", summary="Governed drafts that cannot be issued, with reason, owner and re-quote")
def list_tax_exceptions(limit: int = Query(200, ge=1, le=500),
                        cursor: Optional[str] = Query(None, max_length=512,
                                                      description="next_cursor of the previous page"),
                        db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    # Keeps its existing limit (drafts checked per page; default 200, max 500).
    from app.modules.tax.exception_service import TaxExceptionService

    return TaxExceptionService(db).list_exceptions(organization_id, limit=limit, after_invoice_id=decode_cursor(cursor))


@router.get("/invoices/{invoice_id}/credit-notes/creditable",
            summary="A governed invoice's lines, what is already credited, and its credit notes (with provider ADJUST state)",
            dependencies=[Depends(get_current_billing_admin)])
def governed_creditable(invoice_id: int, db: Session = Depends(get_db),
                        organization_id: int = Depends(get_organization_id)):
    return GovernedCreditService(db).creditable(organization_id, invoice_id)


@router.post("/invoices/{invoice_id}/credit-notes/preview",
             summary="Preview a governed credit note from the original snapshot (nothing is written)",
             dependencies=[Depends(get_current_billing_admin)])
def preview_governed_credit_note(invoice_id: int, data: GovernedCreditCreate, db: Session = Depends(get_db),
                                 organization_id: int = Depends(get_organization_id)):
    return GovernedCreditService(db).preview(organization_id, invoice_id, lines=[l.model_dump() for l in data.lines])


@router.post("/invoices/{invoice_id}/credit-notes", status_code=status.HTTP_201_CREATED,
             summary="Credit a governed invoice from its tax snapshot", dependencies=[Depends(get_current_billing_admin)])
def create_governed_credit_note(
    invoice_id: int,
    data: GovernedCreditCreate,
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_user),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
):
    from app.modules.billing.services import request_keys
    from app.modules.billing.services.credit_note_service import CreditNoteService
    from app.modules.billing.models import CreditNoteType

    try:
        note_type = CreditNoteType(data.credit_note_type.lower())
    except ValueError:
        raise BadRequestException(f"Unknown credit_note_type {data.credit_note_type!r}.")
    def answer(credit_note):
        return {"credit_note_id": credit_note.id, "credit_note_number": credit_note.credit_note_number,
                "status": credit_note.status.name, "subtotal": credit_note.subtotal,
                "tax_amount": credit_note.tax_amount, "total_amount": credit_note.total_amount,
                "tax_lines": view_credit_lines(db, credit_note.id)}

    user_id = current_user.id
    return request_keys.run(
        db, organization_id, user_id, request_keys.CREATE_CREDIT_NOTE, idempotency_key,
        {"invoice_id": invoice_id, **data.model_dump()},
        lambda: answer(GovernedCreditService(db).create(
            organization_id, user_id, invoice_id,
            lines=[l.model_dump() for l in data.lines], credit_note_type=note_type,
            reason=data.reason, issue_date=data.issue_date, customer_note=data.customer_note,
        )), reload=lambda note_id: answer(CreditNoteService(db).get_credit_note(note_id, organization_id)))


# ── ARCH-09-API (decided 9 Dec, pending CTO confirmation): commit / void / adjust as their own endpoints ──
# The existing billing routes keep working. These are the tax-API names for the same operations and share their code.

class InvoiceCommitRequest(_PydBase):
    """expected_revision is optional for now; a commit without it is counted and logged (see RELEASE notes)."""
    model_config = _PydConfig(extra="forbid")
    expected_revision: Optional[int] = Field(None, ge=1)
    quote_id: Optional[int] = Field(None, ge=1)


class InvoiceVoidRequest(_PydBase):
    model_config = _PydConfig(extra="forbid")
    reason: str = Field(..., min_length=3, max_length=2000)


class InvoiceAdjustRequest(_PydBase):
    """kind CREDIT issues a governed credit note; DEBIT a governed debit note. Both take their tax from the invoice's
    committed snapshot, exactly as POST .../credit-notes and .../debit-notes do."""
    model_config = _PydConfig(extra="forbid")
    kind: str = Field(..., pattern="^(CREDIT|DEBIT)$")
    lines: list[dict] = Field(..., min_length=1, max_length=500)
    reason: Optional[str] = Field(None, max_length=2000)
    credit_note_type: str = Field("partial_credit", max_length=30)
    issue_date: Optional[date] = None


@router.post("/invoices/{invoice_id}/commit",
             summary="Commit (issue) a quoted invoice: the tax figures are fixed from its committed quote",
             dependencies=[Depends(get_current_billing_admin), Depends(require_new_revenue_generation_allowed("billing"))])
def commit_governed_invoice(invoice_id: int, data: Optional[InvoiceCommitRequest] = None, db: Session = Depends(get_db),
                            organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user),
                            idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key", max_length=255)):
    from app.modules.billing.routers.invoice_router import commit_invoice

    from app.modules.billing.schemas import InvoiceResponse
    from fastapi.responses import Response as _Response

    result = commit_invoice(db, invoice_id, current_user, data.expected_revision if data is not None else None, via="tax",
                            quote_id=data.quote_id if data is not None else None, idempotency_key=idempotency_key)
    return result if isinstance(result, _Response) else InvoiceResponse.model_validate(result)


@router.post("/invoices/{invoice_id}/void", summary="Void an invoice (its number is never reused)",
             dependencies=[Depends(get_current_billing_admin)])
def void_governed_invoice(invoice_id: int, data: InvoiceVoidRequest, db: Session = Depends(get_db),
                          organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.billing.services import InvoiceService
    from app.modules.billing.schemas import InvoiceResponse

    invoice = InvoiceService(db).void_invoice(invoice_id=invoice_id, organization_id=organization_id,
                                              reason=data.reason, updated_by=current_user.id)
    return InvoiceResponse.model_validate(invoice)


@router.post("/invoices/{invoice_id}/adjust", status_code=status.HTTP_201_CREATED,
             summary="Adjust an issued invoice with a credit or debit note (tax from its snapshot)",
             dependencies=[Depends(get_current_billing_admin)])
def adjust_governed_invoice(invoice_id: int, data: InvoiceAdjustRequest, db: Session = Depends(get_db),
                            organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user),
                            idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key")):
    if data.kind == "CREDIT":
        return create_governed_credit_note(
            invoice_id, GovernedCreditCreate(lines=data.lines, credit_note_type=data.credit_note_type,
                                             reason=data.reason, issue_date=data.issue_date),
            db, organization_id, current_user, idempotency_key)
    from app.modules.tax.policy_schemas import GovernedDebitCreate

    if not data.reason:
        raise BadRequestException("A debit adjustment needs a reason.")
    from app.modules.tax.governed_debit_service import GovernedDebitService

    return _create_or_hold_debit(
        db, GovernedDebitService(db), organization_id, current_user, invoice_id,
        GovernedDebitCreate(lines=data.lines, reason=data.reason, issue_date=data.issue_date),
        "tax_adjustment.approval", "tax_adjustment")


REPORT_CSV_COLUMNS = {
    "legacy-discount-overcollection": ("invoice_number", "issue_date", "status", "currency", "discount_percentage",
                                       "document_discount", "subtotal", "tax_amount", "estimated_overcollected_tax"),
    "duplicate-tax-rows": ("invoice_number", "duplicate_rows"),
    # Phase 8 PR 4
    "retro-analysis": ("invoice_id", "status", "reason", "currency", "original_tax", "comparison_tax", "difference",
                       "direction", "basis_label", "superseded_by", "inputs_hash"),
}


def _csv_cell(value) -> str:
    """One CSV cell. A text cell starting with = + - @ (or a tab / CR) is
    prefixed with ' so a spreadsheet never runs it as a formula."""
    text = "" if value is None else str(getattr(value, "isoformat", lambda: value)())
    if text and text[0] in "=+-@\t\r" and not _is_number(text):
        return "'" + text
    return text


def _is_number(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


def _report_response(db: Session, organization_id: int, user, name: str, report: dict, format: str):
    """T10: the report as JSON, or its invoice rows as CSV (audited export)."""
    if format != "csv":
        return report
    import csv
    import io

    from fastapi.responses import Response

    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService

    columns = REPORT_CSV_COLUMNS[name]
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in report.get("invoices", []):
        writer.writerow([_csv_cell(row.get(c)) for c in columns])
    BillingAuditService(db).log_no_commit(organization_id, user.id, BillingAuditAction.EXPORT, "TaxFindingsReport",
                                          None, new_values={"report": name, "rows": len(report.get("invoices", []))})
    db.commit()
    return Response(content=buffer.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Cache-Control": "no-store",
                             "Content-Disposition": f'attachment; filename="tax-{name}.csv"'})


LIABILITY_CSV_COLUMNS = ["seller", "authority", "currency", "period", "documents", "tax_collected", "tax_credited",
                         "net_liability", "reporting_currency"]


def _default_range(date_from, date_to):
    from datetime import date as _date

    today = _date.today()
    return date_from or _date(today.year, 1, 1), date_to or today


@router.get("/reports/liabilities",
            summary="Tax liabilities by seller, authority, currency and period (a liability, never revenue)")
def tenant_tax_liabilities(
    date_from: Optional[date] = Query(None), date_to: Optional[date] = Query(None),
    format: str = Query("json", pattern="^(json|csv)$"),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(require_tax_report_role),
):
    from app.modules.tax import liability_report as lr

    start, end = _default_range(date_from, date_to)
    report = lr.liabilities(db, organization_id, start, end)
    if format != "csv":
        return report
    import csv
    import io

    from fastapi.responses import Response

    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(LIABILITY_CSV_COLUMNS)
    for row in report["rows"]:
        writer.writerow([_csv_cell(row.get(c)) for c in LIABILITY_CSV_COLUMNS])
    BillingAuditService(db).log_no_commit(organization_id, current_user.id, BillingAuditAction.EXPORT,
                                          "TaxLiabilityReport", None,
                                          new_values={"from": str(start), "to": str(end), "rows": len(report["rows"]),
                                                      "evidence_sha256": report["evidence_sha256"]})
    db.commit()
    return Response(content=buffer.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Cache-Control": "no-store", "X-Evidence-SHA256": report["evidence_sha256"],
                             "Content-Disposition": 'attachment; filename="tax-liabilities.csv"'})


@router.get("/reports/rule-history", summary="Rate versions actually applied on issued documents in a period")
def tenant_rule_history(
    date_from: Optional[date] = Query(None), date_to: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(require_tax_report_role),
):
    from app.modules.tax import liability_report as lr

    start, end = _default_range(date_from, date_to)
    return lr.rule_history(db, organization_id, start, end)


@router.get("/reports/held-invoices", summary="Invoices held for tax: governed seller, no tax determined yet (counts only)")
def tenant_held_invoices(
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(require_tax_report_role),
):
    from app.modules.tax import liability_report as lr

    return lr.held_invoices(db, organization_id)


@router.get("/reports/failed-calculations", summary="Failed tax calculation queue, grouped by reason with owner and severity")
def tenant_failed_calculations(
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(require_tax_report_role),
):
    from app.modules.tax import liability_report as lr

    return lr.failed_calculations(db, organization_id)


@router.get("/reports/legacy-discount-overcollection",
            summary="Estimated tax over-collected by legacy discount-after-tax (this organization)")
def tenant_overcollection_report(
    format: str = Query("json", pattern="^(json|csv)$"),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(require_tax_report_role),
):
    report = TaxFindingsReportService(db).tenant_overcollection(organization_id)
    return _report_response(db, organization_id, current_user, "legacy-discount-overcollection", report, format)


@router.get("/reports/duplicate-tax-rows", summary="Duplicate legacy tax snapshot rows (this organization)")
def tenant_duplicate_tax_rows(
    format: str = Query("json", pattern="^(json|csv)$"),
    db: Session = Depends(get_db),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(require_tax_report_role),
):
    report = TaxFindingsReportService(db).tenant_duplicates(organization_id)
    return _report_response(db, organization_id, current_user, "duplicate-tax-rows", report, format)



# ═════════════════════════════════════════════════════════════════════════
# Phase 4a-2 — provider connections, certificate evidence, provider
# transactions. Tenant-only (get_organization_id refuses platform tokens).
# ═════════════════════════════════════════════════════════════════════════

@router.get("/providers", summary="Tax providers Zoiko can connect to (names and environments; no URLs)")
def list_tax_providers(_org: int = Depends(get_organization_id)):
    """The code-defined provider registry. Endpoints are never returned and
    never accepted: a connection names a provider and an environment only."""
    from app.modules.tax.provider_contract import PROVIDER_REGISTRY

    return {"items": [{"name": name, "environments": sorted(e for e, url in d.endpoints.items()
                                                            if url and url.startswith("https://"))}
                      for name, d in sorted(PROVIDER_REGISTRY.items())]}


@router.get("/provider-connections", summary="Provider connections (credentials never returned)")
def list_provider_connections(seller_entity_id: Optional[int] = Query(None), page: PageParams = Depends(),
                              db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.connection_service import ProviderConnectionService, view_connection

    rows, next_cursor = paginate(ProviderConnectionService(db).list(organization_id, seller_entity_id), page)
    return {"items": [view_connection(r) for r in rows], "next_cursor": next_cursor}


@router.get("/provider-connections/{connection_id}", summary="A provider connection")
def get_provider_connection(connection_id: int, db: Session = Depends(get_db),
                            organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.connection_service import ProviderConnectionService, view_connection

    return view_connection(ProviderConnectionService(db).get(organization_id, connection_id))


@router.post("/provider-connections", status_code=status.HTTP_201_CREATED,
             summary="Propose a provider connection (endpoint from the allowlist; no URL accepted)",
             dependencies=[Depends(get_current_billing_admin)])
def propose_provider_connection(data: ProviderConnectionCreate, db: Session = Depends(get_db),
                                organization_id: int = Depends(get_organization_id),
                                current_user=Depends(get_current_user)):
    from app.modules.tax.connection_service import ProviderConnectionService, view_connection
    from app.modules.tax.enums import ProviderEnvironment
    from app.modules.tax.provider_contract import ProviderMode

    return view_connection(ProviderConnectionService(db).propose(
        organization_id, current_user.id, seller_entity_id=data.seller_entity_id, provider_name=data.provider_name,
        environment=ProviderEnvironment[data.environment], mode=ProviderMode[data.mode]))


def _connection_action(action: str):
    def handler(connection_id: int, data: Optional[DecisionRequest] = None, db: Session = Depends(get_db),
                organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
        from app.modules.tax.connection_service import ProviderConnectionService, view_connection

        svc, reason = ProviderConnectionService(db), (data.reason if data else None)
        if action in ("approve", "reject"):
            row = svc.decide(organization_id, current_user.id, connection_id, approve=action == "approve", reason=reason)
        elif action == "withdraw":
            row = svc.withdraw(organization_id, current_user.id, connection_id)
        elif action == "resume":
            row = svc.request_resume(organization_id, current_user.id, connection_id)
        elif action in ("resume-approve", "resume-reject"):
            row = svc.decide_resume(organization_id, current_user.id, connection_id,
                                    approve=action == "resume-approve", reason=reason)
        else:
            row = svc.test_connection(organization_id, current_user.id, connection_id)
        return view_connection(row)
    return handler


for _action, _dep, _summary in (
    ("approve", get_current_finance_approver, "Approve a provider connection (different user)"),
    ("reject", get_current_finance_approver, "Reject a provider connection"),
    ("withdraw", get_current_billing_admin, "Withdraw a proposed provider connection"),
    ("resume", get_current_billing_admin, "Ask to resume a suspended connection (new credentials set)"),
    ("resume-approve", get_current_finance_approver, "Approve resuming a connection (different user)"),
    ("resume-reject", get_current_finance_approver, "Reject resuming a connection"),
    ("test", get_current_billing_admin, "Test the connection (allowlisted endpoint only)"),
):
    router.add_api_route(f"/provider-connections/{{connection_id}}/{_action}", _connection_action(_action),
                         methods=["POST"], dependencies=[Depends(_dep)], summary=_summary)


@router.post("/provider-connections/{connection_id}/mode-change",
             summary="Propose a mode change (safe mode estimate-only <-> commit) on the same connection",
             dependencies=[Depends(get_current_billing_admin)])
def request_connection_mode_change(connection_id: int, data: ProviderModeChangeRequest, db: Session = Depends(get_db),
                                   organization_id: int = Depends(get_organization_id),
                                   current_user=Depends(get_current_user)):
    from app.modules.tax.connection_service import ProviderConnectionService, view_connection
    from app.modules.tax.provider_contract import ProviderMode

    return view_connection(ProviderConnectionService(db).request_mode_change(
        organization_id, current_user.id, connection_id, ProviderMode[data.mode], data.reason))


@router.post("/provider-connections/{connection_id}/mode-change/approve",
             summary="Approve a mode change (a different finance approver; MFA step-up)",
             dependencies=[Depends(get_current_finance_approver)])
def approve_connection_mode_change(connection_id: int, data: Optional[ProviderModeChangeDecision] = None,
                                   db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                                   current_user=Depends(get_current_user)):
    from app.modules.tax.connection_service import ProviderConnectionService, view_connection
    from app.modules.tax.tenant_step_up import require_tenant_tax_step_up

    data = data or ProviderModeChangeDecision()
    svc = ProviderConnectionService(db)
    row = svc.get(organization_id, connection_id)                     # 404 before asking for a factor
    if row.mode_change_to is None:
        raise BadRequestException("There is no mode change waiting for a decision.")
    svc._checker(row.mode_change_requested_by, current_user.id, "requested this mode change")
    # Phase 5d: tenant step-up (TAX_TENANT_STEP_UP_REQUIRED). Before any change:
    # verify_step_up commits the session.
    step_up = require_tenant_tax_step_up(db, current_user, data.code, data.recovery_code)
    return view_connection(svc.decide_mode_change(organization_id, current_user.id, connection_id, approve=True,
                                                  reason=data.reason, step_up=step_up))


@router.post("/provider-connections/{connection_id}/mode-change/reject", summary="Reject a mode change",
             dependencies=[Depends(get_current_finance_approver)])
def reject_connection_mode_change(connection_id: int, data: ReasonRequest, db: Session = Depends(get_db),
                                  organization_id: int = Depends(get_organization_id),
                                  current_user=Depends(get_current_user)):
    from app.modules.tax.connection_service import ProviderConnectionService, view_connection

    return view_connection(ProviderConnectionService(db).decide_mode_change(
        organization_id, current_user.id, connection_id, approve=False, reason=data.reason))


@router.post("/provider-connections/{connection_id}/mode-change/withdraw", summary="Withdraw a pending mode change",
             dependencies=[Depends(get_current_billing_admin)])
def withdraw_connection_mode_change(connection_id: int, db: Session = Depends(get_db),
                                    organization_id: int = Depends(get_organization_id),
                                    current_user=Depends(get_current_user)):
    from app.modules.tax.connection_service import ProviderConnectionService, view_connection

    return view_connection(ProviderConnectionService(db).withdraw_mode_change(organization_id, current_user.id,
                                                                              connection_id))


@router.put("/provider-connections/{connection_id}/credentials",
            summary="Set or rotate credentials (write-only; never returned)",
            dependencies=[Depends(org_admin_only("provider_credentials.manage"))])
def set_provider_credentials(connection_id: int, data: ProviderCredentialsSet, db: Session = Depends(get_db),
                             organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax.connection_service import ProviderConnectionService, view_connection

    return view_connection(ProviderConnectionService(db).set_credentials(organization_id, current_user.id,
                                                                         connection_id, data.secret))


@router.post("/provider-connections/{connection_id}/credentials/revoke",
             summary="Revoke credentials: freezes the connection (T16)",
             dependencies=[Depends(org_admin_only("provider_credentials.manage"))])
def revoke_provider_credentials(connection_id: int, data: ReasonRequest, db: Session = Depends(get_db),
                                organization_id: int = Depends(get_organization_id),
                                current_user=Depends(get_current_user)):
    from app.modules.tax.connection_service import ProviderConnectionService, view_connection

    return view_connection(ProviderConnectionService(db).revoke_credentials(organization_id, current_user.id,
                                                                            connection_id, data.reason))


# ── exemption certificates (model + evidence) ──

@router.get("/exemption-certificates", summary="Exemption certificates")
def list_exemption_certificates(customer_id: Optional[int] = Query(None), page: PageParams = Depends(),
                                db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    rows, next_cursor = paginate(BuyerEvidenceService(db).list_certificates(organization_id, customer_id), page)
    return {"items": [view_certificate(c) for c in rows], "next_cursor": next_cursor}


@router.post("/exemption-certificates/{certificate_id}/evidence",
             summary="Attach the certificate document once (PDF, PNG or JPEG)",
             dependencies=[Depends(get_current_billing_admin)])
async def attach_certificate_evidence(certificate_id: int, file: UploadFile = File(...),
                                      sha256: Optional[str] = Form(None, max_length=64),
                                      db: Session = Depends(get_db),
                                      organization_id: int = Depends(get_organization_id),
                                      current_user=Depends(get_current_user)):
    from app.config import settings

    content = await file.read(settings.TAX_EVIDENCE_MAX_BYTES + 1)
    return view_certificate(BuyerEvidenceService(db).attach_certificate_evidence(
        organization_id, current_user.id, certificate_id, content=content, media_type=file.content_type or "",
        filename=file.filename, expected_sha256=sha256))


@router.get("/exemption-certificates/{certificate_id}/evidence", summary="Download the certificate document",
            dependencies=[Depends(get_tax_evidence_reader)])
def download_certificate_evidence(certificate_id: int, db: Session = Depends(get_db),
                                  organization_id: int = Depends(get_organization_id)):
    from fastapi.responses import Response

    stored = BuyerEvidenceService(db).certificate_evidence(organization_id, certificate_id)
    return Response(content=stored.content, media_type=stored.media_type,
                    headers={"X-Content-SHA256": stored.sha256, "Cache-Control": "no-store",
                             "Content-Disposition": f'attachment; filename="certificate-{certificate_id}"'})


# ── provider transactions (the stuck-transaction view) ──

def transaction_owner(row) -> Optional[str]:
    """Who has to act next on a provider transaction (Phase 5c): the
    reconciliation worker while it is in flight, a finance approver once a
    void is requested, a billing admin when it needs a person; None once
    it is closed."""
    from app.modules.tax.enums import OutboxState

    if row.void_requested_by is not None and row.state in (OutboxState.REMOTE_COMMITTED,
                                                           OutboxState.REVIEW_REQUIRED):
        return "finance_approver"
    if row.state in (OutboxState.PENDING, OutboxState.UNCERTAIN, OutboxState.REMOTE_COMMITTED):
        return "system"
    if row.state in (OutboxState.REVIEW_REQUIRED, OutboxState.FAILED, OutboxState.CANCELLED):
        return "billing_admin"
    return None


def _transaction_view(db: Session, row, now) -> dict:
    from app.modules.billing.models import Invoice

    invoice = db.get(Invoice, row.invoice_id)
    created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=now.tzinfo)
    return {
        "id": row.id, "operation": row.operation.name, "state": row.state.name, "provider_name": row.provider_name,
        "provider_connection_id": row.provider_connection_id, "invoice_id": row.invoice_id,
        "invoice_number": invoice.invoice_number if invoice else None, "credit_note_id": row.credit_note_id,
        "review_kind": row.review_kind, "review_reason": row.review_reason, "last_error": row.last_error,
        "attempts": row.attempts, "age_seconds": int((now - created).total_seconds()),
        "grace_deadline": row.grace_deadline, "next_attempt_at": row.next_attempt_at,
        "provider_transaction_id": row.provider_transaction_id, "verified": row.verified_at is not None,
        "send_requested": bool(row.send_intent), "void_requested_by": row.void_requested_by,
        "owner": transaction_owner(row), "created_at": row.created_at, "completed_at": row.completed_at,
    }


@router.get("/provider-transactions", summary="This organization's provider transactions")
def list_provider_transactions(state: Optional[str] = Query(None, max_length=30),
                               operation: Optional[str] = Query(None, max_length=20),
                               page: PageParams = Depends(), db: Session = Depends(get_db),
                               organization_id: int = Depends(get_organization_id)):
    from datetime import datetime, timezone

    from app.modules.tax.enums import OutboxOperation, OutboxState
    from app.modules.tax.provider_models import TaxProviderOutbox

    q = db.query(TaxProviderOutbox).filter(TaxProviderOutbox.organization_id == organization_id)
    try:
        if state:
            q = q.filter(TaxProviderOutbox.state == OutboxState[state.upper()])
        if operation:
            q = q.filter(TaxProviderOutbox.operation == OutboxOperation[operation.upper()])
    except KeyError:
        raise BadRequestException("Unknown state or operation.")
    rows, next_cursor = paginate(q.order_by(TaxProviderOutbox.id.desc()).all(), page)
    now = datetime.now(timezone.utc)
    return {"items": [_transaction_view(db, r, now) for r in rows], "next_cursor": next_cursor}


def _own_transaction(db: Session, organization_id: int, row_id: int):
    from app.modules.tax.provider_models import TaxProviderOutbox

    row = db.query(TaxProviderOutbox).filter(TaxProviderOutbox.id == row_id,
                                             TaxProviderOutbox.organization_id == organization_id).first()
    if row is None:
        raise NotFoundException("Provider transaction", row_id)
    return row


@router.get("/provider-transactions/{row_id}", summary="One provider transaction")
def get_provider_transaction(row_id: int, db: Session = Depends(get_db),
                             organization_id: int = Depends(get_organization_id)):
    from datetime import datetime, timezone

    return _transaction_view(db, _own_transaction(db, organization_id, row_id), datetime.now(timezone.utc))


def _transaction_action(action: str):
    def handler(row_id: int, data: Optional[DecisionRequest] = None, db: Session = Depends(get_db),
                organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
        from datetime import datetime, timezone

        from app.modules.tax.provider_issuance import ProviderIssuanceService

        row = _own_transaction(db, organization_id, row_id)
        if action == "void-approve":
            # Phase 5d: voiding at the provider is the second person's step: tenant MFA step-up.
            from app.modules.tax.tenant_step_up import require_tenant_tax_step_up

            if row.void_requested_by == current_user.id:
                raise ForbiddenException("You requested this void; a different user must approve it.")
            data = data or DecisionRequest()
            require_tenant_tax_step_up(db, current_user, data.code, data.recovery_code)
        svc = ProviderIssuanceService(db)
        if action == "check-state":
            return {"transaction": _transaction_view(db, row, datetime.now(timezone.utc)),
                    "provider": svc.check_state(row.id)}
        if action == "retry":
            row = svc.retry(row.id)
        elif action == "void-request":
            row = svc.request_void(row.id, current_user.id)
        else:
            row = svc.approve_void(row.id, current_user.id)
        return _transaction_view(db, row, datetime.now(timezone.utc))
    return handler


for _action, _dep, _summary in (
    ("check-state", get_current_billing_admin, "Ask the provider what it holds (read-only)"),
    ("retry", get_current_billing_admin, "Re-queue a row that failed on our side"),
    ("void-request", get_current_billing_admin, "Ask to void a committed provider transaction"),
    ("void-approve", get_current_finance_approver, "Approve the void (different user; never-sent invoices only)"),
):
    router.add_api_route(f"/provider-transactions/{{row_id}}/{_action}", _transaction_action(_action),
                         methods=["POST"], dependencies=[Depends(_dep)], summary=_summary)


# ── P1-6 debit notes (governed invoices; numbering per seller, series and period) ──

@router.post("/invoices/{invoice_id}/debit-notes/preview",
             summary="Preview a governed debit note from the original snapshot (nothing is written)",
             dependencies=[Depends(get_current_billing_admin)])
def preview_governed_debit_note(invoice_id: int, data: GovernedDebitCreate, db: Session = Depends(get_db),
                                organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.governed_debit_service import GovernedDebitService

    return GovernedDebitService(db).preview(organization_id, invoice_id, lines=[l.model_dump() for l in data.lines])


def _create_or_hold_debit(db, svc, organization_id, current_user, invoice_id, data, action, kind):
    """Issue the debit note, or (flag enforced and the tenant has a Finance Approver) hold the request for them."""
    from fastapi.responses import JSONResponse

    from app.core.role_alignment import must_hold
    from app.modules.tax.finance_approvals import FinanceApprovalService, held_response
    from app.modules.tax.governed_debit_service import view_debit_note

    lines = [l.model_dump(mode="json") for l in data.lines]
    if must_hold(db, action, organization_id):
        preview = svc.preview(organization_id, invoice_id, lines=lines)   # same checks as issuing: no number is used
        svc.require_adjustment_reason(organization_id, svc._invoice(organization_id, invoice_id), preview["tax_amount"],
                                      data.reason)                        # refused now, not after it was approved
        from app.modules.tax.approval_thresholds import below_limit

        if below_limit(db, organization_id, preview.get("currency"), preview.get("total_amount")):
            # Below the organization's approved limit: issued without waiting (the limit was approved by its Finance Approver).
            note = svc.create(organization_id, current_user.id, invoice_id, lines=lines, reason=data.reason,
                              issue_date=data.issue_date)
            return view_debit_note(db, note)
        held = FinanceApprovalService(db).hold(
            organization_id, current_user.id, kind, subject_ref=f"invoice:{invoice_id}", reason=data.reason,
            payload={"invoice_id": invoice_id, "lines": lines, "reason": data.reason,
                     "issue_date": data.issue_date.isoformat() if data.issue_date else None})
        return JSONResponse(status_code=202, content=jsonable_encoder(held_response(held)))
    note = svc.create(organization_id, current_user.id, invoice_id, lines=lines, reason=data.reason, issue_date=data.issue_date)
    return view_debit_note(db, note)


@router.post("/invoices/{invoice_id}/debit-notes", status_code=status.HTTP_201_CREATED,
             summary="Debit a governed invoice (tax from its snapshot; numbered gap-free per seller, series, period)",
             dependencies=[Depends(get_current_billing_admin)])
def create_governed_debit_note(invoice_id: int, data: GovernedDebitCreate, db: Session = Depends(get_db),
                               organization_id: int = Depends(get_organization_id),
                               current_user=Depends(get_current_user)):
    from app.modules.tax.governed_debit_service import GovernedDebitService, view_debit_note

    svc = GovernedDebitService(db)
    return _create_or_hold_debit(db, svc, organization_id, current_user, invoice_id, data, "debit_note.approval", "debit_note")


@router.get("/invoices/{invoice_id}/debit-notes", summary="Debit notes of an invoice",
            dependencies=[Depends(get_current_billing_admin)])
def list_governed_debit_notes(invoice_id: int, db: Session = Depends(get_db),
                              organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.governed_debit_service import GovernedDebitService, view_debit_note

    return {"items": [view_debit_note(db, n) for n in GovernedDebitService(db).list_for_invoice(organization_id, invoice_id)]}


@router.post("/debit-notes/{debit_note_id}/void", summary="Void a debit note (its number is never reused)",
             dependencies=[Depends(get_current_finance_approver)])
def void_governed_debit_note(debit_note_id: int, data: DebitNoteVoid, db: Session = Depends(get_db),
                             organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax.governed_debit_service import GovernedDebitService, view_debit_note

    svc = GovernedDebitService(db)
    return view_debit_note(db, svc.void(organization_id, current_user.id, debit_note_id, data.reason))


@router.get("/debit-notes", summary="Debit notes of the organization, newest first",
            dependencies=[Depends(get_tax_evidence_reader)])
def list_all_governed_debit_notes(page: PageParams = Depends(), db: Session = Depends(get_db),
                                  organization_id: int = Depends(get_organization_id)):
    from app.modules.billing.models import BillingCustomer, Invoice
    from app.modules.tax.governed_debit_service import GovernedDebitService, view_debit_note

    rows, next_cursor = paginate(GovernedDebitService(db).list_all(organization_id), page)
    invoices = {i.id: i.invoice_number for i in db.query(Invoice.id, Invoice.invoice_number).filter(
        Invoice.organization_id == organization_id, Invoice.id.in_([r.invoice_id for r in rows] or [-1]))}
    customers = {c.id: (c.display_name or c.company_name) for c in db.query(
        BillingCustomer.id, BillingCustomer.display_name, BillingCustomer.company_name).filter(
        BillingCustomer.organization_id == organization_id, BillingCustomer.id.in_([r.customer_id for r in rows] or [-1]))}
    return {"items": [{**view_debit_note(db, n), "invoice_number": invoices.get(n.invoice_id),
                       "customer_name": customers.get(n.customer_id)} for n in rows],
            "next_cursor": next_cursor}


@router.get("/debit-notes/{debit_note_id}", summary="One debit note with its tax lines and e-invoice (IRP) facts",
            dependencies=[Depends(get_tax_evidence_reader)])
def get_governed_debit_note(debit_note_id: int, db: Session = Depends(get_db),
                            organization_id: int = Depends(get_organization_id)):
    from app.modules.billing.models import BillingCustomer, Invoice
    from app.modules.tax import document_statutory as statutory
    from app.modules.tax.governed_debit_service import GovernedDebitService, view_debit_note

    note = GovernedDebitService(db).get(organization_id, debit_note_id)
    invoice = db.query(Invoice).filter(Invoice.id == note.invoice_id, Invoice.organization_id == organization_id).first()
    customer = db.query(BillingCustomer).filter(BillingCustomer.id == note.customer_id,
                                                BillingCustomer.organization_id == organization_id).first()
    return {**view_debit_note(db, note), "invoice_number": invoice.invoice_number if invoice else None,
            "customer_name": (customer.display_name or customer.company_name) if customer else None,
            "tax_split": statutory.debit_note_tax_split(db, organization_id, note.id),
            "einvoice": statutory.einvoice_facts(db, organization_id, "debit_note", note.id)}


@router.post("/debit-notes/{debit_note_id}/send-email",
             summary="Email a debit note to its customer with the PDF attached (same rules as credit notes)",
             dependencies=[Depends(get_current_billing_admin)])
def send_governed_debit_note_email(debit_note_id: int, db: Session = Depends(get_db),
                                   organization_id: int = Depends(get_organization_id),
                                   current_user=Depends(get_current_user)):
    from app.modules.tax.governed_debit_service import GovernedDebitService

    return GovernedDebitService(db).send_email(organization_id, current_user.id, debit_note_id)


@router.get("/debit-notes/{debit_note_id}/pdf", summary="The debit note as a PDF (tax split and IRN/QR when present)",
            dependencies=[Depends(get_tax_evidence_reader)])
def governed_debit_note_pdf(debit_note_id: int, db: Session = Depends(get_db),
                            organization_id: int = Depends(get_organization_id)):
    from app.modules.billing.models import BillingCustomer, Invoice
    from app.modules.billing.services.pdf_service import generate_debit_note_pdf
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from app.modules.tax.governed_debit_service import GovernedDebitService

    note = GovernedDebitService(db).get(organization_id, debit_note_id)
    customer = db.query(BillingCustomer).filter(BillingCustomer.id == note.customer_id,
                                                BillingCustomer.organization_id == organization_id).first()
    invoice = db.query(Invoice).filter(Invoice.id == note.invoice_id, Invoice.organization_id == organization_id).first()
    org_config = BillingConfigurationService(db).get_configuration(organization_id)
    pdf = generate_debit_note_pdf(note, customer, org_config, db=db, invoice_number=invoice.invoice_number if invoice else None)
    return _pdf_response(pdf, f"debit-note-{note.debit_note_number.replace('/', '-')}.pdf")


@router.get("/credit-notes/{credit_note_id}/pdf",
            summary="The credit note as a PDF with the seller's and buyer's full tax numbers (own organization only)",
            dependencies=[Depends(get_tax_evidence_reader)])
def governed_credit_note_pdf(credit_note_id: int, db: Session = Depends(get_db),
                             organization_id: int = Depends(get_organization_id)):
    from app.modules.billing.models import BillingCustomer, CreditNote
    from app.modules.billing.services.pdf_service import generate_credit_note_pdf
    from app.modules.billing.services.settings_service import BillingConfigurationService

    note = db.query(CreditNote).filter(CreditNote.id == credit_note_id,
                                       CreditNote.organization_id == organization_id).first()
    if note is None:
        raise NotFoundException("Credit note", credit_note_id)
    customer = db.query(BillingCustomer).filter(BillingCustomer.id == note.customer_id,
                                                BillingCustomer.organization_id == organization_id).first()
    org_config = BillingConfigurationService(db).get_configuration(organization_id)
    pdf = generate_credit_note_pdf(note, customer, org_config, db=db)
    return _pdf_response(pdf, f"credit-note-{(note.credit_note_number or note.id)}".replace("/", "-") + ".pdf")


@router.get("/invoices/{invoice_id}/pdf", summary="The invoice as a PDF (India GST split and IRN/QR when present)",
            dependencies=[Depends(get_tax_evidence_reader)])
def governed_invoice_pdf(invoice_id: int, db: Session = Depends(get_db),
                         organization_id: int = Depends(get_organization_id)):
    from app.modules.billing.models import BillingCustomer, Invoice, InvoiceItem, InvoiceStatus
    from app.modules.billing.services.pdf_service import generate_invoice_pdf
    from app.modules.billing.services.settings_service import BillingConfigurationService

    invoice = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id).first()
    if invoice is None:
        raise NotFoundException("Invoice", invoice_id)
    customer = db.query(BillingCustomer).filter(BillingCustomer.id == invoice.customer_id,
                                                BillingCustomer.organization_id == organization_id).first()
    items = (db.query(InvoiceItem).filter(InvoiceItem.invoice_id == invoice.id, InvoiceItem.organization_id == organization_id)
             .order_by(InvoiceItem.id).all())
    org_config = BillingConfigurationService(db).get_configuration(organization_id)
    pdf = generate_invoice_pdf(invoice, customer, items, org_config, db=db)
    prefix = "draft-" if invoice.status == InvoiceStatus.DRAFT else ""
    return _pdf_response(pdf, f"{prefix}invoice-{(invoice.invoice_number or invoice.id)}".replace("/", "-") + ".pdf")


# ── P1-5 India e-invoice (IRP): obligations, record, cancel ──

@router.get("/einvoices", summary="The e-invoice (IRP) record of a document (own organization only)",
            dependencies=[Depends(get_current_billing_admin)])
def get_einvoice(document_id: int = Query(..., ge=1), document_type: str = Query("invoice", max_length=20),
                 db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.einvoice_service import EInvoiceService, view_record

    row = EInvoiceService(db).record_for(organization_id, document_type, document_id)
    if row is None:
        _not_applicable_or_404(db, organization_id, document_type, document_id, "E-invoice record")
        return {"applicable": False}
    return view_record(row)


@router.post("/einvoices/{document_type}/{document_id}/cancel",
             summary="Cancel an IRN inside the authority's 24-hour window",
             dependencies=[Depends(get_current_finance_approver)])
def cancel_einvoice(document_type: str, document_id: int, data: EInvoiceCancel, db: Session = Depends(get_db),
                    organization_id: int = Depends(get_organization_id)):
    from app.modules.tax.einvoice_service import EInvoiceService, view_record

    return view_record(EInvoiceService(db).cancel(organization_id, document_type, document_id,
                                                  reason_code=data.reason_code, remarks=data.remarks))


@router.post("/einvoice-obligations", status_code=status.HTTP_201_CREATED,
             summary="Propose an effective-dated e-invoice obligation for a seller entity",
             dependencies=[Depends(get_current_billing_admin)])
def propose_einvoice_obligation(data: EInvoiceObligationCreate, db: Session = Depends(get_db),
                                organization_id: int = Depends(get_organization_id),
                                current_user=Depends(get_current_user)):
    from app.modules.tax.einvoice_service import EInvoiceService

    row = EInvoiceService(db).propose_obligation(organization_id, current_user.id, **data.model_dump())
    return {"id": row.id, "status": row.status.name}


def _decide_einvoice_obligation(approve: bool):
    def handler(obligation_id: int, data: DecisionRequest, db: Session = Depends(get_db),
                approver=Depends(get_current_tenant_tax_approver)):
        # R2-14 (D-R2-a): decided by Zoiko's tenant tax approver (Super Admin, MFA); the
        # organization comes from the obligation record, not from the login.
        out = _decide_as_tenant_tax_approver(db, approver, "einvoice_obligation", obligation_id, approve, data)
        return {"id": out["id"], "status": out["status"]}
    return handler


router.add_api_route("/einvoice-obligations/{obligation_id}/approve", _decide_einvoice_obligation(True),
                     methods=["POST"], summary="Approve an e-invoice obligation (Zoiko tenant tax approver, MFA)")
router.add_api_route("/einvoice-obligations/{obligation_id}/reject", _decide_einvoice_obligation(False),
                     methods=["POST"], summary="Reject an e-invoice obligation (Zoiko tenant tax approver, MFA)")


# ── India supply evidence (export / SEZ / OIDAR slots; data only, rules not approved) ─────────────────────

class _PydanticStrict(_PydBase):
    model_config = _PydConfig(extra="forbid")


class IndiaEvidenceCreate(_PydanticStrict):
    kind: str = Field(..., max_length=40)
    customer_id: Optional[int] = Field(None, ge=1)
    seller_entity_id: Optional[int] = Field(None, ge=1)
    invoice_id: Optional[int] = Field(None, ge=1)
    reference: Optional[str] = Field(None, max_length=100)
    buyer_status: Optional[str] = Field(None, max_length=30)
    currency: Optional[str] = Field(None, max_length=3)
    amount: Optional[str] = Field(None, max_length=40)
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None


class SezAnswer(_PydanticStrict):
    is_sez: bool


def _audit_india_evidence(db, organization_id, user, row):
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService

    BillingAuditService(db).log_no_commit(organization_id, user.id, BillingAuditAction.CREATE, "IndiaSupplyEvidence", row.id,
                                          new_values={"kind": row.kind, "customer_id": row.customer_id,
                                                      "seller_entity_id": row.seller_entity_id, "invoice_id": row.invoice_id,
                                                      "buyer_status": row.buyer_status})


@router.get("/india-notices", summary="India notices to show this organization (read-only; flag india_2027_einvoice_notice)")
def india_notices(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                  _user=Depends(require_tax_report_role)):
    """Dated, read-only information. Nothing here changes a calculation or a document. Source: Notification 04/2026-Central Tax,
    p.1 (IN-05c): from 1 January 2027 e-invoicing also covers (iii) reverse-charge supplies received from an unregistered person
    and (iv) import of services; the platform does not create these purchase-side documents."""
    from app.core import rollout

    on = rollout.effective(db, "india_2027_einvoice_notice", organization_id)[0] == "on"
    return {"einvoice_2027": None if not on else {
        "effective_from": "2027-01-01", "source": "04/2026-CT",
        "text": ("From 1 January 2027, e-invoicing also covers reverse-charge purchases from unregistered suppliers and imports of "
                 "services. Zoiko Billing does not create these documents yet.")}}


@router.get("/india-evidence", summary="India supply evidence records (this organization)")
def list_india_evidence(kind: Optional[str] = Query(None, max_length=40), customer_id: Optional[int] = Query(None, ge=1),
                        db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                        _user=Depends(require_tax_report_role)):
    from app.modules.tax import india_evidence as ie

    return {"kinds": list(ie.KINDS), "items": ie.list_for_tenant(db, organization_id, kind=kind, customer_id=customer_id)}


@router.post("/india-evidence", status_code=status.HTTP_201_CREATED,
             summary="Record India supply evidence (changes no tax result; export, SEZ and OIDAR stay held)")
def create_india_evidence(data: IndiaEvidenceCreate, db: Session = Depends(get_db),
                          organization_id: int = Depends(get_organization_id), current_user=Depends(require_tax_report_role)):
    from app.modules.tax import india_evidence as ie

    values = data.model_dump(exclude={"kind"})
    row = ie.record_for_tenant(db, organization_id, current_user.id, data.kind, **values)
    _audit_india_evidence(db, organization_id, current_user, row)
    db.commit()
    return ie.view(row)


@router.get("/customers/{customer_id}/india-sez", summary="Buyer is an SEZ unit: the latest answer")
def get_customer_sez(customer_id: int, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                     _user=Depends(require_tax_report_role)):
    from app.modules.tax import india_evidence as ie

    ie._check_subjects(db, organization_id, {"customer_id": customer_id})
    return {"customer_id": customer_id, "is_sez": {"YES": True, "NO": False}.get(ie.sez_flag(db, organization_id, customer_id)),
            "indian_address": ie.has_indian_address(db, organization_id, customer_id)}


@router.put("/customers/{customer_id}/india-sez", summary="Answer 'Buyer is an SEZ unit' (Yes holds the invoice)")
def set_customer_sez(customer_id: int, data: SezAnswer, db: Session = Depends(get_db),
                     organization_id: int = Depends(get_organization_id), current_user=Depends(require_tax_report_role)):
    from app.modules.tax import india_evidence as ie

    row = ie.record_for_tenant(db, organization_id, current_user.id, ie.SEZ_FLAG, customer_id=customer_id,
                               buyer_status="YES" if data.is_sez else "NO")
    _audit_india_evidence(db, organization_id, current_user, row)
    db.commit()
    return {"customer_id": customer_id, "is_sez": data.is_sez}


# ── UK Part D, D3 and D4: "Set up a country" ─────────────────────────────────────────────────────────────────────────
# Reads and calls the existing services only: every step keeps the approvals those services require.

from typing import List  # noqa: E402
from pydantic import BaseModel as _CSModel, Field as _CSField  # noqa: E402


class CountrySetupRegistration(_CSModel):
    seller_entity_id: int
    registration_number: str = _CSField(..., min_length=1, max_length=40)
    valid_from: date


class CountrySetupActivations(_CSModel):
    seller_entity_id: int
    sale_types: List[str] = _CSField(..., min_length=1, max_length=10)
    effective_from: date


class CountrySetupBulk(_CSModel):
    items: List[dict] = _CSField(..., min_length=1)


class CountrySetupProducts(CountrySetupBulk):
    seller_entity_id: Optional[int] = None                    # the company being set up: the approver sees its name (item 388)


@router.get("/country-setup/countries", summary="Countries this setup offers, with their status")
def country_setup_countries(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax import country_setup, country_summary

    seen, rows = country_setup.progress(db, organization_id), country_setup.list_countries(db)
    return {"items": [{**c, "progress": seen["countries"].get(c["country"])} for c in rows], "resume": seen["resume"],
            "others": country_summary.other_countries(db, organization_id, rows, seen["countries"])}


@router.get("/country-setup/companies", summary="Setup progress of every company, the same seven steps as Set up a country")
def country_setup_companies(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                            current_user=Depends(get_current_user)):
    from app.modules.tax import country_setup

    return country_setup.companies_progress(db, organization_id, current_user)


@router.get("/country-setup/tax-codes", summary="Published tax codes a person may choose for a product")
def country_setup_tax_codes(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    from app.modules.tax import country_setup

    return {"items": country_setup.published_tax_codes(db)}


@router.post("/country-setup/products", summary="Send the chosen tax codes to the Finance Approver as one request (at most 200, item 388)",
             dependencies=[Depends(get_current_billing_admin)])
def country_setup_products(data: CountrySetupProducts, db: Session = Depends(get_db),
                           organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax import product_tax_codes

    return product_tax_codes.propose(db, organization_id, current_user.id, data.items, reason="Chosen in Set up a country",
                                     seller_entity_id=data.seller_entity_id)


@router.post("/country-setup/customers", summary="Confirm tax addresses for many customers (at most 200)",
             dependencies=[Depends(get_current_billing_admin)])
def country_setup_customers(data: CountrySetupBulk, db: Session = Depends(get_db),
                            organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax import country_setup

    return country_setup.bulk_confirm_addresses(db, organization_id, current_user.id, data.items)


class CountrySetupAsk(_CSModel):
    reason: str = _CSField(..., min_length=5, max_length=2000)


@router.post("/country-setup/ask-to-open", summary="Ask Zoiko to open the move to automatic tax for this organization",
             responses={403: {"description": "Only an Org Admin can ask"}})
def country_setup_ask_to_open(data: CountrySetupAsk, db: Session = Depends(get_db),
                              organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_org_admin)):
    from app.modules.tax import country_setup

    return country_setup.ask_zoiko_to_open(db, organization_id, current_user, data.reason)


@router.get("/country-setup/{country}", summary="Setup progress for one country and company")
def country_setup_detail(country: str, seller_entity_id: Optional[int] = Query(None), db: Session = Depends(get_db),
                         organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    from app.modules.tax import country_setup, country_summary

    found = country_setup.detail(db, organization_id, country, seller_entity_id, current_user)
    return {**found, "summary": country_summary.build(db, organization_id, found)}


@router.post("/country-setup/{country}/registration", summary="Record the company's tax number (step 3)",
             dependencies=[Depends(org_admin_only("tax_registration.write"))])
def country_setup_registration(country: str, data: CountrySetupRegistration, db: Session = Depends(get_db),
                               organization_id: int = Depends(get_organization_id),
                               current_user=Depends(get_current_user)):
    from app.modules.tax import country_setup

    return country_setup.record_registration(db, organization_id, current_user.id, country, **data.model_dump())


@router.post("/country-setup/{country}/activations", summary="Ask for tax on each kind of sale (step 4)",
             dependencies=[Depends(org_admin_only("tax_activation.propose"))])
def country_setup_activations(country: str, data: CountrySetupActivations, db: Session = Depends(get_db),
                              organization_id: int = Depends(get_organization_id),
                              current_user=Depends(get_current_user)):
    from app.modules.tax import country_setup

    return country_setup.request_sale_types(db, organization_id, current_user.id, country, **data.model_dump())
