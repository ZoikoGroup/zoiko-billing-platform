"""Part 7 (14 Dec): stable effect identity, canonical payload hash, envelope, conflict quarantine, additive migration."""
import copy
import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.modules.billing.services.accounting_export_service import AccountingExportService
from app.modules.zoikosuite import effects as fx
from app.modules.zoikosuite.models import ZoikoSuiteEffect, ZoikoSuiteException
from tests.test_accounting_export import END, START, world_with_documents, zs  # noqa: F401
from tests.test_tax_phase3a_governed import w  # noqa: F401


def _cands(w):
    world_with_documents(w)
    return AccountingExportService(w["db"])._candidates(w["org"].id, START, END)


def _inv(cands):
    return next(c for c in cands if c["type"] == "invoice")


# ── canonicalization (golden) ─────────────────────────────────────────────────

def test_canonical_json_golden_bytes_and_hash():
    v = {"b": "2", "a": {"z": "1.10", "y": ["x", "é"]}}
    assert fx.canonical_json(v) == '{"a":{"y":["x","é"],"z":"1.10"},"b":"2"}'.encode("utf-8")
    assert fx.payload_hash(v) == fx.payload_hash({"a": {"y": ["x", "é"], "z": "1.10"}, "b": "2"})


def test_golden_hash_is_frozen():
    # If this value changes the canonical form changed: that needs a new PROJECTION_VERSION, not an edit.
    assert fx.payload_hash({"a": "1"}) == "9afeb0f2b203f254312ec8ded441d0318b7c34c57f8695ede42d2215a30c0960"


def test_floats_and_non_string_keys_are_refused():
    with pytest.raises(ValueError):
        fx.canonical_json({"amount": 1.1})
    with pytest.raises(ValueError):
        fx.canonical_json({1: "x"})


# ── identity ─────────────────────────────────────────────────────────────────

def test_effect_id_is_stable_and_has_no_content_batch_or_period(w):
    c = _inv(_cands(w))
    a = fx.effect_id_for(1, 5, "INVOICE_ISSUED", "invoice", c["id"])
    assert a == fx.effect_id_for(1, 5, "INVOICE_ISSUED", "invoice", c["id"])
    assert a != fx.effect_id_for(2, 5, "INVOICE_ISSUED", "invoice", c["id"])
    reg = fx.EffectRegistry(w["db"])
    out1, e1 = reg.record(w["org"].id, c)
    c2 = copy.deepcopy(c)                                   # a later run over another period sees the same document
    out2, e2 = reg.record(w["org"].id, c2)
    assert (out1, out2) == ("CREATED", "UNCHANGED") and e1.effect_id == e2.effect_id
    assert w["db"].query(ZoikoSuiteEffect).count() == 1


def test_metadata_only_change_creates_no_effect_and_no_conflict(w):
    c = _inv(_cands(w))
    reg = fx.EffectRegistry(w["db"])
    reg.record(w["org"].id, c)
    c2 = copy.deepcopy(c)
    c2["data"]["status"], c2["data"]["due_date"], c2["data"]["customer_code"] = "paid", "2030-01-01", "OTHER"
    out, _ = reg.record(w["org"].id, c2)
    assert out == "UNCHANGED" and w["db"].query(ZoikoSuiteException).count() == 0


def test_same_effect_different_content_is_quarantined_not_reposted(w):
    c = _inv(_cands(w))
    reg = fx.EffectRegistry(w["db"])
    _, original = reg.record(w["org"].id, c)
    before = (original.payload_hash, original.financial_revision)
    c2 = copy.deepcopy(c)
    c2["data"]["total_amount"] = "999.99"
    out, row = reg.record(w["org"].id, c2)
    assert out == "CONFLICT" and (row.payload_hash, row.financial_revision) == before      # original untouched
    exc = reg.open_exceptions(w["org"].id)
    assert len(exc) == 1 and exc[0].kind == "CONFLICT" and exc[0].detail["new_hash"] != before[0]
    assert w["db"].query(ZoikoSuiteEffect).count() == 1                                    # no second effect


def test_credit_and_debit_notes_get_their_own_effects_and_components_are_not_effects(w):
    cands = _cands(w)
    reg = fx.EffectRegistry(w["db"])
    kinds = []
    for c in cands:
        out, e = reg.record(w["org"].id, c)
        kinds.append((c["type"], out, e.effect_kind if e else None))
    assert ("credit_note", "CREATED", "CREDIT_NOTE_ISSUED") in kinds and ("debit_note", "CREATED", "DEBIT_NOTE_ISSUED") in kinds
    assert all(k[1] == "NOT_AN_EFFECT" for k in kinds if k[0] in ("tax_component", "credit_note_tax_line", "debit_note_tax_line"))
    ids = [e.effect_id for e in w["db"].query(ZoikoSuiteEffect).all()]
    assert len(ids) == len(set(ids))


def test_tenant_isolation_same_source_id_other_org(w):
    c = _inv(_cands(w))
    reg = fx.EffectRegistry(w["db"])
    reg.record(w["org"].id, c)
    out, _ = reg.record(w["org"].id + 1000, c)              # another tenant: its own effect, never the first tenant's row
    assert out == "CREATED"
    assert w["db"].query(ZoikoSuiteEffect).filter_by(organization_id=w["org"].id).count() == 1


def test_legacy_key_is_mapped_to_the_effect(w):
    c = _inv(_cands(w))
    reg = fx.EffectRegistry(w["db"])
    _, e = reg.record(w["org"].id, c, legacy_key="a" * 64)
    reg.record(w["org"].id, c, legacy_key="a" * 64)          # idempotent
    from app.modules.zoikosuite.models import ZoikoSuiteEffectKeyMap
    rows = w["db"].query(ZoikoSuiteEffectKeyMap).all()
    assert len(rows) == 1 and rows[0].effect_id == e.effect_id


# ── envelope ─────────────────────────────────────────────────────────────────

def test_envelope_has_every_int002_field_and_is_stable_per_revision(w):
    c = _inv(_cands(w))
    _, e = fx.EffectRegistry(w["db"]).record(w["org"].id, c)
    env = fx.build_envelope(e, occurred_at="2026-12-14T10:00:00Z", effective_date="2026-11-05", correlation_id="corr-1")
    assert set(env) == {"schemaVersion", "eventId", "eventType", "correlationId", "causationId", "sourceSystem", "tenantId",
                        "sellerEntityId", "bindingId", "bindingEpoch", "sourceType", "sourceId", "effectId",
                        "financialRevision", "occurredAt", "effectiveDate", "payloadHash", "dependencyEffectIds", "payload"}
    assert env["bindingId"] is None and env["bindingEpoch"] is None            # no binding exists yet (register B01-B12 OPEN)
    assert env["eventId"] == fx.build_envelope(e, occurred_at="x", effective_date=None, correlation_id="c2")["eventId"]
    assert env["payloadHash"] == fx.payload_hash(env["payload"])


# ── migration ────────────────────────────────────────────────────────────────

def _migration():
    path = next((Path(__file__).resolve().parent.parent / "alembic" / "versions").glob("c8e0a2b4d6f9_*.py"))
    spec = importlib.util.spec_from_file_location("zs_migration", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run(engine, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            fn()


def test_migration_is_additive_idempotent_and_downgrade_drops_only_its_tables():
    engine, m = sa.create_engine("sqlite://"), _migration()
    with engine.begin() as c:
        for t in ("organizations", "users", "invoices"):
            c.execute(sa.text(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("INSERT INTO invoices VALUES (7)"))
    assert m.down_revision == "d3a5c7e9f1b2"
    _run(engine, m.upgrade)
    _run(engine, m.upgrade)
    assert {"zs_effects", "zs_effect_key_map", "zs_exceptions"} <= set(sa.inspect(engine).get_table_names())
    _run(engine, m.downgrade)
    after = set(sa.inspect(engine).get_table_names())
    assert not ({"zs_effects", "zs_effect_key_map", "zs_exceptions"} & after) and {"organizations", "users", "invoices"} <= after
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT COUNT(*) FROM invoices")).scalar() == 1
