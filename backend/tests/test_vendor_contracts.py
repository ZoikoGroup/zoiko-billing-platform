"""Task 5: one contract suite per vendor. The same assertions run against the repo's fake today and against the
vendor's sandbox when VENDOR_SANDBOX=1 and its settings are present (see tests/vendor_kits). Without them the sandbox
case is SKIPPED, never failed. No test here calls a network."""
import os

import pytest

from tests.vendor_kits import SCENARIOS, VENDORS, load_factory, sandbox_state


def _sandbox_or_skip(key):
    ready, why = sandbox_state(key)
    if not ready:
        pytest.skip(f"{key} sandbox not run: {why}")


# ── the sandbox switch itself ───────────────────────────────────────────

@pytest.mark.parametrize("key", sorted(VENDORS))
def test_sandbox_is_off_by_default_and_names_what_is_missing(key):
    ready, why = sandbox_state(key, environ={})
    assert not ready and "VENDOR_SANDBOX" in why
    ready, why = sandbox_state(key, environ={"VENDOR_SANDBOX": "1"})
    assert not ready and VENDORS[key].env[0] in why


@pytest.mark.parametrize("key", sorted(VENDORS))
def test_sandbox_needs_a_factory_even_with_every_setting_present(key):
    env = {"VENDOR_SANDBOX": "1", **{n: "x" for n in VENDORS[key].env}}
    ready, why = sandbox_state(key, environ=env)
    assert not ready and f"VENDOR_FACTORY_{key}" in why
    assert sandbox_state(key, environ={**env, f"VENDOR_FACTORY_{key}": "pkg.mod:make"})[0] is True


def test_every_vendor_has_a_role_owner_never_a_person_and_the_five_scenarios():
    assert SCENARIOS == ("success", "invalid_input", "duplicate", "timeout", "outage")
    for v in VENDORS.values():
        assert "unassigned" in v.owner.lower() and v.env and v.family in ("tax_adapter", "irp", "verification", "export")
    assert "STRIPE" not in VENDORS                                   # Stripe is owned elsewhere


# ── tax calculation adapters: AvaTax, Vertex ────────────────────────────

def _tax_cases():
    from tests.fixtures.avatax_fake_transport import FAKE_AVATAX_SECRET, make_avatax_adapter
    from tests.fixtures.vertex_fake_transport import FAKE_VERTEX_SECRET, make_vertex_adapter

    return {"AVATAX": (make_avatax_adapter, FAKE_AVATAX_SECRET), "VERTEX": (make_vertex_adapter, FAKE_VERTEX_SECRET)}


@pytest.mark.parametrize("key", ["AVATAX", "VERTEX"])
@pytest.mark.parametrize("target", ["fake", "sandbox"])
def test_tax_adapter_contract(key, target):
    from tests.tax_provider_conformance import run_all

    if target == "fake":
        factory, secret = _tax_cases()[key]
    else:
        _sandbox_or_skip(key)
        factory, secret = load_factory(key), os.environ[VENDORS[key].env[0]]
    report = run_all(factory, secret=secret)
    assert report["passed"] is True and report["failed"] == []
    assert secret not in str(report)
    if target == "fake":
        assert report["skipped"] == []                               # a fake must simulate every fault
