"""Items 51-67 of 28 December 2026, backend side.

* 67: approving or rejecting a tenant proposal needs a reason of at least 10 characters.
* 55/56: the staff list says who asked, who made the market, who can decide and what each gate says; staff only, read-only.
* 57: the tenant's Approvals page counts what is really waiting for Zoiko, and says when a request skipped the tenant check.
* 58: Set up a country counts the products and customers the chosen company bills, from the seller on its documents.
* 60: a Finance Approver cannot create billing documents and never decides their own work.
* 53/54: a staff member's display name, and whether their password was ever set.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from app.config import settings
from app.core.time_utils import utc_now_naive
from app.modules.auth.models import PlatformRole, SecurityActionPurpose, SecurityActionToken, UserPlatformRole, UserRole
from app.modules.billing.models import (
    CreditNote, CreditNoteStatus, InvoiceItem, Product, Quotation, QuoteStatus, Refund, RefundStatus, WriteOff, WriteOffStatus,
)
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import approval_fallback, tenant_approvals
from app.modules.tax.enums import EntityTaxRegime, TaxOperatingMode, TenantApprovalStatus, TransactionClass
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.models import EntityTaxActivation, EntityTaxRegistration
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.conftest import make_customer, make_invoice, make_organization
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_tax_phase3a_reports_access import _tenant_user
from tests.test_tax_phase3a_governed import build_world

T, SA = "/api/v1/tax", "/api/v1/super-admin/tenant-tax-approvals"
WHY = "checked against the registration"


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", "off")
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})


@pytest.fixture()
def w(db_session):
    w = build_world(db_session, org_code="STA")
    w["tta"] = make_super_admin(db_session, "approver@zoiko.example", PlatformRole.TENANT_TAX_APPROVER)
    w["admin"] = _tenant_user(db_session, w["org"], UserRole.ORG_ADMIN, "admin@sta.example")
    return w


def _activation(w, actor="maker", cls=TransactionClass.B2B_SERVICES):
    reg = w["db"].query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == w["org"].id).first()
    return TenantTaxService(w["db"]).propose_activation(
        w["org"].id, w[actor].id, seller_entity_id=w["entity"].id, jurisdiction_id=w["gb"].id, tax_type_id=w["vat"].id,
        transaction_class=cls, mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED, effective_from=date(2027, 1, 1),
        registration_id=reg.id)


def _regime(w):
    return TenantTaxService(w["db"]).request_regime(w["org"].id, w["maker"].id, w["entity"].id, EntityTaxRegime.LEGACY_MANUAL,
                                                    "pilot ended")


# ── 67: a reason on every decision ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("decision", ["approve", "reject"])
@pytest.mark.parametrize("body", [{}, {"reason": ""}, {"reason": "   ok     "}, {"reason": "too short"}])
def test_a_decision_without_a_real_reason_is_refused_and_changes_nothing(db_session, client_for, w, decision, body):
    act, change = _activation(w), _regime(w)
    for path, row in (("activations", act), ("regime-changes", change)):
        r = client_for(w["tta"]).post(f"{T}/{path}/{row.id}/{decision}", json=body)
        assert r.status_code == 400, r.text
        assert r.json()["message"] == f"A reason of at least 10 characters is required to {decision} this request."
        db_session.refresh(row)
        assert row.status == TenantApprovalStatus.PROPOSED and row.decision_reason is None and row.approved_by is None


def test_the_reason_is_asked_for_before_the_mfa_code(client_for, w, monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)
    r = client_for(w["tta"]).post(f"{T}/activations/{_activation(w).id}/approve", json={})
    assert r.status_code == 400 and "A reason of at least 10 characters" in r.json()["message"]


def test_the_reason_is_kept_on_the_record_and_in_the_platform_audit(db_session, client_for, w):
    act = _activation(w)
    assert client_for(w["tta"]).post(f"{T}/activations/{act.id}/approve", json={"reason": f"  {WHY} "}).status_code == 200
    db_session.refresh(act)
    assert act.decision_reason == WHY
    assert db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "tax_activation",
                                                     PlatformAuditLog.entity_id == act.id).one().reason == WHY


def test_an_older_approval_without_a_reason_stays_as_it_is(db_session, client_for, w):
    old = db_session.query(EntityTaxActivation).filter(EntityTaxActivation.status == TenantApprovalStatus.APPROVED,
                                                       EntityTaxActivation.transaction_class == TransactionClass.B2C_SERVICES).one()
    assert old.decision_reason is None
    act = _activation(w)
    assert client_for(w["tta"]).post(f"{T}/activations/{act.id}/approve", json={"reason": WHY}).status_code == 200
    db_session.refresh(old)
    assert old.decision_reason is None and old.status == TenantApprovalStatus.APPROVED


# ── 55 and 56: who asked, who can decide, the gates ─────────────────────────────────────────────────────────────

def _card(client, act):
    return next(i for i in client.get(SA).json()["items"] if i["kind"] == "activation" and i["id"] == act.id)


def test_the_card_names_the_proposer_the_market_people_and_who_can_decide(db_session, client_for, w):
    act = _activation(w, "admin")
    second = make_super_admin(db_session, "second@zoiko.example", PlatformRole.TENANT_TAX_APPROVER)
    gone = make_super_admin(db_session, "gone@zoiko.example", PlatformRole.TENANT_TAX_APPROVER)
    gone.is_active = False
    db_session.commit()
    card = _card(client_for(w["tta"]), act)
    assert card["proposed_by_label"] == "T U (admin@sta.example), Phase 3a Org org admin"
    assert w["reviewer"].email in card["market_people"]["drafted_by"]
    assert w["publisher"].email in card["market_people"]["published_by"]
    assert card["who_can_decide"] == {"role": "Tenant Tax Approver", "emails": ["approver@zoiko.example", "second@zoiko.example"]}
    assert card["can_decide"] is True
    # the list is what the server would really accept
    assert client_for(second).post(f"{T}/activations/{act.id}/approve", json={"reason": WHY}).status_code == 200


def test_an_approver_who_drafted_or_published_the_market_is_left_out_of_the_list(db_session, client_for, w):
    """The same people the server refuses: here the market's own drafter and publisher also hold the approver role."""
    act = _activation(w)
    for who in ("reviewer", "publisher"):
        db_session.add(UserPlatformRole(user_id=w[who].id, platform_role=PlatformRole.TENANT_TAX_APPROVER))
    db_session.commit()
    card = _card(client_for(w["tta"]), act)
    assert card["who_can_decide"]["emails"] == ["approver@zoiko.example"]
    for who in ("reviewer", "publisher"):
        card = _card(client_for(w[who]), act)
        assert card["can_decide"] is False and card["reason_if_not"].startswith("You authored or published this market")
        assert client_for(w[who]).post(f"{T}/activations/{act.id}/approve", json={"reason": WHY}).status_code == 403
    w["tta"].is_active = False
    db_session.commit()
    assert _card(client_for(w["reviewer"]), act)["who_can_decide"]["emails"] == []


@pytest.mark.parametrize("column", ["created_by_user_id", "maker_user_id", "checker_user_id", "publisher_user_id"])
def test_each_person_behind_the_market_is_refused(db_session, w, monkeypatch, column):
    from types import SimpleNamespace

    people = {"created_by_user_id": None, "maker_user_id": None, "checker_user_id": None, "publisher_user_id": None}
    monkeypatch.setattr(tenant_approvals, "current_availability", lambda *a: SimpleNamespace(**{**people, column: w["tta"].id}))
    assert tenant_approvals.market_conflict(db_session, "activation", _activation(w), w["tta"])


def test_the_gates_come_with_their_evidence(client_for, w):
    gates = _card(client_for(w["tta"]), _activation(w))["market_gate_details"]
    assert len(gates) == 7 and {g["status"] for g in gates.values()} <= {"PASSED", "NOT_APPLICABLE", "NOT_STARTED", "FAILED"}
    assert any(g["evidence_ref"] for g in gates.values())


def test_reading_the_list_changes_nothing_and_no_tenant_role_can_read_it(db_session, client_for, w):
    act = _activation(w)
    audits = db_session.query(PlatformAuditLog).count()
    assert client_for(w["tta"]).get(SA).status_code == 200
    db_session.refresh(act)
    assert act.status == TenantApprovalStatus.PROPOSED and db_session.query(PlatformAuditLog).count() == audits
    for who in ("admin", "maker", "checker"):
        assert client_for(w[who]).get(SA).status_code == 403, who
    # nothing about Zoiko's staff on the tenant's own screens
    for url in (f"{T}/activations", "/api/v1/approvals"):
        text = client_for(w["admin"]).get(url).text
        assert "zoiko.example" not in text and "who_can_decide" not in text and "market_people" not in text, url


# ── 57: what waits for Zoiko ────────────────────────────────────────────────────────────────────────────────────

def _waiting(client):
    r = client.get("/api/v1/approvals")
    assert r.status_code == 200, r.text
    return r.json()["waiting_for_zoiko"]


def test_the_count_is_what_really_waits_for_zoiko_in_this_organization(db_session, client_for, w):
    assert _waiting(client_for(w["checker"]))["count"] == 0
    act, change = _activation(w), _regime(w)
    other = make_organization(db_session, code="OTH", name="Other Org")
    stranger = _tenant_user(db_session, other, UserRole.ORG_ADMIN, "admin@oth.example")
    out = _waiting(client_for(w["checker"]))
    assert out["count"] == 2 == len(out["items"])
    assert {(i["type"], i["id"]) for i in out["items"]} == {("activation", act.id), ("regime_change", change.id)}
    assert _waiting(client_for(stranger)) == {"count": 0, "items": [], "link": out["link"]}
    client_for(w["tta"]).post(f"{T}/activations/{act.id}/approve", json={"reason": WHY})
    assert _waiting(client_for(w["checker"]))["count"] == 1


def test_an_activation_waiting_for_the_finance_approver_is_theirs_not_zoikos(client_for, w, monkeypatch):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"tax_activation.checker": "enforce"})
    act = _activation(w)
    assert act.tenant_check_state == "pending"
    body = client_for(w["checker"]).get("/api/v1/approvals").json()
    assert body["waiting_for_zoiko"]["count"] == 0
    assert [(i["type"], i["can_decide"]) for i in body["items"]] == [("activation", True)]
    assert client_for(w["checker"]).post(f"{T}/activations/{act.id}/check/approve", json={"reason": "checked and agreed"}).status_code == 200
    assert _waiting(client_for(w["checker"]))["count"] == 1


def _note(client, act):
    return next(i for i in client.get(f"{T}/activations").json()["items"] if i["id"] == act.id)["routing_note"]


def test_a_request_made_without_a_finance_approver_says_it_went_straight_to_zoiko(db_session, client_for, w, monkeypatch):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"tax_activation.checker": "enforce"})
    w["checker"].is_active = False
    db_session.commit()
    act = _activation(w)
    w["checker"].is_active = True                           # one is appointed later: the note is about the day it was asked
    db_session.commit()
    assert _note(client_for(w["admin"]), act) == approval_fallback.STRAIGHT_TO_ZOIKO
    assert _waiting(client_for(w["admin"]))["items"][0]["note"] == approval_fallback.STRAIGHT_TO_ZOIKO


def test_no_note_when_there_was_a_finance_approver(client_for, w):
    act = _activation(w)                                    # the check is off, but a Finance Approver exists
    assert _note(client_for(w["admin"]), act) is None


def test_older_requests_get_the_note_only_when_it_is_certain(db_session, w, monkeypatch):
    act = _activation(w)
    from app.modules.billing.models import BillingAuditLog

    db_session.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "EntityTaxActivation",
                                             BillingAuditLog.entity_id == act.id).delete()
    db_session.commit()                                     # as before this change: nothing recorded about the approver
    w["checker"].created_at = datetime(2020, 1, 1)
    db_session.commit()
    assert approval_fallback.routing_note(db_session, act) is None
    w["checker"].created_at = utc_now_naive() + timedelta(days=2)
    db_session.commit()
    assert approval_fallback.routing_note(db_session, act) == approval_fallback.STRAIGHT_TO_ZOIKO


# ── 58: this company's products and customers ───────────────────────────────────────────────────────────────────

@pytest.fixture()
def two(w):
    """The default company bills Indian work; a second, UK company has one invoice and one quotation of its own."""
    db = w["db"]
    uk = LegalEntityService(db).create_entity(w["org"].id, w["admin"].id, entity_code="UK9", legal_name="Fixture UK Ltd",
                                              country_code="GB", address_line1="1 High Street", city="London", postal_code="N1 1AA")
    w["uk"] = uk

    def add_product(code):
        p = Product(organization_id=w["org"].id, name=code, code=code, default_price=10)
        db.add(p)
        db.flush()
        return p

    def bill(customer, prod, seller, number, status=None):
        inv = make_invoice(db, w["org"].id, customer.id, invoice_number=number, **({"status": status} if status else {}))
        inv.seller_entity_id = seller
        db.add(InvoiceItem(organization_id=w["org"].id, invoice_id=inv.id, line_number=1, product_id=prod.id, description="x",
                           quantity=1, unit_price=Decimal("1"), total=Decimal("1")))
        return inv

    w["p_uk"], w["p_other"], w["p_none"] = add_product("UKP"), add_product("INP"), add_product("NEW")
    w["c_uk"] = make_customer(db, w["org"].id, code="CUK", email="uk@buyer.example")
    w["c_quote"] = make_customer(db, w["org"].id, code="CQT", email="q@buyer.example")
    w["c_other"] = make_customer(db, w["org"].id, code="CIN", email="in@buyer.example")
    bill(w["c_uk"], w["p_uk"], uk.id, "UK-1")
    bill(w["c_other"], w["p_other"], None, "IN-1")          # no seller recorded: the default company's
    w["bill"] = bill
    db.add(Quotation(organization_id=w["org"].id, customer_id=w["c_quote"].id, quote_number="Q-1", status=QuoteStatus.SENT,
                     valid_until=date(2027, 1, 1), currency="GBP", seller_entity_id=uk.id))
    db.commit()
    return w


def _steps(client, w, entity):
    r = client.get(f"{T}/country-setup/GB", params={"seller_entity_id": entity.id})
    assert r.status_code == 200, r.text
    return r.json()["steps"]


def test_the_steps_count_what_the_chosen_company_bills_and_list_the_rest_apart(client_for, two):
    s = _steps(client_for(two["admin"]), two, two["uk"])
    prods, custs = s["products"], s["customers"]
    assert (prods["total"], prods["missing"]) == (1, 1) and [p["product_id"] for p in prods["items"]] == [two["p_uk"].id]
    assert {c["customer_id"] for c in custs["items"]} == {two["c_uk"].id, two["c_quote"].id} and custs["total"] == 2
    apart = {p["product_id"]: p["billed_by"] for p in prods["others"]["items"]}
    assert apart[two["p_other"].id] == "other" and apart[two["p_none"].id] == "none"
    assert {c["customer_id"]: c["billed_by"] for c in custs["others"]["items"]}[two["c_other"].id] == "other"
    assert prods["done"] is False and custs["done"] is False


def test_documents_without_a_seller_belong_to_the_default_company(client_for, two):
    s = _steps(client_for(two["admin"]), two, two["entity"])
    assert two["p_other"].id in [p["product_id"] for p in s["products"]["items"]]
    assert two["c_other"].id in [c["customer_id"] for c in s["customers"]["items"]]
    assert two["p_uk"].id not in [p["product_id"] for p in s["products"]["items"]]


def test_a_cancelled_invoice_does_not_link_and_a_shared_product_counts_for_both(client_for, two):
    from app.modules.billing.models import InvoiceStatus

    two["bill"](two["c_other"], two["p_none"], two["uk"].id, "UK-X", InvoiceStatus.CANCELLED)
    two["bill"](two["c_uk"], two["p_other"], two["uk"].id, "UK-2")
    two["db"].commit()
    s = _steps(client_for(two["admin"]), two, two["uk"])
    ids = [p["product_id"] for p in s["products"]["items"]]
    assert two["p_none"].id not in ids and two["p_other"].id in ids
    assert two["c_other"].id not in [c["customer_id"] for c in s["customers"]["items"]]
    s = _steps(client_for(two["admin"]), two, two["entity"])
    assert two["p_other"].id in [p["product_id"] for p in s["products"]["items"]]


def test_a_company_that_has_billed_nothing_is_not_shown_as_finished(client_for, two):
    new = LegalEntityService(two["db"]).create_entity(two["org"].id, two["admin"].id, entity_code="UK8", legal_name="New UK Ltd",
                                                      country_code="GB", address_line1="2 High Street", city="Leeds", postal_code="L1 1AA")
    s = _steps(client_for(two["admin"]), two, new)
    assert s["products"]["total"] == 0 and s["products"]["missing"] == 0 and s["products"]["done"] is False
    assert s["products"]["others"]["missing"] >= 3
    # The customers step follows the country's customers (item 214): the fixture's UK ones are confirmed, whoever bills them.
    here = s["customers"]["here"]
    assert here["total"] > 0 and here["missing"] == 0 and s["customers"]["done"] is True


# ── 60: a Finance Approver makes nothing and never decides their own work ───────────────────────────────────────

def test_a_finance_approver_cannot_create_billing_documents(db_session, client_for, w):
    from app.modules.billing.models import Invoice

    before = db_session.query(Invoice).count()
    c = client_for(w["checker"])
    for url in ("/billing/invoices", "/billing/credit-notes", "/billing/quotations", "/billing/customers"):
        assert c.post(url, json={}).status_code == 403, url
    assert db_session.query(Invoice).count() == before


def test_the_page_names_the_approvers_and_the_last_decision_of_this_organization_only(db_session, client_for, w, monkeypatch):
    """Item 277: names, no emails; the Decided count is the length of the Decided list; nothing of another organization."""
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"tax_activation.checker": "enforce"})
    w["checker"].first_name, w["checker"].last_name = "Ravi", "Kumar"
    db_session.commit()
    act = _activation(w)
    body = client_for(w["admin"]).get("/api/v1/approvals").json()
    assert body["approver_situation"]["approvers"] == ["Ravi Kumar"]
    before = body["counts"]["decided"]
    assert client_for(w["checker"]).post(f"{T}/activations/{act.id}/check/approve", json={"reason": "checked and agreed"}).status_code == 200
    body = client_for(w["admin"]).get("/api/v1/approvals").json()
    listed = client_for(w["admin"]).get("/api/v1/approvals/history").json()["items"]
    assert body["counts"]["decided"] == len(listed) == before + 1
    assert body["last_decided"]["decided_by"] == "Ravi Kumar" and body["last_decided"]["title"] == listed[0]["title"]
    other = make_organization(db_session, code="OT2", name="Other Two")
    stranger = _tenant_user(db_session, other, UserRole.ORG_ADMIN, "admin@ot2.example")
    body = client_for(stranger).get("/api/v1/approvals").json()
    assert body["approver_situation"]["approvers"] == [] and body["last_decided"] is None and body["counts"]["decided"] == 0


def test_a_finance_approver_never_approves_or_rejects_what_they_made(db_session, client_for, w, monkeypatch):
    """Someone who made a request in another role and is a Finance Approver now is still its maker."""
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"tax_activation.checker": "enforce"})
    fa, org, cust = w["checker"], w["org"].id, w["customer"].id
    base = dict(organization_id=org, customer_id=cust, currency="GBP", reason="x", created_by=fa.id, is_active=True)
    cn = CreditNote(credit_note_number="CN-9", credit_note_type="adjustment", status=CreditNoteStatus.DRAFT, subtotal=Decimal("1"),
                    tax_amount=Decimal("0"), total_amount=Decimal("1"), remaining_amount=Decimal("1"), issue_date=date(2026, 12, 1), **base)
    rf = Refund(refund_number="RF-9", refund_type="manual_refund", refund_source="payment", refund_method="bank_transfer",
                status=RefundStatus.PENDING_APPROVAL, amount=Decimal("1"), **base)
    wo = WriteOff(write_off_number="WO-9", write_off_type="bad_debt", write_off_source="invoice",
                  status=WriteOffStatus.PENDING_APPROVAL, amount=Decimal("1"), **base)
    db_session.add_all([cn, rf, wo])
    db_session.commit()
    act = _activation(w, "checker")
    c = client_for(fa)
    items = {i["type"]: i for i in c.get("/api/v1/approvals").json()["items"]}
    for kind, row in (("credit_note", cn), ("refund", rf), ("write_off", wo), ("activation", act)):
        assert items[kind]["can_decide"] is False, kind
        for decision in ("approve", "reject"):
            r = c.post(f"/api/v1/approvals/{kind}/{row.id}/{decision}", json={"reason": "my own work"})
            assert r.status_code == 403, (kind, decision, r.text)
    for url in (f"/billing/credit-notes/{cn.id}/approve", f"/billing/refunds/{rf.id}/approve",
                f"/billing/write-offs/{wo.id}/approve", f"{T}/activations/{act.id}/check/approve"):
        assert c.post(url, json={"reason": "my own work"}).status_code == 403, url
    db_session.expire_all()
    assert (cn.status, rf.status, wo.status, act.status, act.tenant_check_state) == (
        CreditNoteStatus.DRAFT, RefundStatus.PENDING_APPROVAL, WriteOffStatus.PENDING_APPROVAL, TenantApprovalStatus.PROPOSED, "pending")


# ── 53 and 54: staff names and password state ───────────────────────────────────────────────────────────────────

STAFF = "/api/super-admin/staff-invites/staff"


@pytest.fixture()
def boss(db_session):
    return make_super_admin(db_session, "boss@zoiko.example", PlatformRole.PLATFORM_ADMINISTRATOR)


def test_setting_a_display_name_is_audited_and_never_changes_the_email(db_session, client_for, w, boss):
    target = w["tta"]
    r = client_for(boss).put(f"{STAFF}/{target.id}/display-name", json={"first_name": " Ines ", "last_name": "Okafor"})
    assert r.status_code == 200 and r.json() == {"id": target.id, "email": "approver@zoiko.example", "first_name": "Ines", "last_name": "Okafor"}
    db_session.refresh(target)
    assert (target.first_name, target.last_name, target.email) == ("Ines", "Okafor", "approver@zoiko.example")
    row = db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "User", PlatformAuditLog.entity_id == target.id).one()
    assert row.actor_id == boss.id and row.new_values == {"first_name": "Ines", "last_name": "Okafor"}


def test_a_display_name_is_only_for_staff_and_only_by_a_platform_administrator(client_for, w, boss):
    name = {"first_name": "Ines", "last_name": "Okafor"}
    assert client_for(boss).put(f"{STAFF}/{w['admin'].id}/display-name", json=name).status_code == 404
    assert client_for(boss).put(f"{STAFF}/{w['tta'].id}/display-name", json={**name, "last_name": "<b>1</b>"}).status_code == 400
    for who in ("tta", "admin"):
        assert client_for(w[who]).put(f"{STAFF}/{w['tta'].id}/display-name", json=name).status_code == 403


def test_the_staff_list_says_whether_a_password_was_ever_set(db_session, client_for, w, boss):
    new = make_super_admin(db_session, "new@zoiko.example", PlatformRole.AUDITOR)
    new.is_verified = False
    resetting = make_super_admin(db_session, "reset@zoiko.example", PlatformRole.AUDITOR)
    used = make_super_admin(db_session, "used@zoiko.example", PlatformRole.AUDITOR)
    now = utc_now_naive()
    for user, expires, used_at in ((resetting, now + timedelta(hours=1), None), (used, now + timedelta(hours=1), now),
                                   (boss, now - timedelta(hours=1), None)):
        db_session.add(SecurityActionToken(email=user.email, user_id=user.id, purpose=SecurityActionPurpose.RESET,
                                           token_hash=f"h{user.id}", expires_at=expires, used_at=used_at))
    db_session.commit()
    users = {u["email"]: u for u in client_for(boss).get("/api/super-admin/users", params={"limit": 100}).json()["users"]}
    state = {e: u["password_state"] for e, u in users.items()}
    assert (state["new@zoiko.example"], state["reset@zoiko.example"], state["used@zoiko.example"], state["boss@zoiko.example"]) == (
        "never_set", "reset_pending", "set", "set")
    assert state["admin@sta.example"] is None               # tenant accounts: not reported
