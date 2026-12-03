"""P1-8: Stripe Account Links (one-time, org/seller bound) and payout + fee reconciliation. Fake Stripe client."""
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import pytest

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.billing.models import IntegrationConnectionStatus, StripeConnectedAccount
from app.modules.billing.services.stripe_account_link_service import StripeAccountLinkService
from app.modules.billing.stripe_reconciliation_models import StripeAccountLink
from app.modules.tax.legal_entity_service import LegalEntityService
from tests.conftest import make_customer, make_organization, make_payment
from tests.fixtures.stripe_fake_client import FakeStripeAccountClient

RET, REF = "https://app.example.com/billing/payments/stripe-connect", "https://app.example.com/refresh"


@pytest.fixture()
def world(db_session):
    db = db_session
    org = make_organization(db, code="ALK", name="Link Org")
    ent = LegalEntityService(db).ensure_default_entity(org.id)
    from app.modules.auth.models import User, UserRole
    u = User(email="a@alk.example", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id,
             first_name="A", last_name="B", is_active=True, is_verified=True)
    db.add(u)
    db.commit()
    fake = FakeStripeAccountClient()
    return dict(db=db, org=org, ent=ent, user=u, fake=fake, svc=StripeAccountLinkService(db, fake))


def state_of(url):
    return parse_qs(urlparse(url).query)["link_state"][0]


def start(w, **kw):
    out = w["svc"].start(kw.get("org", w["org"].id), kw.get("user", w["user"].id), kw.get("seller", w["ent"].id), RET, REF)
    return out, state_of(w["fake"].links[-1][1])


# ── Account Links ─────────────────────────────────────────────────────

def test_start_creates_the_account_and_a_hosted_link_bound_to_the_seller(world):
    out, nonce = start(world)
    assert out["url"].startswith("https://connect.stripe.test/") and out["expires_in"] == 600
    row = world["db"].query(StripeConnectedAccount).one()
    assert row.organization_id == world["org"].id and row.status == IntegrationConnectionStatus.PENDING_ONBOARDING
    (att,) = world["db"].query(StripeAccountLink).all()
    assert att.seller_entity_id == world["ent"].id and att.state_hash != nonce and nonce not in att.state_hash
    again, _ = start(world)                                          # regenerating reuses the account
    assert world["fake"].created == 1 and again["connected_account_id"] == out["connected_account_id"]


def test_return_url_alone_proves_nothing_status_comes_from_stripe(world):
    out, nonce = start(world)
    res = world["svc"].complete_return(world["org"].id, world["user"].id, nonce)
    assert res["status"].lower().startswith("onboarding") and res["charges_enabled"] is False
    assert res["requirements_currently_due"] == ["external_account"]
    _, nonce2 = start(world)
    world["fake"].complete_kyc(out["connected_account_id"])
    res = world["svc"].complete_return(world["org"].id, world["user"].id, nonce2)
    assert res["status"].lower() == "active" and res["payouts_enabled"] is True


def test_the_link_state_is_one_time(world):
    _, nonce = start(world)
    world["svc"].complete_return(world["org"].id, world["user"].id, nonce)
    with pytest.raises(BadRequestException):
        world["svc"].complete_return(world["org"].id, world["user"].id, nonce)


def test_wrong_user_org_expired_or_unknown_state_is_refused_and_a_mismatch_does_not_burn_it(world):
    _, nonce = start(world)
    other = make_organization(world["db"], code="ALK2", name="Other")
    for org_id, user_id in ((other.id, world["user"].id), (world["org"].id, world["user"].id + 99)):
        with pytest.raises(BadRequestException):
            world["svc"].complete_return(org_id, user_id, nonce)
    with pytest.raises(BadRequestException):
        world["svc"].complete_return(world["org"].id, world["user"].id, "unknown")
    assert world["svc"].complete_return(world["org"].id, world["user"].id, nonce)["seller_entity_id"] == world["ent"].id
    _, n2 = start(world)
    from datetime import datetime, timedelta, timezone
    world["db"].query(StripeAccountLink).filter(StripeAccountLink.consumed_at.is_(None)).update(
        {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)})
    world["db"].commit()
    with pytest.raises(BadRequestException):
        world["svc"].complete_return(world["org"].id, world["user"].id, n2)


def test_a_seller_of_another_organization_is_refused_and_urls_must_be_https(world):
    other = make_organization(world["db"], code="ALK3", name="Other")
    foreign = LegalEntityService(world["db"]).ensure_default_entity(other.id)
    with pytest.raises(NotFoundException):
        world["svc"].start(world["org"].id, world["user"].id, foreign.id, RET, REF)
    with pytest.raises(BadRequestException):
        world["svc"].start(world["org"].id, world["user"].id, world["ent"].id, "http://evil.example/x", REF)
    assert world["fake"].created == 0


def test_an_active_connection_is_not_relinked(world):
    out, nonce = start(world)
    world["fake"].complete_kyc(out["connected_account_id"])
    world["svc"].complete_return(world["org"].id, world["user"].id, nonce)
    with pytest.raises(BadRequestException):
        start(world)


# ── reconciliation ─────────────────────────────────────────────────────

def connect(w):
    out, nonce = start(w)
    w["fake"].complete_kyc(out["connected_account_id"])
    w["svc"].complete_return(w["org"].id, w["user"].id, nonce)


def pay(w, number, amount, fee, charge):
    p = make_payment(w["db"], w["org"].id, make_customer(w["db"], w["org"].id, code="C" + number).id, amount=amount,
                     currency="GBP", payment_number=number)
    p.gateway_charge_id, p.gateway_fee = charge, Decimal(fee)
    w["db"].commit()
    return p


def txn(i, src, amount, fee, cur="gbp", typ="charge"):
    return {"id": f"txn_{i}", "type": typ, "source": src, "amount": amount, "fee": fee, "net": amount - fee, "currency": cur}


def test_a_clean_payout_matches_gross_fee_and_net(world):
    connect(world)
    pay(world, "P1", "120.00", "3.00", "ch_1")
    world["fake"].payouts = [{"id": "po_1", "amount": 11700, "currency": "gbp", "status": "paid", "arrival_date": 1700000000}]
    world["fake"].txns["po_1"] = [txn(1, "ch_1", 12000, 300)]
    res = world["svc"].reconcile_payouts(world["org"].id)
    (p,) = res["payouts"]
    assert p["state"] == "MATCHED" and p["gross"] == "120.00" and p["fees"] == "3.00" and p["net"] == "117.00"
    assert p["matched_payments"] == 1 and res["by_currency"]["GBP"]["mismatched_payouts"] == 0


def test_every_difference_is_flagged_and_nothing_is_changed(world):
    connect(world)
    pay(world, "P1", "120.00", "3.00", "ch_1")
    pay(world, "P2", "50.00", "0", "ch_2")
    world["fake"].payouts = [{"id": "po_2", "amount": 20000, "currency": "gbp", "status": "paid", "arrival_date": None}]
    world["fake"].txns["po_2"] = [txn(1, "ch_1", 12000, 350), txn(2, "ch_2", 4900, 0), txn(3, "ch_x", 1000, 0),
                                  txn(4, "ch_1", 12000, 350)]
    from app.modules.billing.models import Payment
    before = sorted((p.payment_number, p.amount, p.gateway_fee) for p in world["db"].query(Payment).all())
    res = world["svc"].reconcile_payouts(world["org"].id)
    codes = sorted(m["code"] for m in res["payouts"][0]["mismatches"])
    assert res["payouts"][0]["state"] == "MISMATCH"
    assert codes == ["AMOUNT_MISMATCH", "DUPLICATE_SOURCE", "FEE_MISMATCH", "PAYMENT_NOT_FOUND", "PAYOUT_TOTAL_MISMATCH"]
    assert res["by_currency"]["GBP"]["mismatched_payouts"] == 1
    assert before == sorted((p.payment_number, p.amount, p.gateway_fee) for p in world["db"].query(Payment).all())


def test_rerun_is_idempotent_and_updates_in_place(world):
    connect(world)
    pay(world, "P1", "120.00", "3.00", "ch_1")
    world["fake"].payouts = [{"id": "po_1", "amount": 11700, "currency": "gbp", "status": "paid"}]
    world["fake"].txns["po_1"] = [txn(1, "ch_1", 12000, 300)]
    world["svc"].reconcile_payouts(world["org"].id)
    world["svc"].reconcile_payouts(world["org"].id)
    from app.modules.billing.stripe_reconciliation_models import StripePayoutRecon
    assert world["db"].query(StripePayoutRecon).count() == 1


def test_payments_of_another_organization_never_match(world):
    connect(world)
    other = make_organization(world["db"], code="ALK4", name="Other")
    cust = make_customer(world["db"], other.id, code="O1")
    p = make_payment(world["db"], other.id, cust.id, amount="120.00", currency="GBP", payment_number="OTHER")
    p.gateway_charge_id = "ch_1"
    world["db"].commit()
    world["fake"].payouts = [{"id": "po_1", "amount": 12000, "currency": "gbp", "status": "paid"}]
    world["fake"].txns["po_1"] = [txn(1, "ch_1", 12000, 0)]
    res = world["svc"].reconcile_payouts(world["org"].id)
    assert [m["code"] for m in res["payouts"][0]["mismatches"]] == ["PAYMENT_NOT_FOUND"]
    assert StripeAccountLinkService(world["db"]).summary(other.id)["payouts"] == []


def test_failed_payout_and_zero_decimal_currency(world):
    connect(world)
    world["fake"].payouts = [{"id": "po_f", "amount": 5000, "currency": "jpy", "status": "failed"}]
    world["fake"].txns["po_f"] = [txn(1, "ch_j", 5000, 0, cur="jpy")]
    res = world["svc"].reconcile_payouts(world["org"].id)
    codes = {m["code"] for m in res["payouts"][0]["mismatches"]}
    assert "PAYOUT_FAILED" in codes and res["payouts"][0]["payout_amount"] in ("5000", "5000.00")
    assert "PAYOUT_TOTAL_MISMATCH" not in codes


def test_reconciliation_needs_a_connected_account(world):
    with pytest.raises(NotFoundException):
        world["svc"].reconcile_payouts(world["org"].id)
