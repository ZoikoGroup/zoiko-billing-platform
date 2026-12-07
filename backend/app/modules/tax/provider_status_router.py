"""
Super Admin "Provider operations" tab (P2-6): which provider adapters are registered, whether their live switch is
off, and the Stripe Tax comparator's counts. Metadata and counts only: no tenant, quote, amount, address, URL or
credential.
GET /api/v1/super-admin/tax-providers/status   tax_registry.read (tax_reviewer, tax_publisher)
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.capabilities import require_capability
from app.database import get_db
from app.modules.tax import avatax_adapter, vertex_adapter  # noqa: F401  (make sure both are registered)
from app.modules.tax.provider_contract import PROVIDER_REGISTRY, ProviderMode
from app.modules.tax.stripe_tax_comparator import comparator_status

router = APIRouter(prefix="/api/v1/super-admin/tax-providers", tags=["Tax provider adapters"])

#: Adapters with a documented live switch; the label is what the screen shows.
_LABELS = {"avatax": "AvaTax", "vertex": "Vertex"}


def adapter_status() -> list:
    out = []
    for name in sorted(PROVIDER_REGISTRY):
        if name not in _LABELS:
            continue                                   # test fakes and unknown names are not listed
        definition = PROVIDER_REGISTRY[name]
        adapter = definition.factory(endpoint=next(iter(definition.endpoints.values())), credentials="",
                                     mode=ProviderMode.ESTIMATE_ONLY)
        out.append({"provider": name, "label": _LABELS[name], "environments": sorted(definition.endpoints),
                    "live_transport_enabled": type(adapter.transport).__name__ != "DisabledTransport",
                    "adapter_version": adapter.version})
    return out


@router.get("/status")
def status(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db),
           _u=Depends(require_capability("tax_registry.read"))):
    return {"adapters": adapter_status(), "comparator": comparator_status(db, days)}
