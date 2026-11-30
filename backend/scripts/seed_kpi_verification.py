"""
scripts/seed_kpi_verification.py
--------------------------------
Build a FRESH SQLite database with one organization covering every KPI
scenario, then cross-check that every surface reports the same numbers.

Scenarios: active and inactive customers; paid, sent (not yet due),
overdue and discounted invoices; a taxable quote converted to an invoice;
a usage meter; a subscription plan with a trial.

Usage (never point it at a real database -- it refuses to reuse a file):
    python -m scripts.seed_kpi_verification --db ./kpi_verification.sqlite3

Exit code 0 when every check agrees, 1 otherwise.
"""

import argparse
import os
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", default="kpi_verification.sqlite3", help="new SQLite file to create")
    args = parser.parse_args()
    db_path = Path(args.db).resolve()
    if db_path.exists():
        print(f"Refusing to overwrite existing file {db_path}; pass a new --db path.")
        return 2
    os.environ["BILLING_DATABASE_URL"] = f"sqlite:///{db_path}"
    os.environ.setdefault("ENVIRONMENT", "development")
    os.environ["DASHBOARD_KPI_CACHE_TTL_SECONDS"] = "0"

    from app.database import Base, SessionLocal, engine
    import app.main  # noqa: F401  (registers every model)

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        results = seed_and_check(db)
    finally:
        db.close()
    width = max(len(name) for name, *_ in results)
    failed = 0
    for name, ok, detail in results:
        failed += 0 if ok else 1
        print(f"{'OK  ' if ok else 'FAIL'} {name.ljust(width)}  {detail}")
    print(f"\nDatabase: {db_path}\n{len(results) - failed}/{len(results)} checks agree.")
    return 0 if failed == 0 else 1


def seed_and_check(db):
    from app.modules.auth.models import User, UserRole
    from app.modules.billing.models import (
        BillingSubscriptionStatus, CustomerStatus, Invoice, InvoiceItem, InvoiceStatus, Payment,
        PaymentStatus, PaymentType, PlanCategory, BillingPeriod, Product, ProductType, QuoteStatus,
        Subscription, SubscriptionPlan, TaxRate, TaxType,
    )
    from app.modules.billing.services.collection_service import CollectionService
    from app.modules.billing.services.customer_service import CustomerService
    from app.modules.billing.services.dashboard_service import BillingDashboardService
    from app.modules.billing.services.invoice_service import InvoiceService
    from app.modules.billing.services.metrics import BillingMetrics
    from app.modules.billing.services.product_service import ProductService
    from app.modules.billing.services.quote_service import QuoteService
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from app.modules.organizations.models import Organization

    today = date.today()
    org = Organization(organization_name="KPI Verification Org", organization_code="KPIVER", currency="INR")
    db.add(org)
    db.flush()
    db.add(User(email="kpi-admin@example.invalid", hashed_password="x", role=UserRole.ORG_ADMIN,
                organization_id=org.id, first_name="KPI", last_name="Admin", is_active=True, is_verified=True))
    config = BillingConfigurationService(db).get_configuration(org.id)
    config.base_currency = "INR"
    db.add(TaxRate(organization_id=org.id, name="GST 18%", code="GST18", jurisdiction="IN", rate=Decimal("18"),
                   tax_type=list(TaxType)[0], effective_from=today - timedelta(days=400), currency_code="INR",
                   is_default=True, is_active=True))
    db.commit()

    customers = CustomerService(db)
    tcs = customers.create_customer(org.id, 1, company_name="TCS", email="tcs@example.invalid", currency="INR")
    old = customers.create_customer(org.id, 1, company_name="Old Co", email="old@example.invalid", currency="INR")

    products = ProductService(db)
    support = products.create_product(org.id, 1, name="Annual Support", default_price=Decimal("1500"), currency="INR")
    products.create_product(org.id, 1, name="API calls", product_type=ProductType.USAGE, is_usage_billable=True,
                            default_price=Decimal("0.10"), currency="INR")

    def invoice(number, cust, status, total, *, paid=Decimal("0"), issue, due, discount=Decimal("0")):
        inv = Invoice(organization_id=org.id, customer_id=cust.id, invoice_number=number, status=status,
                      issue_date=issue, due_date=due, subtotal=total + discount, discount_amount=discount,
                      discount_percentage=(discount / (total + discount) * 100).quantize(Decimal("0.01")) if discount else 0,
                      total_amount=total, paid_amount=paid, balance_due=total - paid, currency="INR")
        db.add(inv)
        db.flush()
        db.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, product_id=support.id,
                           description="Annual Support", quantity=1, unit_price=total + discount,
                           discount_amount=discount, total=total))
        return inv

    invoice("KV-PAID", tcs, InvoiceStatus.PAID, Decimal("1630"), paid=Decimal("1630"),
            issue=today - timedelta(days=20), due=today - timedelta(days=5))
    db.add(Payment(organization_id=org.id, customer_id=tcs.id, payment_number="KV-PAY-1", payment_type=PaymentType.MANUAL,
                   status=PaymentStatus.CLEARED, amount=Decimal("1630"), net_amount=Decimal("1630"), currency="INR",
                   payment_date=today - timedelta(days=6)))
    invoice("KV-SENT-DISC", tcs, InvoiceStatus.SENT, Decimal("2400"), discount=Decimal("600"),
            issue=today - timedelta(days=3), due=today + timedelta(days=12))
    invoice("KV-OVERDUE", old, InvoiceStatus.SENT, Decimal("1770"),
            issue=today - timedelta(days=75), due=today - timedelta(days=45))
    db.commit()
    customers.deactivate_customer(old.id, org.id, 1)  # billed while active, inactive now

    quotes = QuoteService(db)
    quote = quotes.create_quote(org.id, 1, tcs.id, currency="INR")
    quotes.add_item(quote.id, org.id, product_id=support.id, description="Annual Support",
                    quantity=Decimal("2"), unit_price=Decimal("1500"), price_source="negotiated")
    quote = quotes.get_quote(quote.id, org.id)
    quote.status = QuoteStatus.SENT
    db.commit()
    quotes.accept_quote(quote.id, org.id, 1)
    converted = quotes.convert_to_invoice(quote.id, org.id, 1, "KV-FROM-QUOTE", today, today + timedelta(days=15))
    InvoiceService(db).finalize_invoice(converted.id, org.id, 1)
    converted = InvoiceService(db).repo.get_by_id(converted.id, org.id)

    plan = SubscriptionPlan(organization_id=org.id, plan_code="ABC", plan_name="abc", category=list(PlanCategory)[0],
                            billing_period=BillingPeriod.MONTHLY, unit_price=Decimal("1500"), trial_days=10)
    db.add(plan)
    db.flush()
    db.add(Subscription(organization_id=org.id, customer_id=tcs.id, plan_id=plan.id, subscription_number="KV-SUB-1",
                        status=BillingSubscriptionStatus.ACTIVE, unit_price=Decimal("1500"), quantity=1,
                        start_date=today, current_term_start=today, current_term_end=today + timedelta(days=30),
                        trial_end_date=today + timedelta(days=10), currency="INR"))
    db.commit()

    # ── cross-checks ──────────────────────────────────────────────────────
    expected_billed = Decimal("1630") + Decimal("2400") + Decimal("1770") + Decimal(str(converted.total_amount))
    expected_outstanding = Decimal("2400") + Decimal("1770") + Decimal(str(converted.balance_due))
    kpis = BillingDashboardService(db).get_kpis(org.id, use_cache=False)
    trend = BillingDashboardService(db).get_monthly_revenue(org.id)["monthly_revenue"]
    aging = CollectionService(db).get_aging_buckets(org.id)
    cust_kpi = customers.get_kpi_data(org.id)
    metrics = BillingMetrics(db, org.id)

    def close(a, b):
        return abs(Decimal(str(a)) - Decimal(str(b))) < Decimal("0.01")

    trend_sum = sum(p["revenue"] for p in trend)
    by_customer = sum(r["revenue"] for r in metrics.billed_by_customer())
    by_product = sum(r["revenue"] for r in metrics.billed_by_product())
    aging_sum = sum(b["amount"] for b in aging["buckets"])
    return [
        ("Total Revenue = expected billed", close(kpis["total_revenue"], expected_billed), f"{kpis['total_revenue']:.2f}"),
        ("Revenue Trend sum = Total Revenue", close(trend_sum, kpis["total_revenue"]), f"{trend_sum:.2f}"),
        ("Customer reports = Total Revenue", close(cust_kpi["total_revenue"], kpis["total_revenue"]), f"{cust_kpi['total_revenue']:.2f}"),
        ("Revenue by customer = Total Revenue", close(by_customer, kpis["total_revenue"]), f"{by_customer:.2f}"),
        ("Revenue by product = Total Revenue", close(by_product, kpis["total_revenue"]), f"{by_product:.2f}"),
        ("Collected = cleared payments", close(kpis["collections"], Decimal("1630")), f"{kpis['collections']:.2f}"),
        ("Outstanding = expected", close(kpis["outstanding_amount"], expected_outstanding), f"{kpis['outstanding_amount']:.2f}"),
        ("Aging buckets sum = Outstanding", close(aging_sum, kpis["outstanding_amount"]), f"{aging_sum:.2f}"),
        ("Not-yet-due balance in Current", aging["current"]["total"] >= 2400, f"{aging['current']['total']:.2f}"),
        ("Inactive customer's revenue kept", close(metrics.billed_revenue(customer_id=old.id), Decimal("1770")),
         f"{metrics.billed_revenue(customer_id=old.id):.2f}"),
        ("Quote tax carried to invoice", close(converted.tax_amount, quote.tax_amount) and Decimal(str(quote.tax_amount)) > 0,
         f"quote {quote.tax_amount} / invoice {converted.tax_amount}"),
        ("Usage meter counted once", ProductService(db).catalog_summary(org.id)["meters"]["active"] == 1, "1 meter"),
    ]


if __name__ == "__main__":
    sys.exit(main())
