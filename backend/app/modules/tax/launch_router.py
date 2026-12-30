"""Launching a country with less typing (items 237 to 242, 30 Dec 2026). The same roles as the Tax Control Center: a Tax
Reviewer drafts, both tax roles read. No route here approves, publishes or signs a rule."""
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.capabilities import require_any_capability, require_capability
from app.database import get_db
from app.modules.tax import country_progress, gate_fill, golden_file, pause_drill, source_hints, source_manifest
from app.modules.tax.enums import TaxOperatingMode, TransactionClass
from app.modules.tax.gate_sources import with_warnings
from app.modules.tax.policy_service import MarketAvailabilityService, RulePackService, view_availability

router = APIRouter(prefix="/api/v1/super-admin/tax-registry", tags=["Tax country launch"])
READ, WRITE = "tax_registry.read", "tax_registry.write"


class DraftAllRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    country: str = Field(..., min_length=2, max_length=10)
    transaction_classes: List[TransactionClass] = Field(..., min_length=1, max_length=6)


class ManifestDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: bool
    reason: Optional[str] = Field(None, max_length=2000)


def _bytes(file: UploadFile, limit: int) -> bytes:
    return file.file.read(limit + 1)


@router.get("/gate-fill", summary="Each launch gate's text from the app's own records, or what is missing (item 237)")
def get_gate_fill(jurisdiction_id: int, tax_type_id: int, transaction_class: TransactionClass, mode: TaxOperatingMode,
                  version_id: Optional[int] = Query(None), db: Session = Depends(get_db), _user=Depends(require_capability(READ))):
    where, tax = gate_fill.market_refs(db, jurisdiction_id, tax_type_id)
    existing = MarketAvailabilityService(db).get(version_id) if version_id else None
    return gate_fill.fill(db, jurisdiction=where, tax_type=tax, transaction_class=transaction_class, mode=mode, existing=existing)


@router.get("/draft-all/{country}", summary="What one draft per sale type would hold (item 240)")
def get_draft_all(country: str, db: Session = Depends(get_db), _user=Depends(require_capability(WRITE))):
    return gate_fill.draft_all_preview(db, country)


@router.post("/draft-all", status_code=201, summary="One draft per chosen sale type; none is submitted (item 240)")
def post_draft_all(data: DraftAllRequest, db: Session = Depends(get_db), current_user=Depends(require_capability(WRITE))):
    rows = gate_fill.draft_all(db, current_user.id, data.country, [c.name for c in data.transaction_classes])
    db.commit()
    return {"items": with_warnings(db, rows, view_availability)}


@router.get("/source-manifests", summary="Manifest comparisons, newest first (item 238)")
def list_manifests(db: Session = Depends(get_db), user=Depends(require_capability(READ))):
    return {"items": source_manifest.list_all(db, user)}


@router.post("/source-manifests", status_code=201, summary="Compare a manifest with the captured evidence; changes no source (item 238)")
def post_manifest(file: UploadFile = File(...), db: Session = Depends(get_db),
                  user=Depends(require_any_capability("tax_registry.write", "tax_registry.approve"))):
    return source_manifest.upload(db, user, filename=file.filename, content=_bytes(file, source_manifest.MAX_BYTES))


@router.get("/source-manifests/{comparison_id}", summary="One comparison, row by row")
def get_manifest(comparison_id: int, db: Session = Depends(get_db), user=Depends(require_capability(READ))):
    return source_manifest.get(db, user, comparison_id)


@router.post("/source-manifests/{comparison_id}/decide", summary="A second person confirms the comparison, or sets it aside")
def decide_manifest(comparison_id: int, data: ManifestDecision, db: Session = Depends(get_db),
                    user=Depends(require_any_capability("tax_registry.write", "tax_registry.approve"))):
    return source_manifest.decide(db, user, comparison_id, confirm=data.confirm, reason=data.reason)


@router.post("/rule-packs/{version_id}/golden-file", summary="Read a golden report from CI into the form; attaches nothing (item 239)")
def read_golden_file(version_id: int, file: UploadFile = File(...), db: Session = Depends(get_db), _user=Depends(require_capability(WRITE))):
    from app.modules.tax.policy_models import code_version_of

    row = RulePackService(db).get(version_id)
    return golden_file.read(_bytes(file, golden_file.MAX_BYTES), code=row.code, version=code_version_of(row))


@router.get("/source-revisions/{revision_id}/rate-hints", summary="What this source says about a rate: place, date, page (item 241)")
def rate_hints(revision_id: int, db: Session = Depends(get_db), _user=Depends(require_capability(READ))):
    return source_hints.rate_hints(db, revision_id)


@router.get("/country-progress", summary="Each country's launch steps: state, who, next action (item 242)")
def get_country_progress(country: Optional[str] = Query(None, max_length=10), db: Session = Depends(get_db), user=Depends(require_capability(READ))):
    return country_progress.progress(db, user, country)


# ── item 246: the pause rehearsal ──────────────────────────────────────

class DrillStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    organization_id: int = Field(..., ge=1)
    reason: str = Field(..., min_length=10, max_length=2000)


class DrillStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Optional[str] = Field(None, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


@router.get("/pause-drills/{country}", summary="Pause rehearsals of a country, and the test organizations to choose from (item 246)")
def get_drills(country: str, db: Session = Depends(get_db), user=Depends(require_capability(READ))):
    return pause_drill.overview(db, user, country)


@router.post("/pause-drills/{country}", status_code=201, summary="Ask to rehearse a pause on one test organization")
def start_drill(country: str, data: DrillStart, db: Session = Depends(get_db), user=Depends(require_capability(WRITE))):
    return pause_drill.start(db, user, country, data.organization_id, data.reason)


@router.post("/pause-drills/runs/{drill_id}/stop", summary="End a rehearsal early")
def stop_drill(drill_id: int, data: DrillStep, db: Session = Depends(get_db), user=Depends(require_capability(READ))):
    return pause_drill.stop(db, user, drill_id, data.reason or "")


@router.post("/pause-drills/runs/{drill_id}/{step}", summary="The next step of a rehearsal; a different person carries out each request (MFA)")
def step_drill(drill_id: int, step: str, data: DrillStep, db: Session = Depends(get_db), user=Depends(require_capability(READ))):
    from app.modules.tax.registry_router import require_tax_step_up
    from app.modules.tax.registry_schemas import StepUpRequest

    return pause_drill.advance(db, user, drill_id, step, data.reason, before_change=(
        lambda: require_tax_step_up(db, user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))) if step.endswith("approved") else None)
