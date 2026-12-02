"""
Statutory FX policy, Super Admin (P1-1, decision D6: Tax Control Center tab "Statutory FX policy").

/api/v1/super-admin/tax-fx
    GET  /policies, /rates, /status     tax_registry.read   (tax_reviewer, tax_publisher)
    POST /policies                      tax_registry.write  (tax_reviewer drafts)
    POST /policies/{id}/approve         tax_registry.approve (a DIFFERENT tax_publisher, MFA step-up)
    POST /policies/{id}/retire          tax_registry.approve
    POST /rates                         tax_registry.write  (a published rate with its source-document hash)
Platform data only: no tenant data is read or returned.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.capabilities import require_capability
from app.database import get_db
from app.modules.tax import fx_service as svc
from app.modules.tax.enums import SupplyCategory, TransactionClass
from app.modules.tax.fx_models import FxDateRule, FxSourceKind, FxWeekendRule, TaxFxPolicy, TaxFxRate

router = APIRouter(prefix="/api/v1/super-admin/tax-fx", tags=["Tax statutory FX policy"])


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PolicyCreate(_Strict):
    country_code: str = Field(..., min_length=2, max_length=2)
    transaction_class: Optional[TransactionClass] = None
    supply_category: Optional[SupplyCategory] = None
    from_currency: str = Field(..., min_length=3, max_length=3)
    to_currency: str = Field(..., min_length=3, max_length=3)
    source_kind: FxSourceKind
    source_code: str = Field(..., min_length=1, max_length=60)
    source_name: str = Field(..., min_length=1, max_length=200)
    legal_basis: str = Field(..., min_length=3, max_length=4000)
    date_rule: FxDateRule
    timezone: Optional[str] = Field(None, max_length=64)
    publication_lag_days: int = Field(0, ge=0, le=10)
    weekend_rule: FxWeekendRule = FxWeekendRule.NONE
    fallback_days: int = Field(0, ge=0, le=10)
    rate_base: str = Field(..., min_length=3, max_length=3)
    rate_quote: str = Field(..., min_length=3, max_length=3)
    valid_from: date
    valid_to: Optional[date] = None


class StepUp(_Strict):
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class Retire(_Strict):
    reason: str = Field(..., min_length=3, max_length=2000)


class RateLoad(_Strict):
    source_code: str = Field(..., min_length=1, max_length=60)
    base_currency: str = Field(..., min_length=3, max_length=3)
    quote_currency: str = Field(..., min_length=3, max_length=3)
    rate_date: date
    rate: Decimal = Field(..., gt=0, max_digits=24, decimal_places=10)
    source_document_hash: str = Field(..., min_length=64, max_length=64)
    published_at: Optional[datetime] = None
    proof_ref: Optional[str] = Field(None, max_length=500)


def _step_up(db, user, data: StepUp):
    from app.modules.tax.registry_router import require_tax_step_up
    from app.modules.tax.registry_schemas import StepUpRequest

    return lambda: require_tax_step_up(db, user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))


@router.get("/policies", summary="Statutory FX policies (all versions)")
def list_policies(db: Session = Depends(get_db), _u=Depends(require_capability("tax_registry.read"))):
    rows = db.query(TaxFxPolicy).order_by(TaxFxPolicy.country_code, TaxFxPolicy.id.desc()).all()
    return {"items": [svc.policy_view(p) for p in rows], "reporting_currencies": svc.REPORTING_CURRENCY}


@router.post("/policies", status_code=status.HTTP_201_CREATED, summary="Draft a statutory FX policy")
def create_policy(data: PolicyCreate, db: Session = Depends(get_db), user=Depends(require_capability("tax_registry.write"))):
    return svc.policy_view(svc.create_policy(db, user, **data.model_dump()))


@router.post("/policies/{policy_id}/approve", summary="Approve a draft policy (a different person; MFA)")
def approve_policy(policy_id: int, data: StepUp, db: Session = Depends(get_db),
                   user=Depends(require_capability("tax_registry.approve"))):
    return svc.policy_view(svc.approve_policy(db, user, policy_id, before_change=_step_up(db, user, data)))


@router.post("/policies/{policy_id}/retire", summary="Retire a policy (its rates stop being used at once)")
def retire_policy(policy_id: int, data: Retire, db: Session = Depends(get_db),
                  user=Depends(require_capability("tax_registry.approve"))):
    return svc.policy_view(svc.retire_policy(db, user, policy_id, data.reason))


@router.get("/rates", summary="Published statutory rates on file")
def list_rates(source_code: Optional[str] = Query(None, max_length=60), limit: int = Query(100, ge=1, le=500),
               db: Session = Depends(get_db), _u=Depends(require_capability("tax_registry.read"))):
    q = db.query(TaxFxRate)
    if source_code:
        q = q.filter(TaxFxRate.source_code == source_code)
    return {"items": [svc.rate_view(r) for r in q.order_by(TaxFxRate.rate_date.desc(), TaxFxRate.id.desc()).limit(limit)]}


@router.post("/rates", status_code=status.HTTP_201_CREATED, summary="Record a published rate with its proof hash")
def load_rate(data: RateLoad, db: Session = Depends(get_db), user=Depends(require_capability("tax_registry.write"))):
    return svc.rate_view(svc.load_rate(db, user, **data.model_dump()))


@router.get("/status", summary="Per approved policy: newest rate and staleness")
def fx_status(db: Session = Depends(get_db), _u=Depends(require_capability("tax_registry.read"))):
    return {"items": svc.policy_status(db)}
