"""R2-14 (D-R2-d): organizations.tax_no (and the billing-configuration copy the invoice PDF prints) is encrypted at
rest, masked in every response, audit and diagnostic; the PDF seller block still prints the real number."""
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
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.organizations.models import Organization
from app.modules.organizations.schemas import OrganizationDetail, OrganizationResponse
from app.modules.tax import identifier_crypto as ic
from tests.conftest import make_customer, make_invoice, make_invoice_item, make_organization

TAXID = "27AAAPL1234C1ZV"


def _stored(db, org_id):
    return db.execute(sa.text("SELECT tax_no, tax_no_hash, tax_no_last4 FROM organizations WHERE id = :i"),
                      {"i": org_id}).one()


def _org(db, code="TN1"):
    org = make_organization(db, code=code, name=f"{code} Inc")
    org.tax_no = TAXID
    db.commit()
    return org


def test_ciphertext_at_rest_and_round_trip(db_session):
    org = _org(db_session)
    stored, hashed, tail = _stored(db_session, org.id)
    assert stored.startswith(ic.PREFIX) and stored != TAXID and TAXID not in stored
    assert ic.decrypt_identifier(stored) == TAXID
    assert len(hashed) == 64 and tail == "C1ZV"
    assert hashed == ic.identifier_hash(org.id, "ORGANIZATION_TAX_NO", TAXID)
    db_session.expire_all()
    assert db_session.get(Organization, org.id).tax_no == TAXID


def test_update_refreshes_ciphertext_hash_and_last4(db_session):
    org = _org(db_session, "TN2")
    org.tax_no = "GB123456789"
    db_session.commit()
    stored, hashed, tail = _stored(db_session, org.id)
    assert stored.startswith(ic.PREFIX) and stored != "GB123456789" and "GB123456789" not in stored
    assert ic.decrypt_identifier(stored) == "GB123456789" and tail == "6789"
    org.tax_no = None
    db_session.commit()
    assert tuple(_stored(db_session, org.id)[1:]) == (None, None)


def test_api_schemas_are_masked(db_session):
    org = _org(db_session, "TN3")
    mask = ic.mask_from_last4("C1ZV")
    body = OrganizationResponse.model_validate(org).model_dump(mode="json")
    assert body["tax_no"] == mask and TAXID not in json.dumps(body)
    detail = OrganizationDetail(id=1, name="n", code="c", status="active", tax_no=org.tax_no, currency="USD",
                                total_customers=0, active_customers=0, billing_admins=0,
                                created_at="2026-01-01T00:00:00")
    assert detail.tax_no == mask


def test_org_profile_put_masks_audit_and_ignores_masked_echo(db_session, monkeypatch):
    from app.core import dependencies
    from app.modules.organizations.router import update_my_organization
    from app.modules.organizations.schemas import OrganizationUpdate

    org = _org(db_session, "TN4")
    user = type("U", (), {"id": 5, "organization_id": org.id})()
    monkeypatch.setattr(dependencies, "get_organization_id", lambda u: org.id)
    # masked echo plus another field: the number is untouched
    update_my_organization(OrganizationUpdate(tax_no=ic.mask_from_last4("C1ZV"), website="https://a.example"),
                           user, db_session)
    db_session.expire_all()
    assert db_session.get(Organization, org.id).tax_no == TAXID
    # a real change is stored encrypted and audited masked only
    resp = update_my_organization(OrganizationUpdate(tax_no="DE999888777"), user, db_session)
    assert _stored(db_session, org.id)[0].startswith(ic.PREFIX)
    assert OrganizationResponse.model_validate(resp).tax_no == ic.mask_from_last4("8777")
    blob = json.dumps([[r.old_values, r.new_values] for r in db_session.query(BillingAuditLog).all()], default=str)
    assert TAXID not in blob and "DE999888777" not in blob and "8777" in blob and "C1ZV" in blob


def test_seed_copy_is_encrypted_masked_and_pdf_still_prints_the_real_number(db_session):
    org = _org(db_session, "TN5")
    svc = BillingConfigurationService(db_session)
    config = svc.get_configuration(org.id)
    assert config.tax_number == TAXID                                    # seeded from the decrypted org value
    raw = db_session.execute(sa.text("SELECT tax_number FROM billing_configurations WHERE id=:i"),
                             {"i": config.id}).scalar()
    assert raw.startswith(ic.PREFIX) and TAXID not in raw
    body = BillingConfigurationResponse.model_validate(config).model_dump(mode="json")
    assert body["tax_number"] == ic.mask_from_last4("C1ZV") and TAXID not in json.dumps(body, default=str)

    svc.update_configuration(org.id, 1, tax_label="GST", tax_id_label="GSTIN")
    cust = make_customer(db_session, org.id, currency="INR")
    inv = make_invoice(db_session, org.id, cust.id, total_amount="100.00", currency="INR", invoice_number="TN-1")
    item = make_invoice_item(db_session, org.id, inv.id, unit_price="100.00", total="100.00")
    db_session.commit()
    pdf = generate_invoice_pdf(inv, cust, [item], svc.get_configuration(org.id), db_session)
    text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)
    assert f"GSTIN: {TAXID}" in text
    assert "••••" not in text


def test_config_update_masked_echo_ignored_and_audit_masked(db_session):
    org = _org(db_session, "TN6")
    svc = BillingConfigurationService(db_session)
    svc.get_configuration(org.id)
    svc.update_configuration(org.id, 1, tax_number=ic.mask_from_last4("C1ZV"), tax_label="GST")
    assert svc.get_configuration(org.id).tax_number == TAXID
    svc.update_configuration(org.id, 1, tax_number="FR11222333344")
    blob = json.dumps([[r.old_values, r.new_values] for r in db_session.query(BillingAuditLog).all()], default=str)
    assert "FR11222333344" not in blob and "3344" in blob


def test_tax_diagnostics_never_echo_the_number(db_session):
    from app.modules.billing.services.admin_service import BillingAdminService

    org = _org(db_session, "TN7")
    BillingConfigurationService(db_session).get_configuration(org.id)
    items = BillingAdminService(db_session).get_tax_diagnostics(org.id)
    row = next(i for i in items if i.field == "tax_number")
    assert row.value == ic.mask_from_last4("C1ZV")


# -- migration ----------------------------------------------------------------

def _migration():
    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "b4e6a8c0d2f3_organization_tax_no_encrypted.py"
    spec = importlib.util.spec_from_file_location("org_tax_no_migration", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run(engine, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            fn()


def _scratch(engine, org_rows, cfg_rows):
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE organizations (id INTEGER PRIMARY KEY, tax_no VARCHAR(50))"))
        c.execute(sa.text("CREATE TABLE billing_configurations (id INTEGER PRIMARY KEY, tax_number VARCHAR(100))"))
        for i, v in org_rows:
            c.execute(sa.text("INSERT INTO organizations VALUES (:i, :v)"), {"i": i, "v": v})
        for i, v in cfg_rows:
            c.execute(sa.text("INSERT INTO billing_configurations VALUES (:i, :v)"), {"i": i, "v": v})


def test_migration_backfills_idempotently_and_downgrade_restores():
    engine = sa.create_engine("sqlite://")
    already = ic.encrypt_identifier("FR111222333")
    _scratch(engine, [(1, "GB123456789"), (2, None), (3, already)], [(1, "GB123456789"), (2, None)])
    m = _migration()
    _run(engine, m.upgrade)
    _run(engine, m.upgrade)
    with engine.connect() as c:
        rows = {r.id: r for r in c.execute(sa.text("SELECT * FROM organizations ORDER BY id"))}
        cfg = [r[0] for r in c.execute(sa.text("SELECT tax_number FROM billing_configurations ORDER BY id"))]
    assert rows[1].tax_no.startswith(ic.PREFIX) and "GB123456789" not in rows[1].tax_no
    assert ic.decrypt_identifier(rows[1].tax_no) == "GB123456789"
    assert rows[1].tax_no_last4 == "6789"
    assert rows[1].tax_no_hash == ic.identifier_hash(1, "ORGANIZATION_TAX_NO", "GB123456789")
    assert rows[2].tax_no is None and rows[2].tax_no_hash is None
    assert rows[3].tax_no == already and rows[3].tax_no_last4 == "2333"
    assert cfg[0].startswith(ic.PREFIX) and cfg[1] is None
    _run(engine, m.downgrade)
    with engine.connect() as c:
        cols = {r.name for r in c.execute(sa.text("PRAGMA table_info(organizations)"))}
        vals = [r[0] for r in c.execute(sa.text("SELECT tax_no FROM organizations ORDER BY id"))]
        cfg = [r[0] for r in c.execute(sa.text("SELECT tax_number FROM billing_configurations ORDER BY id"))]
    assert vals == ["GB123456789", None, "FR111222333"] and cfg == ["GB123456789", None]
    assert "tax_no_hash" not in cols and "tax_no_last4" not in cols


def test_migration_refuses_without_keys_and_changes_nothing(monkeypatch):
    m = _migration()

    def _boom():
        raise ic.IdentifierKeyError("TAX_IDENTIFIER_ENCRYPTION_KEY is not set")

    monkeypatch.setattr(ic, "validate_keys_at_startup", _boom)
    engine = sa.create_engine("sqlite://")
    _scratch(engine, [(1, "GB123456789")], [(1, "GB123456789")])
    with pytest.raises(ic.IdentifierKeyError):
        _run(engine, m.upgrade)
    with pytest.raises(ic.IdentifierKeyError):
        _run(engine, m.downgrade)
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT tax_no FROM organizations")).scalar() == "GB123456789"


def test_downgrade_with_wrong_key_changes_nothing(monkeypatch):
    engine = sa.create_engine("sqlite://")
    _scratch(engine, [(1, "GB123456789"), (2, "DE999888777")], [(1, "GB123456789")])
    m = _migration()
    _run(engine, m.upgrade)
    with engine.connect() as c:
        before = [tuple(r) for r in c.execute(sa.text("SELECT id, tax_no FROM organizations ORDER BY id"))]
    from cryptography.fernet import Fernet
    from app.config import settings

    monkeypatch.setattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS", "", raising=False)
    with pytest.raises(ic.IdentifierKeyError):
        _run(engine, m.downgrade)
    with engine.connect() as c:
        assert [tuple(r) for r in c.execute(sa.text("SELECT id, tax_no FROM organizations ORDER BY id"))] == before
        cols = {r.name for r in c.execute(sa.text("PRAGMA table_info(organizations)"))}
    assert "tax_no_hash" in cols
