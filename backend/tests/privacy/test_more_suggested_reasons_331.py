"""Item 331: suggested reasons for voids, cancellations, roll-backs, plans, overrides, staff accounts and pausing a country."""
from datetime import date, datetime

import pytest

from app.core import smart_reason
from app.modules.auth.models import PlatformRole, UserRole
from app.modules.billing.models import BillingAuditLog, CreditNoteStatus, Refund, RefundSource, RefundStatus, RefundType
from app.modules.commercial.models import (
    CommercialOverride, CommercialPlan, CommercialPlanVersion, CommercialPlanVersionStatus, EntitlementDefinition,
)
from app.modules.tax import reason_help_more as more
from tests.privacy.test_suggested_reasons_328 import H, HELP, STAFF_HELP, ask, cn, said  # noqa: F401
from tests.test_fa_inbox import _credit_note, world  # noqa: F401
from tests.test_rollout_controls import _admin
from tests.test_tax_phase2_policy import registration, w as policy_w  # noqa: F401
from tests.test_tax_phase3b_packs import _user


def test_voiding_a_credit_note_names_the_note_only_and_the_audit_knows(cn, client_for):  # noqa: F811
    db, c = cn["db"], _credit_note(cn, status=CreditNoteStatus.ISSUED)
    cn["cust"].company_name = "Private Person"
    c.reason = "Private Person moved"
    admin = _user(db, "adm@cn331.example", UserRole.ORG_ADMIN, cn["org"].id)
    db.commit()
    client = client_for(admin)
    out = ask(client, action="void", type="credit_note", id=c.id)
    assert out["suggestion"].startswith("Void credit note CN-1: GBP 100.00") and out["suggestion"].endswith("Nothing is credited to the customer.")
    assert "Private" not in out["suggestion"]
    r = client.post(f"/api/v1/billing/credit-notes/{c.id}/void", json={"reason": out["suggestion"]}, headers={H: out["token"] + ".1"})
    if r.status_code == 404:
        r = client.post(f"/billing/credit-notes/{c.id}/void", json={"reason": out["suggestion"]}, headers={H: out["token"] + ".1"})
    assert r.status_code == 200, r.text
    db.refresh(c)
    assert c.voided_reason == out["suggestion"] and said(db, "CreditNote", c.id)["use"] == "suggested, used as-is"


def test_a_cancelled_refund_and_who_may_ask(cn, client_for):  # noqa: F811
    db = cn["db"]
    r = Refund(organization_id=cn["org"].id, customer_id=cn["cust"].id, refund_number="RF-1", refund_type=list(RefundType)[0], refund_source=list(RefundSource)[0],
               status=RefundStatus.DRAFT, amount=25, currency="GBP")
    db.add(r)
    admin, stranger = _user(db, "adm@rf331.example", UserRole.BILLING_ADMIN, cn["org"].id), _user(db, "x@rf331.example", UserRole.ORG_ADMIN, cn["other"].id if "other" in cn else None)
    db.commit()
    assert ask(client_for(admin), action="cancel", type="refund", id=r.id)["suggestion"] == "Cancel refund RF-1: GBP 25.00, still a draft. No money is sent back."
    assert client_for(cn["approver"]).get(HELP, params={"action": "cancel", "type": "refund", "id": r.id}).status_code == 403
    if stranger.organization_id:
        assert client_for(stranger).get(HELP, params={"action": "cancel", "type": "refund", "id": r.id}).status_code == 404
    assert client_for(admin).get(HELP, params={"action": "void", "type": "debit_note", "id": 1}).status_code == 403          # a Finance Approver's action


@pytest.fixture()
def sa(db_session):
    return _admin(db_session, "p331@zoiko.example")


def test_a_plan_version_says_its_price_and_what_changes(db_session, client_for, sa):
    p = CommercialPlan(plan_code="grow331", plan_name="Growth")
    db_session.add(p)
    db_session.flush()
    mk = lambda n, price, status, **k: CommercialPlanVersion(plan_id=p.id, version_number=n, plan_name="Growth", currency="GBP", price_amount=price, status=status, **k)  # noqa: E731
    v = mk(2, 49, CommercialPlanVersionStatus.DRAFT, max_users=10, effective_from=date(2027, 1, 1))
    db_session.add_all([mk(1, 45, CommercialPlanVersionStatus.PUBLISHED), v])
    db_session.commit()
    out = ask(client_for(sa), STAFF_HELP, action="submit", type="plan_version", id=v.id)
    assert out["suggestion"] == "Ready for approval: Growth version 2, GBP 49.00 (now GBP 45.00), 10 users, from 1 Jan 2027."


def test_an_override_at_every_step(db_session, client_for, sa):
    from tests.conftest import make_organization

    org = make_organization(db_session, code="OV331", name="Override Co")
    d = db_session.query(EntitlementDefinition).first()
    if d is None:
        col = lambda n: list(EntitlementDefinition.__table__.c[n].type.enum_class)[0] if hasattr(EntitlementDefinition.__table__.c[n].type, "enum_class") else None  # noqa: E731
        d = EntitlementDefinition(key="limits.test331", **{n: v for n in ("value_type", "risk_classification", "enforcement_type") if (v := col(n)) is not None})
        db_session.add(d)
        db_session.flush()
    o = CommercialOverride(organization_id=org.id, entitlement_definition_id=d.id, value=50, reason="typed words", expires_at=datetime(2027, 3, 1))
    db_session.add(o)
    db_session.commit()
    client, what = client_for(sa), f"{d.key} = 50 for Override Co, until 1 Mar 2027"
    assert ask(client, STAFF_HELP, action="submit", type="override", id=o.id)["suggestion"] == f"Ready for approval: {what}."
    assert ask(client, STAFF_HELP, action="revoke", type="override", id=o.id)["suggestion"].startswith(f"End the override {what}.")
    assert ask(client, STAFF_HELP, action="withdraw", type="override", id=o.id)["suggestion"].startswith(f"Take back the request for {what}.")
    r = client.get(STAFF_HELP, params={"action": "request", "type": "override", "id": [org.id, d.id]}).json()
    assert r["suggestion"] == f"Override Co needs its own value for {d.key} instead of the one in its plan."


def test_staff_accounts(db_session, client_for, sa):
    client = client_for(sa)
    leaver = _admin(db_session, "leaver@zoiko.example", PlatformRole.PLATFORM_SECURITY_ADMINISTRATOR if hasattr(PlatformRole, "PLATFORM_SECURITY_ADMINISTRATOR") else list(PlatformRole)[1])
    leaver.first_name, leaver.last_name, leaver.last_login_at = "Lee", "Ver", datetime(2026, 12, 3)
    db_session.commit()
    text = ask(client, STAFF_HELP, action="deactivate", type="staff", id=leaver.id)["suggestion"]
    assert text.startswith("Close the staff account of Lee Ver: ") and text.endswith("last signed in on 3 Dec 2026.") and "@" not in text
    text = client.get(STAFF_HELP, params={"action": "request", "type": "staff_invite", "platform_role": [r.value for r in list(PlatformRole)[:2]]}).json()["suggestion"]
    assert text.startswith("Joins Zoiko staff as ") and " and " in text
    assert client.get(STAFF_HELP, params={"action": "request", "type": "staff_invite", "platform_role": "owner_of_all"}).status_code == 400


def test_a_tenant_never_reaches_the_staff_texts_and_a_rejection_has_none(cn, client_for, sa):  # noqa: F811
    admin = _user(cn["db"], "adm@none331.example", UserRole.ORG_ADMIN, cn["org"].id)
    cn["db"].commit()
    for key in more.STAFF:
        action, kind = key.split(":")
        assert client_for(admin).get(STAFF_HELP, params={"action": action, "type": kind, "id": 1}).status_code == 403, key
    assert not [k for k in (*more.TENANT, *more.STAFF) if k.startswith(("reject", "decline"))]
    assert client_for(sa).get(STAFF_HELP, params={"action": "reject", "type": "override", "id": 1}).status_code == 422
    assert client_for(sa).get(STAFF_HELP, params={"action": "submit", "type": "override", "id": 999}).status_code == 404


def test_pausing_a_country_says_what_stops(policy_w, client_for):  # noqa: F811
    from tests.privacy import test_market_pause_any_country as mp

    client = client_for(policy_w["reviewer"])
    r = client.get(STAFF_HELP, params={"action": "request", "type": "market_pause", "flag": "GB", "mode": "pause"})
    assert mp and r.status_code == 200, r.text
    assert r.json()["suggestion"].startswith("Pause United Kingdom") or r.json()["suggestion"].startswith("Pause UK")
    assert r.json()["suggestion"].endswith("New invoices are held; issued ones don't change.")
    assert client.get(STAFF_HELP, params={"action": "approve", "type": "market_pause", "flag": "GB"}).status_code == 404       # nothing waits
    assert client.get(STAFF_HELP, params={"action": "request", "type": "market_pause", "flag": "GB", "mode": "delete"}).status_code == 400
