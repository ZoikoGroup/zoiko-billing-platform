"""Item 350: the features of one organization's contract, for Super Admin.

On a contract plan a feature left blank is included. Zoiko can switch one
off for one customer. That is an ordinary CommercialOverride with the value
False, so it keeps the existing rules: a reason, an audit row, and a second
Super Admin who approves it before anything changes for the customer.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.time_utils import utc_now_naive
from app.modules.commercial.enums import CommercialOverrideStatus, EntitlementValueType
from app.modules.commercial.models import CommercialOverride, EntitlementDefinition, PlanEntitlement

# The features an access check really reads today. The others can be written
# down, but nothing in the product stops on them yet, so the screen says so.
CHECKED_FEATURES = frozenset({
    "billing.recurring.manage", "billing.usage_metering", "collections.dunning", "security.custom_roles",
})

_SOURCE_BY_LEVEL = {1: "blocked_by_zoiko", 2: "checks_paused", 3: "change", 4: "trial"}


# The one sentence a contract customer sees, on the page and from the server.
CONTRACT_PLAN_CHANGE_MESSAGE = (
    "Your plan is agreed in a contract. Contact your Zoiko representative to change it."
)


def _contract_rows(db: Session, organization_id: int):
    """(subscription, [(plan row, definition)]) for the features governed by the organization's contract."""
    from app.modules.commercial.entitlement_resolver import resolve_open_subscription

    subscription = resolve_open_subscription(db, organization_id)
    if subscription is None:
        return None, []
    return subscription, _contracted_features(db, subscription)


def is_contract_plan(db: Session, subscription) -> bool:
    """A plan arranged with Zoiko: quote-only, or one whose features are governed by a contract."""
    if subscription is None:
        return False
    if subscription.plan is not None and subscription.plan.is_quote_only:
        return True
    return bool(_contracted_features(db, subscription))


def _contracted_features(db: Session, subscription) -> list:
    from app.modules.commercial.cache import get_latest_published_version_id

    version_id = subscription.catalog_version_id
    if version_id is None and subscription.commercial_plan_id is not None:
        version_id = get_latest_published_version_id(db, subscription.commercial_plan_id)
    if version_id is None:
        return []
    return (
        db.query(PlanEntitlement, EntitlementDefinition)
        .join(EntitlementDefinition, EntitlementDefinition.id == PlanEntitlement.entitlement_definition_id)
        .filter(
            PlanEntitlement.plan_version_id == version_id,
            PlanEntitlement.is_contracted.is_(True),
            EntitlementDefinition.value_type == EntitlementValueType.BOOLEAN,
        )
        .order_by(EntitlementDefinition.id)
        .all()
    )


def _open_changes(db: Session, organization_id: int) -> dict[int, CommercialOverride]:
    """The change that matters per feature: one waiting for approval first, then the one in force."""
    now = utc_now_naive()
    rows = (
        db.query(CommercialOverride)
        .filter(
            CommercialOverride.organization_id == organization_id,
            CommercialOverride.status.in_([CommercialOverrideStatus.PENDING_APPROVAL, CommercialOverrideStatus.APPROVED]),
            (CommercialOverride.expires_at.is_(None)) | (CommercialOverride.expires_at > now),
        )
        .order_by(CommercialOverride.id)
        .all()
    )
    found: dict[int, CommercialOverride] = {}
    for row in sorted(rows, key=lambda r: r.status == CommercialOverrideStatus.PENDING_APPROVAL):
        found[row.entitlement_definition_id] = row
    return found


def list_contract_features(db: Session, organization_id: int, *, viewer_id: int | None = None) -> dict:
    from app.modules.commercial.entitlement_catalog_spec import ENTITLEMENT_DISPLAY_NAMES
    from app.modules.commercial.entitlement_resolver import resolve_entitlement

    subscription, rows = _contract_rows(db, organization_id)
    changes = _open_changes(db, organization_id) if rows else {}
    features = []
    for _row, definition in rows:
        resolved = resolve_entitlement(db, organization_id, definition.key)
        change = changes.get(definition.id)
        features.append({
            "entitlement_definition_id": definition.id,
            "key": definition.key,
            "label": ENTITLEMENT_DISPLAY_NAMES.get(definition.key, definition.key),
            "included": bool(resolved.value),
            "checked": definition.key in CHECKED_FEATURES,
            "source": _SOURCE_BY_LEVEL.get(resolved.source_level, "contract"),
            "change": None if change is None else {
                "id": change.id,
                "status": change.status.value,
                "included": bool(change.value),
                "reason": change.reason,
                "requested_by_me": viewer_id is not None and change.requested_by_user_id == viewer_id,
                "created_at": change.created_at,
            },
        })
    plan = subscription.plan if subscription is not None else None
    return {
        "organization_id": organization_id,
        "is_contract": bool(rows),
        "plan_name": plan.plan_name if plan is not None else None,
        "features": features,
    }


def request_feature_off(
    db: Session, *, organization_id: int, entitlement_definition_id: int, reason: str, actor_id: int,
) -> CommercialOverride:
    """Ask for one contract feature to be set to No. Raises ValueError with
    plain words when it cannot be asked for. Never commits."""
    from app.modules.commercial.entitlement_override_service import CommercialOverrideService

    _subscription, rows = _contract_rows(db, organization_id)
    match = next((r for r, d in rows if d.id == entitlement_definition_id), None)
    if match is None:
        raise ValueError("This feature is not part of a contract for this organization.")
    if match.value is False:
        raise ValueError("The contract already says No for this feature.")
    change = _open_changes(db, organization_id).get(entitlement_definition_id)
    if change is not None and change.status == CommercialOverrideStatus.PENDING_APPROVAL:
        raise ValueError("A change to this feature is already waiting for approval.")
    if change is not None:
        raise ValueError("A change to this feature is already in force. Undo it before asking for a new one.")

    service = CommercialOverrideService(db)
    override = service.create_draft(
        organization_id=organization_id,
        entitlement_definition_id=entitlement_definition_id,
        value=False,
        reason=reason,
        requested_by_user_id=actor_id,
    )
    override, _request = service.submit_for_approval(override, requested_by_user_id=actor_id, reason=reason.strip())
    return override
