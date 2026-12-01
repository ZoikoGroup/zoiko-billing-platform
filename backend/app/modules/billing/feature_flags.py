"""Billing Configuration -> Advanced feature switches.

One map of the switches that turn a billing feature on or off for an
organization. When a switch is off:
- its API is refused with 403 and a message that says where to turn it on
  (require_feature, mounted on the feature's router or endpoint);
- the frontend hides its menu entries (BillingShell.jsx FEATURE_NAV mirrors
  this map).
Defaults are ON for every feature that exists today (migration
a5b6c7d8e9f0 turned on the ones whose column used to default off), so nothing
disappears for an existing organization.
"""

from typing import Callable

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database import get_db

FEATURE_LABELS = {
    "enable_quotes": "Quotations",
    "enable_contracts": "Contracts",
    "enable_refunds": "Refunds",
    "enable_discounts": "The discount engine",
    "enable_credit_notes": "Credit notes",
    "enable_usage_billing": "Usage billing",
    "enable_retainers": "Retainers",
    "enable_schedule_invoicing": "Invoice schedules",
}


def feature_enabled(db: Session, organization_id, flag: str) -> bool:
    if not organization_id:
        return True
    from app.modules.billing.services.settings_service import BillingConfigurationService

    config = BillingConfigurationService(db).get_configuration(organization_id)
    return getattr(config, flag, True) is not False


def require_feature(flag: str) -> Callable:
    label = FEATURE_LABELS[flag]

    def _dependency(db: Session = Depends(get_db), current_user=Depends(get_current_user)) -> None:
        if not feature_enabled(db, getattr(current_user, "organization_id", None), flag):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"{label} {'is' if label.endswith('engine') else 'are'} turned off for your organization. "
                       f"An admin can turn this on in Billing Configuration → Advanced.",
            )

    return _dependency
