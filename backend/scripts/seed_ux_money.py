"""
scripts/seed_ux_money.py
------------------------
LOCAL-ONLY synthetic payments, refunds, disputes and subscriptions for the money-screens walk (16-17 Dec 2026).
REFUSES to run unless the database is local. Adds to the world built by seed_ux_review.py and is idempotent. Synthetic only:
gateway ids are fake ("dp_synthetic_*"), no real key, person or account; nothing here talks to Stripe.

Usage (from backend/, after seed_ux_review): BILLING_DATABASE_URL=sqlite:///./ux_review.sqlite3 python -m scripts.seed_ux_money
"""
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.seed_local_demo import ORG_NAME, assert_local_database_url, effective_database_url  # noqa: E402


def _once(db, model, **keys):
    return db.query(model).filter_by(**keys).first()


def main() -> None:
    url = assert_local_database_url(effective_database_url())
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.main  # noqa: F401
    from app.modules.auth.models import User
    from app.modules.billing.models import (
        BillingCustomer, BillingPeriod, BillingSubscriptionStatus, Dispute, DisputeStatus, Invoice, Payment, PaymentAllocation,
        PaymentStatus, PaymentType, PlanCategory, Refund, RefundSource, RefundStatus, RefundType, Subscription, SubscriptionPlan,
    )
    from app.modules.organizations.models import Organization

    db = sessionmaker(bind=create_engine(url), autoflush=False, expire_on_commit=False)()
    org = db.query(Organization).filter(Organization.organization_name == ORG_NAME).first()
    if org is None:
        raise SystemExit("Run scripts.seed_ux_review first: the demo organization does not exist.")
    oid = org.id
    maker = db.query(User).filter(User.organization_id == oid).order_by(User.id).first()
    custs = db.query(BillingCustomer).filter(BillingCustomer.organization_id == oid).order_by(BillingCustomer.id).all()
    if not custs:
        raise SystemExit("No customers in the demo organization.")
    today, made = date.today(), []

    # payments in every state
    pays = {}
    for n, (status, amount, ptype) in enumerate([
        (PaymentStatus.CLEARED, "250.00", PaymentType.MANUAL), (PaymentStatus.PENDING, "80.00", PaymentType.MANUAL),
        (PaymentStatus.PROCESSING, "42.50", PaymentType.INVOICE_PAYMENT), (PaymentStatus.FAILED, "99.00", PaymentType.INVOICE_PAYMENT),
        (PaymentStatus.REFUNDED, "60.00", PaymentType.MANUAL), (PaymentStatus.CLEARED, "1200.00", PaymentType.INVOICE_PAYMENT)], start=2):
        num = f"UXM-PAY-{n:04d}"
        p = _once(db, Payment, organization_id=oid, payment_number=num)
        if p is None:
            p = Payment(organization_id=oid, customer_id=custs[n % len(custs)].id, payment_number=num, payment_type=ptype,
                        status=status, amount=amount, net_amount=amount, currency="GBP", payment_date=today - timedelta(days=n))
            db.add(p)
            db.flush()
            made.append(num)
        pays[status] = p
    inv = db.query(Invoice).filter(Invoice.organization_id == oid, Invoice.status != "draft").first() if False else None
    db.commit()

    # refunds in every state
    cleared = pays[PaymentStatus.CLEARED]
    for n, (status, amount, rtype, extra) in enumerate([
        (RefundStatus.PENDING_APPROVAL, "25.00", RefundType.PARTIAL, {}), (RefundStatus.APPROVED, "30.00", RefundType.PARTIAL, {}),
        (RefundStatus.COMPLETED, "60.00", RefundType.FULL, {"completed_at": datetime.utcnow()}),
        (RefundStatus.REJECTED, "15.00", RefundType.PARTIAL, {}), (RefundStatus.FAILED, "10.00", RefundType.PARTIAL, {"failure_reason": "Synthetic gateway failure"}),
        (RefundStatus.CANCELLED, "5.00", RefundType.PARTIAL, {})], start=2):
        num = f"UXM-REF-{n:04d}"
        if _once(db, Refund, organization_id=oid, refund_number=num) is None:
            db.add(Refund(organization_id=oid, customer_id=cleared.customer_id, payment_id=cleared.id, refund_number=num, refund_type=rtype,
                          refund_source=RefundSource.PAYMENT, status=status, amount=amount, currency="GBP", reason=f"Synthetic {status.value} refund",
                          created_by=maker.id if maker else None, **extra))
            made.append(num)
    db.commit()

    # synthetic disputes (never a real gateway id)
    for n, status in enumerate([DisputeStatus.NEEDS_RESPONSE, DisputeStatus.UNDER_REVIEW, DisputeStatus.WON, DisputeStatus.LOST], start=1):
        gid = f"dp_synthetic_{n:04d}"
        if _once(db, Dispute, organization_id=oid, gateway_dispute_id=gid) is None:
            db.add(Dispute(organization_id=oid, payment_id=cleared.id, gateway_dispute_id=gid, amount="120.00", currency="GBP", status=status,
                           reason="fraudulent" if n % 2 else "product_not_received",
                           evidence_due_by=datetime.now(timezone.utc) + timedelta(days=7) if n == 1 else None))
            made.append(gid)
    db.commit()

    # plans and subscriptions in every state, one renewing tomorrow
    plan = _once(db, SubscriptionPlan, organization_id=oid, plan_code="UXM-ANNUAL")
    if plan is None:
        plan = SubscriptionPlan(organization_id=oid, plan_code="UXM-ANNUAL", plan_name="Annual plan (synthetic)", category=PlanCategory.SUBSCRIPTION,
                                billing_period=BillingPeriod.ANNUAL, unit_price="480.00")
        db.add(plan)
        db.flush()
        made.append("plan UXM-ANNUAL")
    for n, (status, ends, extra) in enumerate([
        (BillingSubscriptionStatus.ACTIVE, 1, {}), (BillingSubscriptionStatus.PAUSED, 20, {"paused_at": datetime.utcnow()}),
        (BillingSubscriptionStatus.PAST_DUE, 3, {}), (BillingSubscriptionStatus.CANCELLED, -5, {"cancelled_at": datetime.utcnow(), "cancellation_reason": "Synthetic"}),
        (BillingSubscriptionStatus.EXPIRED, -40, {}), (BillingSubscriptionStatus.ACTIVE, 200, {"trial_end_date": today + timedelta(days=10)})], start=2):
        num = f"UXM-SUB-{n:04d}"
        if _once(db, Subscription, organization_id=oid, subscription_number=num) is None:
            db.add(Subscription(organization_id=oid, customer_id=custs[n % len(custs)].id, plan_id=plan.id, subscription_number=num, status=status,
                                unit_price="40.00", quantity=1, start_date=today - timedelta(days=60), current_term_start=today - timedelta(days=30),
                                current_term_end=today + timedelta(days=ends), next_billing_at=today + timedelta(days=ends), currency="GBP",
                                is_active=status == BillingSubscriptionStatus.ACTIVE, **extra))
            made.append(num)
    db.commit()
    print("seeded:", ", ".join(made) or "nothing new")


if __name__ == "__main__":
    main()
