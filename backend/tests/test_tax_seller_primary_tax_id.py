"""R2-9: SellerLegalEntity.primary_tax_id is encrypted at rest, masked in every response and audit entry."""
import importlib.util
import json
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.modules.billing.models import BillingAuditLog
from app.modules.tax import identifier_crypto as ic
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.models import SellerLegalEntity
from app.modules.tax.schemas import SellerLegalEntityResponse
from tests.conftest import make_organization

TAXID = "GB123456789"


def _stored(db, entity_id):
    return db.execute(sa.text("SELECT primary_tax_id, primary_tax_id_hash, primary_tax_id_last4 "
                              "FROM seller_legal_entities WHERE id = :i"), {"i": entity_id}).one()


def _entity(db, org, **kw):
    return LegalEntityService(db).create_entity(org.id, None, entity_code="EU1", legal_name="EU Ltd",
                                                primary_tax_id=TAXID, **kw)


def test_create_stores_ciphertext_and_round_trips(db_session):
    org = make_organization(db_session, code="R29A", name="R29A Inc")
    e = _entity(db_session, org)
    stored, hashed, tail = _stored(db_session, e.id)
    assert stored.startswith(ic.PREFIX) and stored != TAXID and TAXID not in stored
    assert ic.decrypt_identifier(stored) == TAXID
    assert len(hashed) == 64 and tail == "6789"
    db_session.expire_all()
    assert db_session.get(SellerLegalEntity, e.id).primary_tax_id == TAXID


def test_update_encrypts_and_refreshes_lookup_columns(db_session):
    org = make_organization(db_session, code="R29B", name="R29B Inc")
    e = _entity(db_session, org)
    LegalEntityService(db_session).update_entity(e.id, org.id, None, primary_tax_id="DE999888777")
    stored, _, tail = _stored(db_session, e.id)
    assert stored.startswith(ic.PREFIX) and stored != "DE999888777" and "DE999888777" not in stored
    assert ic.decrypt_identifier(stored) == "DE999888777" and tail == "8777"


def test_api_response_is_masked_last4_only(db_session):
    org = make_organization(db_session, code="R29C", name="R29C Inc")
    e = _entity(db_session, org)
    body = SellerLegalEntityResponse.model_validate(e).model_dump(mode="json")
    assert body["primary_tax_id"] == ic.mask_from_last4("6789")
    assert TAXID not in json.dumps(body)


def test_masked_value_echoed_back_by_a_form_is_ignored(db_session):
    org = make_organization(db_session, code="R29D", name="R29D Inc")
    e = _entity(db_session, org)
    LegalEntityService(db_session).update_entity(e.id, org.id, None, primary_tax_id=ic.mask_from_last4("6789"),
                                                 legal_name="Renamed Ltd")
    db_session.expire_all()
    assert db_session.get(SellerLegalEntity, e.id).primary_tax_id == TAXID


def test_audit_log_never_holds_the_plaintext(db_session):
    org = make_organization(db_session, code="R29E", name="R29E Inc")
    e = _entity(db_session, org)
    LegalEntityService(db_session).update_entity(e.id, org.id, None, primary_tax_id="DE999888777")
    blob = json.dumps([[r.old_values, r.new_values] for r in db_session.query(BillingAuditLog).all()], default=str)
    assert TAXID not in blob and "DE999888777" not in blob and "6789" in blob


def test_hash_is_org_scoped():
    assert ic.identifier_hash(1, "SELLER_PRIMARY_TAX_ID", TAXID) != ic.identifier_hash(2, "SELLER_PRIMARY_TAX_ID", TAXID)
    assert ic.identifier_hash(1, "SELLER_PRIMARY_TAX_ID", TAXID) == ic.identifier_hash(1, "SELLER_PRIMARY_TAX_ID", " gb123456789 ")


def test_default_entity_bootstrap_encrypts_org_tax_no(db_session):
    org = make_organization(db_session, code="R29F", name="R29F Inc")
    org.tax_no = TAXID
    db_session.flush()
    e = LegalEntityService(db_session).ensure_default_entity(org.id)
    assert _stored(db_session, e.id)[0].startswith(ic.PREFIX)


def _migration():
    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "c9e1a3b5d7f0_seller_primary_tax_id_encrypted.py"
    spec = importlib.util.spec_from_file_location("seller_pid_migration", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run(engine, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            fn()


def _scratch(engine, rows_sql, params=None):
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE seller_legal_entities (id INTEGER PRIMARY KEY, organization_id INTEGER, "
                          "primary_tax_id VARCHAR(100))"))
        c.execute(sa.text(rows_sql), params or {})


def test_migration_backfills_idempotently_and_downgrade_restores():
    engine = sa.create_engine("sqlite://")
    already = ic.encrypt_identifier("FR111222333")
    _scratch(engine, "INSERT INTO seller_legal_entities VALUES (1, 7, 'GB123456789'), (2, 7, NULL), (3, 8, :e)",
             {"e": already})
    m = _migration()
    _run(engine, m.upgrade)
    _run(engine, m.upgrade)  # idempotent
    with engine.connect() as c:
        rows = {r.id: r for r in c.execute(sa.text("SELECT * FROM seller_legal_entities ORDER BY id"))}
    assert rows[1].primary_tax_id.startswith(ic.PREFIX) and "GB123456789" not in rows[1].primary_tax_id
    assert ic.decrypt_identifier(rows[1].primary_tax_id) == "GB123456789"
    assert rows[1].primary_tax_id_last4 == "6789" and len(rows[1].primary_tax_id_hash) == 64
    assert rows[2].primary_tax_id is None and rows[2].primary_tax_id_hash is None
    assert rows[3].primary_tax_id == already            # already encrypted: untouched
    assert rows[3].primary_tax_id_last4 == "2333"
    _run(engine, m.downgrade)
    with engine.connect() as c:
        cols = {r.name for r in c.execute(sa.text("PRAGMA table_info(seller_legal_entities)"))}
        vals = [r[0] for r in c.execute(sa.text("SELECT primary_tax_id FROM seller_legal_entities ORDER BY id"))]
    assert vals == ["GB123456789", None, "FR111222333"]
    assert "primary_tax_id_hash" not in cols and "primary_tax_id_last4" not in cols


def test_migration_refuses_without_keys_and_changes_nothing(monkeypatch):
    m = _migration()

    def _boom():
        raise ic.IdentifierKeyError("TAX_IDENTIFIER_ENCRYPTION_KEY is not set")

    monkeypatch.setattr(ic, "validate_keys_at_startup", _boom)
    engine = sa.create_engine("sqlite://")
    _scratch(engine, "INSERT INTO seller_legal_entities VALUES (1, 7, 'GB123456789')")
    with pytest.raises(ic.IdentifierKeyError):
        _run(engine, m.upgrade)
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT primary_tax_id FROM seller_legal_entities")).scalar() == "GB123456789"
