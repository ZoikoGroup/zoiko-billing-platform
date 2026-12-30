"""tests/test_tax_identifier_encryption.py
-----------------------------------------
P0-2: tax identifiers (customer tax IDs, seller registration numbers) are
encrypted at rest, looked up by a keyed hash, and shown masked.
"""
import importlib.util
import logging
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa

import tests.test_tax_phase2_policy as p2
from app.config import settings
from app.modules.billing.models import BillingAuditLog
from app.modules.tax import identifier_crypto as ic
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService, view_tax_id
from app.modules.tax.context_builder import build_tax_context
from app.modules.tax.models import CustomerTaxId, EntityTaxRegistration, TaxReviewItem
from app.modules.tax.review_service import TaxReviewService
from app.modules.tax.tenant_tax_service import TenantTaxService, view_registration
from tests.conftest import approve_registration, make_customer, make_invoice
from tests.test_tax_phase2_policy import w  # noqa: F401  (fixture)

RAW = " gb 123-456.789 "
REG = "GB123456789"


def _tax_id(w, value=RAW, org="org", customer=None):
    customer = customer or make_customer(w["db"], w[org].id)
    return BuyerEvidenceService(w["db"]).add_tax_id(w[org].id, w["proposer"].id, customer.id, value=value,
                                                    id_type="VAT")


def _registration(w, number=REG, org="org", entity="entity", valid_to=None):
    return approve_registration(TenantTaxService(w["db"]).create_registration(
        w[org].id, w["proposer"].id, seller_entity_id=w[entity].id, jurisdiction_id=w["gb"].id,
        tax_type_id=w["vat"].id, registration_number=number, valid_from=date(2020, 1, 1), valid_to=valid_to))


def _stored(db, table, column, row_id):
    return db.execute(sa.text(f"SELECT {column} FROM {table} WHERE id = :i"), {"i": row_id}).scalar()


# ── at rest ─────────────────────────────────────────────────────────────

def test_tax_id_is_ciphertext_in_the_database_and_plaintext_through_the_orm(w):
    row = _tax_id(w)
    db = w["db"]
    for column in ("value_raw", "value_normalized"):
        stored = _stored(db, "customer_tax_ids", column, row.id)
        expected = {"value_raw": RAW, "value_normalized": "GB123-456.789"}[column]
        # Checks that cannot fail by chance: envelope prefix, not the plaintext, the whole plaintext is
        # absent, and it decrypts back. (Short fragments such as "GB" or "123" can occur in random base64.)
        assert stored.startswith(ic.PREFIX) and stored != expected and expected not in stored
        assert ic.decrypt_identifier(stored) == expected
    db.expire_all()
    again = db.get(CustomerTaxId, row.id)
    assert again.value_raw == RAW and again.value_normalized == "GB123-456.789"
    assert again.value_last4 == "6789" and len(again.value_hash) == 64


def test_registration_number_is_ciphertext_in_the_database_and_plaintext_through_the_orm(w):
    row = _registration(w)
    db = w["db"]
    stored = _stored(db, "entity_tax_registrations", "registration_number", row.id)
    assert stored.startswith(ic.PREFIX) and "123456789" not in stored
    db.expire_all()
    again = db.get(EntityTaxRegistration, row.id)
    assert again.registration_number == REG
    assert again.registration_number_last4 == "6789" and len(again.registration_number_hash) == 64


# ── lookup and duplicate detection ──────────────────────────────────────

def test_hash_finds_the_same_identifier_regardless_of_spacing_and_case_and_is_org_scoped(w):
    row = _tax_id(w)
    db = w["db"]
    probe = ic.identifier_hash(w["org"].id, "CUSTOMER_TAX_ID", "GB 123-456.789")
    assert [r.id for r in db.query(CustomerTaxId).filter(CustomerTaxId.value_hash == probe)] == [row.id]
    other = ic.identifier_hash(w["other"].id, "CUSTOMER_TAX_ID", "GB 123-456.789")
    assert other != probe
    assert db.query(CustomerTaxId).filter(CustomerTaxId.value_hash == other).count() == 0
    reg = _registration(w)
    rprobe = ic.identifier_hash(w["org"].id, "REGISTRATION", "gb123456789")
    assert [r.id for r in db.query(EntityTaxRegistration)
            .filter(EntityTaxRegistration.registration_number_hash == rprobe)] == [reg.id]


# ── masked everywhere it leaves the server ──────────────────────────────

def test_views_and_review_items_show_only_the_masked_form(w):
    db = w["db"]
    tid, reg = _tax_id(w), _registration(w, valid_to=date(2026, 1, 1))
    tv, rv = view_tax_id(tid), view_registration(reg)
    assert tv["value"] == ic.MASK_CHAR * 4 + "6789" and "value_normalized" not in tv
    assert rv["registration_number"] == ic.MASK_CHAR * 4 + "6789"
    assert "123456789" not in repr(tv) + repr(rv)

    TaxReviewService(db).sweep(datetime(2026, 6, 1, tzinfo=timezone.utc))
    items = db.query(TaxReviewItem).all()
    assert items and all("123456789" not in (i.detail or "") for i in items)
    assert any(ic.MASK_CHAR * 4 + "6789" in (i.detail or "") for i in items)


def test_audit_log_and_logs_never_contain_the_plaintext(w, caplog):
    caplog.set_level(logging.DEBUG)
    _tax_id(w)
    _registration(w)
    blob = " ".join(repr((a.old_values, a.new_values)) for a in w["db"].query(BillingAuditLog).all())
    assert "123-456" not in blob and "123456789" not in blob
    assert "123-456" not in caplog.text and "123456789" not in caplog.text


def test_context_facts_carry_masked_tax_ids_only(w):
    customer = make_customer(w["db"], w["org"].id)
    _tax_id(w, customer=customer)
    inv = make_invoice(w["db"], w["org"].id, customer.id)
    w["db"].commit()
    text = repr(build_tax_context(w["db"], w["org"].id, "invoice", inv.id))
    assert ic.MASK_CHAR * 4 + "6789" in text
    assert "123-456" not in text and "123456789" not in text


# ── provider payload still carries the real registration number ─────────

def test_provider_payload_still_gets_the_real_registration_number(w):
    from types import SimpleNamespace

    from app.modules.tax.provider_issuance import registered_jurisdictions

    _registration(w)
    quote = SimpleNamespace(seller_entity_id=w["entity"].id, organization_id=w["org"].id, tax_date=date(2026, 1, 1))
    out = registered_jurisdictions(w["db"], quote)
    assert out and out[0]["registration_number"] == REG


# ── keys ────────────────────────────────────────────────────────────────

def test_production_without_keys_fails_closed_and_development_derives_a_local_key(monkeypatch):
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", "")
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_HASH_KEY", "")
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(ic.IdentifierKeyError):
        ic.encrypt_identifier("X")
    with pytest.raises(ic.IdentifierKeyError):
        ic.identifier_hash(1, "REGISTRATION", "X")
    with pytest.raises(ic.IdentifierKeyError):
        ic.validate_keys_at_startup()
    monkeypatch.setenv("ENVIRONMENT", "development")
    assert ic.decrypt_identifier(ic.encrypt_identifier("X1")) == "X1"


def test_rotation_previous_key_still_decrypts(monkeypatch):
    from cryptography.fernet import Fernet

    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", old)
    token = ic.encrypt_identifier("SECRET-1")
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", new)
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS", old)
    assert ic.decrypt_identifier(token) == "SECRET-1"
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS", "")
    with pytest.raises(ic.IdentifierKeyError):
        ic.decrypt_identifier(token)


def test_mask_format():
    assert ic.mask_identifier("GB123456789") == "••••6789"
    assert ic.mask_identifier(None) == "••••"


# ── migration e1a7c3d9b5f2: backfill and downgrade on SQLite ────────────

def _load_migration():
    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "e1a7c3d9b5f2_tax_identifiers_encrypted.py"
    spec = importlib.util.spec_from_file_location("identifier_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_encrypts_existing_rows_and_downgrade_restores_them():
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    engine = sa.create_engine("sqlite://")
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE customer_tax_ids (id INTEGER PRIMARY KEY, organization_id INTEGER, "
                          "value_raw VARCHAR(100) NOT NULL, value_normalized VARCHAR(100) NOT NULL)"))
        c.execute(sa.text("CREATE TABLE entity_tax_registrations (id INTEGER PRIMARY KEY, organization_id INTEGER, "
                          "registration_number VARCHAR(100) NOT NULL)"))
        c.execute(sa.text("INSERT INTO customer_tax_ids VALUES (1, 7, ' gb 123 ', 'GB123')"))
        c.execute(sa.text("INSERT INTO entity_tax_registrations VALUES (1, 7, 'GB999888777')"))
    migration = _load_migration()

    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()
    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            migration.upgrade()                                   # idempotent
    with engine.connect() as c:
        raw, norm, h, l4 = c.execute(sa.text(
            "SELECT value_raw, value_normalized, value_hash, value_last4 FROM customer_tax_ids")).one()
        reg, rh, rl4 = c.execute(sa.text(
            "SELECT registration_number, registration_number_hash, registration_number_last4 "
            "FROM entity_tax_registrations")).one()
    assert raw.startswith(ic.PREFIX) and norm.startswith(ic.PREFIX) and reg.startswith(ic.PREFIX)
    assert reg != "GB999888777" and "GB999888777" not in reg
    assert raw != " gb 123 " and " gb 123 " not in raw
    assert ic.decrypt_identifier(raw) == " gb 123 " and ic.decrypt_identifier(reg) == "GB999888777"
    assert h == ic.identifier_hash(7, "CUSTOMER_TAX_ID", "GB123") and l4 == "B123"
    assert rh == ic.identifier_hash(7, "REGISTRATION", "GB999888777") and rl4 == "8777"

    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            migration.downgrade()
    with engine.connect() as c:
        assert tuple(c.execute(sa.text("SELECT value_raw, value_normalized FROM customer_tax_ids")).one()) == (
            " gb 123 ", "GB123")
        assert c.execute(sa.text("SELECT registration_number FROM entity_tax_registrations")).scalar() == "GB999888777"
        cols = {r[1] for r in c.execute(sa.text("PRAGMA table_info(customer_tax_ids)"))}
        assert "value_hash" not in cols and "value_last4" not in cols
