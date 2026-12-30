"""
Global Tax Reference Registry HTTP API (ZB-TAX-ARCH-001 Phase 1, §09.1, §10.1).

reference_router — /api/v1/tax
    GET /jurisdictions, GET /rates: any authenticated user. Platform reference
    facts only: no tenant dependency, no tenant data, never an amount owed.
    GET /source-revisions/{id}: privileged evidence lookup, TAX_REVIEWER /
    TAX_PUBLISHER only (super-admin roles; tenants never see artifacts).

admin_router — /api/v1/super-admin/tax-registry
    The staging -> validation -> maker-checker -> publish pipeline.
    TAX_REVIEWER (maker): register sources, attach evidence, stage, amend,
    adopt AI proposals, validate, submit. TAX_PUBLISHER (checker): approve,
    reject, publish — approve and publish need a fresh MFA factor. Neither
    capability is implied by PLATFORM_ADMINISTRATOR.
"""
import logging
from datetime import date, datetime
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.config import settings
from app.core.capabilities import require_any_capability, require_capability
from app.core.dependencies import get_current_user
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException
from app.database import get_db
from app.modules.tax.enums import JurisdictionLevel, RedistributionPermission, StagedRateStatus, StagingOrigin, TransactionClass
from app.modules.tax.pagination import PageParams, decode_cursor, encode_cursor, paginate
from app.modules.tax.registry_models import TaxLegalSourceRevision, TaxRateStaging
from app.modules.tax.registry_schemas import (
    AmendRateRequest,
    PublishedRateResponse,
    RateLookupResponse,
    RegistryReadinessResponse,
    RegisterSourceRevisionRequest,
    RegistryJurisdictionListResponse,
    RejectRateRequest,
    SourceRetireRequest,
    SourceRevisionDetail,
    SourceRevisionListResponse,
    SourceShaCompareRequest,
    StagedRateListResponse,
    StagedRateResponse,
    StageRateRequest,
    StepUpRequest,
    SubmitRateRequest,
)
from app.modules.tax.enums import PlatformVersionStatus
from app.modules.tax.policy_models import (
    TaxActivationCancellation, TaxCodeSetVersion, TaxMarketAvailabilityVersion, TaxRulePackVersion,
)
from app.modules.tax.policy_schemas import ShadowSelectionRequest  # Phase 7
from app.modules.tax.policy_schemas import (
    ActivationCancelRequest,
    AvailabilityAmendRequest,
    ReviewDueNote,
    SourceMonitorChangeRequest,
    SourceMonitorCreate,
    SourceMonitorTier,
    SourceReviewClose,
    RollbackProposeRequest,
    AvailabilityDraftRequest,
    CodeSetDraftRequest,
    MarketBatchRequest,
    PolicyActionRequest,
    RulePackAmendRequest,
    RulePackRegisterRequest,
    TaxCodeUpsertRequest,
)
from app.modules.tax.gate_sources import with_warnings
from app.modules.tax.policy_service import (
    ActivationCancellationService,
    MarketAvailabilityService,
    RulePackService,
    TaxCodeSetService,
    source_dependency_status,
    view_availability,
    view_cancellation,
    view_code_set,
)
from app.modules.tax.rule_pack_panel import panel_view
from app.modules.tax.registry_service import (
    RegistryReadService,
    TaxRegistryPipeline,
    privileged_source_view,
)

from app.modules.tax import source_lifecycle, tcc_guidance

logger = logging.getLogger("zoiko_billing.tax.registry")

reference_router = APIRouter(prefix="/api/v1/tax", tags=["🧾 Tax Reference Registry"])
admin_router = APIRouter(prefix="/api/v1/super-admin/tax-registry", tags=["🧾 Tax Reference Registry (admin)"])


#: Plain names for the rate keys a staged row carries (tax_code), shown beside the code.
TAX_CODE_NAMES = {
    "STANDARD": "Standard rate", "REDUCED": "Reduced rate", "SUPER_REDUCED": "Super-reduced rate", "PARKING": "Parking rate",
    "ZERO": "Zero rate", "ZERO_RATED": "Zero rate", "EXEMPT": "Exempt", "OUT_OF_SCOPE": "Out of scope",
}
STAGED_RATE_EVENTS = "TaxRateStaging"


def _country_of(jurisdiction) -> Optional[str]:
    if jurisdiction is None:
        return None
    code = jurisdiction.country_code or (jurisdiction.code or "")[:2]
    return code.upper() if code else None


def _staged_context(db: Session, rows) -> dict:
    """Read-only context per staged row id: jurisdiction and country, component, a plain tax-code name, the cited source and
    the last audited change (who and when). One query per kind, whatever the number of rows."""
    from app.core.people import person_label
    from app.modules.auth.models import User
    from app.modules.super_admin.models import PlatformAuditLog
    from app.modules.tax.registry_models import TaxChangeApproval, TaxJurisdiction

    rows = list(rows)
    if not rows:
        return {}
    changes = {c.id: c for c in db.query(TaxChangeApproval).filter(
        TaxChangeApproval.id.in_([r.change_approval_id for r in rows if r.change_approval_id] or [0]))}
    countries = {_country_of(r.component.jurisdiction) for r in rows if r.component is not None}
    country_names = dict(db.query(TaxJurisdiction.code, TaxJurisdiction.name)
                         .filter(TaxJurisdiction.code.in_({c for c in countries if c})).all()) if countries else {}
    latest = {}
    for log in (db.query(PlatformAuditLog)
                .filter(PlatformAuditLog.entity_type == STAGED_RATE_EVENTS,
                        PlatformAuditLog.entity_id.in_([r.id for r in rows]))
                .order_by(PlatformAuditLog.created_at, PlatformAuditLog.id).all()):
        latest[log.entity_id] = log                                   # ascending: the last one wins
    actor_ids = {log.actor_id for log in latest.values() if log.actor_id}
    actors = {u.id: u for u in db.query(User).filter(User.id.in_(actor_ids)).all()} if actor_ids else {}
    out = {}
    for r in rows:
        comp = r.component
        jur = comp.jurisdiction if comp is not None else None
        country = _country_of(jur)
        tax_type = comp.tax_type.code if comp is not None and comp.tax_type is not None else None
        plain = TAX_CODE_NAMES.get((r.tax_code or "").upper()) or (r.tax_code or "").replace("_", " ").capitalize()
        src = r.source_revision
        log = latest.get(r.id)
        out[r.id] = {
            "jurisdiction_code": jur.code if jur else None,
            "jurisdiction_name": jur.name if jur else None,
            "country_code": country,
            "country_name": country_names.get(country) if country else None,
            "component_code": comp.code if comp else None,
            "component_name": comp.name if comp else None,
            "tax_type": tax_type,
            "tax_code_name": f"{plain} ({tax_type})" if plain and tax_type else plain or None,
            "source": {
                "id": src.id, "handoff_ref": src.handoff_ref, "title": src.title,
                "evidence_status": getattr(src.evidence_status, "name", src.evidence_status),
                "redistribution_permission": getattr(src.redistribution_permission, "name", src.redistribution_permission),
            } if src is not None else None,
            "last_change": {
                "at": log.created_at.isoformat() if log.created_at else None,
                "action": getattr(log.action, "name", str(log.action)),
                "by_user_id": log.actor_id,
                "by": person_label(actors.get(log.actor_id)) if log.actor_id else None,   # None: the seed or a system job
            } if log is not None else None,
            **_who_decided(r, changes.get(r.change_approval_id)),
        }
    return out


def _who_decided(row, change) -> dict:
    if change is None:
        return {}
    rejected = row.status == StagedRateStatus.REJECTED
    return {"maker_user_id": change.maker_user_id, "submitted_at": change.submitted_at,
            "checker_user_id": change.checker_user_id, "approved_at": None if rejected else change.decided_at,
            "publisher_user_id": change.publisher_user_id, "published_at": change.published_at}


def staged_view(row, context: Optional[dict] = None) -> dict:
    data = {c.key: getattr(row, c.key) for c in row.__table__.columns if c.key in StagedRateResponse.model_fields}
    for key in ("origin", "rate_kind", "status"):
        value = data.get(key)
        data[key] = value.name if hasattr(value, "name") else value
    if context is None:
        from sqlalchemy.orm import object_session

        session = object_session(row)
        context = _staged_context(session, [row]).get(row.id, {}) if session is not None else {}
    data.update(context)
    from app.modules.tax.draft_hygiene import withdrawal_of

    data["withdrawal"] = withdrawal_of(row, "TaxRateStaging")
    return data


DECISION_REASON_MIN = 10


def require_decision_reason(reason: Optional[str], action: str) -> str:
    """Approve, reject and publish of a tax registry change need a reason (at least 10 characters), recorded on the
    approval record and in the audit log. A clear 400 otherwise."""
    text = (reason or "").strip()
    if len(text) < DECISION_REASON_MIN:
        raise BadRequestException(f"A reason of at least {DECISION_REASON_MIN} characters is required to {action} this change.")
    return text


def optional_decision_reason(reason: Optional[str], action: str) -> Optional[str]:
    """Emergency decisions (rollback, activation cancellation) stay one click: the reason is optional on approve, but
    when one is given it must say something (at least 10 characters). It is kept on the request and in the audit log."""
    text = (reason or "").strip()
    if not text:
        return None
    if len(text) < DECISION_REASON_MIN:
        raise BadRequestException(f"A reason to {action} this must be at least {DECISION_REASON_MIN} characters "
                                  "(or leave it empty).")
    return text


class TaxStepUpRequired(BadRequestException):
    """400 with error code TAX_REGISTRY_STEP_UP_REQUIRED (Phase 5a): the
    Tax Control Center prompts for a code and retries the action once."""

    def __init__(self, message: str):
        from app.core.exceptions import ZoikoException

        ZoikoException.__init__(self, status_code=400, error_code="TAX_REGISTRY_STEP_UP_REQUIRED", message=message)


def require_tax_step_up(db: Session, user, data: StepUpRequest) -> None:
    """Approve/publish always need a fresh factor, even while platform-wide
    step-up is retired (MFA_STEP_UP_ENABLED off). Must run before any
    registry mutation: verify_step_up commits the session."""
    from app.config import step_up_bypass_active
    from app.modules.auth.mfa_service import verify_step_up

    from app.modules.auth import mfa_switch

    if mfa_switch.record_skip(db, user, "tax_registry_decision"):        # SUPER_ADMIN_MFA_REQUIRED / TENANT_MFA_ENABLED off
        return
    if not settings.TAX_REGISTRY_STEP_UP_REQUIRED:
        logger.warning("TAX_REGISTRY_STEP_UP_REQUIRED is off: tax registry decision by user %s without step-up.", user.id)
        return
    if step_up_bypass_active():
        verify_step_up(db, user, code=data.code, recovery_code=data.recovery_code, enforce_when_retired=True)
        return
    from app.modules.auth.mfa_service import refuse_new_factor_for_tax

    refuse_new_factor_for_tax(db, user, "tax_registry")              # Phase 5d-F cooling-off
    if not (data.code or data.recovery_code):
        raise TaxStepUpRequired("MFA step-up is required: provide a current authenticator code or a recovery code.")
    verify_step_up(db, user, code=data.code, recovery_code=data.recovery_code, enforce_when_retired=True)


def _source_views(db: Session, rows) -> list[dict]:
    extras = source_lifecycle.source_extras(db, rows)
    return [{**privileged_source_view(r), **extras[r.id]} for r in rows]


# ── Public reference reads ──────────────────────────────────────────────

@reference_router.get("/jurisdictions", response_model=RegistryJurisdictionListResponse,
                      summary="Reference jurisdictions with support and freshness status")
def list_jurisdictions(
    country: Optional[str] = Query(None, max_length=2),
    level: Optional[JurisdictionLevel] = Query(None),
    parent_code: Optional[str] = Query(None, max_length=20),
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
):
    items = RegistryReadService(db).list_jurisdictions(country=country, level=level, parent_code=parent_code)
    items, next_cursor = paginate(items, page, key=lambda j: j["id"])
    return {"items": items, "next_cursor": next_cursor}


@reference_router.get("/coverage", summary="Published tax coverage (supported / limited / unsupported)")
def tax_coverage(
    state: Optional[str] = Query(None, pattern="^(SUPPORTED|LIMITED|UNSUPPORTED)$"),
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
):
    """Launch gate 07: what is approved, for Sales, Support and tenants.
    Published availability only; no drafts, gate evidence or tenant data."""
    from app.modules.tax.policy_service import COVERAGE_STATEMENT, coverage

    items = [c for c in coverage(db) if state is None or c["state"] == state]
    items, next_cursor = paginate(items, page,
                                  key=lambda c: f"{c['jurisdiction_code']}|{c['tax_type']}|{c['transaction_class']}")
    return {"statement": COVERAGE_STATEMENT, "items": items, "next_cursor": next_cursor}


@reference_router.get("/tax-types", summary="Reference tax types (for tenant pickers)")
def reference_tax_types(page: PageParams = Depends(), db: Session = Depends(get_db),
                        _user=Depends(get_current_user)):
    """Phase 5b: platform reference data (code and name), like jurisdictions."""
    from app.modules.tax.registry_models import TaxTypeDefinition

    rows, next_cursor = paginate(db.query(TaxTypeDefinition).order_by(TaxTypeDefinition.code,
                                                                      TaxTypeDefinition.id).all(), page)
    return {"items": [{"id": r.id, "code": r.code, "name": r.name} for r in rows], "next_cursor": next_cursor}


@reference_router.get("/rates", response_model=RateLookupResponse,
                      summary="Reference rate lookup (never an amount owed)")
def lookup_rates(
    jurisdiction_id: int = Query(...),
    tax_code: Optional[str] = Query(None, max_length=50),
    as_of: Optional[date] = Query(None, description="Jurisdiction-local legal date; defaults to today there"),
    known_at: Optional[datetime] = Query(None, description="Knowledge time (UTC); defaults to now"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
):
    return RegistryReadService(db).lookup_rates(
        jurisdiction_id=jurisdiction_id, tax_code=tax_code, as_of=as_of, known_at=known_at,
    )


@reference_router.get("/source-revisions/{revision_id}", response_model=SourceRevisionDetail,
                      summary="Privileged legal-source evidence lookup")
def get_source_revision(
    revision_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_capability("tax_registry.read")),
):
    return _source_views(db, [RegistryReadService(db).get_source_revision(revision_id)])[0]


# ── Readiness ───────────────────────────────────────────────────────────

@admin_router.get("/readiness", response_model=RegistryReadinessResponse,
                  summary="Are enough distinct, MFA-enrolled people in place to publish?")
def registry_readiness(
    db: Session = Depends(get_db),
    _user=Depends(require_capability("tax_registry.read")),
):
    """/auth/mfa/status reports enabled=True while platform step-up is retired,
    so it cannot show whether a TAX_PUBLISHER can pass the registry's
    always-on step-up. This reports actual enrolment."""
    from app.modules.auth import mfa_switch
    from app.modules.auth.models import PlatformRole, User, UserRole
    from app.modules.auth.mfa_service import is_mfa_enabled

    def _active(role):
        return db.query(User).filter(
            User.role == UserRole.SUPER_ADMIN, User.holds_platform_role(role), User.is_active.is_(True),
        ).all()

    reviewers = _active(PlatformRole.TAX_REVIEWER)
    publishers = _active(PlatformRole.TAX_PUBLISHER)
    publishers_mfa = sum(1 for u in publishers if is_mfa_enabled(db, u.id))
    step_up = bool(settings.TAX_REGISTRY_STEP_UP_REQUIRED)
    return {
        "step_up_required": step_up,
        "active_reviewers": len(reviewers),
        "active_publishers": len(publishers),
        "publishers_with_mfa": publishers_mfa,
        "reviewers_with_mfa": sum(1 for u in reviewers if is_mfa_enabled(db, u.id)),
        "ready": bool(reviewers) and (publishers_mfa > 0 if step_up else bool(publishers)),
        # Informational (24 Dec 2026, item 20): the staff MFA switch is off on this server, so step-up is skipped and
        # publishing works today. `ready` above is the go-live check and is not relaxed by this.
        "staff_mfa_switched_off": not mfa_switch.staff_mfa_required(),
    }


# ── Sources ─────────────────────────────────────────────────────────────

@admin_router.get("/source-revisions", response_model=SourceRevisionListResponse)
def list_source_revisions(
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    _user=Depends(require_capability("tax_registry.read")),
):
    rows, next_cursor = paginate(db.query(TaxLegalSourceRevision).order_by(TaxLegalSourceRevision.id).all(), page)
    return {"items": _source_views(db, rows), "next_cursor": next_cursor}


@admin_router.post("/source-revisions", response_model=SourceRevisionDetail, status_code=status.HTTP_201_CREATED)
def register_source_revision(
    data: RegisterSourceRevisionRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.write")),
):
    revision = TaxRegistryPipeline(db).register_source_revision(actor_id=current_user.id, **data.model_dump())
    db.commit()
    db.refresh(revision)
    return _source_views(db, [revision])[0]


@admin_router.post("/source-revisions/{revision_id}/retire", response_model=SourceRevisionDetail,
                   summary="Retire a source that has no captured evidence (nothing is deleted)")
def retire_source_revision(revision_id: int, data: SourceRetireRequest, db: Session = Depends(get_db),
                           current_user=Depends(require_capability("tax_registry.write"))):
    row = source_lifecycle.retire(db, actor_id=current_user.id, revision_id=revision_id, reason=data.reason)
    db.commit()
    return _source_views(db, [row])[0]


@admin_router.post("/source-revisions/{revision_id}/compare-sha256", response_model=SourceRevisionDetail,
                   summary="Compare the captured file's SHA-256 with an expected value (recorded in the audit log only)")
def compare_source_sha256(revision_id: int, data: SourceShaCompareRequest, db: Session = Depends(get_db),
                          current_user=Depends(require_capability("tax_registry.read"))):
    source_lifecycle.compare_sha256(db, actor_id=current_user.id, revision_id=revision_id, expected=data.expected_sha256)
    db.commit()
    return _source_views(db, [RegistryReadService(db).get_source_revision(revision_id)])[0]


@admin_router.post("/source-revisions/{revision_id}/evidence", response_model=SourceRevisionDetail)
def attach_source_evidence(
    revision_id: int,
    file: UploadFile = File(...),
    redistribution_permission: RedistributionPermission = Form(...),
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.write")),
):
    """Upload the captured artifact. The server computes the SHA-256 and sets
    retrieved_at and the storage location; no client-supplied hash exists.
    Over 25 MB is refused with 413 "File too large (max 25 MB)."; at most one
    byte past the limit is read into memory."""
    from app.core.exceptions import PayloadTooLargeException
    from app.modules.tax.registry_service import MAX_ARTIFACT_BYTES, MAX_ARTIFACT_MESSAGE

    try:
        content = file.file.read(MAX_ARTIFACT_BYTES + 1)
    finally:
        file.file.seek(0)
    if len(content) > MAX_ARTIFACT_BYTES:
        raise PayloadTooLargeException(MAX_ARTIFACT_MESSAGE)
    revision = TaxRegistryPipeline(db).attach_evidence(
        actor_id=current_user.id, revision_id=revision_id, content=content,
        media_type=file.content_type or "application/octet-stream", filename=file.filename,
        redistribution_permission=redistribution_permission,
    )
    db.commit()
    db.refresh(revision)
    return _source_views(db, [revision])[0]


# ── Staging pipeline ────────────────────────────────────────────────────

@admin_router.get("/staged-rates", response_model=StagedRateListResponse)
def list_staged_rates(
    status_filter: Optional[StagedRateStatus] = Query(None, alias="status"),
    country: Optional[str] = Query(None, min_length=2, max_length=2, pattern="^[A-Za-z]{2}$",
                                   description="ISO country code: rows whose component's jurisdiction is in that country"),
    tax_code: Optional[str] = Query(None, max_length=50),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    cursor: Optional[str] = Query(None, max_length=512, description="next_cursor of the previous page"),
    include_withdrawn: bool = False,
    db: Session = Depends(get_db),
    _user=Depends(require_capability("tax_registry.read")),
):
    # Keeps its existing skip/limit (default 100, max 500); cursor is additive.
    query = db.query(TaxRateStaging)
    if status_filter is not None:
        query = query.filter(TaxRateStaging.status == status_filter)
    elif not include_withdrawn:
        query = query.filter(TaxRateStaging.status != StagedRateStatus.WITHDRAWN)
    if country or tax_code:
        from sqlalchemy import func, or_

        from app.modules.tax.registry_models import TaxComponent, TaxJurisdiction

        if country:
            cc = country.upper()
            query = (query.join(TaxComponent, TaxComponent.id == TaxRateStaging.component_id)
                     .join(TaxJurisdiction, TaxJurisdiction.id == TaxComponent.jurisdiction_id)
                     .filter(or_(func.upper(TaxJurisdiction.country_code) == cc, TaxJurisdiction.code == cc,
                                 TaxJurisdiction.code.like(f"{cc}-%"))))
        if tax_code:
            query = query.filter(func.upper(TaxRateStaging.tax_code) == tax_code.strip().upper())
    total = query.count()
    after = decode_cursor(cursor)
    query = query.order_by(TaxRateStaging.id)
    query = query.filter(TaxRateStaging.id > int(after)) if after is not None else query.offset(skip)
    rows = query.limit(limit + 1).all()
    more = len(rows) > limit
    rows = rows[:limit]
    context = _staged_context(db, rows)
    return {"items": [staged_view(r, context.get(r.id, {})) for r in rows], "total": total,
            "next_cursor": encode_cursor(rows[-1].id) if more and rows else None}


@admin_router.get("/rate-versions/for-key", summary="Published versions of one rate key (for the Supersedes picker)")
def rate_versions_for_key(
    component_id: int = Query(..., ge=1),
    tax_code: str = Query(..., min_length=1, max_length=50),
    product_scope: str = Query("GENERAL", max_length=100),
    db: Session = Depends(get_db),
    _user=Depends(require_capability("tax_registry.read")),
):
    """Read-only. Every published version of the key (component + tax code + product scope), newest first; an empty list
    means the change would be the first rate for this key."""
    return {"items": TaxRegistryPipeline(db).versions_for_key(component_id, tax_code, product_scope)}


@admin_router.get("/staged-rates/{staged_id}", response_model=StagedRateResponse)
def get_staged_rate(
    staged_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_capability("tax_registry.read")),
):
    return staged_view(TaxRegistryPipeline(db).get_staged(staged_id))


@admin_router.get("/staged-rates/{staged_id}/comparison",
                  summary="Old and new side by side: the staged rate, the rate(s) it replaces or overlaps, checks")
def compare_staged_rate(
    staged_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_capability("tax_registry.read")),
):
    """Phase 5a (P3 change review). Read-only; platform data only."""
    pipeline = TaxRegistryPipeline(db)
    row = pipeline.get_staged(staged_id)
    return {"staged": staged_view(row), **pipeline.comparison(row), "published_version": _published_version(db, row)}


def _published_version(db: Session, row) -> Optional[dict]:
    """For a published proposal (24 Dec 2026, item 16): the rate version it became, when, and who published it as
    "Name (email)", so the panel can say "This is the active rate" instead of "No ACTIVE rate yet"."""
    from app.core.people import person_label
    from app.modules.auth.models import User
    from app.modules.tax.registry_models import TaxChangeApproval, TaxRateVersion

    if not row.published_rate_version_id:
        return None
    version = db.get(TaxRateVersion, row.published_rate_version_id)
    if version is None:
        return None
    change = db.get(TaxChangeApproval, row.change_approval_id) if row.change_approval_id else None
    by = db.get(User, change.publisher_user_id) if change is not None and change.publisher_user_id else None
    return {"id": version.id, "status": version.status.name if version.status else None,
            "published_at": version.published_at.isoformat() if version.published_at else None,
            "published_by_label": person_label(by)}


@admin_router.post("/staged-rates", response_model=StagedRateResponse, status_code=status.HTTP_201_CREATED)
def stage_rate(
    data: StageRateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.write")),
):
    payload = data.model_dump()
    row = TaxRegistryPipeline(db).stage(
        actor_id=current_user.id, origin=StagingOrigin.MANUAL,
        raw_payload=data.model_dump(mode="json"), **payload,
    )
    db.commit()
    db.refresh(row)
    return staged_view(row)


@admin_router.patch("/staged-rates/{staged_id}", response_model=StagedRateResponse)
def amend_staged_rate(
    staged_id: int,
    data: AmendRateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.write")),
):
    row = TaxRegistryPipeline(db).amend(
        actor_id=current_user.id, staged_id=staged_id, changes=data.model_dump(exclude_unset=True),
    )
    db.commit()
    db.refresh(row)
    return staged_view(row)


@admin_router.post("/staged-rates/{staged_id}/adopt", response_model=StagedRateResponse)
def adopt_ai_proposal(
    staged_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.write")),
):
    row = TaxRegistryPipeline(db).adopt(actor_id=current_user.id, staged_id=staged_id)
    db.commit()
    db.refresh(row)
    return staged_view(row)


@admin_router.post("/staged-rates/{staged_id}/validate", response_model=StagedRateResponse)
def validate_staged_rate(
    staged_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.write")),
):
    row = TaxRegistryPipeline(db).validate(actor_id=current_user.id, staged_id=staged_id)
    db.commit()
    db.refresh(row)
    return staged_view(row)


@admin_router.post("/staged-rates/{staged_id}/submit", response_model=StagedRateResponse)
def submit_staged_rate(
    staged_id: int,
    data: SubmitRateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.write")),
):
    row = TaxRegistryPipeline(db).submit(actor_id=current_user.id, staged_id=staged_id, reason=data.reason)
    db.commit()
    db.refresh(row)
    return staged_view(row)


@admin_router.post("/staged-rates/{staged_id}/approve", response_model=StagedRateResponse)
def approve_staged_rate(
    staged_id: int,
    data: StepUpRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.approve")),
):
    reason = require_decision_reason(data.reason, "approve")
    require_tax_step_up(db, current_user, data)
    row = TaxRegistryPipeline(db).approve(actor_id=current_user.id, staged_id=staged_id, reason=reason)
    db.commit()
    db.refresh(row)
    return staged_view(row)


@admin_router.post("/staged-rates/{staged_id}/reject", response_model=StagedRateResponse)
def reject_staged_rate(
    staged_id: int,
    data: RejectRateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.approve")),
):
    reason = require_decision_reason(data.reason, "reject")
    row = TaxRegistryPipeline(db).reject(actor_id=current_user.id, staged_id=staged_id, reason=reason)
    db.commit()
    db.refresh(row)
    return staged_view(row)


@admin_router.post("/staged-rates/{staged_id}/withdraw", response_model=StagedRateResponse,
                   summary="Withdraw a staged rate that was never submitted")
def withdraw_staged_rate(
    staged_id: int,
    data: RejectRateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.read")),
):
    reason = require_decision_reason(data.reason, "withdraw")
    row = TaxRegistryPipeline(db).withdraw(actor=current_user, staged_id=staged_id, reason=reason)
    db.commit()
    db.refresh(row)
    return staged_view(row)


@admin_router.post("/staged-rates/{staged_id}/publish", response_model=PublishedRateResponse)
def publish_staged_rate(
    staged_id: int,
    data: StepUpRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.approve")),
):
    reason = require_decision_reason(data.reason, "publish")
    require_tax_step_up(db, current_user, data)
    pipeline = TaxRegistryPipeline(db)
    version = pipeline.publish(actor_id=current_user.id, staged_id=staged_id, reason=reason)
    db.commit()
    row = pipeline.get_staged(staged_id)
    return {"staged_rate": staged_view(row), "rate_version_id": version.id, "predecessor_id": version.predecessor_id}


# ═════════════════════════════════════════════════════════════════════════
# Phase 2 — platform market availability and tax-code taxonomy
# Same roles and controls as rates: TAX_REVIEWER drafts/validates/submits;
# a different TAX_PUBLISHER approves and publishes with MFA step-up.
# ═════════════════════════════════════════════════════════════════════════

def _market_view(db: Session, row) -> dict:
    return with_warnings(db, [row], view_availability)[0]


@admin_router.get("/market-availability", summary="List market availability versions")
def list_market_availability(
    status_filter: Optional[PlatformVersionStatus] = Query(None, alias="status"),
    include_withdrawn: bool = False,
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    _user=Depends(require_capability("tax_registry.read")),
):
    q = db.query(TaxMarketAvailabilityVersion)
    if status_filter is not None:
        q = q.filter(TaxMarketAvailabilityVersion.status == status_filter)
    elif not include_withdrawn:
        q = q.filter(TaxMarketAvailabilityVersion.status != PlatformVersionStatus.WITHDRAWN)
    rows, next_cursor = paginate(q.order_by(TaxMarketAvailabilityVersion.id).all(), page)
    return {"items": with_warnings(db, rows, view_availability), "next_cursor": next_cursor}


@admin_router.get("/market-availability/class-support",
                  summary="Which active rule pack and published tax code support a transaction class")
def market_class_support(jurisdiction_id: int, tax_type_id: int, transaction_class: TransactionClass,
                         db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.draft_hygiene import class_support

    return class_support(db, jurisdiction_id=jurisdiction_id, tax_type_id=tax_type_id, transaction_class=transaction_class)


@admin_router.post("/market-availability", status_code=status.HTTP_201_CREATED, summary="Draft a market availability version")
def draft_market_availability(
    data: AvailabilityDraftRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.write")),
):
    payload = data.model_dump(exclude_none=True)
    own_number = payload.pop("fill_own_number", False)
    row = MarketAvailabilityService(db).draft(actor_id=current_user.id, **payload)
    if own_number:
        from app.modules.tax.gate_fill import fill_own_number

        row = fill_own_number(db, current_user.id, row)
    db.commit()
    return _market_view(db, row)


@admin_router.patch("/market-availability/{version_id}", summary="Amend a draft availability version")
def amend_market_availability(
    version_id: int,
    data: AvailabilityAmendRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.write")),
):
    row = MarketAvailabilityService(db).amend(actor_id=current_user.id, version_id=version_id,
                                              changes=data.model_dump(exclude_unset=True))
    db.commit()
    return _market_view(db, row)


@admin_router.get("/market-availability/gate-references", summary="Records a launch gate's evidence can point to")
def market_gate_references(country: Optional[str] = Query(None, max_length=10), db: Session = Depends(get_db),
                           _user=Depends(require_capability("tax_registry.read"))):
    return tcc_guidance.gate_references(db, country)


@admin_router.get("/market-availability/{version_id}/tenant-deciders",
                  summary="Who may decide companies' requests for this market, and whether you may (display only)")
def market_tenant_deciders(version_id: int, db: Session = Depends(get_db),
                           current_user=Depends(require_capability("tax_registry.read"))):
    return tcc_guidance.tenant_deciders(db, MarketAvailabilityService(db).get(version_id), current_user)


@admin_router.post("/market-availability/batch/{action}",
                   summary="Approve, reject or publish several markets of one country; each checked and recorded separately (MFA)")
def decide_markets(action: Literal["approve", "reject", "publish"], data: MarketBatchRequest, db: Session = Depends(get_db),
                   current_user=Depends(require_capability("tax_registry.approve"))):
    from app.modules.tax import market_batch

    reason = require_decision_reason(data.reason, action)
    return market_batch.decide(db, current_user, data.ids, action, reason, before_change=lambda: require_tax_step_up(
        db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code)))


def _availability_action(action: str, capability: str, step_up: bool):
    def handler(
        version_id: int,
        db: Session = Depends(get_db),
        current_user=Depends(require_capability(capability)),
        data: Optional[PolicyActionRequest] = None,
    ):
        data = data or PolicyActionRequest()
        decision = require_decision_reason(data.reason, action) if action in ("approve", "reject", "publish") else None
        if step_up:
            require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))
        svc = MarketAvailabilityService(db)
        kwargs = {"actor_id": current_user.id, "version_id": version_id}
        if action == "submit":
            if not (data.reason or "").strip():
                raise BadRequestException("A reason is required.")
            kwargs["reason"] = data.reason
        if decision is not None:
            kwargs["reason"] = decision
        if action == "publish":                     # Phase 8 PR 2: now, or scheduled
            kwargs.update(activate_at_local=data.activate_at_local, timezone=data.timezone,
                          utc_offset=data.utc_offset)
        row = getattr(svc, action)(**kwargs)
        db.commit()
        return _market_view(db, row)
    return handler


for _action, _cap, _step_up in (("validate", "tax_registry.write", False), ("submit", "tax_registry.write", False),
                                ("approve", "tax_registry.approve", True), ("reject", "tax_registry.approve", False),
                                ("publish", "tax_registry.approve", True)):
    admin_router.add_api_route(
        f"/market-availability/{{version_id}}/{_action}", _availability_action(_action, _cap, _step_up),
        methods=["POST"], summary=f"{_action.capitalize()} a market availability version",
    )


class MarketPauseRequest(PolicyActionRequest):
    action: Literal["pause", "resume"]


class MarketPauseDecision(PolicyActionRequest):
    approve: bool


@admin_router.get("/market-pause", summary="Every country whose tax is open or paused, and any request waiting")
def list_market_pauses(db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.market_pause import list_states

    return {"items": list_states(db)}


@admin_router.get("/market-pause/{country}", summary="Is this country's tax open or paused, and is a request waiting")
def market_pause_state(country: str, db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.market_pause import MarketPauseService

    return MarketPauseService(db, country).state()


@admin_router.post("/market-pause/{country}/request", status_code=status.HTTP_201_CREATED,
                   summary="Ask to pause or resume every sale type of a country at once")
def request_market_pause(country: str, data: MarketPauseRequest, db: Session = Depends(get_db),
                         current_user=Depends(require_capability("tax_registry.write"))):
    from app.modules.tax.market_pause import MarketPauseService

    reason = require_decision_reason(data.reason, data.action)
    answer = MarketPauseService(db, country).request(actor_id=current_user.id, action=data.action, reason=reason)
    db.commit()
    return answer


@admin_router.post("/market-pause/{country}/decide", summary="Carry out or turn down the waiting request (a different person)")
def decide_market_pause(country: str, data: MarketPauseDecision, db: Session = Depends(get_db),
                        current_user=Depends(require_capability("tax_registry.approve"))):
    from app.modules.tax.market_pause import MarketPauseService

    reason = require_decision_reason(data.reason, "approve" if data.approve else "reject")
    if data.approve:
        require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))
    answer = MarketPauseService(db, country).decide(actor_id=current_user.id, approve=data.approve, reason=reason)
    db.commit()
    return answer


@admin_router.get("/tax-code-sets", summary="List tax-code set versions")
def list_tax_code_sets(page: PageParams = Depends(), db: Session = Depends(get_db),
                       _user=Depends(require_capability("tax_registry.read")), include_withdrawn: bool = False):
    q = db.query(TaxCodeSetVersion)
    if not include_withdrawn:
        q = q.filter(TaxCodeSetVersion.status != PlatformVersionStatus.WITHDRAWN)
    rows, next_cursor = paginate(q.order_by(TaxCodeSetVersion.id).all(), page)
    return {"items": [view_code_set(db, r) for r in rows], "next_cursor": next_cursor}


@admin_router.post("/tax-code-sets", status_code=status.HTTP_201_CREATED, summary="Draft a tax-code set version")
def draft_tax_code_set(data: CodeSetDraftRequest, db: Session = Depends(get_db),
                       current_user=Depends(require_capability("tax_registry.write"))):
    row = TaxCodeSetService(db).draft(actor_id=current_user.id, **data.model_dump())
    db.commit()
    return view_code_set(db, row)


@admin_router.put("/tax-code-sets/{version_id}/codes", summary="Add or update a tax code in a draft set")
def upsert_tax_code(version_id: int, data: TaxCodeUpsertRequest, db: Session = Depends(get_db),
                    current_user=Depends(require_capability("tax_registry.write"))):
    TaxCodeSetService(db).upsert_code(actor_id=current_user.id, version_id=version_id, **data.model_dump())
    db.commit()
    return view_code_set(db, TaxCodeSetService(db).get(version_id))


@admin_router.delete("/tax-code-sets/{version_id}/codes/{code}", summary="Remove a tax code from a draft set")
def remove_tax_code(version_id: int, code: str, db: Session = Depends(get_db),
                    current_user=Depends(require_capability("tax_registry.write"))):
    TaxCodeSetService(db).remove_code(actor_id=current_user.id, version_id=version_id, code=code)
    db.commit()
    return view_code_set(db, TaxCodeSetService(db).get(version_id))


def _code_set_action(action: str, capability: str, step_up: bool):
    def handler(
        version_id: int,
        db: Session = Depends(get_db),
        current_user=Depends(require_capability(capability)),
        data: Optional[PolicyActionRequest] = None,
    ):
        data = data or PolicyActionRequest()
        decision = require_decision_reason(data.reason, action) if action in ("approve", "reject", "publish") else None
        if step_up:
            require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))
        svc = TaxCodeSetService(db)
        kwargs = {"actor_id": current_user.id, "version_id": version_id}
        if action == "submit":
            if not (data.reason or "").strip():
                raise BadRequestException("A reason is required.")
            kwargs["reason"] = data.reason
        if decision is not None:
            kwargs["reason"] = decision
        row = getattr(svc, action)(**kwargs)
        db.commit()
        return view_code_set(db, row)
    return handler


for _action, _cap, _step_up in (("validate", "tax_registry.write", False), ("submit", "tax_registry.write", False),
                                ("approve", "tax_registry.approve", True), ("reject", "tax_registry.approve", False),
                                ("publish", "tax_registry.approve", True)):
    admin_router.add_api_route(
        f"/tax-code-sets/{{version_id}}/{_action}", _code_set_action(_action, _cap, _step_up),
        methods=["POST"], summary=f"{_action.capitalize()} a tax-code set version",
    )


# ═════════════════════════════════════════════════════════════════════════
# Phase 3b — native rule packs (UK, Australia). Two-person review: a
# TAX_REVIEWER registers, attaches golden tests and submits; a different
# TAX_PUBLISHER (the tax lead) approves and publishes with MFA step-up.
# ═════════════════════════════════════════════════════════════════════════

@admin_router.get("/rule-packs/catalogue", summary="Native rule packs available in code, with their declarations")
def rule_pack_catalogue(db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.engines import rule_pack_class
    from app.modules.tax.rule_pack_integrity import coded_versions

    registered = {}
    for code, version in db.query(TaxRulePackVersion.code, TaxRulePackVersion.version).filter(
            TaxRulePackVersion.status != PlatformVersionStatus.WITHDRAWN):
        registered.setdefault(code, set()).add(str(version))
    items = []
    for code, pack in sorted(RulePackService.catalogue().items()):
        declared = pack.declaration()
        declared["source_dependencies"] = [source_dependency_status(db, ref) for ref in pack.source_refs]
        # Every coded version (24 Dec 2026, item 23), and whether the registry has it yet.
        declared["versions"] = [{**v, "registered": v["version"] in registered.get(code, set()),
                                 "retained": tcc_guidance.is_retained(code, v["version"], v["code_hash"]),
                                 "source_refs": list(getattr(rule_pack_class(code, v["version"]), "source_refs", ()) or ())}
                                for v in coded_versions(code)]
        items.append(declared)
    return {"items": items}


@admin_router.get("/rule-packs", summary="List rule-pack registry versions")
def list_rule_packs(page: PageParams = Depends(), db: Session = Depends(get_db),
                    _user=Depends(require_capability("tax_registry.read")), include_withdrawn: bool = False):
    all_rows = db.query(TaxRulePackVersion).order_by(TaxRulePackVersion.id).all()
    registered = {r.code: set() for r in all_rows}
    for r in all_rows:
        if r.status != PlatformVersionStatus.WITHDRAWN:
            registered[r.code].add(str(r.version))
    rows, next_cursor = paginate([r for r in all_rows if include_withdrawn or r.status != PlatformVersionStatus.WITHDRAWN], page)
    # Items 23 to 25: which coded pack each row runs, newer coded versions, and its own sources live. Read-only.
    return {"items": [panel_view(db, r, registered[r.code]) for r in rows], "next_cursor": next_cursor}


@admin_router.get("/rule-packs/{version_id}/checklist", summary="Sign-off checklist of one version, from live data")
def rule_pack_checklist(version_id: int, db: Session = Depends(get_db),
                        _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.rule_pack_panel import checklist

    return checklist(db, RulePackService(db).get(version_id))


# ═════════════════════════════════════════════════════════════════════════
# Tax Control Center B1 — approvals inbox (screen P8). Tax roles only;
# platform records only (no tenant data).
# ═════════════════════════════════════════════════════════════════════════

# Every kind the inbox builds, so the screen's filter (incl. activation
# cancellations and rollbacks) is never refused with a 422.
from app.modules.tax.approvals_inbox import KINDS as _INBOX_KINDS  # noqa: E402
_INBOX_KIND_PATTERN = "^(" + "|".join(_INBOX_KINDS) + ")$"


@admin_router.get("/approvals-inbox", summary="Platform tax changes awaiting approval, with can_approve per item")
def approvals_inbox(
    kind: Optional[str] = Query(None, pattern=_INBOX_KIND_PATTERN),
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    current_user=Depends(require_capability("tax_registry.read")),
):
    from app.modules.tax.approvals_inbox import approvals_inbox as build, item_key

    items, next_cursor = paginate(build(db, current_user, kind), page, key=item_key)
    return {"items": items, "next_cursor": next_cursor}


@admin_router.get("/approvals-history", summary="Decided platform tax changes: outcome, who decided, when and why")
def approvals_history(
    kind: Optional[str] = Query(None, pattern=_INBOX_KIND_PATTERN),
    page: PageParams = Depends(),
    db: Session = Depends(get_db),
    _user=Depends(require_capability("tax_registry.read")),
):
    """The inbox's "Decided" tab (24 Dec 2026): one entry per decision, newest first, with the decider as
    "Name (email)" (staff only, like the rest of this router) and the value it was about ("20%")."""
    from app.core.people import person_label
    from app.modules.auth.models import User
    from app.modules.tax.approvals_inbox import approvals_history as build

    items, next_cursor = paginate(build(db, kind), page, key=lambda e: f"{e['kind']}:{e['id']}:{e['outcome']}")
    ids = {e[k] for e in items for k in ("decided_by", "submitted_by") if e.get(k)}
    users = {u.id: u for u in db.query(User).filter(User.id.in_(ids or [0]))}
    for e in items:
        e["decided_by_label"] = person_label(users.get(e["decided_by"]), "a removed account") if e.get("decided_by") else None
        e["submitted_by_label"] = person_label(users.get(e.get("submitted_by")), "a removed account") \
            if e.get("submitted_by") else None
    return {"items": items, "next_cursor": next_cursor}


# ═════════════════════════════════════════════════════════════════════════
# Phase 5b (G-5a-1, G-5a-3): reference pickers and tax-staff names for the
# Tax Control Center. Read-only, tax roles only, paged (B3). Creating or
# editing authorities, tax types or components stays deferred (B2).
# ═════════════════════════════════════════════════════════════════════════

@admin_router.get("/authorities", summary="Tax authorities (read-only picker list)")
def list_authorities(page: PageParams = Depends(), db: Session = Depends(get_db),
                     _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.registry_models import TaxAuthority, TaxJurisdiction

    rows = db.query(TaxAuthority).order_by(TaxAuthority.code, TaxAuthority.id).all()
    rows, next_cursor = paginate(rows, page)
    codes = {j.id: j.code for j in db.query(TaxJurisdiction).filter(
        TaxJurisdiction.id.in_([r.jurisdiction_id for r in rows if r.jurisdiction_id]))}
    return {"items": [{"id": r.id, "code": r.code, "name": r.name, "jurisdiction_id": r.jurisdiction_id,
                       "jurisdiction_code": codes.get(r.jurisdiction_id)} for r in rows],
            "next_cursor": next_cursor}


@admin_router.get("/tax-types", summary="Tax types (read-only picker list)")
def list_tax_types(page: PageParams = Depends(), db: Session = Depends(get_db),
                   _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.registry_models import TaxTypeDefinition

    rows, next_cursor = paginate(db.query(TaxTypeDefinition).order_by(TaxTypeDefinition.code,
                                                                      TaxTypeDefinition.id).all(), page)
    return {"items": [{"id": r.id, "code": r.code, "name": r.name} for r in rows], "next_cursor": next_cursor}


@admin_router.get("/components", summary="Tax components (read-only picker list)")
def list_components(jurisdiction_id: Optional[int] = Query(None), page: PageParams = Depends(),
                    db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.registry_models import TaxComponent

    q = db.query(TaxComponent)
    if jurisdiction_id is not None:
        q = q.filter(TaxComponent.jurisdiction_id == jurisdiction_id)
    rows, next_cursor = paginate(q.order_by(TaxComponent.code, TaxComponent.id).all(), page)
    return {"items": [{"id": r.id, "code": r.code, "name": r.name, "jurisdiction_id": r.jurisdiction_id,
                       "jurisdiction_code": r.jurisdiction.code if r.jurisdiction else None,
                       "tax_type_id": r.tax_type_id, "tax_type": r.tax_type.code if r.tax_type else None,
                       "is_cumulative": r.is_cumulative, "is_active": r.is_active} for r in rows],
            "next_cursor": next_cursor}


@admin_router.get("/evidence-bundles/{kind}/{record_id}",
                  summary="Audit-evidence bundle for a source, rate, tax-code set, rule pack or market availability")
def platform_evidence_bundle(kind: str, record_id: int, format: str = Query("json", pattern="^(json|html)$"),
                             db: Session = Depends(get_db),
                             current_user=Depends(require_capability("tax_registry.read"))):
    """Phase 5c (gate 06): platform data only, tax roles only; sealed with
    its own SHA-256 and audited."""
    from fastapi.responses import HTMLResponse

    from app.modules.tax.evidence_bundle import platform_bundle, render_html

    bundle = platform_bundle(db, current_user, kind, record_id)
    if format == "html":
        return HTMLResponse(render_html(bundle), headers={"Cache-Control": "no-store", "X-Bundle-SHA256": bundle["bundle_sha256"]})
    return bundle


@admin_router.get("/people", summary="Names of the platform tax staff (for inbox and history)")
def list_tax_people(page: PageParams = Depends(), db: Session = Depends(get_db),
                    _user=Depends(require_capability("tax_registry.read"))):
    """Only platform users holding a tax role (TAX_REVIEWER / TAX_PUBLISHER): id, name, email, label ("Name (email)", or the
    email when there is no name: two staff named alike stay distinguishable, 24 Dec 2026) and role. Staff only: no other
    platform users, no tenant users."""
    from app.core.people import person_label
    from sqlalchemy import or_

    from app.modules.auth.models import PlatformRole, User, UserRole

    def _held(u):
        return [r for r in (PlatformRole.TAX_REVIEWER, PlatformRole.TAX_PUBLISHER) if u.has_platform_role(r)]

    def _tax_role_name(u):
        held = _held(u)
        return held[0].name if held else (u.platform_role.name if u.platform_role else None)

    rows = db.query(User).filter(
        User.role == UserRole.SUPER_ADMIN, User.organization_id.is_(None),
        or_(User.holds_platform_role(PlatformRole.TAX_REVIEWER), User.holds_platform_role(PlatformRole.TAX_PUBLISHER)),
    ).order_by(User.id).all()
    rows, next_cursor = paginate(rows, page)
    return {"items": [{"id": u.id, "name": f"{u.first_name or ''} {u.last_name or ''}".strip() or u.email or f"User {u.id}",
                       "email": u.email, "label": person_label(u, f"User {u.id}"),
                       "platform_role": _tax_role_name(u), "platform_roles": [r.name for r in _held(u)], "active": bool(u.is_active)} for u in rows],
            "next_cursor": next_cursor}


@admin_router.post("/rule-packs", status_code=status.HTTP_201_CREATED, summary="Register a coded rule pack as a draft")
def register_rule_pack(data: RulePackRegisterRequest, db: Session = Depends(get_db),
                       current_user=Depends(require_capability("tax_registry.write"))):
    row = RulePackService(db).register(actor_id=current_user.id, code=data.code, notes=data.notes,
                                       valid_from=data.valid_from, version=data.version)
    db.commit()
    return panel_view(db, row)


@admin_router.patch("/rule-packs/{version_id}", summary="Attach the golden-test report or notes to a draft pack")
def amend_rule_pack(version_id: int, data: RulePackAmendRequest, db: Session = Depends(get_db),
                    current_user=Depends(require_capability("tax_registry.write"))):
    changes = data.model_dump(exclude_unset=True)
    row = RulePackService(db).amend(actor_id=current_user.id, version_id=version_id, changes=changes)
    db.commit()
    return panel_view(db, row)


def _rule_pack_action(action: str, capability: str, step_up: bool):
    def handler(
        version_id: int,
        db: Session = Depends(get_db),
        current_user=Depends(require_capability(capability)),
        data: Optional[PolicyActionRequest] = None,
    ):
        data = data or PolicyActionRequest()
        decision = require_decision_reason(data.reason, action) if action in ("approve", "reject", "publish") else None
        if step_up:
            require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))
        svc = RulePackService(db)
        kwargs = {"actor_id": current_user.id, "version_id": version_id}
        if action == "submit":
            if not (data.reason or "").strip():
                raise BadRequestException("A reason is required.")
            kwargs["reason"] = data.reason
        if decision is not None:
            kwargs["reason"] = decision
        if action == "publish":                     # Phase 8 PR 2: now, or scheduled
            kwargs.update(activate_at_local=data.activate_at_local, timezone=data.timezone,
                          utc_offset=data.utc_offset)
        row = getattr(svc, action)(**kwargs)
        db.commit()
        return panel_view(db, row)
    return handler


for _action, _cap, _step_up in (("validate", "tax_registry.write", False), ("submit", "tax_registry.write", False),
                                ("approve", "tax_registry.approve", True), ("reject", "tax_registry.approve", False),
                                ("publish", "tax_registry.approve", True)):
    admin_router.add_api_route(
        f"/rule-packs/{{version_id}}/{_action}", _rule_pack_action(_action, _cap, _step_up),
        methods=["POST"], summary=f"{_action.capitalize()} a rule-pack version",
    )


# ═════════════════════════════════════════════════════════════════════════
# Phase 8 PR 2 — cancelling a scheduled activation: a TAX_PUBLISHER (or the
# submitting TAX_REVIEWER) proposes with a reason; a different TAX_PUBLISHER
# approves with MFA step-up. Approving returns the version to APPROVED.
# ═════════════════════════════════════════════════════════════════════════

# 28 Dec 2026, item 47: withdraw a draft nobody submitted. Open to the person who drafted it and to Tax Reviewers, so the
# route needs only the read capability; the service checks who. No MFA: nothing in force changes.
def _withdraw(service, view):
    def handler(version_id: int, data: Optional[PolicyActionRequest] = None, db: Session = Depends(get_db),
                current_user=Depends(require_capability("tax_registry.read"))):
        reason = require_decision_reason(data.reason if data else None, "withdraw")
        row = service(db).withdraw(actor=current_user, version_id=version_id, reason=reason)
        db.commit()
        return view(db, row)
    return handler


for _path, _service, _view, _noun in (
        ("tax-code-sets", TaxCodeSetService, view_code_set, "tax-code set version"),
        ("market-availability", MarketAvailabilityService, lambda db, row: _market_view(db, row), "market availability version"),
        ("rule-packs", RulePackService, lambda db, row: panel_view(db, row), "rule-pack version")):
    admin_router.add_api_route(f"/{_path}/{{version_id}}/withdraw", _withdraw(_service, _view), methods=["POST"],
                               summary=f"Withdraw a {_noun} that was never submitted")


def _cancel_schedule(kind: str):
    def handler(version_id: int, data: ActivationCancelRequest, db: Session = Depends(get_db),
                current_user=Depends(require_capability("tax_registry.read"))):
        c = ActivationCancellationService(db).propose(actor=current_user, kind=kind, version_id=version_id,
                                                      reason=data.reason)
        db.commit()
        return view_cancellation(c)
    return handler


for _kind, _path in (("rule_pack", "rule-packs"), ("market_availability", "market-availability")):
    admin_router.add_api_route(f"/{_path}/{{version_id}}/cancel-schedule", _cancel_schedule(_kind), methods=["POST"],
                               status_code=status.HTTP_201_CREATED,
                               summary="Propose cancelling a scheduled activation (two-person)")


@admin_router.get("/activation-cancellations", summary="Activation cancellation requests")
def list_activation_cancellations(page: PageParams = Depends(), db: Session = Depends(get_db),
                                  _user=Depends(require_capability("tax_registry.read"))):
    rows = db.query(TaxActivationCancellation).order_by(TaxActivationCancellation.id.desc()).all()
    items, next_cursor = paginate(rows, page)
    return {"items": [view_cancellation(c) for c in items], "next_cursor": next_cursor}


def _decide_cancellation(approve: bool):
    def handler(cancellation_id: int, data: Optional[PolicyActionRequest] = None, db: Session = Depends(get_db),
                current_user=Depends(require_capability("tax_registry.approve"))):
        data = data or PolicyActionRequest()
        reason = optional_decision_reason(data.reason, "approve") if approve else require_decision_reason(data.reason, "reject")
        if approve:
            require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))
        c = ActivationCancellationService(db).decide(actor_id=current_user.id, cancellation_id=cancellation_id,
                                                     approve=approve, reason=reason)
        db.commit()
        return view_cancellation(c)
    return handler


admin_router.add_api_route("/activation-cancellations/{cancellation_id}/approve", _decide_cancellation(True),
                           methods=["POST"], summary="Approve cancelling a scheduled activation (MFA step-up)")
admin_router.add_api_route("/activation-cancellations/{cancellation_id}/reject", _decide_cancellation(False),
                           methods=["POST"], summary="Reject cancelling a scheduled activation")


# ═════════════════════════════════════════════════════════════════════════
# Phase 8 PR 3 — emergency rollback: a TAX_PUBLISHER proposes with a reason
# and a severity; a different TAX_PUBLISHER approves with MFA step-up and it
# applies at once. Platform output is aggregate (T13).
# ═════════════════════════════════════════════════════════════════════════

@admin_router.get("/rollbacks", summary="Emergency rollback requests")
def list_rollbacks(page: PageParams = Depends(), db: Session = Depends(get_db),
                   _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.policy_models import TaxRollbackRequest
    from app.modules.tax.rollback_service import view_rollback

    rows = db.query(TaxRollbackRequest).order_by(TaxRollbackRequest.id.desc()).all()
    items, next_cursor = paginate(rows, page)
    return {"items": [view_rollback(r) for r in items], "next_cursor": next_cursor}


@admin_router.get("/rollbacks/candidates", summary="Earlier versions a version can be rolled back to")
def rollback_candidates(kind: str, version_id: int, db: Session = Depends(get_db),
                        _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.rollback_service import RollbackService

    return {"items": RollbackService(db).candidates(kind, version_id)}


@admin_router.post("/rollbacks", status_code=status.HTTP_201_CREATED, summary="Propose an emergency rollback")
def propose_rollback(data: RollbackProposeRequest, db: Session = Depends(get_db),
                     current_user=Depends(require_capability("tax_registry.approve"))):
    from app.modules.tax.rollback_service import RollbackService, view_rollback

    row = RollbackService(db).propose(actor_id=current_user.id, **data.model_dump())
    db.commit()
    return view_rollback(row)


def _decide_rollback(action: str):
    def handler(request_id: int, data: Optional[PolicyActionRequest] = None, db: Session = Depends(get_db),
                current_user=Depends(require_capability("tax_registry.approve"))):
        from app.modules.tax.rollback_service import RollbackService, view_rollback

        data = data or PolicyActionRequest()
        svc = RollbackService(db)
        if action == "approve":
            reason = optional_decision_reason(data.reason, "approve")
            require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))
            row = svc.decide(actor_id=current_user.id, request_id=request_id, approve=True, reason=reason)
        elif action == "reject":
            reason = require_decision_reason(data.reason, "reject")
            row = svc.decide(actor_id=current_user.id, request_id=request_id, approve=False, reason=reason)
        else:
            row = svc.withdraw(actor_id=current_user.id, request_id=request_id)
        db.commit()
        return view_rollback(row)
    return handler


for _action in ("approve", "reject", "withdraw"):
    admin_router.add_api_route(f"/rollbacks/{{request_id}}/{_action}", _decide_rollback(_action), methods=["POST"],
                               summary=f"{_action.capitalize()} an emergency rollback request")


# ═════════════════════════════════════════════════════════════════════════
# Phase 8 PR 4 — retroactive analysis: previews (gate for retroactive rate
# and pack versions) and FULL analyses. Aggregates only (T13); amounts are
# banded when fewer than 3 organizations are affected.
# ═════════════════════════════════════════════════════════════════════════

@admin_router.post("/retro-previews/{kind}/{subject_id}", status_code=status.HTTP_201_CREATED,
                   summary="Run a retroactive analysis preview for a staged rate or pack version")
def run_retro_preview(kind: str, subject_id: int, db: Session = Depends(get_db),
                      current_user=Depends(require_capability("tax_registry.read"))):
    from app.core.capabilities import has_capability
    from app.modules.tax import retro_service

    if not (has_capability(current_user, "tax_registry.write") or has_capability(current_user, "tax_registry.approve")):
        raise ForbiddenException("Tax reviewers and publishers can run a retroactive analysis preview.")
    row = retro_service.run_preview(db, kind, subject_id, current_user.id)
    db.commit()
    return {**retro_service.view_platform(row), "current_problem": None}


@admin_router.get("/retro-previews/{kind}/{subject_id}", summary="The latest preview and whether it is current")
def get_retro_preview(kind: str, subject_id: int, db: Session = Depends(get_db),
                      _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax import retro_service

    row = retro_service.latest_preview(db, kind, subject_id)
    retroactive = retro_service.subject_is_retroactive(db, kind, subject_id)
    return {"preview": retro_service.view_platform(row) if row else None,
            "current_problem": retro_service.preview_problem(db, kind, subject_id), "retroactive": retroactive}


@admin_router.get("/retro-analyses", summary="Retroactive analyses (aggregates only)")
def list_retro_analyses(page: PageParams = Depends(), db: Session = Depends(get_db),
                        _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.retro_models import TaxRetroAnalysis
    from app.modules.tax.retro_service import view_platform

    rows = db.query(TaxRetroAnalysis).filter(TaxRetroAnalysis.mode == "FULL").order_by(TaxRetroAnalysis.id.desc()).all()
    items, next_cursor = paginate(rows, page)
    return {"items": [view_platform(r) for r in items], "next_cursor": next_cursor}


# ═════════════════════════════════════════════════════════════════════════
# Phase 8 PR 5 — official source monitoring (detection only; platform data).
# One TAX_REVIEWER may create, raise the tier, check now and close reviews;
# changes that can weaken detection need a second TAX_REVIEWER or PUBLISHER.
# ═════════════════════════════════════════════════════════════════════════

def _reviewer_or_publisher(user) -> None:
    from app.core.capabilities import has_capability

    if not (has_capability(user, "tax_registry.write") or has_capability(user, "tax_registry.approve")):
        raise ForbiddenException("Tax reviewers and publishers manage source monitoring.")


@admin_router.get("/source-monitors", summary="Monitored official sources")
def list_source_monitors(db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.source_monitor_models import TaxSourceMonitor
    from app.modules.tax.source_monitor_service import view_monitor

    rows = db.query(TaxSourceMonitor).filter(TaxSourceMonitor.retired_at.is_(None)).order_by(TaxSourceMonitor.id).all()
    return {"items": [view_monitor(m, db) for m in rows]}


@admin_router.post("/source-monitors", status_code=status.HTTP_201_CREATED, summary="Monitor an official source")
def create_source_monitor(data: SourceMonitorCreate, db: Session = Depends(get_db),
                          current_user=Depends(require_capability("tax_registry.write"))):
    from app.modules.tax.source_monitor_service import SourceMonitorService, view_monitor

    m = SourceMonitorService(db).create(actor_id=current_user.id, **data.model_dump())
    db.commit()
    return view_monitor(m, db)


@admin_router.post("/source-monitors/{monitor_id}/raise-tier", summary="Check a source more often (one person)")
def raise_monitor_tier(monitor_id: int, data: SourceMonitorTier, db: Session = Depends(get_db),
                       current_user=Depends(require_capability("tax_registry.write"))):
    from app.modules.tax.source_monitor_service import SourceMonitorService, view_monitor

    m = SourceMonitorService(db).raise_tier(actor_id=current_user.id, monitor_id=monitor_id, risk_tier=data.risk_tier)
    db.commit()
    return view_monitor(m, db)


@admin_router.post("/source-monitors/{monitor_id}/check", summary="Check a source now (courtesy limits apply)")
def check_source_now(monitor_id: int, db: Session = Depends(get_db),
                     current_user=Depends(require_capability("tax_registry.write"))):
    from app.modules.tax.source_monitor_service import SourceMonitorService, view_monitor

    svc = SourceMonitorService(db)
    m = svc.get(monitor_id)
    outcome = svc.check(m)
    svc._log(current_user.id, "TaxSourceMonitor", m.id, monitor="checked_now", outcome=outcome)
    db.commit()
    return {"outcome": outcome, "monitor": view_monitor(m, db)}


@admin_router.post("/source-monitors/{monitor_id}/changes", status_code=status.HTTP_201_CREATED,
                   summary="Propose a change that can weaken detection (a second person decides)")
def propose_monitor_change(monitor_id: int, data: SourceMonitorChangeRequest, db: Session = Depends(get_db),
                           current_user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.source_monitor_service import SourceMonitorService, view_change

    _reviewer_or_publisher(current_user)
    c = SourceMonitorService(db).propose_change(actor_id=current_user.id, monitor_id=monitor_id, **data.model_dump())
    db.commit()
    return view_change(c)


def _decide_monitor_change(approve: bool):
    def handler(change_id: int, data: Optional[PolicyActionRequest] = None, db: Session = Depends(get_db),
                current_user=Depends(require_capability("tax_registry.read"))):
        from app.modules.tax.source_monitor_service import SourceMonitorService, view_change

        _reviewer_or_publisher(current_user)
        data = data or PolicyActionRequest()
        c = SourceMonitorService(db).decide_change(actor_id=current_user.id, change_id=change_id, approve=approve,
                                                   reason=data.reason)
        db.commit()
        return view_change(c)
    return handler


admin_router.add_api_route("/source-monitor-changes/{change_id}/approve", _decide_monitor_change(True),
                           methods=["POST"], summary="Approve a monitor change (a different person)")
admin_router.add_api_route("/source-monitor-changes/{change_id}/reject", _decide_monitor_change(False),
                           methods=["POST"], summary="Reject a monitor change")


@admin_router.get("/source-monitors/{monitor_id}/observations", summary="A source's checks (append-only)")
def list_observations(monitor_id: int, page: PageParams = Depends(), db: Session = Depends(get_db),
                      _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.source_monitor_models import TaxSourceObservation
    from app.modules.tax.source_monitor_service import view_observation

    rows = db.query(TaxSourceObservation).filter(TaxSourceObservation.monitor_id == monitor_id).order_by(
        TaxSourceObservation.id.desc()).all()
    items, next_cursor = paginate(rows, page)
    return {"items": [view_observation(o) for o in items], "next_cursor": next_cursor}


@admin_router.get("/source-reviews", summary="Change reviews and reminders")
def list_source_reviews(review_status: Optional[str] = Query("OPEN", alias="status"), page: PageParams = Depends(),
                        db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.source_monitor_models import TaxSourceReview
    from app.modules.tax.source_monitor_service import view_review

    q = db.query(TaxSourceReview)
    if review_status:
        q = q.filter(TaxSourceReview.status == review_status.upper())
    items, next_cursor = paginate(q.order_by(TaxSourceReview.id.desc()).all(), page)
    return {"items": [view_review(r) for r in items], "next_cursor": next_cursor}


@admin_router.post("/source-reviews/{review_id}/close", summary="Close a review: evidence captured, dismissed or checked")
def close_source_review(review_id: int, data: SourceReviewClose, db: Session = Depends(get_db),
                        current_user=Depends(require_capability("tax_registry.write"))):
    from app.modules.tax.source_monitor_service import SourceMonitorService, view_review

    r = SourceMonitorService(db).close_review(actor_id=current_user.id, review_id=review_id, **data.model_dump())
    db.commit()
    return view_review(r)


@admin_router.get("/review-dues", summary="Revalidation due dates (overdue first)")
def list_review_dues(db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.source_monitor_models import TaxReviewDue
    from app.modules.tax.source_monitor_service import view_due

    rows = db.query(TaxReviewDue).order_by(TaxReviewDue.next_review_due).all()
    return {"items": [view_due(d) for d in rows]}


@admin_router.post("/review-dues/{due_id}/reviewed", summary="Record a revalidation")
def mark_due_reviewed(due_id: int, data: ReviewDueNote, db: Session = Depends(get_db),
                      current_user=Depends(require_capability("tax_registry.write"))):
    from app.modules.tax.source_monitor_service import SourceMonitorService, view_due

    d = SourceMonitorService(db).mark_reviewed(actor_id=current_user.id, due_id=due_id, note=data.note)
    db.commit()
    return view_due(d)


# ═════════════════════════════════════════════════════════════════════════
# Phase 4a-1 — provider operations: aggregate health only (T13); no
# organization, invoice or customer identifiers. Suspension freezes a
# provider (T16): its quotes and issuing become PROVIDER_UNAVAILABLE.
# ═════════════════════════════════════════════════════════════════════════

@admin_router.get("/provider-health", summary="Aggregate provider issuing health (counts, oldest age, circuit)")
def provider_health(db: Session = Depends(get_db),
                    _user=Depends(require_any_capability("tax_registry.read", "reliability.read"))):
    from app.modules.tax.provider_issuance import aggregate_health

    return aggregate_health(db)


@admin_router.post("/regression/{subject_kind}/{subject_id}",
                   summary="Run the historical regression for a rule pack version or a staged rate and attach it")
def run_regression(subject_kind: str, subject_id: int, db: Session = Depends(get_db),
                   current_user=Depends(require_capability("tax_registry.write"))):
    from app.modules.tax.regression.runner import build_report, currency_problem, view_report

    if subject_kind == "rule_pack":                      # a published or closed version is read-only (item 45)
        pack = RulePackService(db).get(subject_id)
        if pack.status in (PlatformVersionStatus.ACTIVE, PlatformVersionStatus.SUPERSEDED,
                           PlatformVersionStatus.ROLLED_BACK, PlatformVersionStatus.REJECTED,
                           PlatformVersionStatus.WITHDRAWN):
            raise ConflictException(f"This version is {pack.status.name}: its regression report can't be run again.")
    row = build_report(db, subject_kind, subject_id, current_user.id)
    db.commit()
    return {**view_report(row), "current_problem": currency_problem(db, subject_kind, subject_id)}


@admin_router.get("/regression/{subject_kind}/{subject_id}",
                  summary="The regression report attached to a rule pack version or staged rate, and whether it is current")
def get_regression(subject_kind: str, subject_id: int, db: Session = Depends(get_db),
                   _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.regression.runner import currency_problem, latest, view_report

    if subject_kind not in ("rule_pack", "rate"):
        raise BadRequestException("subject_kind must be rule_pack or rate.")
    report = latest(db, subject_kind, subject_id)
    return {"report": view_report(report),
            "current_problem": currency_problem(db, subject_kind, subject_id)}


@admin_router.get("/shadow/selections", summary="Rule packs chosen for shadow compare, with exit thresholds")
def list_shadow_selections(db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.shadow_models import TaxShadowSelection
    from app.modules.tax.shadow_service import view_selection

    rows = db.query(TaxShadowSelection).order_by(TaxShadowSelection.id.desc()).all()
    return {"items": [view_selection(db, r) for r in rows]}


@admin_router.post("/shadow/selections", status_code=status.HTTP_201_CREATED,
                   summary="Choose the rule pack (active or draft) for shadows and the exit threshold (tax lead; MFA)")
def choose_shadow_selection(data: ShadowSelectionRequest, db: Session = Depends(get_db),
                            current_user=Depends(require_capability("tax_registry.approve"))):
    from app.modules.tax.shadow_service import ShadowSelectionService, view_selection

    require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))
    row = ShadowSelectionService(db).choose(current_user.id, data.rule_pack_version_id,
                                            exit_min_invoices=data.exit_min_invoices, exit_min_days=data.exit_min_days,
                                            reason=data.reason)
    return view_selection(db, row)


@admin_router.post("/shadow/selections/{selection_id}/end", summary="Stop using a rule pack for shadows")
def end_shadow_selection(selection_id: int, db: Session = Depends(get_db),
                         current_user=Depends(require_capability("tax_registry.approve"))):
    from app.modules.tax.shadow_service import ShadowSelectionService, view_selection

    return view_selection(db, ShadowSelectionService(db).end(current_user.id, selection_id))


@admin_router.get("/shadow/aggregate", summary="Shadow compare across tenants: counts only (T13)")
def shadow_aggregate(db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.shadow_models import TaxShadowEnrolment
    from app.modules.tax.shadow_service import enrolment_state, summary

    states = {}
    for row in db.query(TaxShadowEnrolment):
        state = enrolment_state(row)
        states[state] = states.get(state, 0) + 1
    return {"enrolments_by_state": states, **summary(db, None)}


@admin_router.get("/anomalies", summary="Recent anomaly-check runs: aggregate counts and market shares only (T13)")
def tax_anomaly_runs(limit: int = Query(14, ge=1, le=90), db: Session = Depends(get_db),
                     _user=Depends(require_any_capability("tax_registry.read", "reliability.read"))):
    from app.modules.tax.anomaly_models import TaxAnomalyRun
    from app.modules.tax.anomaly_service import thresholds

    rows = db.query(TaxAnomalyRun).order_by(TaxAnomalyRun.id.desc()).limit(limit).all()
    return {"thresholds": thresholds(),
            "items": [{"id": r.id, "started_at": r.started_at, "finished_at": r.finished_at, "counts": r.counts,
                       "markets": r.markets, "alerts_fired": r.alerts_fired or []} for r in rows]}


@admin_router.get("/monitoring", summary="Tax monitoring: aggregate metrics, thresholds and alert states")
def tax_monitoring(db: Session = Depends(get_db),
                   _user=Depends(require_any_capability("tax_registry.read", "reliability.read"))):
    """Phase 6 PR 2. Aggregate only (T13). Read-only: alerts are raised by the
    scheduled tax_monitoring_job into the Attention Engine."""
    from app.modules.tax.monitoring import collect, evaluate

    metrics = collect(db)
    return {**metrics, "alerts": [{**a, "severity": a["severity"].name} for a in evaluate(metrics)]}


def _provider_freeze(action: str):
    def handler(provider_name: str, db: Session = Depends(get_db),
                current_user=Depends(require_capability("tax_registry.approve")),
                data: Optional[PolicyActionRequest] = None):
        from app.modules.tax.provider_issuance import ProviderHealth, aggregate_health

        data = data or PolicyActionRequest()
        require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))
        if action == "suspend" and not (data.reason or "").strip():
            raise BadRequestException("A reason is required.")
        health = ProviderHealth(db)
        if action == "suspend":
            health.suspend(provider_name, data.reason.strip())
        else:
            health.resume(provider_name)
        from app.modules.super_admin.audit_service import PlatformAuditService
        from app.modules.super_admin.models import PlatformAuditAction

        PlatformAuditService(db).log_no_commit(actor_id=current_user.id, actor_role="super_admin",
                                               action=PlatformAuditAction.UPDATE, entity_type="TaxProviderCircuit",
                                               entity_id=None, reason=data.reason,
                                               metadata={"provider": provider_name, "action": action})
        db.commit()
        return aggregate_health(db)
    return handler


for _action in ("suspend", "resume"):
    admin_router.add_api_route(f"/provider-health/{{provider_name}}/{_action}", _provider_freeze(_action),
                               methods=["POST"], summary=f"{_action.capitalize()} a tax provider (T16)")


# ═════════════════════════════════════════════════════════════════════════
# Phase 3a — findings reports: aggregate counts and totals only (T13).
# No organization names or ids, customers or invoice numbers.
# ═════════════════════════════════════════════════════════════════════════

@admin_router.get("/reports/legacy-discount-overcollection", summary="Aggregate legacy discount-after-tax estimate")
def platform_overcollection_report(db: Session = Depends(get_db),
                                   _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.report_service import TaxFindingsReportService

    return TaxFindingsReportService(db).platform_overcollection()


@admin_router.get("/reports/duplicate-tax-rows", summary="Aggregate duplicate legacy tax snapshot rows")
def platform_duplicate_tax_rows(db: Session = Depends(get_db),
                                _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.report_service import TaxFindingsReportService

    return TaxFindingsReportService(db).platform_duplicates()


# ═════════════════════════════════════════════════════════════════════════
# P2-1 / P2-2 — source licences (platform metadata and counts only). Suspend and
# revoke are one audited person (tax_registry.write); reinstating needs
# tax_registry.approve and a different person from the one who froze it.
# ═════════════════════════════════════════════════════════════════════════

from pydantic import BaseModel as _LicBase, Field  # noqa: E402


class SourceLicenceCreate(_LicBase):
    handoff_ref: str
    licensor: str
    terms_url: str
    attribution_text: str
    expires_at: Optional[datetime] = None


class SourceLicenceReason(_LicBase):
    reason: str
    expires_at: Optional[datetime] = None


@admin_router.get("/source-licences", summary="Source licences with freeze impact (metadata and counts only)")
def list_source_licences(db: Session = Depends(get_db), _user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax.source_licence_service import licence_summary

    return licence_summary(db)


@admin_router.post("/source-licences", status_code=status.HTTP_201_CREATED, summary="Record a source licence")
def create_source_licence(data: SourceLicenceCreate, db: Session = Depends(get_db),
                          current_user=Depends(require_capability("tax_registry.write"))):
    from app.modules.tax.source_licence_service import SourceLicenceService, view_licence

    lic = SourceLicenceService(db).register(actor_id=current_user.id, **data.model_dump())
    db.commit()
    return view_licence(lic)


@admin_router.post("/source-licences/{licence_id}/suspend", summary="Suspend a licence (freezes dependants)")
def suspend_source_licence(licence_id: int, data: SourceLicenceReason, db: Session = Depends(get_db),
                           current_user=Depends(require_capability("tax_registry.write"))):
    from app.modules.tax.source_licence_service import SourceLicenceService, view_licence

    lic = SourceLicenceService(db).suspend(actor_id=current_user.id, licence_id=licence_id, reason=data.reason)
    db.commit()
    return view_licence(lic)


@admin_router.post("/source-licences/{licence_id}/revoke", summary="Revoke a licence (freezes dependants)")
def revoke_source_licence(licence_id: int, data: SourceLicenceReason, db: Session = Depends(get_db),
                          current_user=Depends(require_capability("tax_registry.write"))):
    from app.modules.tax.source_licence_service import SourceLicenceService, view_licence

    lic = SourceLicenceService(db).revoke(actor_id=current_user.id, licence_id=licence_id, reason=data.reason)
    db.commit()
    return view_licence(lic)


@admin_router.post("/source-licences/{licence_id}/reinstate", summary="Reinstate a frozen licence (second person)")
def reinstate_source_licence(licence_id: int, data: SourceLicenceReason, db: Session = Depends(get_db),
                             current_user=Depends(require_capability("tax_registry.approve"))):
    from app.modules.tax.source_licence_service import SourceLicenceService, view_licence

    lic = SourceLicenceService(db).reinstate(actor_id=current_user.id, licence_id=licence_id, reason=data.reason,
                                             expires_at=data.expires_at)
    db.commit()
    return view_licence(lic)


# ══════════════════════════════════════════════════════════════
# Part 1 (18 Dec): per-rule review comments and fixture signatures on a draft pack.
# Comments: either tax role. Fixture sign/reject: TAX_PUBLISHER + MFA step-up, never the pack's drafter.
# Neither ever publishes or activates a pack. See rule_pack_review.py.
# ══════════════════════════════════════════════════════════════

class _CommentRequest(_LicBase):
    rule_id: str = Field(..., min_length=1, max_length=20)
    text: str = Field(..., min_length=1, max_length=4000)
    parent_id: Optional[int] = None


class _FixtureDecisionRequest(_LicBase):
    decision: str = Field(..., pattern="^(sign|reject)$")
    reason: Optional[str] = Field(None, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class _SignAllRequest(_LicBase):
    fixture_ids: List[str] = Field(..., min_length=1, max_length=100)
    reason: Optional[str] = Field(None, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


def _tax_role_name(user) -> str:
    from app.core.capabilities import has_capability
    return "tax_publisher" if has_capability(user, "tax_registry.approve") else "tax_reviewer"


@admin_router.get("/rule-packs/{version_id}/review-comments", summary="Review comments on a pack's rules")
def list_rule_pack_comments(version_id: int, rule_id: Optional[str] = Query(None, max_length=20),
                            db: Session = Depends(get_db), current_user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax import rule_pack_review as rpr
    row = rpr._pack(db, version_id)
    return {"items": rpr.list_comments(db, version_id=version_id, rule_id=rule_id),
            "rules": rpr.rules_view(row), "commentable": rpr.commentable(row)}


@admin_router.post("/rule-packs/{version_id}/review-comments", status_code=status.HTTP_201_CREATED,
                   summary="Comment on one draft rule of a pack")
def add_rule_pack_comment(version_id: int, data: _CommentRequest, db: Session = Depends(get_db),
                          current_user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax import rule_pack_review as rpr
    out = rpr.add_comment(db, actor=current_user, version_id=version_id, rule_id=data.rule_id, text=data.text,
                          parent_id=data.parent_id, actor_role=_tax_role_name(current_user))
    db.commit()
    return out


@admin_router.get("/rule-packs/{version_id}/fixtures", summary="Fixtures a Tax Lead can sign, with decisions so far")
def list_rule_pack_fixtures(version_id: int, db: Session = Depends(get_db),
                            current_user=Depends(require_capability("tax_registry.read"))):
    from app.modules.tax import rule_pack_review as rpr
    row = rpr._pack(db, version_id)
    return {"fixtures": rpr.signable_fixtures(row, db), "decisions": rpr.list_decisions(db, version_id=version_id)}


@admin_router.post("/rule-packs/{version_id}/fixtures/sign-all", status_code=status.HTTP_201_CREATED,
                   summary="Sign the listed pending fixtures with one reason (one audit entry each)")
def sign_all_rule_pack_fixtures(version_id: int, data: _SignAllRequest, db: Session = Depends(get_db),
                                current_user=Depends(require_capability("tax_registry.approve"))):
    from app.modules.tax import rule_pack_review as rpr
    reason = require_decision_reason(data.reason, "sign")
    require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))
    out = rpr.sign_all(db, actor=current_user, version_id=version_id, fixture_ids=data.fixture_ids, reason=reason,
                       actor_role="tax_publisher")
    db.commit()
    return {"items": out}


@admin_router.post("/rule-packs/{version_id}/fixtures/{fixture_id}/decision", status_code=status.HTTP_201_CREATED,
                   summary="Sign or reject a fixture (gate-04 evidence). Never publishes the pack.")
def decide_rule_pack_fixture(version_id: int, fixture_id: str, data: _FixtureDecisionRequest,
                             db: Session = Depends(get_db),
                             current_user=Depends(require_capability("tax_registry.approve"))):
    from app.modules.tax import rule_pack_review as rpr
    require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))
    out = rpr.decide_fixture(db, actor=current_user, version_id=version_id, fixture_id=fixture_id,
                             decision=data.decision, reason=data.reason, actor_role="tax_publisher")
    db.commit()
    return out
