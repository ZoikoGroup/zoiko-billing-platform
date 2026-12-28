"""Part 4 (14 Dec, tax): the existing review / publish flow supports what the Tax Lead must do, fail closed.

Reviewer prepares (tax_reviewer, tax_registry.write); the Tax Lead acts as checker / publisher (tax_publisher,
tax_registry.approve) with a fresh MFA step-up on approve and publish. The behavioural two-person, audit and DRAFT-never-used
tests already exist in test_tax_phase3b_packs.py; this file pins the route wiring so a change cannot silently weaken it."""
from app.core.capabilities import _CAPABILITY_ROLE_MAP as CAPABILITIES
from app.modules.auth.models import PlatformRole
from app.modules.tax.registry_router import admin_router


def _routes():
    return {(m, r.path): r for r in admin_router.routes for m in getattr(r, "methods", ())}


def test_every_review_step_has_a_route():
    routes = _routes()
    base = next(p for (_, p) in routes if p.endswith("/rule-packs") and "{" not in p)
    prefix = base[: -len("/rule-packs")]
    for step in ("validate", "submit", "approve", "reject", "publish"):
        assert ("POST", f"{prefix}/rule-packs/{{version_id}}/{step}") in routes, step
    assert ("PATCH", f"{prefix}/rule-packs/{{version_id}}") in routes          # attach report / notes
    assert ("POST", f"{prefix}/rule-packs") in routes                           # register as a draft


def test_maker_and_checker_roles_are_distinct_people_roles():
    assert CAPABILITIES["tax_registry.write"] == {PlatformRole.TAX_REVIEWER}
    assert CAPABILITIES["tax_registry.approve"] == {PlatformRole.TAX_PUBLISHER}
    assert not (CAPABILITIES["tax_registry.write"] & CAPABILITIES["tax_registry.approve"])


def test_approve_and_publish_require_mfa_and_reject_is_a_reasoned_return():
    import inspect
    from app.modules.tax import registry_router as rr
    src = inspect.getsource(rr)
    assert '("approve", "tax_registry.approve", True)' in src and '("publish", "tax_registry.approve", True)' in src
    assert '("reject", "tax_registry.approve", False)' in src
    # Submit needs a reason; approve, reject and publish need one of at least 10 characters (24 Dec 2026).
    assert 'if action == "submit":' in src
    assert 'require_decision_reason(data.reason, action) if action in ("approve", "reject", "publish")' in src
