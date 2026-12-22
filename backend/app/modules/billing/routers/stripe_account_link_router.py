"""modules/billing/routers/stripe_account_link_router.py

P1-8 (billing admin, own organization only):
POST /stripe/connect/account-link          start hosted onboarding for a seller legal entity
POST /stripe/connect/account-link/return   the return page calls this with its one-time link_state
POST /stripe/connect/reconciliation/run    reconcile Stripe payouts and fees against Billing payments
GET  /stripe/connect/reconciliation        payouts with counts, amounts and flagged mismatches
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, get_organization_id
from app.core.role_alignment import org_admin_only, org_admin_or_finance
from app.database import get_db
from app.modules.billing.services.stripe_account_link_service import StripeAccountLinkService

router = APIRouter(prefix="/stripe/connect", tags=["Stripe Connect"])


def get_account_client():
    return None          # None = the live client, built lazily by the service; tests override this dependency


class AccountLinkStart(BaseModel):
    seller_entity_id: int
    return_url: str
    refresh_url: str


class AccountLinkReturn(BaseModel):
    link_state: str


class ReconcileRun(BaseModel):
    created_gte: Optional[int] = None
    created_lte: Optional[int] = None


@router.post("/account-link", status_code=status.HTTP_201_CREATED, dependencies=[Depends(org_admin_only("stripe_connect.manage"))])
def start_account_link(data: AccountLinkStart, db: Session = Depends(get_db), org: int = Depends(get_organization_id),
                       user=Depends(get_current_user), client=Depends(get_account_client)):
    return StripeAccountLinkService(db, client).start(org, user.id, data.seller_entity_id, data.return_url, data.refresh_url)


@router.post("/account-link/return", dependencies=[Depends(org_admin_only("stripe_connect.manage"))])
def account_link_return(data: AccountLinkReturn, db: Session = Depends(get_db), org: int = Depends(get_organization_id),
                        user=Depends(get_current_user), client=Depends(get_account_client)):
    return StripeAccountLinkService(db, client).complete_return(org, user.id, data.link_state)


@router.post("/account-link/status", dependencies=[Depends(org_admin_only("stripe_connect.manage"))])
def account_link_status(db: Session = Depends(get_db), org: int = Depends(get_organization_id),
                        client=Depends(get_account_client)):
    """R2-5: onboarding requirements, from a fresh Stripe account fetch (never from the return URL)."""
    return StripeAccountLinkService(db, client).onboarding_status(org)


@router.get("/reconciliation/mismatches", dependencies=[Depends(org_admin_or_finance("payout_reconciliation.manage"))])
def get_reconciliation_mismatches(db: Session = Depends(get_db), org: int = Depends(get_organization_id)):
    """R2-5: payouts with differences only; ids, amounts and codes; never moves money."""
    return StripeAccountLinkService(db).mismatches(org)


@router.get("/reconciliation/overview", dependencies=[Depends(org_admin_or_finance("payout_reconciliation.manage"))])
def get_reconciliation_overview(date_from: Optional[datetime] = Query(None, alias="from"),
                                date_to: Optional[datetime] = Query(None, alias="to"),
                                db: Session = Depends(get_db), org: int = Depends(get_organization_id)):
    """The screen's one read: a state that is honest about what was checked, plus the payouts table. Read-only, own tenant."""
    return StripeAccountLinkService(db).overview(org, date_from, date_to)


@router.post("/reconciliation/run", dependencies=[Depends(org_admin_or_finance("payout_reconciliation.manage"))])
def run_reconciliation(data: ReconcileRun, db: Session = Depends(get_db), org: int = Depends(get_organization_id),
                       client=Depends(get_account_client)):
    return StripeAccountLinkService(db, client).reconcile_payouts(org, data.created_gte, data.created_lte)


@router.get("/reconciliation", dependencies=[Depends(org_admin_or_finance("payout_reconciliation.manage"))])
def get_reconciliation(db: Session = Depends(get_db), org: int = Depends(get_organization_id)):
    return StripeAccountLinkService(db).summary(org)
