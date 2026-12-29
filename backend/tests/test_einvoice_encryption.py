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

from app.core.exceptions import BadRequestException
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.tax import identifier_crypto as ic
from app.modules.tax.document_statutory import EInvoiceQrUnreadable
from app.modules.tax.einvoice_models import EInvoiceRecord, EInvoiceState
from app.modules.tax.einvoice_service import EInvoiceService, StatutoryPending, _digest, view_record
from tests.privacy.conftest import client_for  # noqa: F401  (fixture)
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


# -- a signed QR that cannot be read holds the PDF ------------------------------------

HELD = "The e-invoice QR code couldn't be read; contact support"


@pytest.fixture()
def unreadable_qr(india, fake):                                                         # noqa: F811
    inv = finalize(india, _ready(india))
    foreign = ic.PREFIX + Fernet(Fernet.generate_key()).encrypt(b"qr").decode()
    india["db"].execute(sa.text("UPDATE einvoice_records SET signed_qr = :q"), {"q": foreign})
    india["db"].commit()
    india["db"].expire_all()
    return inv, foreign


@pytest.fixture()
def emails(monkeypatch):
    sent = []
    for name in ("send_invoice_email", "send_debit_note_email"):
        monkeypatch.setattr(f"app.services.email_service.{name}", lambda **k: sent.append(k) or True)
    return sent


def _customer_email(india):                                                              # noqa: F811
    india["in_buyer"].email = "buyer@example.test"
    india["db"].commit()


def test_the_invoice_pdf_is_held_and_logged_when_its_qr_cannot_be_read(india, unreadable_qr, caplog, client_for):  # noqa: F811
    from app.modules.auth.models import UserRole
    from tests.test_tax_phase3a_governed import _user

    inv, foreign = unreadable_qr
    admin = _user(india["db"], "qr.admin@example.com", UserRole.ORG_ADMIN, india["org"].id)
    with caplog.at_level(logging.ERROR):
        r = client_for(admin).get(f"/api/v1/tax/invoices/{inv.id}/pdf")
    assert r.status_code == 409 and r.json()["message"] == HELD, r.text
    assert "PDF held" in caplog.text and foreign not in caplog.text


def test_an_invoice_whose_qr_cannot_be_read_is_not_emailed(india, unreadable_qr, emails):    # noqa: F811
    _customer_email(india)
    with pytest.raises(EInvoiceQrUnreadable) as exc:
        InvoiceService(india["db"]).send_invoice_via_email(unreadable_qr[0].id, india["org"].id, india["maker"].id)
    assert exc.value.message == HELD and emails == []


def test_a_debit_note_whose_qr_cannot_be_read_is_not_emailed(india, fake, emails, monkeypatch):    # noqa: F811
    from app.modules.tax.governed_debit_service import GovernedDebitService
    from tests.privacy.test_india_documents import _debit

    inv = finalize(india, _ready(india))
    note = _debit(india, inv)
    _customer_email(india)

    def held(*a, **k):
        raise EInvoiceQrUnreadable()
    monkeypatch.setattr("app.modules.tax.document_statutory.einvoice_facts", held)
    with pytest.raises(EInvoiceQrUnreadable):
        GovernedDebitService(india["db"]).send_email(india["org"].id, india["maker"].id, note.id)
    assert emails == []


def test_a_draft_that_needs_an_e_invoice_is_finalized_before_it_is_emailed(india, fake, emails):    # noqa: F811
    """Emailing a draft issues it; it used to skip the registration, so the customer got no IRN and no QR code."""
    inv = _ready(india)
    _customer_email(india)
    svc = InvoiceService(india["db"])
    with pytest.raises(BadRequestException) as exc:
        svc.send_invoice_via_email(inv.id, india["org"].id, india["maker"].id)
    assert exc.value.message == "This invoice needs an e-invoice. Finalize it first, then email it."
    india["db"].rollback()
    assert emails == [] and fake.calls == [] and _record(india, inv) is None
    finalize(india, inv)
    assert svc.send_invoice_via_email(inv.id, india["org"].id, india["maker"].id)["email_delivered"] and len(emails) == 1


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


def test_the_app_reads_every_row_before_during_and_after_the_switch(conn):
    """The new code on the old JSON column (before the migration, after a downgrade), on rows left plain, and after."""
    m = _mig()
    t = sa.table("einvoice_records", sa.column("id"), sa.column("payload_json", ic.EncryptedJSON()),
                 sa.column("signed_invoice", ic.EncryptedIdentifier()), sa.column("signed_qr", ic.EncryptedIdentifier()))
    want = [{**r, "payload_json": json.loads(r["payload_json"])} for r in ROWS]
    read = lambda: [dict(r) for r in conn.execute(sa.select(t).order_by(t.c.id)).mappings()]      # noqa: E731
    assert read() == want
    _run(conn, m.upgrade)
    assert read() == want
    conn.execute(sa.text("UPDATE einvoice_records SET payload_json = :p, signed_qr = :q WHERE id = 1"),
                 {"p": ROWS[0]["payload_json"], "q": ROWS[0]["signed_qr"]})               # written by the old code meanwhile
    assert read() == want
    _run(conn, m.downgrade)
    assert read() == want


def test_the_migration_stops_when_anything_is_left_plain(conn, monkeypatch):
    m = _mig()
    monkeypatch.setattr(m, "backfill_encrypt", lambda bind: 0)
    with pytest.raises(RuntimeError, match="not encrypted"):
        _run(conn, m.upgrade)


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
    with pytest.raises(ic.IdentifierKeyError, match="TAX_IDENTIFIER_ENCRYPTION_KEY is not set"):
        _run(conn, getattr(m, step))
    assert _rows(conn) == ROWS
