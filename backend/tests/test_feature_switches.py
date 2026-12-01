"""Billing Configuration -> Advanced feature switches: off -> the feature's
API answers 403 with where to turn it on; defaults keep everything on."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.billing.feature_flags import FEATURE_LABELS, feature_enabled, require_feature
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_organization


def test_every_feature_is_on_by_default(db_session):
    org = make_organization(db_session, code="FEATDEF")
    for flag in FEATURE_LABELS:
        assert feature_enabled(db_session, org.id, flag), flag


@pytest.mark.parametrize("flag", sorted(FEATURE_LABELS))
def test_switched_off_feature_is_refused_with_a_clear_message(db_session, flag):
    org = make_organization(db_session, code=f"F{abs(hash(flag)) % 10000}")
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    setattr(config, flag, False)
    db_session.commit()
    dependency = require_feature(flag)
    with pytest.raises(HTTPException) as exc:
        dependency(db=db_session, current_user=SimpleNamespace(organization_id=org.id))
    assert exc.value.status_code == 403
    assert "Billing Configuration → Advanced" in exc.value.detail


def test_feature_routers_carry_the_gate():
    import inspect

    from app.modules.billing.router import billing_router
    from app.modules.billing.routers import product_router

    gated = {}
    for included in billing_router.routes:
        deps = getattr(getattr(included, "include_context", None), "dependencies", None) or []
        names = [getattr(d.dependency, "__qualname__", "") for d in deps]
        gated[included.original_router.prefix] = any(n.startswith("require_feature") for n in names)
    for prefix in ("/quotations", "/contracts", "/refunds", "/discounts", "/credit-notes"):
        assert gated.get(prefix) is True, prefix
    assert gated.get("/invoices") is False  # core features are never switched off
    # usage billing is one endpoint of the products router
    source = inspect.getsource(product_router.list_usage_billable)
    assert 'require_feature("enable_usage_billing")' in source
