"""R3-2: the typed registration numbers in billing configuration (business registration, GST, VAT, PAN, TIN) are
encrypted at rest (enc:v1), masked in every response, audit entry and validation message, and still printed
whole on the invoice PDF (server side). The migration is function-tested on scratch SQLite."""
import importlib.util
import io
import json
from pathlib import Path

import pytest
import sqlalchemy as sa
from pypdf import PdfReader

from app.modules.billing.models import BillingAuditLog
from app.modules.billing.schemas import BillingConfigurationResponse
from app.modules.billing.services.pdf_service import generate_invoice_pdf
from app.modules.billing.services.settings_service import ENCRYPTED_NUMBER_FIELDS, BillingConfigurationService
from app.modules.billing.services.validation_service import BillingValidationService
from app.modules.tax import identifier_crypto as ic
from tests.conftest import make_customer, make_invoice, make_invoice_item, make_organization

NUMBERS = {
    "business_registration_number": "U12345DL2020PTC123456",
    "gst_number": "29ABCDE1234F1Z5",
    "vat_number": "GB123456789",
    "pan_number": "ABCDE1234F",
    "tin_number": "TIN-998877",
}
TYPED = tuple(NUMBERS)


def _config(db, code="R32A", **numbers):
    org = make_organization(db, code=code, name=f"{code} Inc")
    db.commit()
    svc = BillingConfigurationService(db)
    svc.get_configuration(org.id)
    svc.update_configuration(org.id, 1, **(numbers or NUMBERS))
    return org, svc


def _raw(db, org_id):
    row = db.execute(sa.text("SELECT " + ", ".join(TYPED) + " FROM billing_configurations WHERE organization_id = :i"),
                     {"i": org_id}).mappings().one()
    return dict(row)


def test_every_typed_number_is_ciphertext_at_rest_and_round_trips(db_session):
    org, svc = _config(db_session)
    raw = _raw(db_session, org.id)
    for field, plain in NUMBERS.items():
        assert raw[field].startswith(ic.PREFIX) and raw[field] != plain and plain not in raw[field], field
        assert ic.decrypt_identifier(raw[field]) == plain
    db_session.expire_all()
    config = svc.get_configuration(org.id)
    assert {f: getattr(config, f) for f in TYPED} == NUMBERS


def test_responses_are_masked_to_the_last_four(db_session):
    org, svc = _config(db_session, "R32B")
    body = BillingConfigurationResponse.model_validate(svc.get_configuration(org.id)).model_dump(mode="json")
    for field, plain in NUMBERS.items():
        assert body[field] == ic.mask_from_last4(ic.last4(plain)), field
    dumped = json.dumps(body, default=str)
    assert not any(p in dumped for p in NUMBERS.values())


def test_a_masked_echo_changes_nothing_and_a_real_change_is_audited_masked(db_session):
    org, svc = _config(db_session, "R32C")
    echo = {f: ic.mask_from_last4(ic.last4(p)) for f, p in NUMBERS.items()}
    svc.update_configuration(org.id, 1, tax_label="GST", **echo)
    db_session.expire_all()
    assert {f: getattr(svc.get_configuration(org.id), f) for f in TYPED} == NUMBERS
    svc.update_configuration(org.id, 1, gst_number="07AAACP1234C1Z9", pan_number="  ")
    db_session.expire_all()
    config = svc.get_configuration(org.id)
    assert config.gst_number == "07AAACP1234C1Z9" and config.pan_number is None        # blank clears
    assert _raw(db_session, org.id)["gst_number"].startswith(ic.PREFIX)
    blob = json.dumps([[r.old_values, r.new_values] for r in db_session.query(BillingAuditLog).all()], default=str)
    for plain in [*NUMBERS.values(), "07AAACP1234C1Z9"]:
        assert plain not in blob, plain
    assert ic.last4("07AAACP1234C1Z9") in blob


def test_validation_messages_never_echo_the_number(db_session):
    org = make_organization(db_session, code="R32D", name="R32D Inc")
    _passed, _warnings, errors, *_ = BillingValidationService(db_session)._validate_registration(
        {"gst_number": "NOTAGSTIN99", "pan_number": "SHORT123"})
    text = " ".join(e.message for e in errors)
    assert "Invalid GSTIN format" in text and "Invalid PAN format" in text
    assert "NOTAGSTIN99" not in text and "SHORT123" not in text
    assert ic.mask_from_last4("N99") in text or ic.mask_from_last4(ic.last4("NOTAGSTIN99")) in text


def test_the_invoice_pdf_still_prints_the_real_numbers(db_session):
    org, svc = _config(db_session, "R32E")
    cust = make_customer(db_session, org.id, currency="USD")
    inv = make_invoice(db_session, org.id, cust.id, total_amount="100.00", currency="USD", invoice_number="R32-1")
    item = make_invoice_item(db_session, org.id, inv.id, unit_price="100.00", total="100.00")
    db_session.commit()
    pdf = generate_invoice_pdf(inv, cust, [item], svc.get_configuration(org.id), db_session)
    text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)
    assert NUMBERS["gst_number"] in text and NUMBERS["vat_number"] in text and "••••" not in text


def test_the_field_list_matches_the_model_columns():
    from app.modules.billing.models import BillingConfiguration

    cols = BillingConfiguration.__table__.columns
    for field in ENCRYPTED_NUMBER_FIELDS:
        assert type(cols[field].type).__name__ == "EncryptedIdentifier", field


# -- migration ----------------------------------------------------------------

def _migration():
    path = next((Path(__file__).resolve().parent.parent / "alembic" / "versions").glob("b5d7f9a1c3e6_*.py"))
    spec = importlib.util.spec_from_file_location("billing_cfg_numbers_migration", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run(engine, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            fn()


def _scratch(rows):
    engine = sa.create_engine("sqlite://")
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE billing_configurations (id INTEGER PRIMARY KEY, business_registration_number "
                          "VARCHAR(100), gst_number VARCHAR(50), vat_number VARCHAR(50), pan_number VARCHAR(50), "
                          "tin_number VARCHAR(50))"))
        for i, r in rows.items():
            c.execute(sa.text("INSERT INTO billing_configurations VALUES (:i, :b, :g, :v, :p, :t)"),
                      {"i": i, "b": r[0], "g": r[1], "v": r[2], "p": r[3], "t": r[4]})
    return engine


def _all(engine):
    with engine.connect() as c:
        return {r[0]: tuple(r[1:]) for r in c.execute(sa.text("SELECT * FROM billing_configurations ORDER BY id"))}


def test_migration_is_chained_from_the_previous_head_with_a_single_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend = Path(__file__).resolve().parent.parent
    script = ScriptDirectory.from_config(Config(str(backend / "alembic.ini")))
    heads = script.get_heads()
    assert len(heads) == 1                                   # a single head; later migrations chain from this one
    assert "b5d7f9a1c3e6" in {r.revision for r in script.walk_revisions()}
    assert "b5d7f9a1c3e6" in {r.revision for r in script.iterate_revisions(heads[0], "base")}
    assert _migration().down_revision == "c5e7a9b1d3f4"


def test_migration_encrypts_idempotently_and_downgrade_restores_every_value():
    already = ic.encrypt_identifier("OLDVAT123")
    rows = {1: ("U1234", "29ABCDE1234F1Z5", "GB123456789", "ABCDE1234F", "TIN1"),
            2: (None, None, None, None, None), 3: ("", "", already, None, " ")}
    engine = _scratch(rows)
    m = _migration()
    _run(engine, m.upgrade)
    first = _all(engine)
    _run(engine, m.upgrade)
    assert _all(engine) == first                                           # idempotent: nothing re-encrypted
    for plain, stored in zip(rows[1], first[1]):
        assert stored.startswith(ic.PREFIX) and plain not in stored and ic.decrypt_identifier(stored) == plain
    assert first[2] == (None,) * 5
    assert first[3][0] == "" and first[3][1] == "" and first[3][2] == already and first[3][4] == " "
    _run(engine, m.downgrade)
    after = _all(engine)
    assert after[1] == rows[1] and after[2] == rows[2]
    assert after[3] == ("", "", "OLDVAT123", None, " ")


def test_migration_refuses_without_keys_and_changes_nothing(monkeypatch):
    m = _migration()

    def _boom():
        raise ic.IdentifierKeyError("TAX_IDENTIFIER_ENCRYPTION_KEY is not set")

    monkeypatch.setattr(ic, "validate_keys_at_startup", _boom)
    rows = {1: ("U1234", "29ABCDE1234F1Z5", "GB123456789", "ABCDE1234F", "TIN1")}
    engine = _scratch(rows)
    with pytest.raises(ic.IdentifierKeyError):
        _run(engine, m.upgrade)
    with pytest.raises(ic.IdentifierKeyError):
        _run(engine, m.downgrade)
    assert _all(engine) == rows


def test_downgrade_with_a_wrong_key_or_overlong_value_changes_nothing(monkeypatch):
    from cryptography.fernet import Fernet
    from app.config import settings

    m = _migration()
    rows = {1: ("U1234", "29ABCDE1234F1Z5", "GB123456789", "ABCDE1234F", "TIN1"),
            2: ("U9999", "07AAACP1234C1Z9", None, None, None)}
    engine = _scratch(rows)
    _run(engine, m.upgrade)
    before = _all(engine)
    with monkeypatch.context() as mp:
        mp.setattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", Fernet.generate_key().decode())
        mp.setattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS", "", raising=False)
        with pytest.raises(ic.IdentifierKeyError):
            _run(engine, m.downgrade)
    assert _all(engine) == before
    with engine.begin() as c:                                              # a value that no longer fits the old column
        c.execute(sa.text("UPDATE billing_configurations SET gst_number = :v WHERE id = 2"),
                  {"v": ic.encrypt_identifier("X" * 60)})
    before = _all(engine)
    with pytest.raises(RuntimeError, match="longer than"):
        _run(engine, m.downgrade)
    assert _all(engine) == before


def test_migration_encrypts_in_batches(monkeypatch):
    m = _migration()
    monkeypatch.setattr(m, "BATCH", 2)
    rows = {i: (f"U{i}", f"GB{i:09d}", None, None, None) for i in range(1, 8)}
    engine = _scratch(rows)
    _run(engine, m.upgrade)
    got = _all(engine)
    assert all(ic.decrypt_identifier(v[1]) == rows[i][1] for i, v in got.items())
