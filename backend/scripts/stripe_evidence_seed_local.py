"""Seed a THROWAWAY local database for the Stripe evidence dry run (T5, 22 Dec 2026).

Creates the tables and two synthetic tenants, each with a linked (test) connected account, one customer, an open invoice
and a cleared payment. Prints the ids the runner needs as JSON. Refuses any database that is not a local file or localhost.

    BILLING_DATABASE_URL=sqlite:///./evidence_run.sqlite3 ENVIRONMENT=development python scripts/stripe_evidence_seed_local.py

Synthetic data only. No key, no call to Stripe. Never point it at a shared or production database.
"""
import json
import os
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # run from anywhere

url = os.environ.get("BILLING_DATABASE_URL", "")
host = urlparse(url).hostname
if not (url.startswith("sqlite") or host in ("localhost", "127.0.0.1", "::1")):
    sys.exit("Refusing to seed: BILLING_DATABASE_URL must be a local SQLite file or localhost.")

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCustomer, IntegrationConnectionStatus, IntegrationEnvironment, Invoice, InvoiceStatus, Payment,
    PaymentGatewayType, PaymentStatus, PaymentType, StripeConnectedAccount,
)
from app.modules.organizations.models import Organization  # noqa: E402

Base.metadata.create_all(engine)
db = SessionLocal()
out = {}
for org_id, name, letter in ((1, "Evidence Tenant A", "A"), (2, "Evidence Tenant B", "B")):
    if db.query(Organization).filter_by(id=org_id).first():
        sys.exit("The database already has tenants; use a fresh file.")
    db.add(Organization(id=org_id, organization_name=name, organization_code=f"evidence-{letter.lower()}"))
    db.add(BillingCustomer(id=org_id, organization_id=org_id, customer_code=f"EV-{letter}", company_name=name,
                           display_name=name, currency="USD"))
    db.add(Invoice(id=org_id, organization_id=org_id, customer_id=org_id, invoice_number=f"EV-INV-{letter}",
                   status=InvoiceStatus.SENT, total_amount=Decimal("100.00"), balance_due=Decimal("100.00"),
                   paid_amount=Decimal("0"), currency="USD", issue_date=date.today(), due_date=date.today()))
    db.add(Payment(id=org_id, organization_id=org_id, customer_id=org_id, payment_number=f"EV-PAY-{letter}",
                   payment_type=PaymentType.INVOICE_PAYMENT, amount=Decimal("50.00"), currency="USD",
                   status=PaymentStatus.CLEARED, gateway=PaymentGatewayType.CREDIT_CARD,
                   stripe_payment_intent_id=f"pi_evidence_{letter.lower()}", gateway_charge_id=f"ch_evidence_{letter.lower()}",
                   payment_date=date.today()))
    db.add(StripeConnectedAccount(organization_id=org_id, environment=IntegrationEnvironment.TEST,
                                  connected_account_id=f"acct_evidence_{letter.lower()}", status=IntegrationConnectionStatus.ACTIVE,
                                  charges_enabled=True, payouts_enabled=True, details_submitted=True))
    out[letter] = {"organization_id": org_id, "account": f"acct_evidence_{letter.lower()}", "invoice_id": org_id,
                   "payment_intent": f"pi_evidence_{letter.lower()}", "charge": f"ch_evidence_{letter.lower()}"}
db.commit()
db.close()
print(json.dumps(out))
