"""R2-5: tenant screens' API: onboarding status (fresh Stripe fetch) and reconciliation mismatches.
Organization scoped; Org Admin / billing admin only; nothing moves money."""
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_current_user
from app.database import Base, get_db
from app.modules.auth.models import User, UserRole
from app.modules.billing.models import (
    IntegrationConnectionStatus, IntegrationEnvironment, Payment, PaymentAllocation, StripeConnectedAccount,
)
from app.modules.billing.routers.stripe_account_link_router import get_account_client, router
from app.modules.billing.stripe_reconciliation_models import StripePayoutRecon
from tests.conftest import make_customer, make_invoice, make_organization, make_payment
from tests.fixtures.stripe_fake_client import FakeStripeAccountClient


@pytest.fixture()
def world():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    out = {"db": db, "fake": FakeStripeAccountClient()}
    for tag in ("A", "B"):
        org = make_organization(db, code=f"R25{tag}", name=f"Org {tag}")
        u = User(email=f"{tag.lower()}@r25.example", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id,
                 first_name=tag, last_name="X", is_active=True, is_verified=True)
        db.add(u)
        db.add(StripeConnectedAccount(organization_id=org.id, environment=IntegrationEnvironment.TEST,
                                      connected_account_id=f"acct_{tag}", status=IntegrationConnectionStatus.ACTIVE,
                                      charges_enabled=True, payouts_enabled=True, details_submitted=True))
        cust = make_customer(db, org.id, code=f"C{tag}")
        pay = make_payment(db, org.id, cust.id, amount="50.00", currency="GBP", payment_number=f"P-{tag}")
        inv = make_invoice(db, org.id, cust.id, invoice_number=f"INV-{tag}-1", currency="GBP")
        db.add(PaymentAllocation(organization_id=org.id, payment_id=pay.id, invoice_id=inv.id, amount=Decimal("50.00")))
        db.add(StripePayoutRecon(
            organization_id=org.id, connected_account_id=f"acct_{tag}", payout_id=f"po_{tag}", currency="GBP",
            payout_amount=Decimal("49.00"), payout_status="paid", txn_count=1, gross_amount=Decimal("51.00"),
            fee_amount=Decimal("0"), net_amount=Decimal("51.00"), matched_payments=1, state="MISMATCH",
            mismatches=[{"code": "AMOUNT_MISMATCH", "balance_transaction_id": "txn_1", "payment_id": pay.id,
                         "billing_amount": "50.00", "stripe_amount": "51.00"}],
            reconciled_at=datetime.now(timezone.utc)))
        db.add(StripePayoutRecon(
            organization_id=org.id, connected_account_id=f"acct_{tag}", payout_id=f"po_ok_{tag}", currency="GBP",
            payout_amount=Decimal("10.00"), payout_status="paid", state="MATCHED", mismatches=[],
            reconciled_at=datetime.now(timezone.utc)))
        db.commit()
        out[tag] = {"user": u, "org": org, "invoice": inv, "payment": pay}
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: out["A"]["user"]
    app.dependency_overrides[get_account_client] = lambda: out["fake"]
    out["api"] = TestClient(app, raise_server_exceptions=False)
    out["app"] = app
    return out


def as_user(w, tag):
    w["app"].dependency_overrides[get_current_user] = lambda: w[tag]["user"]


def test_mismatches_list_has_only_mismatches_with_invoice_links_and_amounts(world):
    r = world["api"].get("/stripe/connect/reconciliation/mismatches")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1 and body["items"][0]["payout_id"] == "po_A"
    m = body["items"][0]["mismatches"][0]
    assert m["code"] == "AMOUNT_MISMATCH" and m["billing_amount"] == "50.00" and m["stripe_amount"] == "51.00"
    assert m["invoices"] == [{"invoice_id": world["A"]["invoice"].id, "invoice_number": "INV-A-1"}]
    assert "po_ok_A" not in r.text


def test_organization_b_cannot_see_organization_a_payouts_mismatches_or_invoices(world):
    as_user(world, "B")
    r = world["api"].get("/stripe/connect/reconciliation/mismatches")
    text = r.text
    assert r.json()["count"] == 1 and r.json()["items"][0]["payout_id"] == "po_B"
    assert "po_A" not in text and "INV-A-1" not in text and "acct_A" not in text
    assert "po_A" not in world["api"].get("/stripe/connect/reconciliation").text


def test_invoice_links_never_cross_organizations(world):
    """A mismatch of org B that (corruptly) names org A's payment must not reveal org A's invoice."""
    row = world["db"].query(StripePayoutRecon).filter_by(payout_id="po_B").one()
    row.mismatches = [{"code": "AMOUNT_MISMATCH", "payment_id": world["A"]["payment"].id}]
    world["db"].commit()
    as_user(world, "B")
    item = world["api"].get("/stripe/connect/reconciliation/mismatches").json()["items"][0]
    assert item["mismatches"][0]["invoices"] == []


def test_onboarding_status_is_not_connected_without_a_row_and_calls_no_stripe(world):
    world["db"].query(StripeConnectedAccount).filter_by(organization_id=world["A"]["org"].id).delete()
    world["db"].commit()
    world["fake"].retrieve_account = lambda *_: (_ for _ in ()).throw(AssertionError("no Stripe call expected"))
    assert world["api"].post("/stripe/connect/account-link/status").json()["state"] == "NOT_CONNECTED"


@pytest.mark.parametrize("acct,state,missing", [
    ({"details_submitted": False, "requirements": {"currently_due": ["external_account", "tos_acceptance.date"]}},
     "ONBOARDING_INCOMPLETE", ["external_account", "tos_acceptance.date"]),
    ({"details_submitted": True, "requirements": {"currently_due": ["individual.id_number"], "past_due": ["individual.id_number"]}},
     "ACTION_REQUIRED", ["individual.id_number"]),
    ({"details_submitted": True, "charges_enabled": False, "payouts_enabled": False,
      "requirements": {"currently_due": [], "disabled_reason": "rejected.fraud"}}, "RESTRICTED", []),
    ({"details_submitted": True, "charges_enabled": True, "payouts_enabled": True, "requirements": {"currently_due": []}},
     "COMPLETE", []),
])
def test_onboarding_status_comes_from_a_fresh_stripe_fetch(world, acct, state, missing):
    world["fake"].accounts["acct_A"] = {"id": "acct_A", **acct}
    body = world["api"].post("/stripe/connect/account-link/status").json()
    assert body["state"] == state and body["missing"] == missing
    row = world["db"].query(StripeConnectedAccount).filter_by(organization_id=world["A"]["org"].id).one()
    assert row.status != IntegrationConnectionStatus.ACTIVE or state == "COMPLETE"      # the local row follows Stripe


def test_onboarding_status_only_reads_the_callers_own_account(world):
    world["fake"].accounts["acct_A"] = {"id": "acct_A", "details_submitted": False, "requirements": {"currently_due": ["x"]}}
    world["fake"].accounts["acct_B"] = {"id": "acct_B", "details_submitted": True, "charges_enabled": True,
                                        "payouts_enabled": True, "requirements": {"currently_due": []}}
    as_user(world, "B")
    body = world["api"].post("/stripe/connect/account-link/status").json()
    assert body["state"] == "COMPLETE" and body["connected_account_id"] == "acct_B"
    as_user(world, "A")
    assert world["api"].post("/stripe/connect/account-link/status").json()["connected_account_id"] == "acct_A"


def test_only_billing_admins_reach_these_routes(world):
    cust = User(email="v@r25.example", hashed_password="x", role=UserRole.AUDITOR, organization_id=world["A"]["org"].id,
                first_name="V", last_name="X", is_active=True, is_verified=True)
    world["db"].add(cust)
    world["db"].commit()
    world["app"].dependency_overrides[get_current_user] = lambda: cust
    assert world["api"].get("/stripe/connect/reconciliation/mismatches").status_code == 403
    assert world["api"].post("/stripe/connect/account-link/status").status_code == 403


# ── the overview: never "no mismatches" when nothing was checked (23 Dec 2026) ───────────────────────────────
OVERVIEW = "/stripe/connect/reconciliation/overview"


def test_overview_says_not_connected_without_a_stripe_account(world):
    world["db"].query(StripeConnectedAccount).filter_by(organization_id=world["A"]["org"].id).delete()
    world["db"].commit()
    body = world["api"].get(OVERVIEW).json()
    assert body["state"] == "NOT_CONNECTED" and body["connected"] is False


def test_overview_connected_with_a_payment_but_no_stored_payout_is_not_run(world):
    world["db"].query(StripePayoutRecon).filter_by(organization_id=world["A"]["org"].id).delete()
    world["db"].query(Payment).filter_by(organization_id=world["A"]["org"].id).update({"gateway_charge_id": "ch_1"})
    world["db"].commit()
    assert world["api"].get(OVERVIEW).json()["state"] == "NOT_RUN"


def test_overview_connected_with_no_card_payment_is_no_payouts_yet(world):
    world["db"].query(StripePayoutRecon).filter_by(organization_id=world["A"]["org"].id).delete()
    world["db"].query(Payment).filter_by(organization_id=world["A"]["org"].id).update({"gateway_charge_id": None, "stripe_payment_intent_id": None})
    world["db"].commit()
    assert world["api"].get(OVERVIEW).json()["state"] == "NO_PAYOUTS"


def test_overview_lists_payouts_with_expected_vs_actual_and_the_mismatch_detail(world):
    body = world["api"].get(OVERVIEW).json()
    assert body["state"] == "MISMATCHES" and body["checked"] == 2 and body["mismatch_count"] == 1
    assert body["last_checked_at"] and body["checked_up_to"]
    bad = next(p for p in body["payouts"] if p["payout_id"] == "po_A")
    assert (bad["expected"], bad["actual"], bad["difference"], bad["fees"]) == ("51.0000", "49.0000", "-2.0000", "0.0000") or \
        (Decimal(bad["expected"]), Decimal(bad["actual"]), Decimal(bad["difference"])) == (Decimal("51"), Decimal("49"), Decimal("-2"))
    assert bad["mismatches"][0]["invoices"] == [{"invoice_id": world["A"]["invoice"].id, "invoice_number": "INV-A-1"}]
    good = next(p for p in body["payouts"] if p["payout_id"] == "po_ok_A")
    assert good["state"] == "MATCHED" and good["mismatches"] == []


def test_overview_all_match_when_every_checked_payout_agrees(world):
    world["db"].query(StripePayoutRecon).filter_by(organization_id=world["A"]["org"].id, state="MISMATCH").delete()
    world["db"].commit()
    body = world["api"].get(OVERVIEW).json()
    assert body["state"] == "ALL_MATCH" and body["checked"] == 1 and body["mismatch_count"] == 0


def test_overview_date_filter_and_an_empty_range_is_not_all_match(world):
    body = world["api"].get(OVERVIEW, params={"from": "2099-01-01T00:00:00", "to": "2099-12-31T00:00:00"}).json()
    assert body["state"] == "NONE_IN_RANGE" and body["payouts"] == []
    assert world["api"].get(OVERVIEW, params={"from": "2000-01-01T00:00:00"}).json()["checked"] == 2


def test_overview_is_tenant_scoped_and_read_only(world):
    as_user(world, "B")
    text = world["api"].get(OVERVIEW).text
    assert "po_B" in text and "po_A" not in text and "po_ok_A" not in text and "INV-A-1" not in text and "acct_A" not in text
    assert world["api"].post(OVERVIEW).status_code == 405


def test_overview_is_refused_for_other_roles(world):
    cust = User(email="x@r25.example", hashed_password="x", role=UserRole.AUDITOR, organization_id=world["A"]["org"].id,
                first_name="B", last_name="X", is_active=True, is_verified=True)
    world["db"].add(cust)
    world["db"].commit()
    world["app"].dependency_overrides[get_current_user] = lambda: cust
    assert world["api"].get(OVERVIEW).status_code == 403
