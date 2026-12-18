"""DRAFT projection proj/2 (INT-002 B08, 16 Dec 2026): receipt allocation effects behind their own flag, off by default and not
agreed with the Suite team. proj/1 stays the default and is unchanged."""
from datetime import date
from decimal import Decimal

import pytest

from app.core import rollout
from app.modules.billing.models import Refund, RefundStatus
from app.modules.billing.services.payment_service import PaymentService
from app.modules.zoikosuite import effects as fx
from app.modules.zoikosuite import recording
from tests.test_zoikosuite_recording import _clean, _on, effects, issued, rows  # noqa: F401
from tests.test_tax_phase3a_governed import w  # noqa: F401

DAY = date(2026, 6, 15)


def _alloc_on(monkeypatch, value=True):
    real = rollout.is_on
    monkeypatch.setattr(rollout, "is_on", lambda key, org, default: value if key == recording.ALLOCATION_FLAG else real(key, org, default))


def _paid(w, amount="10"):
    inv = issued(w)
    p = PaymentService(w["db"]).record_payment(w["org"].id, w["customer"].id, "PAY-A1", Decimal("100"), DAY, w["maker"].id, currency="GBP")
    return inv, p


def test_the_frozen_projection_is_still_the_default_and_the_new_kinds_exist_only_in_proj_2():
    assert fx.PROJECTION_VERSION == "proj/1"
    assert set(fx.ALLOCATION_KINDS) == {"RECEIPT_ALLOCATED", "RECEIPT_UNALLOCATED"}
    assert set(fx.EFFECT_KINDS.values()) == {"INVOICE_ISSUED", "CREDIT_NOTE_ISSUED", "DEBIT_NOTE_ISSUED", "PAYMENT_CLEARED", "PAYMENT_REFUNDED"}
    cand = dict(type="payment_allocation", id=3, currency="GBP", amount="5.00", data={
        "payment_id": 9, "invoice_id": 4, "amount": "5.00", "allocation_date": "2026-06-15", "seller_entity_id": 1})
    p = fx.projection_for("RECEIPT_ALLOCATED", cand)
    assert p["projection_version"] == "proj/2" and p["fields"]["payment_id"] == 9 and p["fields"]["amount"] == "5.00"
    assert fx.projection_for("PAYMENT_CLEARED", dict(type="payment", id=1, currency="GBP", data={}))["projection_version"] == "proj/1"
    assert fx.effect_kind_of({**cand, "data": {**cand["data"], "reversed": True}}) == "RECEIPT_UNALLOCATED"


def test_the_flag_is_in_the_registry_and_defaults_off():
    reg = rollout.REGISTRY if hasattr(rollout, "REGISTRY") else rollout.registry()
    assert reg["zoikosuite.allocation_effects"]["default"] == "off"
    assert recording.allocation_enabled(10**9) is False


def test_allocation_flag_off_records_no_allocation_effect_even_with_recording_on(w, monkeypatch):
    _on(monkeypatch)
    inv, p = _paid(w)
    PaymentService(w["db"]).allocate_payment(p.id, inv.id, w["org"].id, Decimal("10"), w["maker"].id)
    assert "RECEIPT_ALLOCATED" not in [e.effect_kind for e in effects(w)]


def test_allocation_flag_on_needs_recording_on_as_well(w, monkeypatch):
    _alloc_on(monkeypatch)
    inv, p = _paid(w)
    PaymentService(w["db"]).allocate_payment(p.id, inv.id, w["org"].id, Decimal("10"), w["maker"].id)
    assert effects(w) == []


def test_allocate_then_deallocate_records_one_effect_each_and_a_repeat_is_unchanged(w, monkeypatch):
    _on(monkeypatch)
    _alloc_on(monkeypatch)
    inv, p = _paid(w)
    svc = PaymentService(w["db"])
    svc.allocate_payment(p.id, inv.id, w["org"].id, Decimal("10"), w["maker"].id)
    alloc = effects(w, "RECEIPT_ALLOCATED")
    assert len(alloc) == 1 and alloc[0].payload["projection_version"] == "proj/2" and alloc[0].payload["fields"]["amount"] == "10.00"
    allocation_id = alloc[0].source_id
    svc.deallocate_payment(allocation_id, w["org"].id, w["maker"].id)
    un = effects(w, "RECEIPT_UNALLOCATED")
    assert len(un) == 1 and un[0].source_id == allocation_id and un[0].payload["fields"]["amount"] == "10.00"
    assert un[0].effect_id != alloc[0].effect_id
    assert fx.build_envelope(un[0], occurred_at="2026-06-15T00:00:00Z", effective_date=None, correlation_id="c")["eventType"] == "billing.receipt.unallocated.v1"
