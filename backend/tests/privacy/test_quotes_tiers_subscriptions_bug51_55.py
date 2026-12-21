"""BUG-51..55: price list currency, real document numbers, tier prices, auto-renewal, manual subscription invoices."""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modules.billing.models import (
    BillingPeriod, BillingSubscriptionStatus, Invoice, Payment, PaymentAllocation, Product, Quotation,
)
from app.modules.billing.schemas import (
    PlanTierCreate, PricingRuleTierCreate, QuotationListResponse, QuotationResponse, SubscriptionResponse,
)
from app.modules.billing.services.payment_service import PaymentService
from app.modules.billing.services.pricing_service import PriceListService
from app.modules.billing.services.quote_service import QuoteService
from app.modules.billing.services.subscription_service import SubscriptionService
from tests.conftest import make_customer, make_organization, make_subscription, make_subscription_plan


@pytest.fixture()
def world(db_session):
    org = make_organization(db_session, code="B5155", name="Bug Org")
    cust = make_customer(db_session, org.id, code="B5155C")
    plan = make_subscription_plan(db_session, org.id, code="B5155P")
    db_session.commit()
    return org, cust, plan


def _sub(db, world, **kw):
    org, cust, plan = world
    sub = make_subscription(db, org.id, cust.id, plan.id, **kw)
    db.commit()
    return sub


def _invoices(db, sub):
    return db.query(Invoice).filter(Invoice.subscription_id == sub.id).order_by(Invoice.id).all()


# -- BUG-51 -----------------------------------------------------------------

def test_price_list_item_uses_the_lists_currency(db_session, world):
    org, _, _ = world
    product = Product(organization_id=org.id, name="Monitor", code="MON", product_type="good", default_price=0, currency="INR")
    db_session.add(product)
    db_session.commit()
    svc = PriceListService(db_session)
    plist = svc.create(org.id, 1, name="L", code="L1", currency="INR", effective_from=date.today())
    item = svc.add_item(org.id, plist.id, 1, product_id=product.id, unit_price=Decimal("10"), currency=None)
    assert item.currency == "INR"


# -- BUG-52 -----------------------------------------------------------------

def test_quotation_carries_the_invoice_number_and_customer_name(db_session, world):
    org, cust, _ = world
    inv = Invoice(organization_id=org.id, customer_id=cust.id, invoice_number="INV-2026-00017",
                  issue_date=date.today(), due_date=date.today(), currency="INR")
    db_session.add(inv)
    db_session.flush()
    quote = Quotation(organization_id=org.id, customer_id=cust.id, quote_number="Q-1", currency="INR", converted_to_invoice_id=inv.id)
    db_session.add(quote)
    db_session.commit()
    svc = QuoteService(db_session)
    one = QuotationResponse.model_validate(svc.get_quote(quote.id, org.id))
    assert one.converted_to_invoice_number == "INV-2026-00017"
    assert one.customer_name == (cust.display_name or cust.company_name)
    page = QuotationListResponse.model_validate(svc.list_quotes(org.id))
    assert page.items[0].converted_to_invoice_number == "INV-2026-00017"


# -- BUG-53 -----------------------------------------------------------------

@pytest.mark.parametrize("schema", [PlanTierCreate, PricingRuleTierCreate])
@pytest.mark.parametrize("field", ["unit_price", "flat_fee"])
def test_negative_tier_amounts_are_refused(schema, field):
    with pytest.raises(ValidationError):
        schema(from_quantity=1000, to_quantity=10000, **{field: Decimal("-50000")})
    schema(from_quantity=1, **{field: Decimal("0")})


# -- BUG-54 -----------------------------------------------------------------

def test_auto_renew_follows_the_organization_unless_overridden(db_session, world, monkeypatch):
    sub = _sub(db_session, world)
    svc = SubscriptionService(db_session)
    assert svc.renewal_info(sub) == (True, "organization")
    monkeypatch.setattr(svc, "_subscription_settings", lambda _org: {"enable_auto_renewal": False})
    assert svc.renewal_info(sub) == (False, "organization")
    monkeypatch.setattr(svc, "_subscription_settings", lambda _org: {"enable_auto_renewal": True})
    sub.cancel_at_period_end = True
    assert svc.renewal_info(sub) == (False, "cancels_at_period_end")
    sub.cancel_at_period_end = False
    sub.plan.billing_period = BillingPeriod.ONE_TIME
    assert svc.renewal_info(sub) == (False, "one_time_plan")
    sub.status = BillingSubscriptionStatus.CANCELLED
    assert svc.renewal_info(sub) == (False, "status")


def test_subscription_response_without_renewal_info_is_unknown_not_no(db_session, world):
    assert SubscriptionResponse.model_validate(_sub(db_session, world)).auto_renew is None


# -- BUG-55 -----------------------------------------------------------------

def test_trial_subscription_can_be_invoiced_early_exactly_once(db_session, world):
    first_bill = date.today() + timedelta(days=1)
    sub = _sub(db_session, world, next_billing_at=first_bill)
    org = world[0]
    svc = SubscriptionService(db_session)
    preview = svc.manual_invoice_preview(sub)
    assert preview["can_generate"] and preview["early"] and preview["period_start"] == first_bill
    assert svc.generate_invoice(sub.id, org.id, 1, manual=True)["invoice_id"]

    again = svc.generate_invoice(sub.id, org.id, 1, manual=True)
    assert again["skipped"] and "already invoiced" in again["reason"]
    invoices = _invoices(db_session, sub)
    assert len(invoices) == 1 and invoices[0].issue_date == first_bill
    assert again["latest_invoice"]["invoice_number"] == invoices[0].invoice_number


def test_subscription_due_today_is_invoiced_and_preview_matches(db_session, world):
    sub = _sub(db_session, world, unit_price="200.00")
    svc = SubscriptionService(db_session)
    preview = svc.manual_invoice_preview(sub)
    svc.generate_invoice(sub.id, world[0].id, 1, manual=True)
    inv = _invoices(db_session, sub)[0]
    assert Decimal(str(preview["total"])) == inv.total_amount and preview["period_end"] == sub.current_term_end


def test_refused_manual_invoice_changes_nothing(db_session, world):
    """Pressing Generate Invoice on a subscription set to cancel must not cancel it there and then."""
    sub = _sub(db_session, world)
    sub.cancel_at_period_end = True
    db_session.commit()
    result = SubscriptionService(db_session).generate_invoice(sub.id, world[0].id, 1, manual=True)
    db_session.refresh(sub)
    assert result["skipped"] and "cancel" in result["reason"]
    assert sub.status == BillingSubscriptionStatus.ACTIVE and not _invoices(db_session, sub)


def test_due_subscriptions_accept_a_text_or_real_date(db_session, world):
    sub = _sub(db_session, world)
    svc = SubscriptionService(db_session)
    for day in (date.today(), date.today().isoformat()):
        assert [s.id for s in svc.list_due_for_billing(world[0].id, day)] == [sub.id]


def test_payments_can_be_limited_to_one_subscription(db_session, world):
    org, cust, _ = world
    sub = _sub(db_session, world)
    svc = SubscriptionService(db_session)
    inv_id = svc.generate_invoice(sub.id, org.id, 1)["invoice_id"]
    pays = [Payment(organization_id=org.id, customer_id=cust.id, payment_number=n, amount=Decimal("5"), currency="USD",
                    payment_date=date.today(), payment_type="manual") for n in ("P-SUB", "P-OTHER")]
    db_session.add_all(pays)
    db_session.flush()
    db_session.add(PaymentAllocation(organization_id=org.id, payment_id=pays[0].id, invoice_id=inv_id, amount=Decimal("5")))
    db_session.commit()
    listed = PaymentService(db_session).list_payments(org.id, subscription_id=sub.id)
    assert [p.payment_number for p in listed["items"]] == ["P-SUB"]
