"""
R3-20 e2e fixture (LOCAL throw-away database only). Run from backend/ with the SAME BILLING_DATABASE_URL as the server:

    python ../frontend/e2e/governed_fixture.py

Why: a governed invoice needs a seller entity in the GOVERNED regime, and the regime change can only be approved
after Zoiko has PUBLISHED a market (a multi-role, MFA-gated release chain that cannot be completed in a local seed).
So this script, after seed_local_demo.py:
  * switches the demo GB seller entity to GOVERNED directly in the scratch database (no guard is changed; the server
    code is untouched, only a row in a throw-away file);
  * adds draft invoice DEMO-GBP-0002 WITH a valid QUOTED tax quote (real context fingerprint and document hash), so it can be issued, and
  * draft invoice DEMO-NOFACT-0001 for a customer with NO tax address and no quote (blocked by a missing fact: it must
    appear in Exceptions).
It refuses any non-local database (the same check as the seed) and is idempotent.
"""
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from scripts.seed_local_demo import ORG_NAME, assert_local_database_url, effective_database_url  # noqa: E402


def main():
    url = assert_local_database_url(effective_database_url())
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.main  # noqa: F401  (all models)
    from app.modules.billing.models import BillingCustomer, Invoice, InvoiceItem, InvoiceStatus
    from app.modules.organizations.models import Organization
    from app.modules.tax.enums import EntityTaxRegime, RoundingMode, TaxOutcome, TaxQuoteStatus
    from app.modules.tax.models import SellerLegalEntity
    from app.modules.tax.quote_models import TaxQuote, TaxQuoteComponent, TaxQuoteLine
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    engine = create_engine(url)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    org = db.query(Organization).filter(Organization.organization_name == ORG_NAME).one()
    oid = org.id
    gb = db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == oid, SellerLegalEntity.is_default.is_(True)).one()
    gb.tax_regime = EntityTaxRegime.GOVERNED
    today, now = date.today(), datetime.utcnow()
    maker_id = db.query(Invoice).filter(Invoice.organization_id == oid).first().created_by

    def draft(number, customer, subtotal, tax):
        row = db.query(Invoice).filter(Invoice.organization_id == oid, Invoice.invoice_number == number).first()
        if row is not None:
            return row, False
        total = Decimal(subtotal) + Decimal(tax)
        row = Invoice(organization_id=oid, customer_id=customer.id, seller_entity_id=gb.id, invoice_number=number,
                      status=InvoiceStatus.DRAFT, issue_date=today, due_date=today + timedelta(days=30), tax_date=today,
                      subtotal=Decimal(subtotal), tax_amount=Decimal(tax), total_amount=total, paid_amount=Decimal("0"),
                      balance_due=total, currency="GBP", created_by=maker_id)
        db.add(row)
        db.flush()
        db.add(InvoiceItem(organization_id=oid, invoice_id=row.id, line_number=1, description="E2E demo line",
                           quantity=Decimal("1"), unit_price=Decimal(subtotal), total=Decimal(subtotal),
                           tax_percentage=Decimal("0")))
        db.flush()
        return row, True

    cust = db.query(BillingCustomer).filter(BillingCustomer.organization_id == oid, BillingCustomer.customer_code == "DEMO-GB").one()
    inv, new = draft("DEMO-GBP-0002", cust, "200.00", "40.00")
    if new:
        item = db.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id).first()
        db.commit()                                              # a quote's fingerprint fields are immutable: compute them first
        from app.modules.tax.determination_service import TaxDeterminationService
        with sessionmaker(bind=engine)() as fresh:               # the real ones, computed from the committed rows
            fingerprint, doc_hash = TaxDeterminationService(fresh).current_fingerprints(oid, "invoice", inv.id)
        gb_jur = db.query(TaxJurisdiction).filter(TaxJurisdiction.code == "GB").first()
        vat = db.query(TaxTypeDefinition).filter(TaxTypeDefinition.code == "VAT").first()
        q = TaxQuote(organization_id=oid, document_type="invoice", document_id=inv.id, seller_entity_id=gb.id,
                     status=TaxQuoteStatus.QUOTED, currency="GBP", currency_decimals=2, rounding_mode=RoundingMode.HALF_UP, tax_date=today,
                     pricing_mode="exclusive", context_fingerprint=fingerprint, document_hash=doc_hash,
                     request_hash="e2e0" * 16, subtotal=Decimal("200.00"), discount_amount=Decimal("0"),
                     tax_amount=Decimal("40.00"), total_amount=Decimal("240.00"), created_by=maker_id, created_at=now)
        db.add(q)
        db.flush()
        ln = TaxQuoteLine(organization_id=oid, tax_quote_id=q.id, document_line_id=item.id, line_number=1,
                          outcome=TaxOutcome.STANDARD, explanation_code="E2E_FIXTURE", is_tax_inclusive=False,
                          quantity=Decimal("1"), gross_unrounded=Decimal("200"), line_discount_unrounded=Decimal("0"),
                          document_discount_unrounded=Decimal("0"), taxable_base_unrounded=Decimal("200"),
                          tax_unrounded=Decimal("40"), effective_rate=Decimal("20"), taxable_base=Decimal("200.00"),
                          tax_amount=Decimal("40.00"), line_total=Decimal("240.00"))
        db.add(ln)
        db.flush()
        db.add(TaxQuoteComponent(organization_id=oid, tax_quote_id=q.id, tax_quote_line_id=ln.id, component_code="GB-VAT",
                                 label="UK VAT", jurisdiction_id=gb_jur.id if gb_jur else None,
                                 tax_type_id=vat.id if vat else None, rate_source="REGISTRY", rate_percent=Decimal("20"),
                                 taxable_unrounded=Decimal("200"), tax_unrounded=Decimal("40"), tax_amount=Decimal("40.00"),
                                 reporting_code="VAT-STD"))
        inv.tax_quote_id = q.id

    nofact = db.query(BillingCustomer).filter(BillingCustomer.organization_id == oid, BillingCustomer.customer_code == "DEMO-NOFACT").first()
    if nofact is None:
        nofact = BillingCustomer(organization_id=oid, customer_code="DEMO-NOFACT", company_name="No Address Ltd",
                                 display_name="No Address Ltd", currency="GBP", email="nofact@zoikolocal.com")
        db.add(nofact)
        db.flush()
    draft("DEMO-NOFACT-0001", nofact, "80.00", "0.00")
    db.commit()
    print("fixture applied: GB entity GOVERNED, DEMO-GBP-0002 (draft, valid quote), DEMO-NOFACT-0001 (draft, no tax address)")


if __name__ == "__main__":
    main()
