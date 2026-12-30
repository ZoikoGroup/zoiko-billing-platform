"""Items 203-235 (29 Dec 2026): less manual work, with every control kept. The first half checks what is easier; the guard
tests at the end check that nobody can do both halves of anything."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.config import settings
from app.core import rollout
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException
from app.modules.auth.models import PlatformRole, UserRole
from app.modules.billing.models import BillingAuditLog, Product
from app.modules.tax import finance_approvals_inbox as inbox, my_actions, policy_approval, setup_bundle, tenant_migration as tm
from app.modules.tax.enums import TenantApprovalStatus, TransactionClass
from app.modules.tax.models import EntityTaxActivation, EntityTaxRegistration
from app.modules.tax.policy_service import MarketAvailabilityService
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_uk_d3_country_setup import BASE, DIGITAL, _company, _registered_company, open_market
from tests.test_tax_phase3b_packs import NATIVE, GATES, UkVatDomesticServices, _user, build_world, customer, publish_pack

SA, ACTIONS = "/api/v1/super-admin/tenant-tax-approvals", "/api/v1/my-actions"
STAFF = "/api/super-admin/my-actions"
WHY = "checked against the registration"
TODAY = datetime.now(timezone.utc).date()
ALL_FOUR = ["B2B_SERVICES", "B2C_SERVICES", "B2B_DIGITAL", "B2C_DIGITAL"]


@pytest.fixture()
def w(db_session, monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    monkeypatch.setattr(settings, "TENANT_REGIME_MIGRATION", True)
    w = build_world(db_session, org_code="LMW")
    w["checker"].first_name, w["checker"].last_name = "Ravi", "Kumar"
    publish_pack(w, UkVatDomesticServices.code)
    open_market(w, DIGITAL)
    for key, email, role in (("tta", "tta@zoiko.example", PlatformRole.TENANT_TAX_APPROVER),
                             ("p1", "p1@zoiko.example", PlatformRole.PLATFORM_ADMINISTRATOR),
                             ("p2", "p2@zoiko.example", PlatformRole.PLATFORM_ADMINISTRATOR)):
        w[key] = make_super_admin(db_session, email, role)
    db_session.commit()
    return w


def _get(client, eid):
    return client.get(f"{BASE}/GB", params={"seller_entity_id": eid}).json()


def _ready_company(w, client):
    """A UK company whose VAT number the Finance Approver approved, and that asked for all four sale types."""
    eid = _registered_company(w, client)
    reg = w["db"].query(EntityTaxRegistration).filter_by(seller_entity_id=eid).one()
    if reg.status.name == "PENDING":
        inbox.decide(w["db"], w["org"].id, w["checker"], "registration", reg.id, approve=True, reason="Checked and agreed")
    r = client.post(f"{BASE}/GB/activations", json={"seller_entity_id": eid, "sale_types": ALL_FOUR, "effective_from": TODAY.isoformat()})
    assert [i["result"] for i in r.json()["items"]] == ["created"] * 4, r.text
    return eid


def _ask_move(w, eid, actor="admin"):
    return tm.request(w["db"], w["org"].id, w[actor], eid, TODAY, "Pilot: start automatic VAT")


def _keys(rows, group=None):
    return {r["key"] for r in rows["items"] if group is None or r["group"] == group}


# ── 212: the VAT number step ─────────────────────────────────────────────────────────────────────────────────────

def test_212_a_number_saved_in_the_setup_waits_for_the_finance_approver(w, client_for):
    from app.modules.tax import tenant_approvals as ta

    client = client_for(w["admin"])
    eid = _registered_company(w, client)
    reg = w["db"].query(EntityTaxRegistration).filter_by(seller_entity_id=eid).one()
    assert reg.status.name == "PENDING"
    rec = _get(client, eid)["steps"]["registration"]["record"]
    assert rec["state"] == "waiting" and rec["waiting_for"] == "Ravi Kumar (Finance Approver)"
    inbox.decide(w["db"], w["org"].id, w["checker"], "registration", reg.id, approve=True, reason="Checked and agreed")
    w["db"].refresh(reg)
    assert reg.status.name == "ACTIVE" and "No tenant check" not in str(ta.registration_approved_by(reg))


def _save_on_the_registrations_screen(w, client, number):
    r = client.post("/api/v1/tax/registrations", json={
        "seller_entity_id": _new_entity(w, number), "country_code": "GB", "tax_type_id": w["gb"]["tax_type"].id,
        "registration_number": number, "valid_from": "2026-01-01"})
    assert r.status_code == 201, r.text
    return r.json(), w["db"].get(EntityTaxRegistration, r.json()["id"])


def test_212_the_registrations_screen_waits_too_and_only_another_person_decides(w, client_for, monkeypatch):
    """Decided 30 Dec 2026: the same rule on every screen, and no switch that could turn it off."""
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"tax_registration.checker": "off"})         # a leftover setting: ignored
    assert "tax_registration.checker" not in rollout.REGISTRY
    client = client_for(w["admin"])
    shown, reg = _save_on_the_registrations_screen(w, client, "GB111111111")
    assert (shown["status"], shown["check_state"]) == ("PENDING", "pending")
    row = next(i for i in inbox.collect(w["db"], w["org"].id) if i["key"] == f"registration:{reg.id}")
    assert row["created_by_id"] == w["admin"].id
    assert client.post(f"/api/v1/approvals/registration/{reg.id}/approve", json={"reason": WHY}).status_code == 403       # its maker
    assert client_for(w["checker"]).post(f"/api/v1/approvals/registration/{reg.id}/approve", json={"reason": WHY}).status_code == 200
    w["db"].refresh(reg)
    assert (reg.status.name, reg.checked_by) == ("ACTIVE", w["checker"].id)
    # A change waits the same way; the registration keeps its effect until the change is approved.
    r = client_for(w["admin"]).patch(f"/api/v1/tax/registrations/{reg.id}", json={"valid_to": "2027-01-01"})
    assert r.status_code == 200 and (r.json()["status"], r.json()["check_state"], r.json()["valid_to"]) == ("ACTIVE", "pending", None)


def test_212_without_a_finance_approver_it_takes_effect_and_says_nobody_checked_it(w, client_for):
    from app.modules.tax import tenant_approvals as ta

    w["checker"].is_active = False
    w["db"].commit()
    shown, reg = _save_on_the_registrations_screen(w, client_for(w["admin"]), "GB222222222")
    assert (shown["status"], shown["check_state"]) == ("ACTIVE", None)
    label = ta.registration_approved_by(reg)["label"]
    assert "No tenant check" in label and "no Finance Approver" in label
    assert not [i for i in inbox.collect(w["db"], w["org"].id) if i["type"] == "registration"]


def test_212_an_earlier_registration_keeps_its_record(w):
    """Saved on another screen while the switch existed and was off: it stays effective and still says why nobody checked it."""
    from app.modules.tax import tenant_approvals as ta
    from tests.conftest import approve_registration

    reg = approve_registration(_plain_registration(w, "GB333333333"))
    reg.check_state = reg.checked_by = reg.checked_at = None
    w["db"].commit()
    assert "was not switched on" in ta.registration_approved_by(reg)["label"]


def _plain_registration(w, number):
    from app.modules.tax.tenant_tax_service import TenantTaxService

    return TenantTaxService(w["db"]).create_registration(
        w["org"].id, w["admin"].id, seller_entity_id=_new_entity(w, number), jurisdiction_id=w["gb"]["jurisdiction"].id,
        tax_type_id=w["gb"]["tax_type"].id, registration_number=number, valid_from=date(2026, 1, 1))


def _new_entity(w, tag):
    from app.modules.tax.legal_entity_service import LegalEntityService

    return LegalEntityService(w["db"]).create_entity(w["org"].id, w["admin"].id, entity_code=f"E{tag[-3:]}", legal_name=f"E{tag[-3:]} Ltd",
                                                     country_code="GB").id


# ── 214, 217, 218, 224: the setup page's own data ────────────────────────────────────────────────────────────────

def test_214_customers_of_this_country_come_first_and_the_others_are_not_needed(w, client_for):
    from tests.conftest import make_customer

    db, client = w["db"], client_for(w["admin"])
    eid = _company(w, client)
    db.query(__import__("app.modules.tax.models", fromlist=["x"]).CustomerTaxAddress).delete()
    db.commit()
    make = lambda code, **cf: make_customer(db, w["org"].id, code=code, email=f"{code.lower()}@buyer.example")  # noqa: E731
    uk = make("UKC")
    uk.billing_address = "1 High Street, London, N1 1AA"
    uk.custom_fields = {"billing_address_parts": {"line1": "1 High Street", "city": "London", "postal_code": "N1 1AA", "text": uk.billing_address}}
    uk.currency = "GBP"
    db.commit()
    step = _get(client, eid)["steps"]["customers"]
    known = {c["customer_id"]: c["suggested"] for c in step["here"]["items"] + step["elsewhere"]["items"]}
    assert known[uk.id]["city"] == "London" and known[uk.id]["postal_code"] == "N1 1AA"
    assert step["done"] is False and step["here"]["total"] + len(step["elsewhere"]["items"]) >= 1
    uk.billing_address = "9 New Road, Leeds"                  # changed on another screen: the old parts are not suggested
    db.commit()
    step = _get(client, eid)["steps"]["customers"]
    known = {c["customer_id"]: c["suggested"] for c in step["here"]["items"] + step["elsewhere"]["items"]}
    assert known[uk.id]["city"] is None and known[uk.id]["address_text"] == "9 New Road, Leeds"


def test_214_the_step_is_done_when_this_countrys_customers_are_confirmed(w, client_for):
    client = client_for(w["admin"])                      # build_world confirmed two UK customers and one Australian one
    from tests.conftest import make_customer

    eid = _company(w, client)
    make_customer(w["db"], w["org"].id, code="ELSE", email="else@buyer.example")    # no country, billed by nobody
    w["db"].commit()
    step = _get(client, eid)["steps"]["customers"]
    assert step["here"] == {"total": 2, "missing": 0, "items": []} and step["done"] is True
    assert step["elsewhere"]["missing"] == 1


@pytest.mark.parametrize("name,kind,expected", [
    ("Cloud software plan", "service", "DIG"), ("Office chair", "good", None), ("Platform consulting", "service", None),
    ("Monthly plan", "service", None)])
def test_217_one_fitting_code_is_suggested_and_anything_unclear_is_not(name, kind, expected):
    from types import SimpleNamespace as N
    from app.modules.tax.country_setup import suggested_code

    codes = [{"tax_code_id": 1, "code": "DIG", "name": "Digital", "supply_category": "DIGITAL"},
             {"tax_code_id": 2, "code": "SVC", "name": "Services", "supply_category": "SERVICES"},
             {"tax_code_id": 3, "code": "SVC2", "name": "Other services", "supply_category": "SERVICES"}]
    got = suggested_code(N(name=name, description=None, product_type=kind), codes)
    assert (got and got["code"]) == expected
    assert suggested_code(N(name="Support plan", description=None, product_type="service"), codes) is None      # two codes fit


def test_217_a_suggestion_changes_nothing_until_it_is_sent_and_approved(w, client_for):
    p = Product(organization_id=w["org"].id, name="SaaS plan", code="SAAS", default_price=10)
    w["db"].add(p)
    w["db"].commit()
    client = client_for(w["admin"])
    eid = _company(w, client)
    step = _get(client, eid)["steps"]["products"]
    row = next(i for i in step["items"] + step["others"]["items"] if i["product_id"] == p.id)
    assert row["suggested_code"]["code"] == "DIG" and row["state"] == "missing"


def test_218_whats_left_names_the_step_the_button_and_who_it_waits_for(w, client_for):
    client = client_for(w["admin"])
    eid = _registered_company(w, client)
    left = {s["key"]: s for s in _get(client, eid)["left"]}
    assert left["registration"]["waits_for"] == "Ravi Kumar (Finance Approver)" and left["sale_types"]["waits_for"] is None
    assert left["sale_types"]["button"] == "Choose what you sell" and left["sale_types"]["step"] == 4
    assert "customers" not in left                                                 # confirmed already
    assert "company" not in left


def test_224_when_nobody_can_decide_it_says_so_and_what_to_do(w):
    from app.modules.tax.approval_fallback import waits_for

    out = waits_for(w["db"], w["org"].id, "regime_migration", w["checker"].id)
    assert out["nobody"] and "only Finance Approver made this request" in out["text"] and "second Finance Approver" in out["advice"]


def test_224_a_sale_type_whose_every_approver_made_the_market_says_nobody_can_decide(w, client_for):
    eid = _ready_company(w, client_for(w["admin"]))
    acts = w["db"].query(EntityTaxActivation).filter_by(seller_entity_id=eid).all()
    w["tta"].is_active = False
    w["db"].commit()
    item = _get(client_for(w["admin"]), eid)["steps"]["sale_types"]["items"][0]
    assert item["waiting_for"].startswith("nobody yet") and "@" not in item["waiting_for"]
    assert "Ask Zoiko support" in item["advice"] and len(acts) == 4


# ── 225: ask Zoiko to open it ────────────────────────────────────────────────────────────────────────────────────

def test_225_asking_is_seen_by_zoiko_and_opens_nothing(w, client_for, monkeypatch):
    monkeypatch.setattr(settings, "TENANT_REGIME_MIGRATION", False)
    client = client_for(w["admin"])
    eid = _registered_company(w, client)
    assert _get(client, eid)["steps"]["review"]["opening"]["state"] == "closed"
    assert client_for(w["maker"]).post(f"{BASE}/ask-to-open", json={"reason": "Please open it"}).status_code == 403
    r = client_for(w["admin"]).post(f"{BASE}/ask-to-open", json={"reason": "Ready to start in the UK"})
    assert r.status_code == 200 and r.json()["state"] == "asked", r.text
    assert tm.enabled(w["org"].id) is False
    row = next(i for i in client_for(w["p1"]).get(STAFF).json()["items"] if i["kind"] == "rollout_ask")
    assert row["group"] == "do" and row["preview"] == "Ready to start in the UK" and w["org"].organization_name in row["title"]
    out = rollout.request_change(w["db"], w["p1"], tm.FLAG, w["org"].id, "on", "Asked for by the organization")
    assert out["state"] == "pending_confirmation"
    assert rollout.ask_state(w["db"], tm.FLAG, w["org"].id)["state"] == "confirming"
    with pytest.raises(ForbiddenException):
        rollout.confirm_change(w["db"], w["p1"], out["change"]["id"], approve=True, reason=None)
    rollout.confirm_change(w["db"], w["p2"], out["change"]["id"], approve=True, reason=None)
    assert rollout.ask_state(w["db"], tm.FLAG, w["org"].id)["state"] == "open"


# ── 227, 228: the move and the Finance Approver ──────────────────────────────────────────────────────────────────

def test_228_the_move_is_in_the_approvals_inbox_and_counts_for_zoiko_only_afterwards(w, client_for):
    from app.modules.notifications.models import InAppNotification

    eid = _ready_company(w, client_for(w["admin"]))
    row = _ask_move(w, eid)
    client = client_for(w["checker"])
    item = next(i for i in client.get("/api/v1/approvals").json()["items"] if i["type"] == "regime_migration")
    assert item["id"] == row.id and item["can_decide"] is True
    zoiko = client.get("/api/v1/approvals").json()["waiting_for_zoiko"]["items"]
    assert not [i for i in zoiko if i["type"] == "regime_migration"]
    bell = w["db"].query(InAppNotification).filter_by(user_id=w["checker"].id, entity_type="TenantRegimeMigration").one()
    assert bell.link == f"/billing/approvals?open=regime_migration:{row.id}"
    assert f"regime_migration:{row.id}" in _keys(client.get(ACTIONS).json(), "decide")
    r = client.post(f"/api/v1/approvals/regime_migration/{row.id}/approve", json={"reason": "Checked and agreed"})
    assert r.status_code == 200, r.text
    after = client.get("/api/v1/approvals").json()
    assert not [i for i in after["items"] if i["type"] == "regime_migration"]
    assert [i["id"] for i in after["waiting_for_zoiko"]["items"] if i["type"] == "regime_migration"] == [row.id]


def test_227_the_requester_sees_cancel_and_the_server_refuses_self_approval(w, client_for):
    eid = _ready_company(w, client_for(w["admin"]))
    row = _ask_move(w, eid)
    client = client_for(w["admin"])
    m = _get(client, eid)["steps"]["review"]["migration"]
    assert m["is_mine"] is True and m["can_decide"] is False
    assert m["waits_for"]["text"] == "Ravi Kumar (Finance Approver)"
    r = client.post(f"/api/v1/tax/regime-migrations/{row.id}/approve", json={"reason": "I approve my own request"})
    assert r.status_code in (400, 403)
    w["db"].refresh(row)
    assert row.status == "REQUESTED"
    assert _get(client_for(w["checker"]), eid)["steps"]["review"]["migration"]["can_decide"] is True


# ── 221, 222: my actions ─────────────────────────────────────────────────────────────────────────────────────────

def test_221_each_person_sees_their_own_list_and_a_waiting_row_says_who_has_it(w, client_for):
    eid = _ready_company(w, client_for(w["admin"]))
    fa, admin = client_for(w["checker"]).get(ACTIONS).json(), client_for(w["admin"]).get(ACTIONS).json()
    assert not _keys(fa, "do") and any(k.startswith("setup:") for k in _keys(admin, "do"))
    steps = [r["preview"] for r in admin["items"] if r["key"].startswith(f"setup:{eid}:") and r["group"] == "do"]
    assert steps == sorted(steps)                                                  # the setup steps in the order they are done
    waiting = [r for r in admin["items"] if r["kind"] == "activation"]
    assert len(waiting) == 4 and all(r["group"] == "waiting" and r["waits_for"] == "Zoiko's Tenant Tax Approver" for r in waiting)
    assert admin["counts"]["mine"] == len(_keys(admin, "do") | _keys(admin, "decide"))
    assert "@" not in str([r["waits_for"] for r in admin["items"]])                 # a tenant never sees a staff email
    assert client_for(w["maker"]).get(ACTIONS).status_code == 403                  # a billing admin has no approvals
    assert client_for(w["admin"]).get(STAFF).status_code == 403
    assert eid


def test_221_222_a_submitted_market_is_the_publishers_to_decide_and_says_who_it_went_to(w, client_for):
    svc = MarketAvailabilityService(w["db"])
    row = svc.draft(actor_id=w["reviewer"].id, jurisdiction_id=w["gb"]["jurisdiction"].id, tax_type_id=w["gb"]["tax_type"].id,
                    transaction_class=TransactionClass.B2C_GOODS, mode=NATIVE, gates=GATES)
    svc.amend(actor_id=w["reviewer"].id, version_id=row.id, changes={"gates": {"AVAILABILITY_REGISTRY_UPDATED": {
        "status": "PASSED", "evidence_ref": f"Market availability #{row.id}"}}})
    svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
    w["db"].commit()
    key = f"market_availability:{row.id}"
    assert f"submit:{key}" in _keys(client_for(w["reviewer"]).get(STAFF).json(), "do")
    svc.submit(actor_id=w["reviewer"].id, version_id=row.id, reason="goods")
    w["db"].commit()
    mine = next(r for r in client_for(w["publisher"]).get(STAFF).json()["items"] if r["key"] == key)
    assert mine["group"] == "decide" and mine["link"] == f"/super-admin/tax/availability?open={row.id}" and mine["title"].startswith(f"#{row.id} · ")
    theirs = next(r for r in client_for(w["reviewer"]).get(STAFF).json()["items"] if r["key"] == key)
    assert theirs["group"] == "waiting" and w["publisher"].email in theirs["waits_for"]
    sent = client_for(w["reviewer"]).get(f"{STAFF}/sent-to", params={"key": key}).json()
    assert sent["text"].startswith("Sent to ") and w["publisher"].email in sent["text"]
    svc.approve(actor_id=w["publisher"].id, version_id=row.id)
    w["db"].commit()
    assert f"publish:{key}" in _keys(client_for(w["publisher"]).get(STAFF).json(), "do")
    assert f"publish:{key}" in _keys(client_for(w["reviewer"]).get(STAFF).json(), "waiting")


def test_221_reading_the_lists_changes_nothing(w, client_for):
    _ready_company(w, client_for(w["admin"]))
    before = w["db"].query(BillingAuditLog).count()
    for user, url in ((w["admin"], ACTIONS), (w["checker"], ACTIONS), (w["tta"], STAFF), (w["p1"], STAFF)):
        assert client_for(user).get(url).status_code == 200
    assert w["db"].query(BillingAuditLog).count() == before


# ── 223, 231: one screen, separate records ───────────────────────────────────────────────────────────────────────

def _bundle(client, eid):
    r = client.get(f"{SA}/bundles")
    assert r.status_code == 200, r.text
    return next(b for b in r.json()["items"] if b["id"] == eid)


def test_231_the_bundle_shows_the_setup_and_approves_it_part_by_part(w, client_for):
    eid = _ready_company(w, client_for(w["admin"]))
    move = _ask_move(w, eid)
    client = client_for(w["tta"])
    b = _bundle(client, eid)
    assert "4 sale types + move to automatic VAT" in b["title"] and len(b["parts"]) == 5 and b["checklist"]
    held = next(p for p in b["parts"] if p["kind"] == "regime_migration")
    assert held["can_decide"] is False and "Finance Approver first" in held["reason_if_not"]
    inbox.decide(w["db"], w["org"].id, w["checker"], "regime_migration", move.id, approve=True, reason="Checked and agreed")
    parts = [{"kind": p["kind"], "id": p["id"]} for p in _bundle(client, eid)["parts"]]
    r = client.post(f"{SA}/bundles/{eid}/decide", json={"parts": parts, "approve": True, "reason": WHY})
    assert r.status_code == 200 and [i["result"] for i in r.json()["items"]] == ["approved"] * 5, r.text
    w["db"].expire_all()
    acts = w["db"].query(EntityTaxActivation).filter_by(seller_entity_id=eid).all()
    assert {a.status for a in acts} == {TenantApprovalStatus.APPROVED} and {a.approved_by for a in acts} == {w["tta"].id}
    assert w["db"].get(tm.TenantRegimeMigration, move.id).status in ("CONFIRMED", "APPLIED")
    logs = w["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "EntityTaxActivation",
                                                 BillingAuditLog.entity_id.in_([a.id for a in acts])).all()
    assert {x.entity_id for x in logs} == {a.id for a in acts}                      # one trail each


def test_223_one_part_can_be_rejected_alone(w, client_for):
    eid = _ready_company(w, client_for(w["admin"]))
    client = client_for(w["tta"])
    first, *rest = [{"kind": p["kind"], "id": p["id"]} for p in _bundle(client, eid)["parts"]]
    assert client.post(f"{SA}/bundles/{eid}/decide", json={"parts": [first], "approve": False, "reason": ""}).status_code in (400, 422)
    assert client.post(f"{SA}/bundles/{eid}/decide", json={"parts": [first], "approve": False, "reason": "Not sold by them yet"}).json()["items"][0]["result"] == "rejected"
    assert client.post(f"{SA}/bundles/{eid}/decide", json={"parts": rest, "approve": True, "reason": WHY}).status_code == 200
    got = {a.id: a.status.name for a in w["db"].query(EntityTaxActivation).filter_by(seller_entity_id=eid).populate_existing()}
    assert got[first["id"]] == "REJECTED" and [got[p["id"]] for p in rest] == ["APPROVED"] * 3


def test_231_another_companys_request_is_never_taken_along(w, client_for):
    client = client_for(w["admin"])
    a, b = _ready_company(w, client), _company(w, client, code="UK9")
    act = w["db"].query(EntityTaxActivation).filter_by(seller_entity_id=a).first()
    r = client_for(w["tta"]).post(f"{SA}/bundles/{b}/decide", json={"parts": [{"kind": "activation", "id": act.id}], "approve": True, "reason": WHY})
    assert r.status_code == 404


def test_223_markets_of_one_country_are_approved_together_and_never_by_their_drafter(w, client_for):
    svc, ids = MarketAvailabilityService(w["db"]), []
    for cls in (TransactionClass.B2B_GOODS, TransactionClass.B2C_GOODS):
        row = svc.draft(actor_id=w["reviewer"].id, jurisdiction_id=w["gb"]["jurisdiction"].id, tax_type_id=w["gb"]["tax_type"].id,
                        transaction_class=cls, mode=NATIVE, gates=GATES)
        svc.amend(actor_id=w["reviewer"].id, version_id=row.id, changes={"gates": {"AVAILABILITY_REGISTRY_UPDATED": {
            "status": "PASSED", "evidence_ref": f"Market availability #{row.id}"}}})
        svc.validate(actor_id=w["reviewer"].id, version_id=row.id)
        svc.submit(actor_id=w["reviewer"].id, version_id=row.id, reason="goods")
        ids.append(row.id)
    w["db"].commit()
    url = "/api/v1/super-admin/tax-registry/market-availability/batch/"
    body = {"ids": ids, "reason": WHY}
    assert client_for(w["reviewer"]).post(url + "approve", json=body).status_code == 403
    r = client_for(w["publisher"]).post(url + "approve", json=body)
    assert r.status_code == 200 and [i["result"] for i in r.json()["items"]] == ["approved", "approved"], r.text
    assert [i["result"] for i in client_for(w["publisher"]).post(url + "publish", json=body).json()["items"]] == ["published", "published"]


# ── 232: approval by policy, off by default ──────────────────────────────────────────────────────────────────────

FLAG = rollout.POLICY_APPROVAL + "GB"


def _policy_on(w):
    out = rollout.request_change(w["db"], w["p1"], FLAG, None, "on", "The Tax Lead decided it")
    assert out["state"] == "pending_confirmation" and rollout.effective(w["db"], FLAG)[0] == "off"
    with pytest.raises(ForbiddenException):
        rollout.confirm_change(w["db"], w["p1"], out["change"]["id"], approve=True, reason=None)
    rollout.confirm_change(w["db"], w["p2"], out["change"]["id"], approve=True, reason=None)
    assert rollout.effective(w["db"], FLAG)[0] == "on"


def _states(w, eid):
    return {a.transaction_class.name: a.status.name for a in
            w["db"].query(EntityTaxActivation).filter_by(seller_entity_id=eid).populate_existing()}


def test_232_it_is_off_everywhere_and_a_person_decides(w, client_for):
    assert all(rollout.effective(w["db"], rollout.POLICY_APPROVAL + c)[0] == "off" for c in ("GB", "AU"))
    eid = _ready_company(w, client_for(w["admin"]))
    assert set(_states(w, eid).values()) == {"PROPOSED"}


def test_232_when_on_the_standard_ones_are_approved_and_zoiko_can_take_one_back(w, client_for):
    _policy_on(w)
    eid = _ready_company(w, client_for(w["admin"]))
    acts = w["db"].query(EntityTaxActivation).filter_by(seller_entity_id=eid).populate_existing().all()
    assert set(_states(w, eid).values()) == {"APPROVED"}
    assert all(a.approved_by is None and a.decision_reason.startswith("Approved by policy: market #") for a in acts)
    client = client_for(w["tta"])
    assert {f"policy:{a.id}" for a in acts} == _keys(client.get(STAFF).json(), "policy")
    url = f"{SA}/by-policy/{acts[0].id}/reverse"
    assert client.post(url, json={"reason": "x"}).status_code in (400, 422)
    assert client.post(url, json={"reason": "The company sells goods, not services"}).status_code == 200
    w["db"].expire_all()
    assert acts[0].status == TenantApprovalStatus.REJECTED and acts[0].decision_reason.startswith("Reversed by Zoiko: ")
    # after a reversal a person decides, for 90 days
    r = client_for(w["admin"]).post(f"{BASE}/GB/activations", json={"seller_entity_id": eid, "sale_types": [acts[0].transaction_class.name],
                                                                   "effective_from": TODAY.isoformat()}).json()["items"][0]
    assert r["result"] == "created" and w["db"].get(EntityTaxActivation, r["activation_id"]).status == TenantApprovalStatus.PROPOSED


def test_232_a_start_date_in_the_past_waits_for_a_person(w, client_for):
    _policy_on(w)
    client = client_for(w["admin"])
    eid = _registered_company(w, client)
    reg = w["db"].query(EntityTaxRegistration).filter_by(seller_entity_id=eid).one()
    inbox.decide(w["db"], w["org"].id, w["checker"], "registration", reg.id, approve=True, reason="Checked and agreed")
    client.post(f"{BASE}/GB/activations", json={"seller_entity_id": eid, "sale_types": ["B2B_SERVICES"],
                                               "effective_from": (TODAY - timedelta(days=3)).isoformat()})
    assert _states(w, eid) == {"B2B_SERVICES": "PROPOSED"}


def test_232_a_registration_that_is_not_in_force_waits_for_a_person(w, client_for):
    _policy_on(w)
    client = client_for(w["admin"])
    eid = _registered_company(w, client)                                            # the Finance Approver has not approved the number
    client.post(f"{BASE}/GB/activations", json={"seller_entity_id": eid, "sale_types": ["B2B_SERVICES"], "effective_from": TODAY.isoformat()})
    assert "APPROVED" not in _states(w, eid).values()


def test_232_the_other_country_is_not_switched_and_the_move_keeps_its_steps(w, client_for):
    _policy_on(w)
    assert policy_approval.is_on(w["db"], "AU", w["org"].id) is False
    eid = _ready_company(w, client_for(w["admin"]))
    row = _ask_move(w, eid)
    assert row.status == "REQUESTED"                                                # the Finance Approver, then Zoiko


# ── 234: every "waiting for the Finance Approver" state is in the inbox ──────────────────────────────────────────

def test_234_everything_that_waits_for_the_finance_approver_is_in_the_inbox():
    """A new kind of request that waits for the Finance Approver has to be added here and to the inbox. The last four kinds
    (provider connections in three steps, test runs, corrections, tax locations) are in test_inbox_tax_requests_234.py."""
    waits = {"registration", "number_check", "activation", "product_classification", "product_tax_codes", "credit_note", "refund", "write_off", "regime_migration",
             "pseudonym_key", "period_close", "approval_threshold", "provider_connection", "provider_mode_change", "provider_resume",
             "shadow_run", "remediation_batch", "manual_resolution"} | set(inbox.HELD_KINDS)
    assert waits == set(inbox.TYPE_TAB)
    assert {"debit_note", "tax_adjustment"} <= set(inbox.HELD_KINDS)
    for kind in waits:
        assert inbox._model_of(kind) is not None


# ── 230 (229 is in test_pilot_uk_au.py) ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_230_a_newer_revision_without_evidence_is_named_and_nothing_else_changes(w):
    from app.modules.tax.gate_sources import with_warnings
    from app.modules.tax.policy_models import TaxMarketAvailabilityVersion
    from app.modules.tax.policy_service import source_dependency_status, view_availability
    from app.modules.tax.registry_models import TaxLegalSourceRevision
    from app.modules.tax.registry_service import TaxRegistryPipeline

    db = w["db"]
    before = source_dependency_status(db, "S11")
    assert before["approved"] and before["fallback"] is None
    old = db.get(TaxLegalSourceRevision, before["source_id"])
    new = TaxRegistryPipeline(db).register_source_revision(
        actor_id=w["reviewer"].id, authority_id=old.authority_id, source_tier=old.source_tier, acquisition_method=old.acquisition_method,
        permanent_url="https://example.gov.uk/s11", title="S11", citation="S11", language="en", handoff_ref="S11")
    db.commit()
    after = source_dependency_status(db, "S11")
    assert after["fallback"] == f"Using S11 rev {old.id}; rev {new.id} has no captured evidence yet"
    assert (after["source_id"], after["approved"]) == (old.id, True)
    row = db.query(TaxMarketAvailabilityVersion).first()
    row.gates = {**row.gates, "LEGAL_AUTHORITY_AND_USAGE_RIGHTS": {"status": "PASSED", "evidence_ref": "S11: VAT Act"}}
    view = with_warnings(db, [row], view_availability)[0]
    db.rollback()
    assert view["source_fallbacks"] == [{"gate": "LEGAL_AUTHORITY_AND_USAGE_RIGHTS", "message": after["fallback"]}]
    assert f"source:{new.id}" in _keys(my_actions.staff(db, w["reviewer"]), "do")


# ── 226: guards. Nobody does both halves ─────────────────────────────────────────────────────────────────────────

def test_226_a_list_never_offers_a_person_their_own_request(w, client_for):
    eid = _ready_company(w, client_for(w["admin"]))
    row = _ask_move(w, eid)
    mine = my_actions.tenant(w["db"], w["org"].id, w["admin"])
    assert f"regime_migration:{row.id}" in _keys(mine, "waiting") and f"regime_migration:{row.id}" not in _keys(mine, "decide")
    with pytest.raises((ForbiddenException, BadRequestException)):
        inbox.decide(w["db"], w["org"].id, w["admin"], "regime_migration", row.id, approve=True, reason="My own request")


@pytest.mark.parametrize("column", ["created_by_user_id", "maker_user_id", "checker_user_id", "publisher_user_id"])
def test_226_the_people_behind_a_market_cannot_decide_its_sale_types_in_a_bundle(w, client_for, monkeypatch, column):
    from types import SimpleNamespace as N
    from app.modules.tax import tenant_approvals as ta

    eid = _ready_company(w, client_for(w["admin"]))
    who = dict.fromkeys(("created_by_user_id", "maker_user_id", "checker_user_id", "publisher_user_id"), None)
    real = ta.current_availability

    def market(*a, **k):
        row = real(*a, **k)
        return N(**{**{c.name: getattr(row, c.name) for c in row.__table__.columns}, **who, column: w["tta"].id}) if row is not None else None

    monkeypatch.setattr(ta, "current_availability", market)
    client = client_for(w["tta"])
    b = _bundle(client, eid)
    assert b["can_decide"] is False
    r = client.post(f"{SA}/bundles/{eid}/decide", json={"parts": [{"kind": p["kind"], "id": p["id"]} for p in b["parts"]], "approve": True, "reason": WHY})
    assert r.status_code == 403 and set(_states(w, eid).values()) == {"PROPOSED"}
    assert f"bundle:{eid}" in _keys(client.get(STAFF).json(), "waiting")


def test_226_the_finance_approver_step_of_the_move_cannot_be_skipped_by_zoiko(w, client_for):
    eid = _ready_company(w, client_for(w["admin"]))
    row = _ask_move(w, eid)
    r = client_for(w["tta"]).post(f"{SA}/bundles/{eid}/decide", json={"parts": [{"kind": "regime_migration", "id": row.id}], "approve": True, "reason": WHY})
    assert r.status_code in (403, 409)
    w["db"].refresh(row)
    assert row.status == "REQUESTED"


def test_226_an_ask_and_a_simple_view_never_skip_the_second_administrator(w):
    db = w["db"]
    for key, spec in rollout.REGISTRY.items():
        strict = [m for m in spec["modes"] if m in rollout.ENFORCING]
        if not strict or rollout.effective(db, key, w["org"].id)[0] in rollout.ENFORCING:
            continue
        out = rollout.request_change(db, w["p1"], key, w["org"].id, strict[-1], "Guard test of the second person")
        assert out["state"] == "pending_confirmation", key
        with pytest.raises(ForbiddenException):
            rollout.confirm_change(db, w["p1"], out["change"]["id"], approve=True, reason=None)
        assert rollout.effective(db, key, w["org"].id)[0] not in rollout.ENFORCING, key


def test_226_a_policy_approval_cannot_be_forged_or_reversed_twice(w, client_for):
    eid = _ready_company(w, client_for(w["admin"]))
    act = w["db"].query(EntityTaxActivation).filter_by(seller_entity_id=eid).first()
    assert client_for(w["tta"]).post(f"{SA}/by-policy/{act.id}/reverse", json={"reason": WHY}).status_code == 404
    assert client_for(w["admin"]).post(f"{SA}/by-policy/{act.id}/reverse", json={"reason": WHY}).status_code == 403
