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


# ── India IRP gateway ───────────────────────────────────────────────────
# Sandbox factory protocol: VENDOR_FACTORY_IRP returns (gateway, payload) where payload(doc_no, bad_hsn=False)
# builds a request the vendor's sandbox accepts (or refuses for an invalid HSN/SAC).

GSTIN, FY = "27AAPFU0939F1ZV", "2026-27"


def _irp_fake():
    from tests.fixtures.irp_fake_gateway import FakeIrpGateway

    gw = FakeIrpGateway()
    return gw, lambda doc_no, bad_hsn=False: {"SellerGstin": GSTIN, "FinancialYear": FY, "DocType": "INV", "DocNo": doc_no, "Digest": "d"}


def _irp_contract(gw, payload, *, faults):
    from app.modules.tax.irp_contract import IrpAmbiguous, IrpCancelRefused, IrpDuplicate, IrpRejected, IrpTimeout

    import uuid
    doc = "INV-" + uuid.uuid4().hex[:8]
    ack = gw.generate_irn(payload(doc))                                            # success
    assert len(ack.irn) == 64 and ack.ack_no and ack.signed_qr
    assert gw.verify_signed_qr(ack, seller_gstin=GSTIN, doc_number=doc) is True    # the QR names this IRN and document
    assert gw.verify_signed_qr(ack, seller_gstin=GSTIN, doc_number=doc + "X") is False
    with pytest.raises(IrpDuplicate) as dup:                                       # duplicate carries the existing ack
        gw.generate_irn(payload(doc))
    assert dup.value.ack.irn == ack.irn
    assert gw.get_irn_by_document(GSTIN, FY, "INV", doc).irn == ack.irn            # lookup before any resubmission
    assert gw.get_irn_by_document(GSTIN, FY, "INV", doc + "-none") is None
    with pytest.raises(IrpRejected):                                               # invalid input is a definite refusal
        if faults:
            gw.mode = "reject_hsn"
        gw.generate_irn(payload(doc + "-bad", bad_hsn=True))
    if faults:
        gw.mode = "accept"
    gw.cancel_irn(ack.irn, "1", "contract test")                                   # inside the window
    with pytest.raises(IrpCancelRefused):
        gw.cancel_irn(ack.irn, "1", "contract test")                               # already cancelled
    if not faults:
        return
    gw.mode = "timeout_after_accept"                                               # timeout: it may have registered
    doc2 = doc + "-t"
    with pytest.raises(IrpTimeout):
        gw.generate_irn(payload(doc2))
    assert gw.get_irn_by_document(GSTIN, FY, "INV", doc2) is not None             # look up first, never resubmit blindly
    gw.mode = "lookup_down"                                                        # outage: no conclusion
    with pytest.raises(IrpAmbiguous):
        gw.get_irn_by_document(GSTIN, FY, "INV", doc2)


@pytest.mark.parametrize("target", ["fake", "sandbox"])
def test_irp_gateway_contract(target):
    if target == "fake":
        gw, payload = _irp_fake()
        _irp_contract(gw, payload, faults=True)
    else:
        _sandbox_or_skip("IRP")
        gw, payload = load_factory("IRP")()
        _irp_contract(gw, payload, faults=False)                                   # faults need the vendor's own simulator


def test_irp_has_no_live_path_without_a_registered_gateway():
    from app.modules.tax.irp_contract import IrpUnavailable, register_gateway, resolve_gateway

    register_gateway(None)
    with pytest.raises(IrpUnavailable):
        resolve_gateway()


# ── verification services: HMRC, ABN, VIES ──────────────────────────────
# Sandbox factory protocol: VENDOR_FACTORY_<KEY>() returns a transport (request dict -> {"status", "json"}); the
# test number comes from the VENDOR_..._TEST_* settings.

class _T:
    def __init__(self, status=200, body=None, exc=None):
        self.status, self.body, self.exc, self.calls = status, body, exc, []

    def __call__(self, request):
        self.calls.append(request)
        if self.exc:
            raise self.exc
        return {"status": self.status, "json": self.body}


def _fx(name):
    import json
    from pathlib import Path

    return json.loads((Path(__file__).parent / "fixtures" / "verification" / name).read_text(encoding="utf-8"))


def _verification_cases():
    from app.modules.tax import verification_services as vs

    return {
        "HMRC": dict(service=vs.HMRC, call=lambda n: vs.verify_hmrc_vat(n), valid="123456789", bad="12345",
                     ok=("hmrc_found.json", 200), unknown=("hmrc_not_found.json", 404), env_number="VENDOR_HMRC_TEST_VRN"),
        "ABN": dict(service=vs.ABN, call=lambda n: vs.verify_abn(n), valid="51824753556", bad="51824753557",
                    ok=("abn_active_gst.json", 200), unknown=("abn_unknown.json", 200), env_number="VENDOR_ABN_TEST_ABN"),
        "VIES": dict(service=vs.VIES, call=lambda n: vs.verify_vies("FR", n), valid="40303265045", bad="!!",
                     ok=("vies_valid.json", 200), unknown=("vies_invalid.json", 200), env_number="VENDOR_VIES_TEST_NUMBER"),
    }


@pytest.mark.parametrize("key", ["HMRC", "ABN", "VIES"])
@pytest.mark.parametrize("target", ["fake", "sandbox"])
def test_verification_service_contract(key, target, monkeypatch):
    from app.modules.tax import verification_services as vs
    from app.modules.tax.enums import VerificationStatus as VS

    c = _verification_cases()[key]
    for s in vs.SERVICES:
        vs.unregister_transport(s)
    monkeypatch.delenv(vs._FLAGS[c["service"]], raising=False)
    try:
        assert c["call"](c["valid"]).status == VS.UNAVAILABLE and c["call"](c["valid"]).code == "SERVICE_DISABLED"   # off by default
        monkeypatch.setenv(vs._FLAGS[c["service"]], "true")
        assert c["call"](c["valid"]).code == "NO_TRANSPORT"                                                       # no transport, no call
        assert c["call"](c["bad"]).status == VS.NOT_VALID                                                         # invalid input
        if target == "fake":
            vs.register_transport(c["service"], _T(c["ok"][1], _fx(c["ok"][0])))
            ok = c["call"](c["valid"])                                                                            # success
            vs.register_transport(c["service"], _T(c["unknown"][1], _fx(c["unknown"][0])))
            assert c["call"](c["valid"]).status == VS.NOT_VALID                                                   # unknown number
            for t in (_T(503, None), _T(429, None), _T(exc=TimeoutError()), _T(exc=ConnectionError())):          # outage / timeout
                vs.register_transport(c["service"], t)
                assert c["call"](c["valid"]).status == VS.UNAVAILABLE                                             # never VERIFIED, never NOT_VALID
        else:
            _sandbox_or_skip(key)
            vs.register_transport(c["service"], load_factory(key)())
            ok = c["call"](os.environ[c["env_number"]])
        assert ok.status == VS.VERIFIED
        assert set(ok.response()) == {"service", "code"}                                                          # no number, no reply body kept
    finally:
        for s in vs.SERVICES:
            vs.unregister_transport(s)


# ── ZoikoSuite accounting endpoint ──────────────────────────────────────
# Sandbox factory protocol: VENDOR_FACTORY_ZOIKOSUITE() returns a ZoikoSuiteTransport.

def _zs_entry(key):
    return {"externalId": key, "kind": "SALES_INVOICE", "sourceId": 1, "currency": "GBP", "amount": "10.00", "replaces": None, "fields": {}}


def _zs_contract(tx, *, faults):
    import uuid

    from app.modules.billing.services.accounting_export_contract import SinkUnavailable

    k = "contract-" + uuid.uuid4().hex[:10]
    (first,) = tx.post_entries("batch-1", [_zs_entry(k)])
    assert first["status"] == "accepted" and first["idempotency_key"] == k and first.get("ref")        # success
    (again,) = tx.post_entries("batch-2", [_zs_entry(k)])
    assert again["status"] == "duplicate" and again["idempotency_key"] == k                           # idempotent on externalId
    if not faults:
        return
    tx.reject_kinds = {"RECEIPT"}                                                                     # invalid input
    (bad,) = tx.post_entries("batch-3", [{**_zs_entry(k + "r"), "kind": "RECEIPT"}])
    assert bad["status"] == "rejected" and bad["code"] == "ACCOUNT_NOT_MAPPED"
    tx.drop_replies_for = {k + "lost"}                                                                # timeout: stored, never acknowledged
    assert tx.post_entries("batch-4", [_zs_entry(k + "lost")]) == []
    tx.drop_replies_for = set()                                                                       # the network recovers
    assert tx.post_entries("batch-5", [_zs_entry(k + "lost")])[0]["status"] == "duplicate"           # retry is safe
    tx.down = True                                                                                    # outage
    with pytest.raises(SinkUnavailable):
        tx.post_entries("batch-6", [_zs_entry(k + "x")])
    assert k + "x" not in tx.entries


@pytest.mark.parametrize("target", ["fake", "sandbox"])
def test_zoikosuite_transport_contract(target):
    if target == "fake":
        from tests.fixtures.zoikosuite_fake_sink import FakeZoikoSuiteTransport

        _zs_contract(FakeZoikoSuiteTransport(), faults=True)
    else:
        _sandbox_or_skip("ZOIKOSUITE")
        _zs_contract(load_factory("ZOIKOSUITE")(), faults=False)


def test_zoikosuite_default_transport_refuses_every_call():
    from app.modules.billing.services.accounting_export_contract import SinkUnavailable, ZoikoSuiteSink

    with pytest.raises(SinkUnavailable):
        ZoikoSuiteSink().transport.post_entries("b", [_zs_entry("k")])
