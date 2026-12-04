"""R2-2: the DevOps inventory script is READ-ONLY (SELECT only), refuses to run without an explicit
--database-url and prints ids and counts only. Tested ONLY against a local SQLite file fixture."""
import json

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base
from app.modules.billing.models import IntegrationConnectionStatus, IntegrationEnvironment, StripeConnectedAccount
from scripts import cert_flag_inventory as inventory
from tests.test_tax_phase3a_governed import build_world


@pytest.fixture()
def fixture_url(tmp_path):
    url = f"sqlite:///{(tmp_path / 'inventory.db').as_posix()}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    world = build_world(db, org_code="INV")
    db.add(StripeConnectedAccount(organization_id=world["org"].id, environment=IntegrationEnvironment.TEST,
                                  connected_account_id="acct_inv_1", status=IntegrationConnectionStatus.ACTIVE,
                                  charges_enabled=True, payouts_enabled=True, details_submitted=True))
    db.commit()
    org_id = world["org"].id
    db.close()
    engine.dispose()
    return url, org_id


def test_refuses_to_run_without_an_explicit_database_url(capsys, monkeypatch):
    monkeypatch.setenv("BILLING_DATABASE_URL", "postgresql://should-never-be-used/x")
    assert inventory.main([]) == 2
    assert "--database-url" in capsys.readouterr().err


def test_inventory_lists_ids_and_counts_only_and_issues_select_statements_only(fixture_url, capsys):
    url, org_id = fixture_url
    statements = []
    original = inventory.make_engine

    def spying(u):
        engine = original(u)

        @event.listens_for(engine, "before_cursor_execute")
        def _spy(conn, cursor, statement, parameters, context, executemany):    # noqa: ANN001
            statements.append(statement)

        return engine

    inventory.make_engine = spying
    try:
        assert inventory.main(["--database-url", url, "--json"]) == 0
    finally:
        inventory.make_engine = original
    out = json.loads(capsys.readouterr().out)
    assert statements and all(s.lstrip().lower().startswith(("select", "with")) for s in statements)
    assert not any(w in s.lower() for s in statements for w in ("insert ", "update ", "delete ", "create ", "alter ", "drop "))
    (item,) = out["items"]
    assert item["organization_id"] == org_id and item["stripe_connected_active"] is True
    assert item["seller_entities"] == {"GOVERNED:GB": 1}
    classes = {a["transaction_class"]: a["mode"] for a in item["governed_activations"]}
    assert classes == {"b2b_services": "native_rulepack_approved", "b2c_services": "native_rulepack_approved",
                       "b2b_digital": "provider_approved", "b2c_digital": "tenant_config_approved"}
    assert out["totals"]["with_governed_activations"] == 1 and out["totals"]["with_active_stripe"] == 1
    blob = json.dumps(out).lower()
    for private in ("p3a", "phase 3a org", "fixture", "gb-fixture", "acct_inv_1", "pilot", "legal", "@"):
        assert private not in blob                                               # no names, tax ids, account ids, emails
    text_report = inventory.render(out)
    assert "org" in text_report and "acct_" not in text_report


def test_the_read_only_guard_refuses_writes_and_ddl(tmp_path):
    engine = inventory.make_engine(f"sqlite:///{(tmp_path / 'guard.db').as_posix()}")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar() == 1
        for statement in ("CREATE TABLE t (id integer)", "INSERT INTO t VALUES (1)", "UPDATE t SET id = 2",
                          "DELETE FROM t", "DROP TABLE t"):
            with pytest.raises(inventory.WriteAttempted):
                conn.execute(text(statement))


def test_inventory_lists_certification_scopes_that_still_cannot_match(tmp_path, capsys):
    """R2-16: scopes with no seller or no registration key, ids and codes only (no masked references)."""
    from datetime import datetime, timezone

    from app.modules.tax.certification_models import TaxCertificationScope

    url = f"sqlite:///{(tmp_path / 'scopes.db').as_posix()}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    now = datetime.now(timezone.utc)

    def scope(key, seller, registration_ref=None, registration_id=None):
        db.add(TaxCertificationScope(scope_key=key * 64 if len(key) == 1 else key, title="t", seller_ref="\u2022\u2022\u2022\u20229999",
                                     registration_ref=registration_ref, seller_entity_id=seller,
                                     registration_entity_id=registration_id, jurisdiction_code="GB", scenario="b2c_services",
                                     tax_route="native_rule_pack", payment_model="none", pack_version="p@1",
                                     created_at=now, updated_at=now))

    scope("a", None)                                       # no seller
    scope("b", 1, registration_ref="\u2022\u2022\u2022\u2022TURE")       # seller, registration reference but no key
    scope("c", 1, registration_ref="\u2022\u2022\u2022\u2022TURE", registration_id=1)   # complete
    scope("d", 1)                                          # complete (no registration)
    db.commit()
    db.close()
    engine.dispose()
    assert inventory.main(["--database-url", url, "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    listed = {u["scope_id"]: u["missing"] for u in out["unmatched_scopes"]}
    assert listed == {1: ["seller_entity_id"], 2: ["registration_entity_id"]}
    assert out["totals"]["scopes_unmatched"] == 2 and out["totals"]["scopes_without_seller"] == 1
    assert "9999" not in json.dumps(out) and "TURE" not in json.dumps(out)
    assert "cannot match yet: 2" in inventory.render(out)
