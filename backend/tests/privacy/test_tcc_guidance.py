"""Items 162 to 168 (29 Dec 2026), backend side: read-only facts for the Tax Control Center. Nothing here may decide,
block or change anything, and the rule for deciding tenant proposals stays the one `tenant_approvals.decide` enforces."""
import json
import pathlib

import pytest

from app.modules.auth.models import PlatformRole, UserPlatformRole
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import tcc_guidance, tenant_approvals
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion
from app.modules.tax.policy_service import RulePackService
from app.modules.tax.rule_pack_retention import MANIFEST_PATH
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_staff_and_tenant_approvals import SA, _activation, _settings, w  # noqa: F401

R = "/api/v1/super-admin/tax-registry"
SHA = "a1" * 20


@pytest.fixture()
def staff(db_session, w):  # noqa: F811
    w["pub"] = make_super_admin(db_session, "tax.publisher@example.com", PlatformRole.TAX_PUBLISHER)
    return w


# ── 163: the running commit, read from the checkout's files ─────────────

def test_the_running_commit_is_read_from_the_checkout(tmp_path):
    git, app = tmp_path / ".git", tmp_path / "backend" / "app"
    (git / "refs" / "heads").mkdir(parents=True)
    app.mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    assert tcc_guidance.read_commit(app) is None                              # a branch without a commit yet
    (git / "packed-refs").write_text(f"# pack-refs with: peeled\n{SHA} refs/heads/main\n")
    assert tcc_guidance.read_commit(app) == SHA
    (git / "refs" / "heads" / "main").write_text("b2" * 20 + "\n")
    assert tcc_guidance.read_commit(app) == "b2" * 20                         # the loose ref is the newer one
    (git / "HEAD").write_text(SHA + "\n")                                     # a deploy checks out the commit itself
    assert tcc_guidance.read_commit(app) == SHA
    (git / "HEAD").write_text("something else")
    assert tcc_guidance.read_commit(app) is None


# ── 162: the version in retention.json is marked, and the file is only read ──

def test_the_catalogue_marks_the_versions_kept_in_retention_json(client_for, staff):
    before = pathlib.Path(MANIFEST_PATH).read_bytes()
    kept = {(v["code"], v["version"]) for v in json.loads(before)["versions"] if not v.get("retired")}
    items = client_for(staff["pub"]).get(f"{R}/rule-packs/catalogue").json()["items"]
    marked = {(p["code"], v["version"]) for p in items for v in p["versions"] if v["retained"]}
    assert marked == kept and ("AU-GST-DOMESTIC-SERVICES", "3") in marked
    assert pathlib.Path(MANIFEST_PATH).read_bytes() == before
    assert tcc_guidance.is_retained("AU-GST-DOMESTIC-SERVICES", "3", "0" * 64) is False      # another hash is another code


# ── 166: who can still decide, in step with the rule that decides ────────

def test_who_can_decide_a_markets_requests_matches_the_rule(db_session, client_for, staff):  # noqa: F811
    act = _activation(staff)
    market = tenant_approvals.current_availability(db_session, act.jurisdiction_id, act.tax_type_id, act.transaction_class)
    url = f"{R}/market-availability/{market.id}/tenant-deciders"
    said = client_for(staff["pub"]).get(url).json()
    assert any("approver@zoiko.example" in p for p in said["people"])
    assert said["you_can"] is False and said["not_you"] == "you don't hold the Tenant Tax Approver role"
    row = client_for(staff["tta"]).get(SA).json()["items"][0]
    assert row["can_decide"] is True and row["not_you"] is None

    both = staff["publisher"]                                                 # published the market, and is an approver too
    db_session.add(UserPlatformRole(user_id=both.id, platform_role=PlatformRole.TENANT_TAX_APPROVER))
    db_session.commit()
    said = client_for(both).get(url).json()
    assert not any(both.email in p for p in said["people"]) and said["without_you"] == said["people"] != []
    assert said["you_can"] is False and said["not_you"] == "you approved and published this market"
    row = client_for(both).get(SA).json()["items"][0]
    assert row["can_decide"] is False and row["not_you"] == "you approved and published this market"
    assert tenant_approvals.market_conflict(db_session, "activation", act, both)                       # the rule itself, as before
    assert tenant_approvals.market_conflict(db_session, "activation", act, staff["tta"]) is None


def test_asking_who_can_decide_writes_nothing_and_is_for_tax_staff(db_session, client_for, staff):
    market = db_session.query(TaxMarketAvailabilityVersion).first()
    count = db_session.query(PlatformAuditLog).count()
    assert client_for(staff["pub"]).get(f"{R}/market-availability/{market.id}/tenant-deciders").status_code == 200
    assert client_for(staff["pub"]).get(f"{R}/market-availability/999999/tenant-deciders").status_code == 404
    assert db_session.query(PlatformAuditLog).count() == count
    for path in (f"market-availability/{market.id}/tenant-deciders", "market-availability/gate-references"):
        assert client_for(staff["maker"]).get(f"{R}/{path}").status_code == 403              # a company's user


# ── 167: references for the gates ────────────────────────────────────────

def test_gate_references_list_sources_rates_packs_runs_and_exports_of_the_country(db_session, client_for, staff):
    RulePackService(db_session).register(actor_id=staff["reviewer"].id, code="GB-VAT-DOMESTIC-SERVICES", version="3")
    db_session.commit()
    client = client_for(staff["pub"])
    refs = lambda **q: {g["key"]: g["items"] for g in client.get(f"{R}/market-availability/gate-references", params=q).json()["groups"]}  # noqa: E731
    gb = refs(country="GB")
    assert list(gb) == ["primary_sources", "sources", "rates", "rule_packs", "golden_reports", "fixtures", "regression", "exports"]
    assert gb["exports"] == []
    assert any("GB-VAT" in r and "rate version" in r and "20%" in r for r in gb["rates"])
    assert any("GB-VAT-DOMESTIC-SERVICES" in p and "0 of " in p and "fixtures signed" in p for p in gb["fixtures"])
    assert any(p.startswith("GB-VAT-DOMESTIC-SERVICES v3 (rule pack ") for p in gb["rule_packs"])
    assert all(", captured " in s for s in gb["primary_sources"] + gb["sources"])
    market = db_session.query(TaxMarketAvailabilityVersion).filter_by(jurisdiction_id=staff["gb"].id).first()
    assert client.get(f"{R}/evidence-bundles/market_availability/{market.id}").status_code == 200
    export, = refs(country="GB")["exports"]
    assert export.startswith(f"Evidence export of market availability {market.id}, ") and "SHA-256 " in export
    assert refs(country="AU")["exports"] == [] and not any("GB-VAT" in r for r in refs(country="AU")["rates"])
    assert refs()["exports"] == [export]
