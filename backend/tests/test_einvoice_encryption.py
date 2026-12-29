"""The stored India e-invoice data (payload, signed invoice, signed QR) is encrypted at rest (29 Dec 2026). The
migration is tested on SQLite always and, with TAX_PG_TEST_URL (set in CI), on a real PostgreSQL JSON column too, inside a
transaction that is rolled back."""
import importlib.util
import json
import logging
import os
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from cryptography.fernet import Fernet

from app.modules.tax import identifier_crypto as ic
from app.modules.tax.einvoice_models import EInvoiceRecord, EInvoiceState
from app.modules.tax.einvoice_service import EInvoiceService, StatutoryPending, _digest, view_record
from tests._db_guard import require_local_database
from tests.test_tax_india_einvoice import (  # noqa: F401  (fixtures)
    BUYER, SELLER, _cert_flags_off, _op, _ready, _record, fake, finalize, india,
)
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)

COLUMNS = ("payload_json", "signed_invoice", "signed_qr")
PG_URL = os.environ.get("TAX_PG_TEST_URL", "").strip()
if os.environ.get("TAX_PG_TESTS_REQUIRED") and not PG_URL:
    raise RuntimeError("TAX_PG_TESTS_REQUIRED is set but TAX_PG_TEST_URL is empty")


def _raw(db):
    return db.execute(sa.text("SELECT id, payload_json, signed_invoice, signed_qr FROM einvoice_records")).mappings().one()


# -- at rest and through the app ------------------------------------------------

def test_a_registered_invoice_is_ciphertext_at_rest_and_reads_back(india, fake):          # noqa: F811
    inv = _ready(india)
    finalize(india, inv)
    raw = _raw(india["db"])
    for c in COLUMNS:
        assert raw[c].startswith(ic.PREFIX), c
        assert SELLER not in raw[c] and BUYER not in raw[c], c
    rec = _record(india, inv)
    assert rec.state == EInvoiceState.REGISTERED
    assert rec.payload_json["SellerGstin"] == SELLER and rec.payload_json["BuyerGstin"] == BUYER
    assert _digest(rec.payload_json) == rec.payload_digest                                # the digest did not change
    assert view_record(rec)["signed_qr"] == rec.signed_qr and not ic.is_encrypted(rec.signed_qr)


def test_json_stored_before_the_migration_still_reads(india, fake):                      # noqa: F811
    inv = _ready(india)
    finalize(india, inv)
    plain = json.dumps({"SellerGstin": SELLER})
    india["db"].execute(sa.text("UPDATE einvoice_records SET payload_json = :p"), {"p": plain})
    india["db"].commit()
    assert _record(india, inv).payload_json == {"SellerGstin": SELLER}


def test_a_form_that_cannot_be_decrypted_is_never_sent(india, fake, caplog):              # noqa: F811
    """Stored under another key: nothing is asked or sent, and neither the value nor the ciphertext is logged."""
    fake.mode = "timeout_before"
    inv = _ready(india)
    with pytest.raises(Exception):
        finalize(india, inv)
    fake.mode = "accept"
    db = india["db"]
    foreign = ic.PREFIX + Fernet(Fernet.generate_key()).encrypt(b'{"SellerGstin": "X"}').decode()
    db.execute(sa.text("UPDATE einvoice_records SET payload_json = :p"), {"p": foreign})
    db.commit()
    before = list(fake.calls)
    rec = _record(india, inv)
    assert rec.payload_json is None                                                       # one bad row breaks no query
    quote = type("Q", (), {"id": 1})()
    svc = EInvoiceService(db)
    svc._certification_gate = lambda record, q: None
    svc.build_payload = lambda *a, **k: {"SellerGstin": SELLER, "Digest": rec.payload_digest}
    with caplog.at_level(logging.DEBUG), pytest.raises(StatutoryPending) as exc:
        svc.register(india["org"].id, None, inv, quote)
    assert exc.value.code == "EINVOICE_PAYLOAD_UNREADABLE"
    assert fake.calls == before
    assert SELLER not in caplog.text and foreign not in caplog.text
    assert _raw(db)["payload_json"] == foreign                                            # left as it is, recoverable


def test_the_repair_script_covers_the_new_columns():
    from scripts.find_undecryptable_tax_identifiers import _billing_columns

    assert {("einvoice_records", c) for c in COLUMNS} <= set(_billing_columns())


def test_a_key_rotation_keeps_old_rows_readable(monkeypatch):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    t = ic.EncryptedJSON()
    monkeypatch.setattr(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", old)
    stored = t.process_bind_param({"a": [1, "\u20b9"]}, None)
    monkeypatch.setattr(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", new)
    assert t.process_result_value(stored, None) is None
    monkeypatch.setattr(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS", old)
    assert t.process_result_value(stored, None) == {"a": [1, "\u20b9"]}


# -- migration f4c8e2b6a0d3 --------------------------------------------------------

def _mig():
    path = next((Path(__file__).resolve().parent.parent / "alembic" / "versions").glob("f4c8e2b6a0d3_*.py"))
    spec = importlib.util.spec_from_file_location("mig_f4c8", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


PAYLOAD = '{"SellerGstin": "%s",  "DocNo": "A/1", "Name": "\u0905"}' % SELLER              # odd spacing is kept on purpose
ROWS = [
    {"id": 1, "payload_json": PAYLOAD, "signed_invoice": "jwt." + SELLER, "signed_qr": "qr." + SELLER},
    {"id": 2, "payload_json": "{}", "signed_invoice": None, "signed_qr": ""},
]


@pytest.fixture(params=["sqlite", "postgresql"])
def conn(request):
    """A scratch einvoice_records as it was before the migration."""
    if request.param == "sqlite":
        engine = sa.create_engine("sqlite:///:memory:")
    else:
        if not PG_URL:
            pytest.skip("TAX_PG_TEST_URL is not set: the PostgreSQL column change is not exercised")
        require_local_database(PG_URL)
        engine = sa.create_engine(PG_URL)
    with engine.connect() as c:
        tx = c.begin()
        if request.param == "postgresql":
            c.execute(sa.text("CREATE SCHEMA mig_f4c8_scratch"))
            c.execute(sa.text("SET LOCAL search_path TO mig_f4c8_scratch"))
        c.execute(sa.text("CREATE TABLE einvoice_records (id INTEGER PRIMARY KEY, payload_json JSON NOT NULL, "
                          "signed_invoice TEXT, signed_qr TEXT)"))
        for r in ROWS:
            c.execute(sa.text("INSERT INTO einvoice_records VALUES (:id, :payload_json, :signed_invoice, :signed_qr)"
                              if request.param == "sqlite" else
                              "INSERT INTO einvoice_records VALUES (:id, CAST(:payload_json AS json), :signed_invoice, :signed_qr)"), r)
        yield c
        tx.rollback()
    engine.dispose()


def _run(c, fn):
    with Operations.context(MigrationContext.configure(c)):
        fn()


def _rows(c):
    cast = "CAST(payload_json AS TEXT)"
    return [dict(r) for r in c.execute(sa.text(
        f"SELECT id, {cast} AS payload_json, signed_invoice, signed_qr FROM einvoice_records ORDER BY id")).mappings()]


def _pg_type(c):
    return c.execute(sa.text("SELECT data_type FROM information_schema.columns WHERE table_schema = 'mig_f4c8_scratch' "
                             "AND column_name = 'payload_json'")).scalar()


def test_migration_encrypts_existing_rows_and_the_way_back_is_exact(conn):
    m = _mig()
    assert m.down_revision == "e3b7d1a9f4c6"
    _run(conn, m.upgrade)
    first = _rows(conn)
    assert all(first[0][c].startswith(ic.PREFIX) and SELLER not in first[0][c] for c in COLUMNS)
    assert ic.decrypt_identifier(first[0]["payload_json"]) == PAYLOAD
    assert first[1]["payload_json"].startswith(ic.PREFIX) and first[1]["signed_invoice"] is None and first[1]["signed_qr"] == ""
    if conn.dialect.name == "postgresql":
        assert _pg_type(conn) == "text"
    m.backfill_encrypt(conn)
    assert _rows(conn) == first                                                           # a second run changes nothing
    _run(conn, m.downgrade)
    assert _rows(conn) == ROWS                                                            # byte for byte
    if conn.dialect.name == "postgresql":
        assert _pg_type(conn) == "json"
    _run(conn, m.upgrade)
    assert ic.decrypt_identifier(_rows(conn)[0]["signed_qr"]) == "qr." + SELLER


def test_downgrade_with_the_wrong_key_changes_nothing(conn, monkeypatch):
    m = _mig()
    _run(conn, m.upgrade)
    before = _rows(conn)
    monkeypatch.setattr(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS", "")
    with pytest.raises(ic.IdentifierKeyError):
        _run(conn, m.downgrade)
    assert _rows(conn) == before


@pytest.mark.parametrize("step", ["upgrade", "downgrade"])
def test_a_missing_key_in_production_stops_before_any_change(conn, monkeypatch, step):
    m = _mig()
    monkeypatch.setattr(ic, "_production", lambda: True)
    monkeypatch.setattr(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", "")
    monkeypatch.setattr(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS", "")
    with pytest.raises(ic.IdentifierKeyError):
        _run(conn, getattr(m, step))
    assert _rows(conn) == ROWS
