"""Tax codes, market availability and the approvals inbox: items 46 to 50 (28 Dec 2026)."""
import pytest
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.modules.auth.models import PlatformRole
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax.country_setup import COUNTRIES
from app.modules.tax.draft_hygiene import evidence_problem
from app.modules.tax.enums import (
    MARKET_GATE_LABELS, TRANSACTION_CLASS_LABELS, MarketGate, PlatformVersionStatus, RateKind, StagedRateStatus, StagingOrigin,
    TaxOperatingMode, TransactionClass,
)
from app.modules.tax.policy_models import TaxCodeSetVersion, TaxMarketAvailabilityVersion, TaxRulePackVersion
from app.modules.tax.policy_service import MarketAvailabilityService, RulePackService, TaxCodeSetService
from app.modules.tax.registry_models import TaxComponent, TaxRateStaging
from app.modules.tax.registry_service import RegistryImmutabilityError, RegistryStateError, TaxRegistryPipeline
from tests.market_gates import draft_market
from tests.test_tax_phase3b_packs import GATES, w  # noqa: F401 (fixture)

BASE = "/api/v1/super-admin/tax-registry"
WHY = "Drafted by mistake, wrong class"
CODE = {"code": "DIG-STD", "name": "Digital services", "supply_category": "digital", "registry_product_scope": "GENERAL"}


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)


@pytest.fixture()
def staff(w, client_for):  # noqa: F811
    """client(role) for the two tax roles of the world."""
    return lambda who: client_for(w[who])


def _draft_set(c, *codes, code="ZT-TEST"):
    res = c.post(f"{BASE}/tax-code-sets", json={"code": code})
    assert res.status_code == 201, res.text
    for one in codes:
        assert c.put(f"{BASE}/tax-code-sets/{res.json()['id']}/codes", json=one).status_code == 200
    return res.json()["id"]


def _to(staff, sid, *actions, path="tax-code-sets"):
    for action in actions:
        c = staff("reviewer" if action in ("validate", "submit") else "publisher")
        res = c.post(f"{BASE}/{path}/{sid}/{action}", json={"reason": WHY})
        assert res.status_code == 200, (action, res.text)
    return res.json()


def _market(w, cls=TransactionClass.B2C_GOODS, mode=TaxOperatingMode.REFERENCE_ONLY, gates=None):  # noqa: F811
    market = w["db"].query(TaxMarketAvailabilityVersion).filter(
        TaxMarketAvailabilityVersion.status == PlatformVersionStatus.ACTIVE).first()
    row = draft_market(MarketAvailabilityService(w["db"]), actor_id=w["reviewer"].id, jurisdiction_id=market.jurisdiction_id,
                                                   tax_type_id=market.tax_type_id, transaction_class=cls, mode=mode, gates=gates)
    w["db"].commit()
    return row


# ── 46: one open tax-code set at a time ────────────────────────────────

def test_a_second_set_is_refused_at_every_open_step(staff):
    c = staff("reviewer")
    sid = _draft_set(c, CODE)
    for action in ("validate", "submit", "approve", None):
        res = staff("reviewer").post(f"{BASE}/tax-code-sets", json={"code": "zt-test"})         # any spelling of the name
        assert res.status_code == 409, res.text
        assert res.json()["message"] == ("ZT-TEST v1 is still open: add codes to it, or wait until it is published or "
                                         "rejected.")
        if action:
            _to(staff, sid, action)
    _to(staff, sid, "publish")
    second = staff("reviewer").post(f"{BASE}/tax-code-sets", json={"code": "ZT-TEST"}).json()
    assert second["version"] == 2 and [x["code"] for x in second["codes"]] == ["DIG-STD"]        # starts from the published one


@pytest.mark.parametrize("ending", ["reject", "withdraw"])
def test_a_rejected_or_withdrawn_set_frees_the_next_draft(staff, ending):
    sid = _draft_set(staff("reviewer"), CODE)
    if ending == "reject":
        _to(staff, sid, "validate", "submit", "reject")
    else:
        assert staff("reviewer").post(f"{BASE}/tax-code-sets/{sid}/withdraw", json={"reason": WHY}).status_code == 200
    assert staff("reviewer").post(f"{BASE}/tax-code-sets", json={"code": "ZT-TEST"}).json()["version"] == 2


# ── 47: withdraw ───────────────────────────────────────────────────────

def _four_drafts(w, staff):  # noqa: F811
    db = w["db"]
    rate = TaxRegistryPipeline(db).stage(actor_id=w["reviewer"].id, origin=StagingOrigin.MANUAL, raw_payload=None,
                                         component_id=db.query(TaxComponent.id).first()[0], tax_code="ZT",
                                         product_scope="GENERAL", rate_kind=RateKind.STANDARD)
    pack = RulePackService(db).register(actor_id=w["reviewer"].id, code="GB-VAT-DOMESTIC-SERVICES", version="2")
    db.commit()
    return {"tax-code-sets": (TaxCodeSetVersion, _draft_set(staff("reviewer"), CODE)),
            "market-availability": (TaxMarketAvailabilityVersion, _market(w).id),
            "staged-rates": (TaxRateStaging, rate.id), "rule-packs": (TaxRulePackVersion, pack.id)}


def _ids(c, path, **params):
    out, cursor = set(), None
    while True:
        body = c.get(f"{BASE}/{path}", params={**params, **({"cursor": cursor} if cursor else {})}).json()
        out |= {i["id"] for i in body["items"]}
        cursor = body.get("next_cursor")
        if not cursor:
            return out


def test_withdraw_keeps_the_record_writes_the_audit_log_and_hides_it_by_default(w, staff):  # noqa: F811
    for path, (model, rid) in _four_drafts(w, staff).items():
        c = staff("reviewer")
        url = f"{BASE}/{path}/{rid}/withdraw"
        assert c.post(url, json={"reason": "too short"}).status_code == 400, path
        assert c.post(url, json={}).status_code == 400, path
        assert rid in _ids(c, path), path
        body = c.post(url, json={"reason": WHY})
        assert body.status_code == 200, (path, body.text)
        assert body.json()["status"] == "WITHDRAWN"
        said = body.json()["withdrawal"]
        assert said["reason"] == WHY and w["reviewer"].email in said["by"] and said["at"]
        w["db"].expire_all()
        assert w["db"].get(model, rid).status.name == "WITHDRAWN"                                 # kept, not deleted
        entry = w["db"].query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == model.__name__,
                                                       PlatformAuditLog.entity_id == rid).order_by(PlatformAuditLog.id.desc()).first()
        assert (entry.actor_id, entry.reason, entry.metadata_) == (w["reviewer"].id, WHY, {"withdrawn": True})
        assert entry.new_values == {"status": "WITHDRAWN"}
        assert rid not in _ids(c, path) and rid in _ids(c, path, include_withdrawn=True), path
        again = c.post(url, json={"reason": WHY})
        assert again.status_code == 409, path                                                     # final
        assert c.post(f"{BASE}/{path}/{rid}/validate", json={}).status_code == 409, path


def test_nothing_submitted_approved_published_or_rejected_can_be_withdrawn(w, staff):  # noqa: F811
    sid = _draft_set(staff("reviewer"), CODE)
    for path, model in (("tax-code-sets", TaxCodeSetVersion), ("market-availability", TaxMarketAvailabilityVersion)):
        rid = sid if path == "tax-code-sets" else _market(w).id
        _to(staff, rid, "validate", path=path)
        for action in ("submit", "approve", "publish"):
            _to(staff, rid, action, path=path)
            res = staff("reviewer").post(f"{BASE}/{path}/{rid}/withdraw", json={"reason": WHY})
            assert res.status_code == 409 and "never submitted" in res.json()["message"], (path, action, res.text)
        w["db"].expire_all()
        assert w["db"].get(model, rid).status == PlatformVersionStatus.ACTIVE
    rate = w["db"].query(TaxRateStaging).filter(TaxRateStaging.status == StagedRateStatus.PUBLISHED).first()
    if rate is not None:
        assert staff("reviewer").post(f"{BASE}/staged-rates/{rate.id}/withdraw", json={"reason": WHY}).status_code == 409
    pack = w["db"].query(TaxRulePackVersion).filter(TaxRulePackVersion.status == PlatformVersionStatus.ACTIVE).first()
    if pack is not None:
        assert staff("reviewer").post(f"{BASE}/rule-packs/{pack.id}/withdraw", json={"reason": WHY}).status_code == 409


def test_only_the_maker_or_a_tax_reviewer_may_withdraw(w, staff):  # noqa: F811
    rid = _market(w).id
    url = f"{BASE}/market-availability/{rid}/withdraw"
    assert staff("publisher").post(url, json={"reason": WHY}).status_code == 403                  # a publisher who did not draft it
    row = w["db"].get(TaxMarketAvailabilityVersion, rid)
    row.created_by_user_id = w["publisher"].id                                                    # still an editable draft
    w["db"].commit()
    assert staff("publisher").post(url, json={"reason": WHY}).status_code == 200                  # the maker


def test_a_withdrawn_version_is_final_and_a_withdrawn_pack_can_be_registered_again(w, staff):  # noqa: F811
    db = w["db"]
    svc = RulePackService(db)
    first = svc.register(actor_id=w["reviewer"].id, code="GB-VAT-DOMESTIC-SERVICES", version="2")
    with pytest.raises(RegistryStateError):
        svc.register(actor_id=w["reviewer"].id, code="GB-VAT-DOMESTIC-SERVICES", version="2")
    svc.withdraw(actor=w["reviewer"], version_id=first.id, reason=WHY)
    db.commit()
    first_id = first.id
    again = svc.register(actor_id=w["reviewer"].id, code="GB-VAT-DOMESTIC-SERVICES", version="2")
    db.commit()
    assert again.id != first_id and again.code_hash == db.get(TaxRulePackVersion, first_id).code_hash
    first = db.get(TaxRulePackVersion, first_id)
    first.status = PlatformVersionStatus.PENDING_REVIEW
    with pytest.raises(RegistryImmutabilityError):
        db.flush()
    db.rollback()


def test_two_live_rows_of_one_pack_version_are_still_impossible(w):  # noqa: F811
    db = w["db"]
    row = RulePackService(db).register(actor_id=w["reviewer"].id, code="GB-VAT-DOMESTIC-SERVICES", version="2")
    db.commit()
    copy = {c.key: getattr(row, c.key) for c in TaxRulePackVersion.__table__.columns if c.key != "id"}
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(TaxRulePackVersion(**copy))
            db.flush()


# ── 48: plain class names, and what supports a class ───────────────────

def test_the_labels_are_the_tenant_wizards_without_the_country():
    assert set(TRANSACTION_CLASS_LABELS) == set(TransactionClass)
    for s in COUNTRIES["GB"]["sale_types"]:
        assert s["label"] == TRANSACTION_CLASS_LABELS[TransactionClass[s["key"]]].replace(" to ", " to UK ")


def test_class_support_reads_the_active_pack_and_the_published_codes(w, staff):  # noqa: F811
    db = w["db"]
    row = RulePackService(db).register(actor_id=w["reviewer"].id, code="GB-VAT-DOMESTIC-SERVICES", version="1")
    market = db.query(TaxMarketAvailabilityVersion).filter(TaxMarketAvailabilityVersion.status == PlatformVersionStatus.ACTIVE).all()
    gb = next(m for m in market if m.jurisdiction.code == "GB")

    def ask(cls):
        res = staff("reviewer").get(f"{BASE}/market-availability/class-support", params={
            "jurisdiction_id": gb.jurisdiction_id, "tax_type_id": gb.tax_type_id, "transaction_class": cls})
        assert res.status_code == 200, res.text
        return res.json()

    assert ask("b2c_services")["rule_packs"] == []                                                # a draft pack covers nothing
    row.status = PlatformVersionStatus.ACTIVE
    row.published_at = row.created_at
    db.commit()
    assert ask("b2c_services")["rule_packs"] == [{"id": row.id, "code": "GB-VAT-DOMESTIC-SERVICES", "version": "1", "status": "ACTIVE"}]
    assert ask("b2c_digital")["rule_packs"] == []                                                 # v1 does not declare digital
    assert ask("b2c_services")["has_published_code"] is True and ask("b2c_goods")["supply_category"] == "GOODS"
    published = {c.supply_category.name for c in db.query(TaxCodeSetVersion).filter(
        TaxCodeSetVersion.status == PlatformVersionStatus.ACTIVE).one().codes}
    assert ask("b2c_digital")["has_published_code"] is ("DIGITAL" in published)


# ── 49: evidence references ────────────────────────────────────────────

@pytest.mark.parametrize("ref,says", [
    ("", "without an evidence reference"), ("   ", "without an evidence reference"), ("UK-11", "at least 6 characters"),
    ("Legal authority", "repeats the gate's name"), ("LEGAL AUTHORITY AND USAGE RIGHTS", "repeats the gate's name"),
    ("legal_authority_and_usage_rights", "repeats the gate's name"),
    ("GB-LEG: VATA 1994 s.2 (UK-11a)", None),
])
def test_what_counts_as_an_evidence_reference(ref, says):
    problem = evidence_problem(MarketGate.LEGAL_AUTHORITY_AND_USAGE_RIGHTS, {"status": "PASSED", "evidence_ref": ref})
    assert (problem is None) if says is None else says in problem


def test_every_gate_refuses_its_own_name_and_an_untouched_gate_is_fine():
    for gate, label in MARKET_GATE_LABELS.items():
        assert "repeats" in evidence_problem(gate, {"status": "PASSED", "evidence_ref": label.upper()})
        assert evidence_problem(gate, {"status": "NOT_STARTED", "evidence_ref": None}) is None


def test_validate_refuses_a_gate_name_as_evidence_and_an_older_submitted_version_is_not_held(w, staff):  # noqa: F811
    bad = {**GATES, "LEGAL_AUTHORITY_AND_USAGE_RIGHTS": {"status": "PASSED", "evidence_ref": "Legal authority"}}
    row = _market(w, mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED, gates=bad)
    c = staff("reviewer")
    body = c.post(f"{BASE}/market-availability/{row.id}/validate", json={}).json()
    assert body["status"] == "VALIDATION_FAILED" and len(body["validation_errors"]) == 1
    assert "repeats the gate's name" in body["validation_errors"][0]
    # Validated before this rule existed: submitting checks again.
    row.status, row.validation_errors = PlatformVersionStatus.VALIDATED, None
    w["db"].commit()
    assert c.post(f"{BASE}/market-availability/{row.id}/submit", json={"reason": WHY}).status_code == 409
    # Submitted before this rule existed (production #1 and #3): its content is frozen, so approve and publish still work.
    good = {**GATES, "AVAILABILITY_REGISTRY_UPDATED": {"status": "PASSED", "evidence_ref": f"Market availability #{row.id}"}}
    c.patch(f"{BASE}/market-availability/{row.id}", json={"gates": good})
    _to(staff, row.id, "validate", "submit", path="market-availability")
    from sqlalchemy.orm.attributes import set_committed_value

    set_committed_value(row, "gates", bad)
    svc = MarketAvailabilityService(w["db"])
    assert svc.errors(row) == [] and svc._draft_errors(row)
    svc.approve(actor_id=w["publisher"].id, version_id=row.id, reason=WHY)
    assert svc.publish(actor_id=w["publisher"].id, version_id=row.id, reason=WHY).status == PlatformVersionStatus.ACTIVE


# ── 50: what is inside each inbox item ─────────────────────────────────

def test_the_inbox_says_what_each_item_contains(w, staff):  # noqa: F811
    svc_code = {"code": "SVC-STD", "name": "Services", "supply_category": "services", "registry_product_scope": "GENERAL"}
    _to(staff, _draft_set(staff("reviewer"), CODE, svc_code), "validate", "submit", "approve", "publish")
    sid = _draft_set(staff("reviewer"), {**svc_code, "code": "ADV-STD"}, {**svc_code, "name": "Services, renamed"})
    c = staff("reviewer")
    assert c.delete(f"{BASE}/tax-code-sets/{sid}/codes/DIG-STD").status_code == 200
    _to(staff, sid, "validate", "submit")
    market = _market(w, cls=TransactionClass.B2C_GOODS)
    _to(staff, market.id, "validate", "submit", path="market-availability")
    items = {(i["kind"], i["id"]): i for i in staff("publisher").get(f"{BASE}/approvals-inbox").json()["items"]}
    item = items[("tax_code_set", sid)]
    assert item["summary"] == ("ZT-TEST v2 · 2 codes: ADV-STD, SVC-STD · Removes: DIG-STD / Adds: ADV-STD / Changes: SVC-STD")
    assert item["changes"] == {"published_version": 1, "codes": ["ADV-STD", "SVC-STD"], "added": ["ADV-STD"],
                               "removed": ["DIG-STD"], "changed": ["SVC-STD"]}
    assert item["reason"] == WHY
    item = items[("market_availability", market.id)]
    assert item["summary"] == f"Market availability #{market.id} · {market.jurisdiction.code} {market.tax_type.code} · Goods to consumers"


def test_a_first_set_has_nothing_to_compare_with(w, staff):  # noqa: F811
    sid = _draft_set(staff("reviewer"), CODE)
    _to(staff, sid, "validate", "submit")
    item = next(i for i in staff("publisher").get(f"{BASE}/approvals-inbox", params={"kind": "tax_code_set"}).json()["items"]
                if i["id"] == sid)
    assert item["changes"]["published_version"] is None
    assert item["summary"] == "ZT-TEST v1 · 1 code: DIG-STD · Removes: none / Adds: DIG-STD"
    assert w["reviewer"].platform_role == PlatformRole.TAX_REVIEWER
