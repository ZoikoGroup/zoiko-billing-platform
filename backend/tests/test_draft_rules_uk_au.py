"""Part 2 (14 Dec, tax): draft UK/AU rules cite the source register, never invent a value, and never affect a calculation."""
import csv
import pathlib
import re

import pytest

from app.modules.tax import draft_rules_uk_au as dr
from app.modules.tax.rule_packs import AuGstDomesticServices, UkVatDomesticServices  # noqa: F401
from tests.pack_signatures import sign_all_fixtures
from tests.test_source_register_draft import REG

APP = pathlib.Path(__file__).resolve().parent.parent / "app"


def _src():
    return {r["id"]: r for r in csv.DictReader(REG.open(encoding="utf-8"))}


def test_every_rule_is_draft_and_cites_existing_register_rows():
    src = _src()
    assert len(dr.rules_for("GB")) >= 10 and len(dr.rules_for("AU")) >= 8
    for r in dr.DRAFT_RULES:
        assert r["status"] == "DRAFT" and r["reviewer"] is None and r["sources"], r["id"]
        assert all(s in src for s in r["sources"]), r["id"]


#: A source was read: its page loaded (14 Dec) or its official original was ingested (23 Dec).
READ = ("VERIFIED", "ORIGINAL_PDF")


def test_a_value_is_cited_only_from_verified_sources():
    src = _src()
    for r in dr.DRAFT_RULES:
        if r["cited_value"] is not None:
            assert all(src[s]["retrieval"] in READ for s in r["sources"]), r["id"]
        if any(src[s]["retrieval"] not in READ for s in r["sources"]):
            assert r["cited_value"] is None, r["id"]


def test_cited_numbers_appear_in_the_quoted_source_text():
    src = _src()
    assert "20%" in src["UK-01"]["verified_facts"] and "5%" in src["UK-01"]["verified_facts"] and "0%" in src["UK-01"]["verified_facts"]
    for r in dr.DRAFT_RULES:
        for token in re.findall(r"\d+%", r["cited_value"] or ""):
            assert any(token in src[s]["verified_facts"] for s in r["sources"]), (r["id"], token)


def test_australia_cites_only_values_quoted_in_the_captured_originals():
    """The originals were captured on 28 Dec 2026; before that no Australian value was cited at all."""
    src, cited = _src(), {r["id"]: r for r in dr.rules_for("AU") if r["cited_value"] is not None}
    assert set(cited) == {"AU-R01", "AU-R05", "AU-R06", "AU-R07"} and cited["AU-R01"]["cited_value"] == "10%"
    for r in cited.values():
        assert all(r["cited_value"] in src[s]["verified_facts"] for s in r["sources"]), r["id"]


# The review screen (Part 1, 18 Dec) lists these rules so a Tax Lead can comment on them. It is a review path, not a
# determination path: nothing the engine, resolver or determination service imports may reach it.
REVIEW_ONLY = ("draft_rules_uk_au.py", "rule_pack_review.py")


def test_the_engine_never_imports_the_draft_rules():
    for p in APP.rglob("*.py"):
        if p.name in REVIEW_ONLY:
            continue
        assert "draft_rules_uk_au" not in p.read_text(encoding="utf-8", errors="ignore"), p


def test_only_the_review_routes_import_the_review_module():
    importers = {p.name for p in APP.rglob("*.py")
                 if p.name != "rule_pack_review.py" and "rule_pack_review" in p.read_text(encoding="utf-8", errors="ignore")}
    # Items 237 and 243: they only read who signed, for the staff's draft form and go/no-go record ...
    assert importers == {"registry_router.py", "rule_pack_signoff.py", "gate_fill.py", "go_no_go.py"}, importers
    # ... and only the staff routes reach them, never a calculation.
    for helper, routes in {"gate_fill": {"launch_router.py", "registry_router.py"}, "go_no_go": {"certification_router.py", "reason_help_rest.py"},
                           # Item 380: a suggested sentence for the staff's go/no-go reason box; it reads the gate, it signs nothing.
                           "reason_help_rest": {"reason_help.py", "reason_help_router.py"}}.items():
        users = {p.name for p in APP.rglob("*.py") if p.name != f"{helper}.py"
                 and re.search(rf"^\s*(from|import)\b.*\b{helper}\b", p.read_text(encoding="utf-8", errors="ignore"), re.M)}
        assert users == routes, (helper, users)
    # The panel's read-only view (28 Dec 2026) is itself used by the staff routes only (item 237: also by their draft form).
    assert {p.name for p in APP.rglob("*.py") if p.name != "rule_pack_panel.py"
            and "rule_pack_panel" in p.read_text(encoding="utf-8", errors="ignore")} == {"registry_router.py", "gate_fill.py"}
    # The signature gate (item 36) is reached by the approval workflow and its inbox, never by a calculation.
    assert {p.name for p in APP.rglob("*.py") if p.name != "rule_pack_signoff.py"
            and "rule_pack_signoff" in p.read_text(encoding="utf-8", errors="ignore")} == {
                "rule_pack_panel.py", "policy_service.py", "approvals_inbox.py", "tcc_guidance.py",
                "my_actions.py"}             # item 221: reads who still has to sign, to list it; it decides nothing
    # The gate reference picker (item 173) only counts signatures, and only the staff routes and their panel use it.
    assert {p.name for p in APP.rglob("*.py") if p.name != "tcc_guidance.py"
            and "tcc_guidance" in p.read_text(encoding="utf-8", errors="ignore")} == {"registry_router.py", "rule_pack_panel.py"}


@pytest.mark.parametrize("pack", ["GB-VAT-DOMESTIC-SERVICES", "AU-GST-DOMESTIC-SERVICES"])
def test_rules_name_packs_that_exist_and_hold_no_rate(pack):
    from app.modules.tax.engines import registered_rule_packs
    codes = {c.code for c in registered_rule_packs().values()} if isinstance(registered_rule_packs(), dict) else {c.code for c in registered_rule_packs()}
    assert pack in codes
    assert any(pack in r["implemented_by"] for r in dr.DRAFT_RULES)


# ── a DRAFT / unpublished pack never affects a calculation (uses the Phase 3b world) ──
from app.modules.tax.engines import EngineResolver  # noqa: E402
from app.modules.tax.policy_service import RulePackService  # noqa: E402
from app.modules.tax.tenant_tax_service import TenantTaxService  # noqa: E402
from tests.test_tax_phase3b_packs import GOLDEN, w  # noqa: E402,F401


@pytest.mark.parametrize("code,version", [("GB-VAT-DOMESTIC-SERVICES", "1"), ("GB-VAT-DOMESTIC-SERVICES", "2"),
                                          ("AU-GST-DOMESTIC-SERVICES", "1"), ("AU-GST-DOMESTIC-SERVICES", "2"),
                                          ("AU-GST-DOMESTIC-SERVICES", "3")])
def test_unpublished_pack_versions_resolve_to_no_engine(w, code, version):
    svc = RulePackService(w["db"])
    row = svc.register(actor_id=w["reviewer"].id, code=code, version=version)
    assert str(row.status.value).lower() in ("pending_review", "draft")
    w["db"].commit()
    for act in TenantTaxService(w["db"]).list_activations(w["org"].id):
        engine, reason = EngineResolver(w["db"]).engine_for(act)
        assert engine is None, (code, version)


def test_a_pack_approved_but_not_published_still_resolves_to_no_engine(w):
    svc = RulePackService(w["db"])
    row = svc.register(actor_id=w["reviewer"].id, code="AU-GST-DOMESTIC-SERVICES", version="2")
    svc.amend(actor_id=w["reviewer"].id, version_id=row.id, changes={"golden_test_report": GOLDEN})
    svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
    svc.submit(actor_id=w["reviewer"].id, version_id=row.id, reason="draft review")
    sign_all_fixtures(w["db"], row, w["publisher"])
    svc.approve(actor_id=w["publisher"].id, version_id=row.id)
    w["db"].commit()
    for act in TenantTaxService(w["db"]).list_activations(w["org"].id):
        engine, _ = EngineResolver(w["db"]).engine_for(act)
        assert engine is None


def test_the_determination_path_cannot_reach_the_review_or_draft_modules_even_transitively():
    """Fresh interpreter: import every module on the determination and issuance path, then the whole app, and check
    that neither review-only module was loaded as a side effect."""
    import os
    import subprocess
    import sys

    code = (
        "import sys\n"
        "import app.modules.tax.engines, app.modules.tax.rule_packs, app.modules.tax.determination_service\n"
        "import app.modules.tax.issuance_gate, app.modules.tax.provider_issuance, app.modules.tax.rule_pack_integrity\n"
        "import app.modules.tax.regression.runner, app.modules.billing.services.invoice_service\n"
        "bad = [m for m in ('app.modules.tax.rule_pack_review', 'app.modules.tax.draft_rules_uk_au') if m in sys.modules]\n"
        "print('AFTER_PATH', bad)\n"
        "import app.main\n"
        "bad = [m for m in ('app.modules.tax.rule_pack_review', 'app.modules.tax.draft_rules_uk_au') if m in sys.modules]\n"
        "print('AFTER_APP', bad)\n"
    )
    env = {**os.environ, "PYTHONPATH": str(APP.parent)}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=str(APP.parent), timeout=100)
    assert out.returncode == 0, out.stderr[-800:]
    assert "AFTER_PATH []" in out.stdout and "AFTER_APP []" in out.stdout, out.stdout
