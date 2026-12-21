"""Settings that used to be saved-but-ignored, now each one is saved, read by the logic, and visible in the
result: dunning, collections, subscriptions, pricing and quotations. Every default keeps the behaviour an
organization had before the setting existed."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.auth.models import User, UserRole
from app.modules.billing.models import (
    BillingPeriod, BillingSubscriptionStatus, CollectionsCase, CreditNote, DunningActionType, DunningCase,
    DunningLevel, Invoice, InvoiceItem, InvoiceStatus, PlanCategory, QuotationVersion, Refund, Subscription,
    SubscriptionPlan, SubscriptionEvent,
)
from app.modules.billing.services.collection_service import CollectionService
from app.modules.billing.services.dunning_service import DunningService
from app.modules.billing.services.pricing_service import PricingService
from app.modules.billing.services.quote_service import QuoteService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.services.subscription_service import SubscriptionService
from app.modules.billing.tasks.escalation_to_collections import _escalate_org_cases
from tests.conftest import (
    make_customer, make_invoice, make_organization, make_payment, make_subscription, make_subscription_plan,
)

TODAY = date.today()


def _save(db, org_id, **values):
    BillingConfigurationService(db).update_configuration(org_id, 1, **values)


def _overdue_invoice(db, org_id, cust_id, days, number):
    inv = make_invoice(db, org_id, cust_id, status=InvoiceStatus.OVERDUE, total_amount="500.00", invoice_number=number)
    inv.due_date = TODAY - timedelta(days=days)
    db.commit()
    return inv


# ── Dunning and escalation: the four Payment Settings fields drive the job and the levels ─────────────
def test_dunning_settings_gate_the_cases_and_the_levels(db_session):
    org = make_organization(db_session, code="DUNP")
    cust = make_customer(db_session, org.id)
    # Enable dunning, max attempts (levels used), interval (days overdue before dunning starts), escalation days
    _save(db_session, org.id, auto_dunning=True, dunning_level_count=2, dunning_wait_days=5, collections_wait_days=14,
          enable_escalation_to_collections=True, late_payment_fee_flat=Decimal("0"), late_payment_fee_percentage=Decimal("0"))
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    assert (config.auto_dunning, config.dunning_level_count, config.dunning_wait_days, config.collections_wait_days) == (True, 2, 5, 14)

    action = next(a for a in DunningActionType if "email" not in a.value.lower())
    for n, low, high in ((1, 1, 9), (2, 10, 29), (3, 30, None)):
        db_session.add(DunningLevel(organization_id=org.id, level_number=n, name=f"L{n}", min_days_overdue=low,
                                    max_days_overdue=high, action_type=action))
    early = _overdue_invoice(db_session, org.id, cust.id, 3, "EARLY")      # inside the 5-day interval: no case
    mid = _overdue_invoice(db_session, org.id, cust.id, 12, "MID")          # level 2 (the last of the 2 used)
    old = _overdue_invoice(db_session, org.id, cust.id, 40, "OLD")          # would be level 3: beyond max attempts

    results = {r["invoice_number"]: r for r in DunningService(db_session).process_dunning(org.id)}
    assert "EARLY" not in results
    assert results["MID"]["current_level"] == 2
    assert "OLD" not in results                       # level 3 is beyond max attempts: no further reminder

    # Escalation days: MID (12 days) stays in dunning, OLD (40 days) goes to collections.
    assert _escalate_org_cases(db_session, org.id, config.collections_wait_days) == 1
    assert db_session.query(CollectionsCase).filter_by(invoice_id=old.id).count() == 1
    assert db_session.query(CollectionsCase).filter_by(invoice_id=mid.id).count() == 0


# ── Collections ────────────────────────────────────────────────────────────────────────────────────
def _collections_setup(db, code):
    org = make_organization(db, code=code)
    cust = make_customer(db, org.id)
    inv = _overdue_invoice(db, org.id, cust.id, 40, f"COL-{code}")
    return org, cust, inv


def test_collections_defaults_keep_current_behaviour(db_session):
    org, cust, inv = _collections_setup(db_session, "COLD")
    case = CollectionService(db_session).open_case(org.id, cust.id, inv.id, "C-1", 1)
    assert case.assigned_to is None and case.priority.value == "normal"


def test_collections_can_be_turned_off(db_session):
    org, cust, inv = _collections_setup(db_session, "COLOFF")
    _save(db_session, org.id, payment_extra_settings={"enable_collections": False})
    with pytest.raises(BadRequestException, match="Collections is turned off"):
        CollectionService(db_session).open_case(org.id, cust.id, inv.id, "C-1", 1)
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    from app.modules.billing.services import org_settings
    assert org_settings.collections_enabled(config) is False        # the escalation job reads the same switch


def test_default_priority_and_auto_assign(db_session):
    org, cust, inv = _collections_setup(db_session, "COLAUTO")
    first = User(email="a@x.test", hashed_password="x", role=UserRole.BILLING_ADMIN, organization_id=org.id,
                 first_name="A", last_name="A", is_active=True)
    second = User(email="b@x.test", hashed_password="x", role=UserRole.BILLING_ADMIN, organization_id=org.id,
                  first_name="B", last_name="B", is_active=True)
    db_session.add_all([first, second])
    db_session.commit()
    _save(db_session, org.id, payment_extra_settings={"collections_auto_assign": True, "default_collection_priority": "urgent"})
    svc = CollectionService(db_session)
    one = svc.open_case(org.id, cust.id, inv.id, "C-1", 1)
    assert one.priority.value == "urgent" and one.assigned_to == first.id

    inv2 = _overdue_invoice(db_session, org.id, cust.id, 50, "COL-2")
    two = svc.open_case(org.id, cust.id, inv2.id, "C-2", 1)
    assert two.assigned_to == second.id          # the lighter workload gets the next case
    inv3 = _overdue_invoice(db_session, org.id, cust.id, 60, "COL-3")
    explicit = svc.open_case(org.id, cust.id, inv3.id, "C-3", 1, assigned_to=first.id, priority="low")
    assert explicit.assigned_to == first.id and explicit.priority.value == "low"   # what the user chose wins


def test_invalid_collection_settings_are_rejected(db_session):
    org = make_organization(db_session, code="COLBAD")
    with pytest.raises(BadRequestException, match="priority"):
        _save(db_session, org.id, payment_extra_settings={"default_collection_priority": "whenever"})


# ── Subscriptions ──────────────────────────────────────────────────────────────────────────────────
def _plan(db, org_id, price="120.00", code="P1"):
    plan = SubscriptionPlan(organization_id=org_id, plan_code=code, plan_name=code, category=list(PlanCategory)[0],
                            billing_period=BillingPeriod.MONTHLY, unit_price=Decimal(price))
    db.add(plan)
    db.commit()
    return plan


def test_grace_period_delays_marking_a_subscription_past_due(db_session):
    org = make_organization(db_session, code="GRACES")
    cust = make_customer(db_session, org.id)
    _save(db_session, org.id, auto_suspend_enabled=True, dunning_wait_days=1, grace_period_days=10,
          late_payment_fee_flat=Decimal("0"), late_payment_fee_percentage=Decimal("0"))
    action = next(a for a in DunningActionType if "email" not in a.value.lower())
    db_session.add(DunningLevel(organization_id=org.id, level_number=1, name="Final", min_days_overdue=1,
                                max_days_overdue=None, action_type=action))
    plan = make_subscription_plan(db_session, org.id)
    sub = make_subscription(db_session, org.id, cust.id, plan.id)
    inv = _overdue_invoice(db_session, org.id, cust.id, 4, "GR-1")

    DunningService(db_session).process_dunning(org.id)
    assert db_session.get(Subscription, sub.id).status == BillingSubscriptionStatus.ACTIVE      # inside the grace period

    inv.due_date = TODAY - timedelta(days=11)
    db_session.commit()
    DunningService(db_session).process_dunning(org.id)
    assert db_session.get(Subscription, sub.id).status == BillingSubscriptionStatus.PAST_DUE    # grace period over


def test_calendar_month_alignment_makes_a_short_first_term_billed_pro_rata(db_session):
    org = make_organization(db_session, code="ALIGN")
    cust = make_customer(db_session, org.id)
    plan = _plan(db_session, org.id, price="300.00")
    svc = SubscriptionService(db_session)

    anniversary = svc.create_subscription(org.id, 1, cust.id, plan.id, start_date=date(2026, 1, 16), subscription_number="A-1")
    assert anniversary.current_term_end == date(2026, 2, 16)                          # the default: anniversary

    _save(db_session, org.id, subscription_extra_settings={"billing_cycle_alignment": "calendar_month"})
    other = make_customer(db_session, org.id, code="ALIGNED", email="aligned@example.com")  # one subscription per customer and plan
    aligned = svc.create_subscription(org.id, 1, other.id, plan.id, start_date=date(2026, 1, 16), subscription_number="A-2")
    assert aligned.current_term_end == date(2026, 2, 1)                               # ends on the 1st

    aligned.next_billing_at = date(2026, 1, 16)
    db_session.commit()
    result = svc.generate_invoice(aligned.id, org.id, 1)
    invoice = db_session.get(Invoice, result["invoice_id"])
    assert invoice.total_amount == Decimal("154.84")                                  # 16 of 31 days of 300
    db_session.refresh(aligned)
    assert aligned.current_term_start == date(2026, 1, 16) and aligned.current_term_end == date(2026, 2, 1)
    assert svc._compute_next_billing_date(date(2026, 2, 1), BillingPeriod.MONTHLY, org.id) == date(2026, 3, 1)


def _billed_subscription(db, org, cust, plan, paid, number=None, amount="300.00"):
    """A subscription 10 days into a 30-day term whose invoice (300.00) was issued at the start of the term."""
    start = TODAY - timedelta(days=10)
    sub = make_subscription(db, org.id, cust.id, plan.id, unit_price=amount, next_billing_at=TODAY + timedelta(days=20),
                            subscription_number=number)
    sub.current_term_start, sub.current_term_end, sub.start_date = start, start + timedelta(days=30), start
    inv = Invoice(organization_id=org.id, customer_id=cust.id, subscription_id=sub.id, invoice_number=f"SUB-{sub.id}",
                  status=InvoiceStatus.PAID if paid else InvoiceStatus.SENT, issue_date=start, due_date=start,
                  currency="USD", subtotal=Decimal(amount), tax_amount=Decimal("0"), total_amount=Decimal(amount),
                  paid_amount=Decimal(amount) if paid else Decimal("0"), balance_due=Decimal("0") if paid else Decimal(amount))
    db.add(inv)
    db.commit()
    if paid:
        pay = make_payment(db, org.id, cust.id, amount=amount, payment_number=f"PAY-{sub.id}")
        pay.invoice_id = inv.id
        db.commit()
    return sub, inv


def test_cancel_without_the_settings_changes_nothing_money_wise(db_session):
    org = make_organization(db_session, code="CANOFF")
    cust = make_customer(db_session, org.id)
    sub, _ = _billed_subscription(db_session, org, cust, _plan(db_session, org.id), paid=True)
    SubscriptionService(db_session).cancel_subscription(sub.id, org.id, "no thanks", 1, at_period_end=False)
    assert db_session.query(CreditNote).count() == 0 and db_session.query(Refund).count() == 0


def _cancel(db, org, sub):
    SubscriptionService(db).cancel_subscription(sub.id, org.id, "no thanks", 1, at_period_end=False)


def test_prorate_on_cancel_issues_a_credit_note_for_the_unused_days(db_session):
    org = make_organization(db_session, code="PROCAN")
    cust = make_customer(db_session, org.id)
    sub, inv = _billed_subscription(db_session, org, cust, _plan(db_session, org.id), paid=False)
    _save(db_session, org.id, subscription_extra_settings={"prorate_on_cancel": True})
    _cancel(db_session, org, sub)
    note = db_session.query(CreditNote).one()
    assert note.total_amount == Decimal("200.00") and note.invoice_id == inv.id          # 20 of 30 days of 300
    assert note.status.value == "draft"                                                  # still goes through approval
    events = [e.event_type for e in db_session.query(SubscriptionEvent).filter_by(subscription_id=sub.id)]
    assert "cancellation_proration" in events


def test_auto_refund_on_cancel_creates_a_draft_refund_instead(db_session):
    org = make_organization(db_session, code="AUTOREF")
    cust = make_customer(db_session, org.id)
    sub, inv = _billed_subscription(db_session, org, cust, _plan(db_session, org.id), paid=True)
    _save(db_session, org.id, payment_extra_settings={"auto_refund_on_cancel": True},
          subscription_extra_settings={"prorate_on_cancel": True})
    _cancel(db_session, org, sub)
    refund = db_session.query(Refund).one()
    assert refund.amount == Decimal("200.00") and refund.invoice_id == inv.id and refund.status.value == "draft"
    assert db_session.query(CreditNote).count() == 0           # the refund replaces the credit, never both


def test_prorate_on_plan_change_bills_or_credits_the_difference(db_session):
    org = make_organization(db_session, code="PROCHG")
    cust = make_customer(db_session, org.id)
    cheap, dear = _plan(db_session, org.id, "300.00", "CHEAP"), _plan(db_session, org.id, "600.00", "DEAR")
    sub, inv = _billed_subscription(db_session, org, cust, cheap, paid=True)
    svc = SubscriptionService(db_session)

    svc.change_plan(sub.id, org.id, dear.id, 1)                              # setting off: nothing extra is billed
    assert db_session.query(Invoice).filter(Invoice.invoice_number.like("%ADJ%")).count() == 0

    _save(db_session, org.id, subscription_extra_settings={"prorate_on_change": True})
    # A customer can hold only one subscription to a plan, so each case has its own customer.
    cust2 = make_customer(db_session, org.id, code="SECOND", email="second@example.com")
    sub2, _ = _billed_subscription(db_session, org, cust2, cheap, paid=True, number="SUB-2")
    svc.change_plan(sub2.id, org.id, dear.id, 1)
    adjustment = db_session.query(Invoice).filter(Invoice.invoice_number.like("%ADJ%")).one()
    assert adjustment.total_amount == Decimal("200.00") and adjustment.status == InvoiceStatus.DRAFT   # new 400 left - old 200 unused

    cust3 = make_customer(db_session, org.id, code="THIRD", email="third@example.com")
    sub3, _ = _billed_subscription(db_session, org, cust3, dear, paid=True, number="SUB-3", amount="600.00")
    back = svc.change_plan(sub3.id, org.id, cheap.id, 1)                     # downgrade: the customer is credited
    note = db_session.query(CreditNote).one()
    assert note.total_amount == Decimal("200.00") and back.plan_id == cheap.id   # unused 400 of the old plan - 200 for the new one


def test_default_billing_period_for_new_subscription_plans(db_session):
    org = make_organization(db_session, code="DEFPER")
    svc = SubscriptionService(db_session)
    plan = svc.create_plan(org.id, 1, plan_code="X1", plan_name="X", category=list(PlanCategory)[0], billing_period=None,
                           unit_price=Decimal("5"))
    assert plan.billing_period == BillingPeriod.MONTHLY                          # unchanged default
    _save(db_session, org.id, subscription_extra_settings={"default_billing_period": "annual"})
    plan = svc.create_plan(org.id, 1, plan_code="X2", plan_name="X", category=list(PlanCategory)[0], billing_period=None,
                           unit_price=Decimal("5"))
    assert plan.billing_period == BillingPeriod.ANNUAL
    explicit = svc.create_plan(org.id, 1, plan_code="X3", plan_name="X", category=list(PlanCategory)[0],
                               billing_period=BillingPeriod.QUARTERLY, unit_price=Decimal("5"))
    assert explicit.billing_period == BillingPeriod.QUARTERLY


# ── Pricing ────────────────────────────────────────────────────────────────────────────────────────
def test_pricing_defaults_apply_to_new_plans_in_both_modules(db_session):
    org = make_organization(db_session, code="PRCDEF")
    _save(db_session, org.id, default_trial_days=14, default_billing_frequency=BillingPeriod.QUARTERLY)
    sub_plan = SubscriptionService(db_session).create_plan(
        org.id, 1, plan_code="T1", plan_name="T", category=list(PlanCategory)[0], billing_period=BillingPeriod.MONTHLY,
        trial_days=None, unit_price=Decimal("5"))
    assert sub_plan.trial_days == 14 and sub_plan.billing_period == BillingPeriod.MONTHLY      # explicit period kept
    sent = SubscriptionService(db_session).create_plan(
        org.id, 1, plan_code="T2", plan_name="T", category=list(PlanCategory)[0], billing_period=BillingPeriod.MONTHLY,
        trial_days=3, unit_price=Decimal("5"))
    assert sent.trial_days == 3                                                  # what the form sent wins

    from app.modules.billing.models import Product
    product = Product(organization_id=org.id, code="PR-1", name="P", currency="USD", default_price=Decimal("5"))
    db_session.add(product)
    db_session.commit()
    plan = PricingService(db_session).create_plan(org.id, 1, product_id=product.id, name="N", billing_period=None,
                                                  trial_days=None, effective_from=TODAY, unit_price=Decimal("5"))
    assert plan.billing_period == BillingPeriod.QUARTERLY and plan.trial_days == 14


def test_price_precision_rounds_unit_prices(db_session):
    org = make_organization(db_session, code="PRCPREC")
    from app.modules.billing.services.pricing_engine import PricingEngine, UNIT_PRICE_PLACES
    engine = PricingEngine(db_session)
    assert engine._price_places(org.id) == UNIT_PRICE_PLACES                      # default: the engine's 4 places
    _save(db_session, org.id, pricing_extra_settings={"price_precision": 2})
    assert engine._price_places(org.id) == Decimal("0.01")
    with pytest.raises(BadRequestException, match="Price precision"):
        _save(db_session, org.id, pricing_extra_settings={"price_precision": 9})


# ── Quotations ─────────────────────────────────────────────────────────────────────────────────────
def test_quotation_default_currency(db_session):
    org = make_organization(db_session, code="QCUR")
    cust = make_customer(db_session, org.id)
    cust.currency = None
    db_session.commit()
    svc = QuoteService(db_session)
    org_currency = BillingConfigurationService(db_session).get_default_currency(org.id)
    assert svc.create_quote(org.id, 1, cust.id).currency == org_currency            # unchanged default
    _save(db_session, org.id, quotation_extra_settings={"default_currency": "eur"})
    assert svc.create_quote(org.id, 1, cust.id).currency == "EUR"
    own = make_customer(db_session, org.id, code="C2", currency="GBP", email="g@x.test")
    assert svc.create_quote(org.id, 1, own.id).currency == "GBP"                    # the customer's own currency still wins
    with pytest.raises(BadRequestException, match="not a supported currency"):
        _save(db_session, org.id, quotation_extra_settings={"default_currency": "ZZZ"})


def test_quotation_version_history(db_session):
    org = make_organization(db_session, code="QVER")
    cust = make_customer(db_session, org.id)
    svc = QuoteService(db_session)
    quote = svc.create_quote(org.id, 1, cust.id, subject="First")
    svc.update_quote(quote.id, org.id, 1, subject="Second")
    assert db_session.query(QuotationVersion).count() == 0 and (quote.quote_version or 1) == 1   # off: nothing recorded

    _save(db_session, org.id, quotation_extra_settings={"version_history": True})
    svc.update_quote(quote.id, org.id, 1, subject="Third")
    svc.add_item(quote.id, org.id, description="Widget", quantity=2, unit_price=Decimal("50"))
    versions = svc.list_versions(quote.id, org.id)
    assert [v["version_number"] for v in versions] == [2, 1]
    assert versions[1]["snapshot"]["header"]["subject"] == "Second"               # the state before "Third"
    assert versions[0]["snapshot"]["header"]["subject"] == "Third" and versions[0]["snapshot"]["items"] == []
    db_session.refresh(quote)
    assert quote.quote_version == 3
