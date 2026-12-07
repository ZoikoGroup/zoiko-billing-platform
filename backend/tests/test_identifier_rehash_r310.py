"""R3-10: hash-key rotation. Dual-key read window (TAX_IDENTIFIER_HASH_KEY_PREVIOUS), a resumable and idempotent
batch re-hash job over the five hashed tables, counts-only audit and logging, a verification query, and the
refusal to run when the previous key is unset."""
import json
import logging
import secrets
from datetime import datetime, timezone

import pytest
import sqlalchemy as sa

from app.config import settings
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import identifier_crypto as ic
from app.modules.tax import identifier_rehash as job
from app.modules.tax.einvoice_models import EInvoiceRecord
from app.modules.tax.einvoice_models import EInvoiceState
from app.modules.tax.models import CustomerTaxId, EntityTaxRegistration
from tests.conftest import make_customer
from tests.test_tax_identifier_encryption import REG, _registration, _tax_id
from tests.test_tax_phase2_policy import w  # noqa: F401  (fixture)

PRIMARY = "27AAAPL1234C1ZV"
TAX_NO = "DE811907980"
GSTIN = "29ABCDE1234F1Z5"
SECRET_PLAINTEXTS = ("GB123-456.789", REG, PRIMARY, TAX_NO, GSTIN, "123456789")


def _seed(w):
    """One row (at least) in each of the five hashed tables, hashed under the CURRENT (soon old) key."""
    db = w["db"]
    _tax_id(w)
    _tax_id(w, value="FR 11 222 333 444", customer=make_customer(db, w["org"].id, code="CUST2"))
    _tax_id(w, value="IE 6388047V", org="other", customer=make_customer(db, w["other"].id))
    _registration(w)
    w["entity"].primary_tax_id = PRIMARY
    w["other_entity"].primary_tax_id = "GB987654321"
    w["org"].tax_no = TAX_NO
    w["other"].tax_no = "NL123456789B01"
    now = datetime.now(timezone.utc)
    db.add(EInvoiceRecord(
        organization_id=w["org"].id, document_type="invoice", document_id=1, seller_gstin=GSTIN,
        seller_gstin_hash=ic.identifier_hash(w["org"].id, "GSTIN", GSTIN), seller_gstin_last4=ic.last4(GSTIN),
        financial_year="2026-27", doc_number="INV1", state=EInvoiceState.PENDING, payload_json={}, payload_digest="d" * 64,
        attempts=0, created_at=now, updated_at=now))
    db.commit()
    return db


@pytest.fixture()
def keys(monkeypatch):
    """Rotation window: the key the data was hashed with becomes PREVIOUS, a fresh key becomes current."""
    old = settings.TAX_IDENTIFIER_HASH_KEY
    new = secrets.token_urlsafe(32)

    def rotate():
        monkeypatch.setattr(settings, "TAX_IDENTIFIER_HASH_KEY", new)
        monkeypatch.setattr(settings, "TAX_IDENTIFIER_HASH_KEY_PREVIOUS", old, raising=False)

    return {"old": old, "new": new, "rotate": rotate}


def _hashes(db):
    out = {}
    for spec in job.TABLES:
        out[spec.table] = [tuple(r) for r in db.execute(sa.text(
            f"SELECT id, {spec.hash_col} FROM {spec.table} ORDER BY id"))]
    return out


def _ciphertexts(db):
    return [tuple(r) for spec in job.TABLES for r in db.execute(sa.text(
        f"SELECT id, {spec.plain_col} FROM {spec.table} ORDER BY id"))]


def _audit(db):
    return [r for r in db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == job.AUDIT_ENTITY)
            .order_by(PlatformAuditLog.id)]


# -- refusals -----------------------------------------------------------------

def test_refuses_without_a_previous_key_and_changes_nothing(w, monkeypatch):
    db = _seed(w)
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_HASH_KEY_PREVIOUS", "", raising=False)
    before = _hashes(db)
    with pytest.raises(job.RehashRefused, match="PREVIOUS is not set"):
        job.rehash(db)
    assert _hashes(db) == before and _audit(db) == []


def test_refuses_when_the_previous_key_equals_the_current_one(w, monkeypatch):
    db = _seed(w)
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_HASH_KEY_PREVIOUS", settings.TAX_IDENTIFIER_HASH_KEY, raising=False)
    with pytest.raises(job.RehashRefused, match="equals"):
        job.rehash(db)
    assert _audit(db) == []


def test_a_placeholder_previous_key_counts_as_unset(w, monkeypatch):
    _seed(w)
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_HASH_KEY_PREVIOUS", "<set-me>", raising=False)
    assert ic.previous_hash_key_configured() is False
    with pytest.raises(job.RehashRefused):
        job.rehash(w["db"])


# -- dual-key read window -----------------------------------------------------

def test_lookup_accepts_either_key_during_the_window_and_not_a_third(w, keys):
    db = _seed(w)
    org = w["org"].id
    row = db.query(CustomerTaxId).filter(CustomerTaxId.organization_id == org).first()
    plain = row.value_normalized
    stored_old = row.value_hash
    keys["rotate"]()
    assert stored_old != ic.identifier_hash(org, "CUSTOMER_TAX_ID", plain)           # the current key moved on
    found = db.query(CustomerTaxId).filter(
        CustomerTaxId.organization_id == org,
        ic.identifier_hash_clause(CustomerTaxId.value_hash, org, "CUSTOMER_TAX_ID", plain)).all()
    assert [r.id for r in found] == [row.id]                                        # found by the previous key
    assert ic.identifier_hash_matches(stored_old, org, "CUSTOMER_TAX_ID", plain)
    assert ic.identifier_hash_matches(ic.identifier_hash(org, "CUSTOMER_TAX_ID", plain), org, "CUSTOMER_TAX_ID", plain)
    assert not ic.identifier_hash_matches("0" * 64, org, "CUSTOMER_TAX_ID", plain)
    assert not ic.identifier_hash_matches(stored_old, w["other"].id, "CUSTOMER_TAX_ID", plain)   # organisation scoped
    assert not ic.identifier_hash_matches(None, org, "CUSTOMER_TAX_ID", plain)
    job.rehash(db)                                                                   # and by the current key after
    db.expire_all()
    found = db.query(CustomerTaxId).filter(
        CustomerTaxId.organization_id == org,
        ic.identifier_hash_clause(CustomerTaxId.value_hash, org, "CUSTOMER_TAX_ID", plain)).all()
    assert [r.id for r in found] == [row.id]


def test_without_a_window_only_the_current_key_matches(w, keys, monkeypatch):
    db = _seed(w)
    org = w["org"].id
    row = db.query(CustomerTaxId).filter(CustomerTaxId.organization_id == org).first()
    stored_old, plain = row.value_hash, row.value_normalized
    keys["rotate"]()
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_HASH_KEY_PREVIOUS", "", raising=False)    # window closed
    assert ic.identifier_hash_candidates(org, "CUSTOMER_TAX_ID", plain) == [ic.identifier_hash(org, "CUSTOMER_TAX_ID", plain)]
    assert not ic.identifier_hash_matches(stored_old, org, "CUSTOMER_TAX_ID", plain)


# -- the job ------------------------------------------------------------------

def test_rehash_moves_every_table_to_the_current_key_and_leaves_ciphertext_alone(w, keys):
    db = _seed(w)
    cipher_before = _ciphertexts(db)
    keys["rotate"]()
    stale = job.verify(db)
    assert all(v["rows"] >= 1 and v["stale"] == v["rows"] for v in stale.values()), stale
    assert set(stale) == {"customer_tax_ids", "entity_tax_registrations", "seller_legal_entities", "organizations",
                          "einvoice_records"}
    report = job.rehash(db, batch_size=2)
    assert all(v["updated"] == v["rows"] - v["empty"] and v["from_previous_key"] == v["updated"] for v in report.values())
    assert all(v["stale"] == 0 for v in job.verify(db).values())
    assert _ciphertexts(db) == cipher_before                                          # only hashes change
    org = w["org"].id
    got = db.execute(sa.text("SELECT tax_no_hash, tax_no_last4 FROM organizations WHERE id = :i"), {"i": org}).one()
    assert got == (ic.identifier_hash(org, "ORGANIZATION_TAX_NO", TAX_NO), ic.last4(TAX_NO))
    reg = db.query(EntityTaxRegistration).first()
    assert reg.registration_number_hash == ic.identifier_hash(reg.organization_id, "REGISTRATION", REG)


def test_second_run_is_idempotent_and_writes_nothing(w, keys):
    db = _seed(w)
    keys["rotate"]()
    job.rehash(db)
    after_first = _hashes(db)
    statements = []
    engine = db.get_bind()
    listener = lambda conn, cur, stmt, *a: statements.append(stmt.lstrip())        # noqa: E731
    sa.event.listen(engine, "before_cursor_execute", listener)
    try:
        report = job.rehash(db)
    finally:
        sa.event.remove(engine, "before_cursor_execute", listener)
    assert all(v["updated"] == 0 and v["unchanged"] == v["rows"] - v["empty"] for v in report.values())
    assert _hashes(db) == after_first
    hashed = {s.table for s in job.TABLES}
    written = [s for s in statements if s.upper().startswith("UPDATE") and s.split()[1] in hashed]
    assert not written, written                      # no hash row is written again (the audit chain is not a data table)


def test_resume_after_an_interruption_with_a_checkpoint(w, keys):
    db = _seed(w)
    keys["rotate"]()
    seen = {}

    def crash_after_first_batch(table, last_id, _counts):
        seen[table] = last_id
        raise RuntimeError("process killed")

    with pytest.raises(RuntimeError, match="process killed"):
        job.rehash(db, batch_size=1, on_batch=crash_after_first_batch)
    first_table = next(iter(seen))
    partial = job.verify(db)
    assert partial[first_table]["stale"] == partial[first_table]["rows"] - 1           # exactly one batch was committed
    assert [r.metadata_["kind"] for r in _audit(db)] == ["start", "failure"]
    assert _audit(db)[1].metadata_["counts"]["error"] == "RuntimeError"

    resumed = job.rehash(db, batch_size=1, checkpoint=seen)                           # resume where it stopped
    assert resumed[first_table]["rows"] == partial[first_table]["rows"] - 1            # the done row is not visited
    assert all(v["stale"] == 0 for v in job.verify(db).values())
    # no checkpoint at all is also safe: everything is already current
    again = job.rehash(db, batch_size=1)
    assert all(v["updated"] == 0 for v in again.values())


def test_dry_run_counts_only_and_writes_no_hash_and_no_audit(w, keys):
    db = _seed(w)
    keys["rotate"]()
    before = _hashes(db)
    report = job.rehash(db, apply=False)
    assert sum(v["updated"] for v in report.values()) >= 5
    assert _hashes(db) == before and _audit(db) == []


def test_audit_entries_at_start_and_finish_carry_counts_only(w, keys):
    db = _seed(w)
    keys["rotate"]()
    job.rehash(db, actor_id=None)
    entries = _audit(db)
    assert [e.metadata_["kind"] for e in entries] == ["start", "finish"]
    assert set(entries[1].metadata_["counts"]["tables"]) == {s.table for s in job.TABLES}
    blob = json.dumps([[e.metadata_, e.reason] for e in entries])
    for secret in (*SECRET_PLAINTEXTS, keys["old"], keys["new"]):
        assert secret not in blob


def test_nothing_secret_reaches_the_log(w, keys, caplog):
    db = _seed(w)
    old_hashes = [h for rows in _hashes(db).values() for _id, h in rows]
    keys["rotate"]()
    with caplog.at_level(logging.DEBUG):
        job.rehash(db, batch_size=2)
        job.verify(db)
    new_hashes = [h for rows in _hashes(db).values() for _id, h in rows]
    text = caplog.text
    assert "identifier rehash batch table=" in text                                    # the per-batch counts line exists
    for secret in (*SECRET_PLAINTEXTS, keys["old"], keys["new"], *old_hashes, *new_hashes):
        assert secret and secret not in text, "a secret reached the log"


def test_a_failure_is_audited_with_the_error_class_only(w, keys, monkeypatch):
    db = _seed(w)
    keys["rotate"]()
    monkeypatch.setattr(ic, "decrypt_identifier", lambda stored: (_ for _ in ()).throw(ic.IdentifierKeyError("secret detail")))
    with pytest.raises(ic.IdentifierKeyError):
        job.rehash(db)
    kinds = [e.metadata_["kind"] for e in _audit(db)]
    assert kinds == ["start", "failure"]
    assert "secret detail" not in json.dumps([e.metadata_ for e in _audit(db)])


# -- the command line ---------------------------------------------------------

def test_cli_refuses_without_database_url_or_previous_key(tmp_path, monkeypatch, capsys):
    from sqlalchemy import create_engine

    from app.database import Base
    from scripts import rehash_tax_identifiers as cli

    assert cli.main([]) == 2
    url = f"sqlite:///{(tmp_path / 'rehash.db').as_posix()}"
    Base.metadata.create_all(create_engine(url))
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_HASH_KEY_PREVIOUS", "", raising=False)
    assert cli.main(["--database-url", url]) == 3
    assert "TAX_IDENTIFIER_HASH_KEY_PREVIOUS is not set" in capsys.readouterr().err
    assert cli.main(["--database-url", url, "--apply", "--verify"]) == 2
    assert cli.main(["--database-url", url, "--verify"]) == 0                           # empty database: nothing stale


def test_cli_writes_a_checkpoint_of_ids_only(tmp_path, w, keys):
    from sqlalchemy import create_engine

    from scripts import rehash_tax_identifiers as cli

    # build a file database holding the seeded rows by copying through the same session is not possible on an
    # in-memory test database, so exercise the checkpoint helpers directly
    path = tmp_path / "checkpoint.json"
    cli._save_checkpoint(str(path), {"customer_tax_ids": 7, "organizations": 3})
    assert json.loads(path.read_text()) == {"customer_tax_ids": 7, "organizations": 3}
    assert cli._load_checkpoint(str(path)) == {"customer_tax_ids": 7, "organizations": 3}
    assert cli._load_checkpoint(str(tmp_path / "missing.json")) == {}
    assert cli.render({"organizations": {"rows": 1, "updated": 1}}) == "organizations: rows=1, updated=1"
