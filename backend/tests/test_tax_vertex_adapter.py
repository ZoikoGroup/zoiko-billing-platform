"""
P2-6: Vertex sandbox adapter, against the fake transport and synthetic fixtures only. No network; the live
switch is off by construction. Same conformance suite as AvaTax (P1-2).
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.tax.engines import LineInput
from app.modules.tax.enums import TaxOutcome
from app.modules.tax.provider_contract import (
    PROVIDER_REGISTRY,
    ProviderAmbiguous,
    ProviderMode,
    ProviderRateLimited,
    ProviderRefused,
    ProviderTimeout,
    RemoteTransactionState,
    provider_definition,
)
from app.modules.tax.vertex_adapter import VERTEX_ENDPOINTS, DisabledTransport, VertexAdapter
from tests.fixtures.vertex_fake_transport import FAKE_VERTEX_SECRET, FakeVertexTransport, make_vertex_adapter
from tests.tax_provider_conformance import CHECKS, Skip, check_credentials_never_leak, \
    check_payload_fields_are_minimal, run_all, sample_payload


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_vertex_adapter_conforms(check):
    try:
        check(make_vertex_adapter)
    except Skip as exc:
        pytest.skip(str(exc))


def test_payload_fields_are_minimal():
    check_payload_fields_are_minimal()


def test_vertex_never_leaks_credentials(caplog):
    check_credentials_never_leak(make_vertex_adapter, FAKE_VERTEX_SECRET, caplog)


def test_run_all_passes_and_skips_nothing():
    report = run_all(make_vertex_adapter, secret=FAKE_VERTEX_SECRET)
    assert report["passed"] is True and report["failed"] == [] and report["skipped"] == []
    assert "VERTEX_SECRET_SUPERSECRET" not in str(report)


# ── registry and the live switch ────────────────────────────────────────

def test_registered_with_allowlisted_https_endpoints_only():
    import app.modules.tax.connection_service  # noqa: F401  (imports the adapters)
    definition = provider_definition("vertex")
    assert definition is PROVIDER_REGISTRY["vertex"] and definition.endpoints == VERTEX_ENDPOINTS
    assert definition.endpoint("SANDBOX").startswith("https://")


def test_default_factory_adapter_is_switched_off_nothing_reaches_the_network():
    adapter = provider_definition("vertex").factory(endpoint=VERTEX_ENDPOINTS["SANDBOX"], credentials=FAKE_VERTEX_SECRET,
                                                    mode=ProviderMode.COMMIT)
    assert isinstance(adapter.transport, DisabledTransport)
    with pytest.raises(ProviderRefused):
        adapter.commit(idempotency_key="k1", payload=sample_payload("k1"))
    assert adapter.test_connection()["ok"] is False


def test_token_is_fetched_once_reused_and_refreshed_after_a_401_and_secret_stays_out_of_bodies():
    adapter = make_vertex_adapter(transport=FakeVertexTransport(expire_token_once=True))
    adapter.commit(idempotency_key="k2", payload=sample_payload("k2"))
    adapter.commit(idempotency_key="k3", payload=sample_payload("k3"))
    t = adapter.fake_transport
    assert t.hosts == {"sandbox.vertex-tax.example"} and t.tokens_issued == 2      # first expired once, then reused
    for method, path, headers, body in t.calls:
        if path != "/oauth/token":
            assert headers["Authorization"].startswith("Bearer ")
            assert "VERTEX_SECRET" not in str(body) and "VERTEX_SECRET" not in path


def test_estimate_only_mode_can_never_commit():
    adapter = make_vertex_adapter(mode=ProviderMode.ESTIMATE_ONLY)
    with pytest.raises(ProviderRefused):
        adapter.commit(idempotency_key="k4", payload=sample_payload("k4"))
    assert adapter.fake_transport.docs == {}


# ── error mapping ───────────────────────────────────────────────────────

def test_throttling_carries_the_retry_after_from_the_fixture():
    with pytest.raises(ProviderRateLimited) as exc:
        make_vertex_adapter(fail="rate_limited").commit(idempotency_key="k5", payload=sample_payload("k5"))
    assert exc.value.retry_after_seconds == 23


def test_validation_error_is_a_definite_refusal_and_does_not_echo_the_body():
    with pytest.raises(ProviderRefused) as exc:
        make_vertex_adapter(fail="commit_error").commit(idempotency_key="k6", payload=sample_payload("k6"))
    assert "InvalidAddress" in str(exc.value) and "could not be resolved" not in str(exc.value)


def test_5xx_and_timeouts_are_ambiguous_never_refusals():
    with pytest.raises(ProviderAmbiguous) as exc:
        make_vertex_adapter(fail="server_error").commit(idempotency_key="k7", payload=sample_payload("k7"))
    assert not isinstance(exc.value, ProviderRefused)
    with pytest.raises(ProviderTimeout):
        make_vertex_adapter(fail="timeout_before_success").commit(idempotency_key="k8", payload=sample_payload("k8"))


def test_bad_credentials_are_a_refusal_and_missing_ones_make_no_call():
    adapter = make_vertex_adapter(transport=FakeVertexTransport(authenticated=False))
    with pytest.raises(ProviderRefused):
        adapter.commit(idempotency_key="k9", payload=sample_payload("k9"))
    assert adapter.test_connection()["ok"] is False
    transport = FakeVertexTransport()
    bare = VertexAdapter(endpoint=VERTEX_ENDPOINTS["SANDBOX"], credentials="", transport=transport)
    with pytest.raises(ProviderRefused):
        bare.commit(idempotency_key="k10", payload=sample_payload("k10"))
    assert transport.calls == []


def test_duplicate_create_409_is_answered_by_reading_the_document_back():
    adapter = make_vertex_adapter()
    first = adapter.commit(idempotency_key="k11", payload=sample_payload("k11"))
    assert adapter.commit(idempotency_key="k11", payload=sample_payload("k11")) == first
    assert len(adapter.fake_transport.docs) == 1


def test_void_marks_the_document_and_voiding_the_unknown_is_an_error():
    adapter = make_vertex_adapter()
    tid = adapter.commit(idempotency_key="k12", payload=sample_payload("k12"))
    adapter.void(transaction_id=tid, idempotency_key="k12:v", reason="test")
    assert adapter.transaction_state(idempotency_key="k12").state == RemoteTransactionState.VOIDED
    with pytest.raises(Exception):
        adapter.void(transaction_id="nope", idempotency_key="x", reason="test")


# ── determine ───────────────────────────────────────────────────────────

def _request(country, region=None, activations=()):
    place = {"country_code": country, "subdivision_code": region, "line1": "1 Example St", "city": "X", "postal_code": "000"}
    return SimpleNamespace(
        db=None, tax_date=date(2026, 6, 1), currency="CAD" if country == "CA" else "GBP", activations=list(activations),
        facts={"buyer": {"place_of_supply": {"role": "BILLING", "address": place}}},
        line=LineInput(line_id=1, line_number=1, product_id=None, tax_code="SVC", supply_category=None,
                       registry_product_scope=None, transaction_class=None, is_tax_inclusive=False),
        business_buyer=None)


def _activation(juris_code, tax_code, act_id=1):
    return SimpleNamespace(id=act_id, jurisdiction_id=10 + act_id, tax_type_id=20 + act_id,
                           jurisdiction=SimpleNamespace(code=juris_code), tax_type=SimpleNamespace(code=tax_code))


def test_determine_turns_a_synthetic_gb_estimate_into_a_rate_for_our_engine():
    result = make_vertex_adapter().determine(_request("GB", activations=[_activation("GB", "VAT")]))
    assert result.outcome == TaxOutcome.STANDARD
    comp = result.components[0]
    assert comp.rate_percent == Decimal("20.0") and comp.rate_source == "PROVIDER" and comp.component_code == "GB VAT"
    assert (result.provider_tax_date, result.provider_currency) == (date(2026, 6, 1), "GBP")
    assert result.provider_line_tax == Decimal("20.0")


def test_determine_ontario_hst_maps_to_the_hst_activation():
    result = make_vertex_adapter().determine(_request("CA", "ON", activations=[_activation("CA-ON", "HST")]))
    assert [c.rate_percent for c in result.components] == [Decimal("13.00")] and result.components[0].activation_id == 1


def test_determine_without_an_address_is_not_determined_not_zero():
    req = _request("GB")
    req.facts = {"buyer": {"place_of_supply": None}}
    assert make_vertex_adapter().determine(req).outcome == TaxOutcome.NOT_DETERMINED


def test_determine_outage_fails_closed():
    adapter = make_vertex_adapter(transport=FakeVertexTransport(fail="rate_limited", sticky=True))
    result = adapter.determine(_request("GB", activations=[_activation("GB", "VAT")]))
    assert result.outcome == TaxOutcome.NOT_DETERMINED and result.explanation_code == "PROVIDER_UNAVAILABLE"


def test_determine_a_zero_rated_reply_carries_its_reason_code_not_a_silent_zero():
    result = make_vertex_adapter().determine(_request("ZR", activations=[_activation("GB", "VAT")]))
    assert result.components == [] and result.reason_code == "ZERO_RATED" and result.provider_line_tax == Decimal("0")


def test_determine_a_component_in_an_unheld_jurisdiction_is_not_mapped_to_an_activation():
    result = make_vertex_adapter().determine(_request("GB", activations=[_activation("CA-ON", "HST")]))
    assert result.outcome == TaxOutcome.NOT_DETERMINED and result.explanation_code == "PROVIDER_COMPONENT_UNMAPPED"
